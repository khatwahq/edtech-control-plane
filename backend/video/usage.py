"""A client's use of the video service, from the readings kept (``VideoUsageReading``) and the GPU minutes typed by a
person (``VideoExtraUsage``), and the alert for a library nobody reads. No network and no cost here.

**Whose day.** A day counts for the client that had the library on it, by the Cairo dates of the links. On the day a
library moves from one client to another, the day is the new client's alone: a library is moved to put a mistaken link
right, and one day must not be billed twice. A day on which nobody had the library is nobody's.

**What is not known is None with a reason, never 0.** ``days_missing`` counts the ended days without a reading; today
is not missing before it ends. A sum or a mean with missing days is that of the days read.

**A day whose traffic went down.** The service's newest value counts, as it is what the service charges by, but a day's
traffic can only grow: ``delivery_lowered`` counts the days with a value below an earlier one, so that a wrong 0 is seen
by a person before a month is billed."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db.models import Max
from django.utils import timezone

from core.periods import month_of, months_between, next_month
from fleet.models import Client
from notifications import services as alerts
from notifications.models import Alert, Severity, Subject

from .models import VideoExtraUsage, VideoLibrary, VideoUsageReading

CLOSED_MONTHS = 12  # how many ended months a client's answer holds
LATE_AFTER = timedelta(hours=26)  # a day and two missed hours
MISSING_ALERT = "video.reading_missing"
NO_LIBRARY, NOT_READ, NOT_TYPED = "no_library", "not_read", "not_typed"


@dataclass(frozen=True)
class Figure:
    value: int | None
    days_read: int
    days_missing: int
    reason: str | None  # why there is no value


@dataclass(frozen=True)
class MonthUse:
    month: date
    storage: Figure  # the mean of the days read, in bytes
    delivery: Figure  # the sum of the days read, in bytes
    delivery_lowered: int  # the days whose newest value is below an earlier one
    gpu_minutes: int | None
    extra_version: int  # of the typed minutes; 0: never typed


@dataclass(frozen=True)
class Use:
    current: MonthUse
    closed: list[MonthUse]  # newest first


def holder(links: Iterable[VideoLibrary], library_uuid: uuid.UUID, day: date):
    """The id of the client whose day this is, or None. ``links``: every link of the library, of any client."""
    touching = [
        row
        for row in links
        if row.library_uuid == library_uuid
        and timezone.localdate(row.created_at) <= day
        and (row.unlinked_at is None or day <= timezone.localdate(row.unlinked_at))
    ]
    last = max(touching, key=lambda row: row.created_at, default=None)
    return last.client_id if last else None


def newest(readings, field: str) -> dict[tuple[uuid.UUID, date], VideoUsageReading]:
    """Of each library and day, the newest reading that holds ``field``."""
    rows = readings.filter(**{f"{field}__isnull": False}).order_by("library_uuid", "day", "-read_at")
    return {(row.library_uuid, row.day): row for row in rows.distinct("library_uuid", "day")}


def _storage(days: dict[date, list[uuid.UUID]], found, today: date) -> Figure:
    values, missing = [], 0
    for day, libraries in days.items():
        # two libraries on one day: the client changed its library, and the later reading is the new one's
        rows = [found[library, day] for library in libraries if (library, day) in found]
        if rows:
            values.append(max(rows, key=lambda row: row.read_at).storage_bytes)
        elif day < today:
            missing += 1
    mean = (2 * sum(values) + len(values)) // (2 * len(values)) if values else None  # to the nearest byte
    return Figure(mean, len(values), missing, _reason(days, mean))


def _delivery(days: dict[date, list[uuid.UUID]], found, today: date) -> Figure:
    values, read, missing = [], 0, 0
    for day, libraries in days.items():
        rows = [found[library, day] for library in libraries if (library, day) in found]
        values += [row.bandwidth_bytes for row in rows]
        if len(rows) == len(libraries):
            read += 1
        elif day < today:
            missing += 1
    total = sum(values) if values else None
    return Figure(total, read, missing, _reason(days, total))


def _reason(days, value: int | None) -> str | None:
    if value is not None:
        return None
    return NOT_READ if days else NO_LIBRARY


def of_client(client: Client, links, readings, extras, today: date | None = None) -> Use:
    """``links``, ``readings``, ``extras``: querysets of the three tables that the caller may read, of any client."""
    today = today or timezone.localdate()
    current = month_of(today)
    libraries = {row.library_uuid for row in links.filter(client=client)}
    links = list(links.filter(library_uuid__in=libraries))
    typed = {row.month: row for row in extras.filter(client=client).order_by("month", "-version").distinct("month")}
    begun = [month_of(timezone.localdate(row.created_at)) for row in links if row.client_id == client.pk]
    months = months_between(min([*begun, *typed, current]), current)[-(CLOSED_MONTHS + 1) :]
    readings = readings.filter(client=client, day__gte=months[0], day__lte=today)
    storage, traffic = newest(readings, "storage_bytes"), newest(readings, "bandwidth_bytes")
    most = readings.order_by().values_list("library_uuid", "day").annotate(most=Max("bandwidth_bytes"))
    lowered = {(row[0], row[1]) for row in most if row[2] is not None and traffic[row[:2]].bandwidth_bytes < row[2]}

    # an archived client keeps its link, whose days end with the day it was archived
    last = today if client.archived_at is None else min(today, timezone.localdate(client.archived_at))

    def one(month: date) -> MonthUse:
        end = min(next_month(month) - timedelta(days=1), last)
        held = {}
        for day in (month + timedelta(days=place) for place in range((end - month).days + 1)):
            mine = [library for library in libraries if holder(links, library, day) == client.pk]
            if mine:
                held[day] = mine
        extra = typed.get(month)
        return MonthUse(
            month,
            _storage(held, storage, today),
            _delivery(held, traffic, today),
            sum(any((library, day) in lowered for library in mine) for day, mine in held.items()),
            extra.gpu_minutes if extra else None,
            extra.version if extra else 0,
        )

    *closed, now = [one(month) for month in months]
    return Use(now, closed[::-1])


# --- the alert for a library nobody reads ---------------------------------------------------------------------------


def _late(now: datetime) -> dict[uuid.UUID, Client]:
    """The clients whose library, linked for longer than ``LATE_AFTER``, has no good reading since then. A good one
    holds the storage: that is the value nobody can fill in later."""
    since = now - LATE_AFTER
    # guard: unscoped-ok: a system sweep over the linked libraries
    linked = VideoLibrary.objects.filter(unlinked_at__isnull=True, created_at__lte=since).select_related("client")
    linked = list(linked.exclude(client__status=Client.Status.ARCHIVED))
    # guard: unscoped-ok: a system sweep over the readings since then
    good = VideoUsageReading.objects.filter(read_at__gt=since, storage_bytes__isnull=False)
    good = set(good.order_by().values_list("client_id", "library_uuid").distinct())
    return {row.client_id: row.client for row in linked if (row.client_id, row.library_uuid) not in good}


def _dedupe(client_id) -> str:
    return f"{MISSING_ALERT}:client:{client_id}"


def watch(now: datetime | None = None) -> None:
    """The default worker, every minute: opens one alert per late client, and closes it once a good reading is in, the
    library is unlinked, the client archived or the switch turned off."""
    late = _late(now or timezone.now()) if settings.VIDEO_BILLING_ENABLED else {}
    # guard: unscoped-ok: the open alerts of this kind, a system read
    told = Alert.objects.filter(kind=MISSING_ALERT, resolved_at__isnull=True)
    told = set(told.values_list("subject_id", flat=True))
    for client_id in sorted(told - set(late), key=str):
        alerts.resolve_alert(_dedupe(client_id))
    for client_id in sorted(set(late) - told, key=str):
        alerts.open_alert(
            MISSING_ALERT,
            Severity.WARNING,
            subject_type=Subject.CLIENT,
            subject_id=client_id,
            text=f"The video use of client {late[client_id].name} has not been read for 26 hours or more. The storage "
            "of a day nobody reads cannot be filled in later. Check the hourly command video_usage_read.",
            dedupe=_dedupe(client_id),
            link=f"/clients/{client_id}",
        )


# --- the GPU minutes typed by a person ------------------------------------------------------------------------------


def typed_version(extras, client: Client, month: date) -> int:
    newest_row = extras.filter(client=client, month=month).order_by("-version").first()
    return newest_row.version if newest_row else 0


def type_minutes(actor, client: Client, month: date, version: int, gpu_minutes: int) -> VideoExtraUsage:
    # guard: unscoped-ok: a write on the client the caller has locked
    return VideoExtraUsage.objects.create(
        client=client, month=month, version=version, gpu_minutes=gpu_minutes, created_by=actor
    )
