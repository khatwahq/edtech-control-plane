"""Reads every linked library's use at the video service and keeps it (``manage.py video_usage_read``, hourly, in
``web``). For each library: today's row, always (storage, settings, the total play time, and today's traffic if the
answer holds it), and a row for each other day of the trend whose value is new or changed. ``video.usage`` has the rule
of whose day it is.

**A library that left its client** (unlinked, moved, or the client archived) is read for ``FINISH_DAYS`` more, for the
traffic of the days it was its client's: the service goes on counting a day after we last asked. Its storage is not
read any more: that would be another day's.

The service's trend dates are kept as given. One library's failure stops no other. One run at a time (an advisory lock
held by the whole run); the network calls run with no transaction open. **Locks**, per library: its client's row."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from fleet.models import Client

from . import usage, usage_client
from .models import VideoLibrary, VideoUsageReading

logger = logging.getLogger(__name__)
RUN_LOCK = 734_612  # pg advisory lock, held by a whole run
INTERNAL = "internal"
FINISH_DAYS = 7


@dataclass
class Report:
    read: int = 0
    stored: int = 0
    without_storage: int = 0
    skipped: int = 0  # unlinked, moved or archived while it was being read
    finished: int = 0  # read for the traffic of a client that has the library no more
    lowered: int = 0  # days whose traffic the service now says is less than it said before
    failed: list[str] = field(default_factory=list)  # the code of each library not read
    settings_failed: list[str] = field(default_factory=list)  # read, but not its DRM settings


@contextmanager
def _alone():
    # guard: unscoped-ok: an advisory lock, no rows read
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [RUN_LOCK])
        taken = cursor.fetchone()[0]
    try:
        yield taken
    finally:
        if taken:
            # guard: unscoped-ok: an advisory lock, no rows read
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [RUN_LOCK])


def run() -> Report | None:
    """None: another run holds the lock, and nothing was read."""
    with _alone() as taken:
        if not taken:
            return None
        report = Report()
        # guard: unscoped-ok: the system reads every linked library
        links = VideoLibrary.objects.filter(unlinked_at__isnull=True).exclude(client__status=Client.Status.ARCHIVED)
        links = list(links.order_by("created_at", "id"))
        for link in links:
            _try(report, link.pk, _read, link, report)
        for client_id, library_uuid in _left({(link.client_id, link.library_uuid) for link in links}):
            _try(report, library_uuid, _finish, client_id, library_uuid, report)
        return report


def _try(report: Report, name, step, *given) -> None:
    try:
        step(*given)
    except usage_client.ReadError as exc:
        report.failed.append(exc.code)
    except Exception:
        logger.exception("could not keep the video use of %s; the next run tries again", name)
        report.failed.append(INTERNAL)


def _left(live: set) -> list[tuple]:
    """``(client id, library)`` of the links that ended lately: by the link's own date, not by the last reading, which
    may be older. An archived client keeps its link and has no date of its own; its row is not changed after that."""
    since = timezone.now() - timedelta(days=FINISH_DAYS)
    ended = Q(unlinked_at__gte=since) | Q(
        unlinked_at__isnull=True, client__status=Client.Status.ARCHIVED, client__updated_at__gte=since
    )
    # guard: unscoped-ok: the system finishes the days of the libraries that left
    rows = VideoLibrary.objects.filter(ended).order_by().values_list("client_id", "library_uuid").distinct()
    return sorted((row for row in rows if row not in live), key=str)


def _finish(client_id, library_uuid, report: Report) -> None:
    read_at = timezone.now()
    try:
        found = usage_client.use(library_uuid)
    except usage_client.ReadError as exc:
        # guard: not-a-secret: one of the fixed failure codes
        if exc.code == usage_client.NOT_FOUND:  # deleted at the service: what was read is all there will be
            return
        raise
    with transaction.atomic():
        # guard: unscoped-ok: the library's client, locked: no link of it changes meanwhile
        client = Client.objects.select_for_update(no_key=True).get(pk=client_id)
        days = _days_of(client, library_uuid, found)
        if client.status == Client.Status.ARCHIVED:  # its link has no end: its days end with the day it was archived
            last = timezone.localdate(client.updated_at)
            days = {day: traffic for day, traffic in days.items() if day <= last}
        rows = _past(client, library_uuid, days, read_at, report)
        VideoUsageReading.objects.bulk_create(rows)  # guard: unscoped-ok: a write on the locked client
    report.finished += 1
    report.stored += len(rows)


def _read(link: VideoLibrary, report: Report) -> None:
    read_at = timezone.now()
    found = usage_client.use(link.library_uuid)
    try:
        drm = usage_client.drm(link.library_uuid)
    except usage_client.ReadError as exc:  # whether this credential may read them is undocumented
        report.settings_failed.append(exc.code)
        drm = usage_client.Drm(None, None)
    stored = _keep(link, read_at, found, drm, report)
    if stored is None:
        report.skipped += 1
        return
    report.read += 1
    report.stored += stored
    report.without_storage += found.storage_bytes is None


def _keep(
    link: VideoLibrary, read_at: datetime, found: usage_client.Use, drm: usage_client.Drm, report: Report
) -> int | None:
    """How many rows were added. None: the library is not this client's any more."""
    today = timezone.localdate(read_at)
    with transaction.atomic():
        # guard: unscoped-ok: the link's client, locked: no link of it changes meanwhile
        client = Client.objects.select_for_update(no_key=True).get(pk=link.client_id)
        # guard: unscoped-ok: whether the link is still the client's
        live = VideoLibrary.objects.filter(pk=link.pk, unlinked_at__isnull=True).exists()
        if client.status == Client.Status.ARCHIVED or not live:
            return None
        mine = _days_of(client, link.library_uuid, found)
        now = mine.pop(today, usage_client.Traffic(None, None))
        rows = [
            _row(
                client,
                link.library_uuid,
                today,
                read_at,
                now,
                storage_bytes=found.storage_bytes,
                play_seconds_total=found.play_seconds_total,
                drm_policy=drm.policy,
                drm_billing_mode=drm.billing_mode,
            )
        ]
        # guard: unscoped-ok: the locked client's own readings
        so_far = VideoUsageReading.objects.filter(client=client, library_uuid=link.library_uuid, day=today)
        before = usage.newest(so_far, "bandwidth_bytes").get((link.library_uuid, today))
        report.lowered += _fell(now.bandwidth_bytes, before)
        rows += _past(client, link.library_uuid, mine, read_at, report)
        VideoUsageReading.objects.bulk_create(rows)  # guard: unscoped-ok: a write on the locked client
        return len(rows)


