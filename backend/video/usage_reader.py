"""Reads every linked library's use at the video service and keeps it (``manage.py video_usage_read``, hourly, in
``web``). For each library: today's row, always (storage, settings, the total play time, and today's traffic if the
answer holds it), and a row for each other day of the trend whose value is new or changed. ``video.usage`` has the rule
of whose day it is.

The service's trend dates are kept as given. One library's failure stops no other. One run at a time (an advisory lock
held by the whole run); the network calls run with no transaction open. **Locks**, per library: its client's row."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

from django.db import connection, transaction
from django.utils import timezone

from fleet.models import Client

from . import usage, usage_client
from .models import VideoLibrary, VideoUsageReading

logger = logging.getLogger(__name__)
RUN_LOCK = 734_612  # pg advisory lock, held by a whole run
INTERNAL = "internal"


@dataclass
class Report:
    read: int = 0
    stored: int = 0
    without_storage: int = 0
    skipped: int = 0  # unlinked, moved or archived while it was being read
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
        for link in links.order_by("created_at", "id"):
            try:
                _read(link, report)
            except usage_client.ReadError as exc:
                report.failed.append(exc.code)
            except Exception:
                logger.exception("could not keep the video use of link %s; the next run tries again", link.pk)
                report.failed.append(INTERNAL)
        return report


def _read(link: VideoLibrary, report: Report) -> None:
    read_at = timezone.now()
    found = usage_client.use(link.library_uuid)
    try:
        drm = usage_client.drm(link.library_uuid)
    except usage_client.ReadError as exc:  # whether this credential may read them is undocumented
        report.settings_failed.append(exc.code)
        drm = usage_client.Drm(None, None)
    stored = _keep(link, read_at, found, drm)
    if stored is None:
        report.skipped += 1
        return
    report.read += 1
    report.stored += stored
    report.without_storage += found.storage_bytes is None


def _keep(link: VideoLibrary, read_at: datetime, found: usage_client.Use, drm: usage_client.Drm) -> int | None:
    """How many rows were added. None: the library is not this client's any more."""
    today = timezone.localdate(read_at)
    with transaction.atomic():
        # guard: unscoped-ok: the link's client, locked: no link of it changes meanwhile
        client = Client.objects.select_for_update(no_key=True).get(pk=link.client_id)
        # guard: unscoped-ok: every link of the library just read
        links = list(VideoLibrary.objects.filter(library_uuid=link.library_uuid))
        if client.status == Client.Status.ARCHIVED or not any(
            row.pk == link.pk and row.unlinked_at is None for row in links
        ):
            return None
        mine = {
            day: traffic
            for day, traffic in found.days.items()
            if usage.holder(links, link.library_uuid, day) == client.pk
        }
        now = mine.pop(today, usage_client.Traffic(None, None))
        rows = [
            _row(
                link,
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
        kept = VideoUsageReading.objects.filter(client=client, library_uuid=link.library_uuid, day__in=list(mine))
        known = {name: usage.newest(kept, name) for name in ("bandwidth_bytes", "views")}
        for day, traffic in sorted(mine.items()):
            if any(_changed(getattr(traffic, name), rows_, link, day, name) for name, rows_ in known.items()):
                rows.append(_row(link, day, read_at, traffic))
        VideoUsageReading.objects.bulk_create(rows)  # guard: unscoped-ok: a write on the locked client
        return len(rows)


def _changed(value: int | None, known: dict, link: VideoLibrary, day, name: str) -> bool:
    """A value that this answer did not hold changes nothing."""
    before = known.get((link.library_uuid, day))
    return value is not None and (before is None or getattr(before, name) != value)


def _row(link: VideoLibrary, day, read_at: datetime, traffic: usage_client.Traffic, **rest) -> VideoUsageReading:
    return VideoUsageReading(
        client_id=link.client_id,
        library_uuid=link.library_uuid,
        day=day,
        read_at=read_at,
        bandwidth_bytes=traffic.bandwidth_bytes,
        views=traffic.views,
        **rest,
    )
