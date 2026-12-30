"""Reports, Operations (docs/design/reports.md §5, Screen 81): uptime, deployments, alerts, versions, disks, response
time and recovery, over the servers in service the reader may see. The deployments and the alerts have permissions of
their own: without them that block is ``{"hidden": true}`` and nothing of it is read."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, time, timedelta

from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone

from core.periods import Period, compared_with, last_months, month_of, next_month
from deployments.models import DEPLOY_READERS, Deployment
from fleet.models import CLIENT_READERS, IN_SERVICE, SERVER_READERS, Client, Server
from monitoring import services as monitoring
from notifications import services as alerts
from notifications.models import ALERT_READERS
from rbac import services as rbac
from releases.models import Release

from .money import change_bp

SERIES, SERIES_MAX = 6, 24
DAYS_MAX = 92  # a longer period has no strip of days
DISK_DAYS = 30
S = Deployment.State
UNDER_WAY = (S.RUNNING, S.VERIFYING)
HIDDEN = {"hidden": True}


def server_key(user) -> str | None:
    """The key the caller reads servers with, or ``None``."""
    held = rbac.effective_permissions(user)
    return next((key for key in SERVER_READERS if key in held), None)


def _now() -> datetime:
    return timezone.now()


def _moment(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min))


def _bp(part: float, whole: float) -> int | None:
    return round(part * 10_000 / whole) if whole else None


def _up_bp(up: int, probed: int) -> int | None:
    """The share of the checks that passed. One that failed keeps it under 100%, however many passed."""
    bp = _bp(up, probed)
    return min(bp, 9_999) if up < probed else bp


def _starts_at(first: date, now: datetime) -> str | None:
    """The checks' day is a UTC day. Until it begins, a period of the Cairo day alone has none: when it will."""
    begins = datetime.combine(first, time.min, tzinfo=UTC)
    return timezone.localtime(begins).isoformat() if now < begins else None


def report(user, key: str, period: Period, client: Client | None = None) -> dict:
    now = _now()
    today = timezone.localdate(now)
    last = min(period.last, today)
    first = period.first or monitoring.first_probed_day(user, key) or last
    before = compared_with(period)
    months = last_months(first, last, SERIES)[-SERIES_MAX:]
    servers = Server.objects.for_user(user, key).filter(status__in=IN_SERVICE, archived_at__isnull=True)
    if client is not None:
        servers = servers.filter(client=client)
    servers = list(servers.select_related("client__pinned_release", "installed_release").order_by("label", "pk"))
    ids = [server.pk for server in servers]
    start = min(first, months[0], before.first if before else first)
    probes = monitoring.uptime_of(user, key, ids, start, last)
    down = monitoring.outages_of(user, key, ids, _moment(start), min(_moment(last + timedelta(days=1)), now))
    # the disk's line is always over the newest 30 days: it looks ahead from today, whatever the period
    means = monitoring.daily_means_of(user, key, ids, min(start, today - timedelta(days=DISK_DAYS)), today)

    def span(period_first: date, period_last: date) -> tuple[datetime, datetime]:
        return _moment(period_first), min(_moment(period_last + timedelta(days=1)), now)

    def totals(days_first: date, days_last: date) -> tuple[int, int]:
        held = [value for by_day in probes.values() for day, value in by_day.items() if days_first <= day <= days_last]
        return sum(up for _, up in held), sum(probed for probed, _ in held)

    from_, to = span(first, last)
    return {
        "period": period.data(first),
        "compared_with": before.data(before.first) if before else None,
        "client": {"id": str(client.pk), "name": client.name} if client else None,
        "servers": len(servers),
        "measured": sum(any(first <= day <= last for day in probes.get(pk, {})) for pk in ids),
        "uptime": {
            "bp": _up_bp(*totals(first, last)),
            "starts_at": _starts_at(first, now),
            "previous_bp": _up_bp(*totals(before.first, before.last)) if before else None,
            "down_minutes": round(sum(row.minutes(from_, to) for row in down)),
            "rows": [
                _server_row(server, probes.get(server.pk, {}), down, first, last, from_, to) for server in servers
            ],
        },
        "deployments": _deployments(user, client, first, last, before, months),
        "alerts": _alerts(user, client, ids, first, last, before),
        "versions": _versions(servers),
        "disks": _disks(servers, means, today),
        "response": [{"month": f"{month:%Y-%m}", "ms": _response(means, month)} for month in months],
        "recovery": [{"month": f"{month:%Y-%m}", **_recovery(down, month)} for month in months],
    }


