"""What the Operations report reads (docs/design/reports.md §5; ``reports.operations``): uptime, outages and the daily
metrics of many servers at once. Read only, on the caller's scoped rows. The probe's and the metrics' days are UTC."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

from django.db.models import Max, Min

from . import server_page
from .models import BackupRun, MetricDay, Outage, UptimeDay

DISK, RESPONSE = "disk_pct_max", "app_mean_ms"


@dataclass(frozen=True)
class Down:
    """A time a server was down; ``ended_at`` is ``None`` while it still is."""

    server_id: object
    started_at: datetime
    ended_at: datetime | None

    def minutes(self, start: datetime, end: datetime) -> float:
        """How much of it lies between the two moments."""
        overlap = min(self.ended_at or end, end) - max(self.started_at, start)
        return max(overlap.total_seconds() / 60, 0)


def uptime(user, key: str, servers: list, first: date, last: date) -> dict:
    """``{server id: {day: (probe cycles, cycles where everything answered)}}``."""
    rows = UptimeDay.objects.for_user(user, key).filter(server__in=servers, day__range=(first, last), probed__gt=0)
    found: dict = defaultdict(dict)
    for server, day, probed, up in rows.values_list("server_id", "day", "probed", "up"):
        found[server][day] = (probed, up)
    return dict(found)


def outages(user, key: str, servers: list, start: datetime, end: datetime) -> list[Down]:
    """The times a server was down that touch the span. An agent that went silent, or a deploy, is not one."""
    rows = Outage.objects.for_user(user, key).filter(server__in=servers, cause=Outage.Cause.DOWN, started_at__lt=end)
    rows = rows.exclude(ended_at__lte=start).order_by("started_at")
    return [Down(*row) for row in rows.values_list("server_id", "started_at", "ended_at")]


def daily_means(user, key: str, servers: list, first: date, last: date) -> dict:
    """``{server id: {day: (samples, mean disk use in %, mean response in ms)}}``; a value nobody measured is
    ``None``."""
    rows = MetricDay.objects.for_user(user, key).filter(server__in=servers, day__range=(first, last))
    found: dict = defaultdict(dict)
    for server, day, samples, stats in rows.values_list("server_id", "day", "samples", "stats"):
        found[server][day] = (samples, *((stats.get(name) or [None, None])[1] for name in (DISK, RESPONSE)))
    return dict(found)


def first_probed_day(user, key: str) -> date | None:
    return UptimeDay.objects.for_user(user, key).aggregate(day=Min("day"))["day"]


def last_good_backups(user, key: str, servers: list) -> dict:
    """``{server id: when its newest good backup was taken}``; one that never had any is not in it."""
    rows = BackupRun.objects.for_user(user, key).filter(server__in=servers, ok=True, kind__in=server_page.DUMP_KINDS)
    return dict(rows.order_by().values("server_id").annotate(at=Max("stamp")).values_list("server_id", "at"))