def _days_of(client: Client, library_uuid, found: usage_client.Use) -> dict[date, usage_client.Traffic]:
    # guard: unscoped-ok: every link of the library just read
    links = list(VideoLibrary.objects.filter(library_uuid=library_uuid))
    return {day: traffic for day, traffic in found.days.items() if usage.holder(links, library_uuid, day) == client.pk}


def _past(client: Client, library_uuid, days: dict, read_at: datetime, report: Report) -> list[VideoUsageReading]:
    """A row for each of these days with a value that is new or changed. One that the answer did not hold is neither."""
    # guard: unscoped-ok: the locked client's own readings
    kept = VideoUsageReading.objects.filter(client=client, library_uuid=library_uuid, day__in=list(days))
    known = {name: usage.newest(kept, name) for name in ("bandwidth_bytes", "views")}
    rows = []
    for day, traffic in sorted(days.items()):
        changed = False
        for name, found in known.items():
            value, before = getattr(traffic, name), found.get((library_uuid, day))
            changed = changed or (value is not None and (before is None or value != getattr(before, name)))
        report.lowered += _fell(traffic.bandwidth_bytes, known["bandwidth_bytes"].get((library_uuid, day)))
        if changed:
            rows.append(_row(client, library_uuid, day, read_at, traffic))
    return rows


def _fell(value: int | None, before: VideoUsageReading | None) -> bool:
    return value is not None and before is not None and value < before.bandwidth_bytes


def _row(
    client: Client, library_uuid, day: date, read_at: datetime, traffic: usage_client.Traffic, **rest
) -> VideoUsageReading:
    return VideoUsageReading(
        client=client,
        library_uuid=library_uuid,
        day=day,
        read_at=read_at,
        bandwidth_bytes=traffic.bandwidth_bytes,
        views=traffic.views,
        **rest,
    )