def _server_row(server, by_day: dict, down: list, first: date, last: date, from_: datetime, to: datetime) -> dict:
    held = {day: value for day, value in by_day.items() if first <= day <= last}
    length = (last - first).days + 1
    days = [first + timedelta(days=n) for n in range(length)] if length <= DAYS_MAX else []
    return {
        "server": {"id": str(server.pk), "label": server.label},
        "client": {"id": str(server.client_id), "name": server.client.name} if server.client_id else None,
        "bp": _up_bp(sum(up for _, up in held.values()), sum(probed for probed, _ in held.values())),
        "down_minutes": round(sum(row.minutes(from_, to) for row in down if row.server_id == server.pk))
        if held
        else None,
        "days": [_up_bp(held[day][1], held[day][0]) if day in held else None for day in days],
    }


def _deployments(user, client, first: date, last: date, before: Period | None, months: list[date]) -> dict:
    """Runs that started and have ended. Only ``verified`` is a success: the version was seen running. One that was
    rolled back, or that a person had to repair, is a failure even when the server is well again."""
    held = rbac.effective_permissions(user)
    key = next((key for key in DEPLOY_READERS if key in held), None)
    clients = next((key for key in CLIENT_READERS if key in held), None)
    if key is None or clients is None:
        return HIDDEN
    rows = Deployment.objects.for_user(user, key).filter(
        client__in=Client.objects.for_user(user, clients).values("pk"), started_at__isnull=False
    )
    rows = rows.exclude(state__in=UNDER_WAY)
    if client is not None:
        rows = rows.filter(client=client)

    def count(start: date, end: date) -> dict:
        found = rows.filter(started_at__gte=_moment(start), started_at__lt=_moment(end + timedelta(days=1)))
        good = Q(state=S.VERIFIED)
        sums = found.order_by().aggregate(worked=Count("pk", filter=good), failed=Count("pk", filter=~good))
        return {**sums, "success_bp": _bp(sums["worked"], sums["worked"] + sums["failed"])}

    series = rows.filter(started_at__gte=_moment(months[0]), started_at__lt=_moment(last + timedelta(days=1)))
    by_month = {
        timezone.localtime(row["month"]).date(): row
        for row in series.annotate(month=TruncMonth("started_at"))
        .order_by()
        .values("month")
        .annotate(worked=Count("pk", filter=Q(state=S.VERIFIED)), failed=Count("pk", filter=~Q(state=S.VERIFIED)))
    }
    none = {"worked": 0, "failed": 0}
    return {
        "hidden": False,
        **count(first, last),
        "previous_bp": count(before.first, before.last)["success_bp"] if before else None,
        "by_month": [
            {"month": f"{month:%Y-%m}", **{name: by_month.get(month, none)[name] for name in none}} for month in months
        ],
    }


def _alerts(user, client, servers: list, first: date, last: date, before: Period | None) -> dict:
    """The alerts opened in the period that the caller may see, by kind; how many of them are still open."""
    held = rbac.effective_permissions(user)
    if not any(key in held for key in ALERT_READERS):
        return HIDDEN
    rows = alerts.visible_alerts(user, alerts.reader_key(user, held), held)
    if client is not None:
        rows = rows.filter(subject_id__in=[client.pk, *servers])

    def opened(start: date, end: date):
        return rows.filter(opened_at__gte=_moment(start), opened_at__lt=_moment(end + timedelta(days=1))).order_by()

    found = opened(first, last).values("kind").annotate(count=Count("pk"), open=Count("pk", filter=Q(resolved_at=None)))
    kinds = sorted(found, key=lambda row: (-row["count"], row["kind"]))
    total, previous = sum(row["count"] for row in kinds), opened(before.first, before.last).count() if before else None
    return {
        "hidden": False,
        "count": total,
        "previous": previous,
        "change_bp": change_bp(total, previous),
        "open": sum(row["open"] for row in kinds),
        "by_kind": kinds,
    }


def _tag(tag: str) -> tuple:
    """Sorts release tags by their numbers; a tag of another shape comes before every version."""
    parts = tag.removeprefix("v").split(".")
    return (1, *map(int, parts)) if len(parts) == 3 and all(part.isdigit() for part in parts) else (0,)


def _versions(servers: list) -> dict:
    """What the panel recorded as installed on each server **now**, the newest version first."""
    # guard: unscoped-ok: releases are the platform's own list, public to every reader of a server
    offered = Release.objects.filter(withdrawn=False, prerelease=False, integrity_alert=False)
    newest = max(offered.values_list("tag", flat=True), key=_tag, default=None)
    installed = {
        server.installed_release.tag: server.installed_release for server in servers if server.installed_release
    }
    counts = Counter(server.installed_release.tag for server in servers if server.installed_release)
    pinned = {
        server.client_id: server.client for server in servers if server.client_id and server.client.pinned_release_id
    }
    return {
        "newest": newest,
        "on_newest": counts.get(newest, 0),
        "unknown": sum(server.installed_release is None for server in servers),
        "rows": [
            {
                "tag": tag,
                "published_at": installed[tag].published_at.isoformat() if installed[tag].published_at else None,
                "servers": counts[tag],
            }
            for tag in sorted(counts, key=_tag, reverse=True)
        ],
        "pinned": [
            {"client": {"id": str(pk), "name": client.name}, "tag": client.pinned_release.tag}
            for pk, client in sorted(pinned.items(), key=lambda item: item[1].name.casefold())
        ],
    }


def _disks(servers: list, means: dict, today: date) -> list[dict]:
    """The fullest disk of each server, the fullest first, and when it passes the limit (the server page's own rule)."""
    rows = []
    for server in servers:
        by_day = means.get(server.pk, {})
        points = [
            (day.toordinal(), by_day[day][1])
            for day in sorted(by_day)
            if day > today - timedelta(days=DISK_DAYS) and by_day[day][1] is not None
        ]
        used, age = (points[-1][1], today.toordinal() - points[-1][0]) if points else (None, 0)
        rows.append(
            {
                "server": {"id": str(server.pk), "label": server.label},
                "used_bp": None if used is None else round(used * 100),
                "forecast": monitoring.disk_outlook(points, used, age),
            }
        )
    return sorted(rows, key=lambda row: (row["used_bp"] is None, -(row["used_bp"] or 0), row["server"]["label"]))


def _response(means: dict, month: date) -> int | None:
    """The mean time of an answer over every server's reports of the month, weighted by the reports."""
    until = next_month(month)
    held = [
        (samples, ms)
        for by_day in means.values()
        for day, (samples, _, ms) in by_day.items()
        if month <= day < until and ms is not None
    ]
    weight = sum(samples for samples, _ in held)
    return round(sum(samples * ms for samples, ms in held) / weight) if weight else None


def _recovery(down: list, month: date) -> dict:
    """From the start of an outage to its end, over those that began in the month and have ended."""
    held = [
        (row.ended_at - row.started_at).total_seconds() / 60
        for row in down
        if row.ended_at and month_of(timezone.localtime(row.started_at).date()) == month
    ]
    return {"minutes": round(sum(held) / len(held)) if held else None, "outages": len(held)}
