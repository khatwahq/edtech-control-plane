"""The status pages (design/observability.md §7.1, §7.2; PR O4): read-only answers built from what the outside probe,
the agent's reports and the panel's own records already hold. Nothing here writes, and nothing leaves the panel as a
file (decision 22).

Every query is scoped to the reader: the server is found with ``Server.objects.for_user(user, key)`` and every
monitoring row with ``for_user`` and the same server-reader key. Two reads are not scoped by a model of their own and
say so: the server's open alerts (the alert rows of a server the reader may read) and the client's domain and stage
(through the server row the reader found). The cost appears only for a holder of ``servers.costs``. Business numbers
never appear: they are not in ``ServerHealth`` or the samples (§7.3, O5).

**Badges** (one list everywhere): ``healthy``, ``warning``, ``critical``, ``stale`` (the source is older than three of
its intervals: three reports for the agent, three probe cycles for the probe, three days for the daily TLS check) and
``muted`` (a warning or critical level of a rule muted in maintenance). A value's level comes from the rule state the
last live report left in ``ServerHealth.rules`` (O3), else from the effective limits of ``monitoring.limits``. Rows of
rules deferred to 3d / 3h (version, features, unapplied migrations) show the §6.1 level for display only; they alert
nothing yet.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from fleet.models import MaintenanceWindow, Server
from notifications.models import RANK, Alert, Subject

from . import limits as limits_service
from . import probes, rules
from .models import (
    BackupRun,
    MetricHour,
    Outage,
    ProbeSample,
    ReportSample,
    RouteStatHour,
    ServerHealth,
    State,
    UptimeDay,
)
from .report_schema import stamp

HEALTHY, WARNING, CRITICAL, STALE, MUTED = "healthy", "warning", "critical", "stale", "muted"
PROBE, AGENT, PANEL = "probe", "agent", "panel"
REPORT_EVERY = timedelta(seconds=60)
PROBE_EVERY = timedelta(seconds=60)
TLS_EVERY = timedelta(days=1)
STALE_AFTER = 3  # intervals of the source
TABS = (
    "overview",
    "infrastructure",
    "database",
    "app",
    "errors",
    "security",
    "backups",
    "deploy",
    "jobs",
    "runtime",
    "limits",
)
# worst first: the state's own weight (0 healthy .. 3 critical) and its order among equals
STATE_WEIGHT = {
    State.DOWN: 3,
    State.SILENT: 2,
    State.DEGRADED: 2,
    State.UNKNOWN: 1,
    State.MAINTENANCE: 1,
    State.OK: 0,
}
STATE_ORDER = [State.DOWN, State.SILENT, State.DEGRADED, State.UNKNOWN, State.MAINTENANCE, State.OK]
RENEWAL_SOON = 14  # days, the stat card "renewing in 14 days" (§7.1)
TLS_WARNING_DAYS, TLS_CRITICAL_DAYS = 14, 3
RENEWAL_WARNING_DAYS, RENEWAL_CRITICAL_DAYS = 14, 3
SILENT_WARNING, SILENT_CRITICAL = timedelta(minutes=15), timedelta(minutes=60)
NIGHTLY_LIMIT_H, OFFSITE_LIMIT_H = 26, 48
LISTED = 20  # outages, maintenance windows, alerts
BACKUPS_LISTED = 30


def clock() -> datetime:
    """The time the answers are computed for (one place, so tests can pin it)."""
    return timezone.now()


# --- formatting ------------------------------------------------------------------------------------------------------


def _num(value: float, digits: int = 1) -> str:
    text = f"{value:,.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def size(value: float | None) -> str:
    """Bytes in the largest unit that keeps a whole part (1024-based, as the host reports them)."""
    if value is None:
        return "—"
    for unit, scale in (("TB", 2**40), ("GB", 2**30), ("MB", 2**20), ("KB", 2**10)):
        if abs(value) >= scale:
            return f"{_num(value / scale, 2)} {unit}"
    return f"{_num(value, 0)} B"


def rate(value: float | None) -> str:
    return "—" if value is None else f"{size(value)}/s"


def pct(value: float | None) -> str:
    return "—" if value is None else f"{_num(value, 1)} %"


def ms(value: float | None) -> str:
    return "—" if value is None else f"{_num(value, 1)} ms"


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    seconds = max(0.0, seconds)
    if seconds < 90:
        return f"{int(seconds)} s"
    if seconds < 90 * 60:
        return f"{int(seconds // 60)} min"
    if seconds < 48 * 3600:
        return f"{_num(seconds / 3600, 1)} h"
    return f"{_num(seconds / 86400, 1)} days"


def count(value: float | None) -> str:
    return "—" if value is None else _num(value, 0)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _day(value: date) -> str:
    """A calendar day as the pages write it: "9 Feb 2027" (never 2/9/2027)."""
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def _expiry(value: str) -> str:
    """A reported expiry stamp as a Cairo calendar day ("27 Dec 2026"), or the stamp as sent if it does not parse."""
    at = stamp(value)
    return value if at is None else _day(timezone.localtime(at).date())


def _at(value: datetime) -> str:
    """An instant in the panel's zone (Africa/Cairo, settings.TIME_ZONE), as the pages write it:
    "7 Dec 2026, 16:18 Cairo time"."""
    local = timezone.localtime(value)
    return f"{_day(local.date())}, {local:%H:%M} Cairo time"


# --- rows ------------------------------------------------------------------------------------------------------------


@dataclass
class Row:
    """One value of the page: its name, a detail line, where it comes from, its limits and its badge."""

    key: str
    name: str
    value: str
    detail: str = ""
    source: str = AGENT
    checked_at: datetime | None = None
    fresh: bool = True
    limits: dict | None = None
    level: str = HEALTHY  # healthy, warning, critical
    muted: bool = False
    number: float | None = None

    @property
    def badge(self) -> str:
        if not self.fresh:
            return STALE
        if self.muted and self.level in (WARNING, CRITICAL):
            return MUTED
        return self.level

    def data(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "value": self.value,
            "detail": self.detail,
            "source": self.source,
            "checked_at": _iso(self.checked_at),
            "fresh": self.fresh,
            "limits": self.limits,
            "badge": self.badge,
            "number": self.number,
        }


@dataclass
class Context:
    server: Server
    health: ServerHealth | None
    now: datetime
    limits: dict
    alerts: list = field(default_factory=list)

    @property
    def values(self) -> dict:
        current = self.health.current if self.health else {}
        return current.get("values") or {}

    @property
    def detail(self) -> dict:
        current = self.health.current if self.health else {}
        return current.get("detail") or {}

    @property
    def states(self) -> dict:
        return (self.health.rules if self.health else None) or {}

    @property
    def report_at(self) -> datetime | None:
        return self.health.last_report_at if self.health else None

    @property
    def probe_at(self) -> datetime | None:
        return self.health.last_probe_at if self.health else None

    @property
    def report_fresh(self) -> bool:
        return fresh(self.report_at, REPORT_EVERY, self.now)

    @property
    def in_maintenance(self) -> bool:
        return self.server.status == Server.Status.MAINTENANCE

    def open_kinds(self) -> dict[str, str]:
        return {alert.kind: alert.severity for alert in self.alerts}


def fresh(at: datetime | None, every: timedelta, now: datetime) -> bool:
    """Not stale: seen within three of the source's intervals."""
    return at is not None and now - at <= every * STALE_AFTER


def _limits(rule: rules.Rule, limit: rules.Limit) -> dict:
    return {"warning": limit.warning, "critical": limit.critical, "unit": rule.unit, "lower_is_worse": rule.low}


def _level_of(severity: str | None) -> str:
    return {rules.WARNING: WARNING, rules.CRITICAL: CRITICAL}.get(severity, HEALTHY)


def rule_row(ctx: Context, key: str, rule_key: str, name: str, value: str, detail: str = "") -> Row:
    """A value watched by a rule of O3: its badge is the rule's level on the last live report (muted in maintenance)."""
    rule = rules.RULES[rule_key]
    limit = ctx.limits[rule_key]
    number = rule.value(ctx.values, ctx.detail)
    state = ctx.states.get(rule_key) or {}
    if state.get("level") is not None and "value" in state:
        level = _level_of(state["level"])
        muted = bool(state.get("muted"))
    elif number is not None and not rule.days:
        level = _level_of(rules.level(rule, limit, number))
        muted = ctx.in_maintenance and rule.muted_in_maintenance and level != HEALTHY
    else:
        level, muted = HEALTHY, False
    has_data = ctx.report_at is not None and (number is not None or value != "—")
    return Row(
        key,
        name,
        value,
        detail,
        AGENT,
        ctx.report_at,
        fresh=ctx.report_fresh if has_data or ctx.report_at else False,
        limits=_limits(rule, limit),
        level=level,
        muted=muted,
        number=number,
    )


def info_row(ctx: Context, key: str, name: str, value: str, detail: str = "", number: float | None = None) -> Row:
    """A value no rule watches: healthy unless its source is stale."""
    return Row(key, name, value, detail, AGENT, ctx.report_at, fresh=ctx.report_fresh, number=number)


def _display_level(bad: bool, severity: str = CRITICAL) -> str:
    return severity if bad else HEALTHY


# --- one server: the rows of each tab ----------------------------------------------------------------------------


def _probe_rows(ctx: Context, latest: ProbeSample | None) -> list[Row]:
    health = ctx.health
    domain = ctx.server.client.domain if ctx.server.client_id else ""
    targets = {
        probes.API: ("API health check", f"https://api.{domain}/api/health/" if domain else "no domain recorded"),
        probes.SITE: ("Website", f"https://{domain}/" if domain else "no domain recorded"),
        probes.DASHBOARD: ("Dashboard", f"https://dashboard.{domain}/" if domain else "no domain recorded"),
    }
    out = []
    for kind, (name, where) in targets.items():
        failing = getattr(health, f"{kind}_fail", 0) if health else 0
        error = getattr(health, f"{kind}_error", "") if health else ""
        answer_ms = getattr(latest, f"{kind}_ms", None) if latest else None
        status = getattr(latest, f"{kind}_status", None) if latest else None
        if health is None or health.last_probe_at is None:
            value, level = ("no probe target" if health and health.target_error else "not probed yet"), HEALTHY
        elif failing:
            value = f"failing ({failing} in a row)"
            level = CRITICAL if failing >= 3 else WARNING
        else:
            value, level = "answering", HEALTHY
        parts = [where]
        if status:
            parts.append(f"HTTP {status}")
        if answer_ms is not None and latest is not None:
            parts.append(f"{answer_ms} ms")
        if error:
            parts.append(f"error: {error}")
        out.append(
            Row(
                f"probe_{kind}",
                name,
                value,
                " · ".join(parts),
                PROBE,
                ctx.probe_at,
                fresh=fresh(ctx.probe_at, PROBE_EVERY, ctx.now),
                limits={"warning": None, "critical": 3, "unit": "failures", "lower_is_worse": False},
                level=level,
                muted=ctx.in_maintenance and level != HEALTHY,
                number=float(failing),
            )
        )
    return out


def _tls_row(ctx: Context) -> Row:
    health = ctx.health
    limits = {"warning": TLS_WARNING_DAYS, "critical": TLS_CRITICAL_DAYS, "unit": "days", "lower_is_worse": True}
    if health is None or health.tls_checked_at is None:
        return Row("tls", "TLS certificate", "not checked yet", "", PROBE, None, fresh=False, limits=limits)
    if health.tls_error or health.tls_not_after is None:
        return Row(
            "tls",
            "TLS certificate",
            "could not be read",
            f"error: {health.tls_error or 'unknown'}",
            PROBE,
            health.tls_checked_at,
            fresh=fresh(health.tls_checked_at, TLS_EVERY, ctx.now),
            limits=limits,
            level=WARNING,
        )
    days = (health.tls_not_after - ctx.now).total_seconds() / 86400
    level = CRITICAL if days < TLS_CRITICAL_DAYS else WARNING if days < TLS_WARNING_DAYS else HEALTHY
    detail = f"expires {_day(timezone.localtime(health.tls_not_after).date())}"
    if health.tls_missing:
        detail += " · not covered: " + ", ".join(health.tls_missing)
        level = level if level == CRITICAL else WARNING
    else:
        detail += " · covers the four names"
    return Row(
        "tls",
        "TLS certificate",
        f"{max(0, int(days))} days left",
        detail,
        PROBE,
        health.tls_checked_at,
        fresh=fresh(health.tls_checked_at, TLS_EVERY, ctx.now),
        limits=limits,
        level=level,
        muted=ctx.in_maintenance and level != HEALTHY,
        number=round(days, 1),
    )


def _agent_row(ctx: Context) -> Row:
    limits = {"warning": 15, "critical": 60, "unit": "min", "lower_is_worse": False}
    if ctx.report_at is None:
        return Row("agent", "Agent report", "no report yet", "the agent reports every 60 s", AGENT, None, limits=limits)
    silent = ctx.now - ctx.report_at
    level = CRITICAL if silent >= SILENT_CRITICAL else WARNING if silent >= SILENT_WARNING else HEALTHY
    return Row(
        "agent",
        "Agent report",
        f"{duration(silent.total_seconds())} ago",
        f"last live report {_at(ctx.report_at)} · the agent reports every 60 s",
        AGENT,
        ctx.report_at,
        fresh=True,  # this row is the freshness itself
        limits=limits,
        level=level,
        muted=ctx.in_maintenance and level != HEALTHY,
        number=round(silent.total_seconds() / 60, 1),
    )


def _renewal_row(ctx: Context) -> Row:
    limits = {
        "warning": RENEWAL_WARNING_DAYS,
        "critical": RENEWAL_CRITICAL_DAYS,
        "unit": "days",
        "lower_is_worse": True,
    }
    day = ctx.server.renewal_date
    if day is None:
        return Row("renewal", "Provider renewal", "not recorded", "", PANEL, None, limits=limits)
    days = (day - timezone.localdate(ctx.now)).days
    level = CRITICAL if days <= RENEWAL_CRITICAL_DAYS else WARNING if days <= RENEWAL_WARNING_DAYS else HEALTHY
    value = "passed" if days < 0 else "today" if days == 0 else f"in {days} days"
    return Row(
        "renewal",
        "Provider renewal",
        value,
        f"{_day(day)} · {ctx.server.provider or 'no provider'}",
        PANEL,
        None,
        limits=limits,
        level=level,
        muted=ctx.in_maintenance and level != HEALTHY,
        number=float(days),
    )


def _infrastructure(ctx: Context) -> list[Row]:
    v, d = ctx.values, ctx.detail
    mounts = d.get("mounts") or []
    fullest = max((m for m in mounts if m.get("total")), key=lambda m: (m.get("used") or 0) / m["total"], default=None)
    inode_fullest = max(
        (m for m in mounts if m.get("inodes_total")),
        key=lambda m: (m.get("inodes_used") or 0) / m["inodes_total"],
        default=None,
    )
    containers = d.get("containers") or []
    running = sum(1 for c in containers if c.get("state") == "running")
    restarts = [c for c in containers if c.get("restarts_24h") is not None]
    most_restarts = max(restarts, key=lambda c: c["restarts_24h"], default=None)
    with_limit = [c for c in containers if c.get("mem_used") is not None and c.get("mem_limit")]
    closest = max(with_limit, key=lambda c: c["mem_used"] / c["mem_limit"], default=None)
    memory = rules.RULES["memory"].value(v, d)
    free = v["mem_total"] - v["mem_used"] if v.get("mem_total") and v.get("mem_used") is not None else None
    load = rules.RULES["load"].value(v, d)
    docker = d.get("docker") or {}
    rows = [
        rule_row(ctx, "cpu", "cpu", "CPU usage", pct(v.get("cpu_pct")), f"{count(v.get('cores'))} cores"),
        rule_row(
            ctx,
            "memory",
            "memory",
            "Memory usage",
            pct(memory),
            f"{size(free)} free of {size(v.get('mem_total'))}"
            + (f" · swap {size(v.get('swap_used'))} of {size(v.get('swap_total'))}" if v.get("swap_total") else ""),
        ),
        rule_row(
            ctx,
            "disk",
            "disk",
            "Disk usage (fullest mount)",
            pct(v.get("disk_pct_max")),
            f"{size(fullest.get('used'))} used of {size(fullest['total'])} on {fullest['path']}" if fullest else "",
        ),
        rule_row(
            ctx,
            "inodes",
            "inodes",
            "Inodes (fullest mount)",
            pct(v.get("inode_pct_max")),
            f"{count(inode_fullest.get('inodes_used'))} of {count(inode_fullest['inodes_total'])} on "
            f"{inode_fullest['path']}"
            if inode_fullest
            else "",
        ),
        rule_row(
            ctx,
            "disk_busy",
            "disk_busy",
            "Disk busy (top disk)",
            pct(v.get("disk_busy_pct")),
            f"read {rate(v.get('disk_read_bps'))} · write {rate(v.get('disk_write_bps'))}",
        ),
        info_row(
            ctx,
            "network",
            "Network traffic (in + out)",
            rate((v.get("net_rx_bps") or 0) + (v.get("net_tx_bps") or 0))
            if v.get("net_rx_bps") is not None or v.get("net_tx_bps") is not None
            else "—",
            f"in {rate(v.get('net_rx_bps'))} · out {rate(v.get('net_tx_bps'))} · errors "
            f"{count(v.get('net_errors'))} · drops {count(v.get('net_drops'))}",
        ),
        rule_row(
            ctx,
            "load",
            "load",
            "Load per core",
            "—" if load is None else _num(load, 2),
            f"1 min {count_or(v.get('load1'))} · 5 min {count_or(v.get('load5'))} · 15 min "
            f"{count_or(v.get('load15'))} · {count(v.get('cores'))} cores",
        ),
        info_row(ctx, "uptime", "Server uptime", duration(v.get("uptime_s")), "since the last boot"),
        info_row(ctx, "os", "Operating system", d.get("os") or "—", d.get("kernel") or ""),
        rule_row(
            ctx,
            "containers",
            "containers_down",
            "Platform containers running",
            f"{running} of {len(containers)}" if containers else "—",
            "every reported container of the platform's compose project",
        ),
        rule_row(
            ctx,
            "container_restarts",
            "container_restarts",
            "Container restarts (24 h)",
            count(most_restarts["restarts_24h"]) if most_restarts else "—",
            f"most: {most_restarts['name']} · {count(sum(c.get('restarts') or 0 for c in containers))} since created"
            if most_restarts
            else "",
        ),
        rule_row(
            ctx,
            "container_memory",
            "container_memory",
            "Container memory (closest to its limit)",
            pct(round(100 * closest["mem_used"] / closest["mem_limit"], 1)) if closest else "—",
            f"{closest['name']}: {size(closest['mem_used'])} of {size(closest['mem_limit'])}" if closest else "",
        ),
        info_row(
            ctx,
            "docker_disk",
            "Docker disk use",
            size(sum(docker.get(k) or 0 for k in ("images", "volumes", "build_cache"))) if docker else "—",
            f"images {size(docker.get('images'))} · volumes {size(docker.get('volumes'))} · build cache "
            f"{size(docker.get('build_cache'))}"
            if docker
            else "",
        ),
    ]
    return rows


def count_or(value: float | None) -> str:
    return "—" if value is None else _num(value, 2)


def _database(ctx: Context) -> list[Row]:
    v = ctx.values
    connected = v.get("db_connected")
    connections = rules.RULES["db_connections"].value(v, ctx.detail)
    oldest = v.get("db_oldest_tx_s")
    unapplied = v.get("db_unapplied")
    unapplied_row = info_row(
        ctx,
        "db_unapplied",
        "Unapplied migrations",
        count(unapplied),
        "checked after each deploy's verify window (rule with 3d)",
        number=unapplied,
    )
    unapplied_row.level = _display_level(bool(unapplied))
    unapplied_row.limits = {"warning": None, "critical": 1, "unit": "count", "lower_is_worse": False}
    return [
        rule_row(
            ctx,
            "db_connected",
            "db_down",
            "Database connection",
            "—" if connected is None else "connected" if connected else "not connected",
        ),
        rule_row(ctx, "db_ms", "db_ms", "Response time", ms(v.get("db_ms")), "a fixed SELECT 1"),
        rule_row(
            ctx,
            "db_connections",
            "db_connections",
            "Connections used of the maximum",
            pct(connections),
            f"{count(v.get('db_conn_used'))} of {count(v.get('db_conn_max'))} · active {count(v.get('db_active'))} · "
            f"idle {count(v.get('db_idle'))} · idle in transaction {count(v.get('db_idle_in_tx'))}",
        ),
        rule_row(
            ctx,
            "db_long_queries",
            "db_long_queries",
            "Long-running queries",
            count(v.get("db_long_queries")),
            "running longer than 30 s (backup sessions left out)",
        ),
        rule_row(
            ctx,
            "db_cache_hit",
            "db_cache_hit",
            "Cache hit ratio",
            pct(v.get("db_cache_hit_pct")),
            "reads served from memory",
        ),
        rule_row(ctx, "db_deadlocks", "db_deadlocks", "Deadlocks (24 h)", count(v.get("db_deadlocks_24h"))),
        rule_row(ctx, "db_locks", "db_locks", "Locks waiting", count(v.get("db_locks_waiting"))),
        rule_row(
            ctx,
            "db_oldest_tx",
            "db_oldest_tx",
            "Oldest open transaction",
            "none open" if oldest in (None, 0) and v.get("db_connected") else duration(oldest),
            "backup sessions left out",
        ),
        info_row(ctx, "db_size", "Database size", size(v.get("db_size"))),
        unapplied_row,
    ]


def _app(ctx: Context) -> list[Row]:
    v = ctx.values
    rpm = v.get("app_rpm")
    return [
        info_row(
            ctx,
            "app_rpm",
            "Requests per minute (last hour)",
            "—" if rpm is None else f"{_num(rpm, 1)} req/min",
            "—" if rpm is None else f"{count(rpm * 60)} requests in the last hour",
            number=rpm,
        ),
        rule_row(
            ctx,
            "app_p95",
            "app_p95",
            "p95 latency (last hour)",
            ms(v.get("app_p95_ms")),
            f"p50 {ms(v.get('app_p50_ms'))} · p99 {ms(v.get('app_p99_ms'))}",
        ),
        info_row(
            ctx,
            "app_mean",
            "Mean latency (last hour)",
            ms(v.get("app_mean_ms")),
            f"p50 {ms(v.get('app_p50_ms'))} · p95 {ms(v.get('app_p95_ms'))} · p99 {ms(v.get('app_p99_ms'))}",
            number=v.get("app_mean_ms"),
        ),
        info_row(
            ctx,
            "app_sessions",
            "Active sessions",
            count(v.get("app_sessions")),
            "signed-in users now",
            number=v.get("app_sessions"),
        ),
    ]


def _errors(ctx: Context) -> list[Row]:
    v = ctx.values
    rpm = v.get("app_rpm")
    requests = rpm * 60 if rpm else None
    share = rules.RULES["app_5xx"].value(v, ctx.detail)
    four = None if v.get("app_4xx") is None or not requests else round(100 * v["app_4xx"] / requests, 3)
    return [
        rule_row(
            ctx,
            "app_5xx",
            "app_5xx",
            "5xx server errors (last hour)",
            pct(share),
            f"{count(v.get('app_5xx'))} of {count(requests)} requests",
        ),
        rule_row(
            ctx, "app_exceptions", "app_exceptions", "Unexpected exceptions (last hour)", count(v.get("app_exceptions"))
        ),
        rule_row(
            ctx,
            "app_timeouts",
            "app_timeouts",
            "Timeouts and cancelled requests (last hour)",
            count(rules.RULES["app_timeouts"].value(v, ctx.detail)),
            f"timed out {count(v.get('app_timeouts'))} · cancelled by the user {count(v.get('app_cancelled'))}",
        ),
        info_row(
            ctx,
            "app_4xx",
            "4xx request errors (last hour)",
            pct(four),
            f"{count(v.get('app_4xx'))} of {count(requests)} requests · shown, never alerted",
            number=four,
        ),
    ]


def _ports(ports: list | None, reported: bool) -> str:
    """The open ports; ``None`` in a report is "unknown" (the agent could not read them), no report at all "—"."""
    if ports:
        return ", ".join(str(p) for p in sorted(ports))
    if ports == []:
        return "none"
    return "unknown" if reported else "—"


def _security(ctx: Context) -> list[Row]:
    v, d = ctx.values, ctx.detail
    ports = d.get("public_ports")
    ufw = v.get("ufw_active")
    return [
        rule_row(
            ctx,
            "security_updates",
            "security_updates",
            "Pending security updates",
            count(v.get("sec_updates")),
            "the level counts the days they have been pending",
        ),
        rule_row(
            ctx,
            "reboot",
            "reboot",
            "Reboot required",
            "—" if v.get("reboot_required") is None else "yes" if v["reboot_required"] else "no",
            "the level counts the days it has been required",
        ),
        rule_row(
            ctx,
            "public_port",
            "public_port",
            "Ports open to the world",
            _ports(ports, "public_ports" in d),
            "expected: " + ", ".join(str(p) for p in sorted(rules.ALLOWED_PORTS)),
        ),
        info_row(ctx, "ufw", "Firewall (ufw)", "—" if ufw is None else "active" if ufw else "inactive"),
        info_row(
            ctx, "ssh_failures", "SSH sign-in failures (last hour)", count(v.get("sec_ssh_failures_1h")), "counts only"
        ),
        info_row(ctx, "banned", "Addresses banned by fail2ban", count(v.get("sec_banned")), "counts only"),
        info_row(
            ctx, "app_signins", "Failed sign-ins to the platform (last hour)", count(v.get("sec_failed_signins_1h"))
        ),
        info_row(ctx, "app_locked", "Accounts locked (last hour)", count(v.get("sec_locked_1h"))),
    ]


def _backup_rows(ctx: Context, newest: dict) -> list[Row]:
    kinds = ctx.open_kinds()
    rows = []
    for kind, name, alert, hours in (
        ("nightly", "Nightly backup", rules.BACKUP_STALE, NIGHTLY_LIMIT_H),
        ("offsite", "Off-site copy", rules.BACKUP_OFFSITE, OFFSITE_LIMIT_H),
        ("predeploy", "Pre-deploy backup", None, None),
    ):
        run = newest.get(kind)
        ok_run = newest.get(f"{kind}_ok")
        if run is None:
            value, detail = "none reported", ""
        else:
            value = f"{duration((ctx.now - run.stamp).total_seconds())} ago" + ("" if run.ok else " (failed)")
            detail = f"{_at(run.stamp)} · {size(run.size_bytes)}"
            if run.dump_entries is not None:
                detail += f" · {count(run.dump_entries)} dump entries"
            if not run.ok and ok_run is not None:
                detail += f" · last good {_at(ok_run.stamp)}"
        level = HEALTHY
        if run is not None and not run.ok:
            level = CRITICAL
        elif alert and alert in kinds:
            level = _level_of(kinds[alert])
        rows.append(
            Row(
                f"backup_{kind}",
                name,
                value,
                detail,
                AGENT,
                ctx.report_at,
                fresh=ctx.report_fresh,
                limits={"warning": None, "critical": hours, "unit": "h", "lower_is_worse": False} if hours else None,
                level=level,
                # a failed run is never muted (§6.2); the freshness alerts are
                muted=ctx.in_maintenance and level != HEALTHY and (run is None or run.ok),
            )
        )
    return rows


def _features(ctx: Context) -> dict | None:
    features = (ctx.detail.get("release") or {}).get("features")
    if not features:
        return None
    expires = features.get("expires_at")
    days = None
    if expires:
        at = stamp(expires)
        days = None if at is None else int((at - ctx.now).total_seconds() // 86400)
    return {
        "version": features.get("version"),
        "state": features.get("state"),
        "expires_at": expires,
        "days_left": days,
        "keys": features.get("keys") or [],
    }


def _deploy(ctx: Context) -> list[Row]:
    release = ctx.detail.get("release") or {}
    reported = release.get("version")
    recorded = ctx.server.installed_release.tag if ctx.server.installed_release_id else None
    differs = bool(reported and recorded and reported != recorded)
    installed = Row(
        "installed",
        "Installed version (panel record)",
        recorded or "not recorded",
        f"recorded {_at(ctx.server.installed_recorded_at)}" if ctx.server.installed_recorded_at else "",
        PANEL,
    )
    version = info_row(
        ctx,
        "reported_version",
        "Version reported by the server",
        reported or "—",
        "differs from the panel's record (rule with 3d)" if differs else "",
    )
    version.level = _display_level(differs, WARNING)
    features = _features(ctx)
    if features is None:
        feature_row = info_row(ctx, "features", "Features file", "—", "not reported")
    else:
        days = features["days_left"]
        feature_row = info_row(
            ctx,
            "features",
            "Features file",
            features["state"] or "—",
            f"version {features['version']} · "
            + (f"expires {_expiry(features['expires_at'])} ({days} days left)" if days is not None else "no expiry")
            + f" · {len(features['keys'])} features enabled",
            number=days,
        )
        feature_row.level = _display_level(features["state"] != "valid")  # never muted (decision 30)
    return [installed, version, feature_row]


def _jobs(ctx: Context) -> list[Row]:
    v, d = ctx.values, ctx.detail
    queues = d.get("queues") or []
    beat = d.get("beat_last_run")
    beat_ago = beat_text = None
    if beat:
        at = stamp(beat)
        beat_ago = None if at is None else (ctx.now - at).total_seconds()
        beat_text = None if at is None else _at(at)

    def yes_no(name, yes="up", no="down"):
        flag = v.get(name)
        return "—" if flag is None else yes if flag else no

    return [
        info_row(
            ctx,
            "queued",
            "Tasks waiting in queues",
            count(v.get("jobs_queued")),
            " · ".join(f"{q['name']} {count(q.get('length'))}" for q in queues),
        ),
        rule_row(ctx, "jobs_failed", "jobs_failed", "Tasks failed (last hour)", count(v.get("jobs_failed_1h"))),
        info_row(
            ctx, "beat", "Scheduler last run", "—" if beat_ago is None else f"{duration(beat_ago)} ago", beat_text or ""
        ),
        info_row(
            ctx,
            "redis",
            "Redis",
            yes_no("redis_connected", "connected", "not connected"),
            f"memory {size(v.get('redis_mem'))}",
        ),
        info_row(ctx, "nginx", "nginx", yes_no("nginx_up")),
        info_row(ctx, "certbot", "Certificate renewal timer", yes_no("acme_timer", "enabled", "disabled")),
    ]


def _runtime(ctx: Context) -> list[Row]:
    health = ctx.health
    skew = health.skew_seconds if health else 0
    window = next((w for w in ctx.server.open_windows), None) if hasattr(ctx.server, "open_windows") else None
    return [
        _agent_row(ctx),
        Row(
            "clock",
            "Clock offset",
            f"{abs(skew)} s {'ahead' if skew > 0 else 'behind' if skew < 0 else ''}".strip(),
            "the server's clock against the panel's, from the last live report",
            AGENT,
            ctx.report_at,
            fresh=ctx.report_fresh if ctx.report_at else False,
            limits={"warning": 120, "critical": 600, "unit": "s", "lower_is_worse": False},
            level=CRITICAL if abs(skew) > 600 else WARNING if abs(skew) > 120 else HEALTHY,
            number=float(skew),
        ),
        info_row(
            ctx, "uptime_rt", "Server uptime", duration(ctx.values.get("uptime_s")), ctx.detail.get("kernel") or ""
        ),
        Row(
            "maintenance",
            "Maintenance",
            "in maintenance" if window else "not in maintenance",
            f"{window.reason} · until {_at(window.planned_end)} · alerts muted" if window else "",
            PANEL,
            level=HEALTHY,
        ),
    ]


def _dots(tabs: dict[str, list[Row]]) -> dict[str, str | None]:
    """The worst level inside each tab (a warning or critical; stale and muted values make no dot)."""
    dots = {}
    for tab, rows in tabs.items():
        badges = {row.badge for row in rows}
        dots[tab] = CRITICAL if CRITICAL in badges else WARNING if WARNING in badges else None
    return dots


# --- one server: the whole page ------------------------------------------------------------------------------------


def _uptime(user, key: str, server: Server, now: datetime) -> dict:
    # the last 24 h from the probe samples; longer spans from the daily counters
    samples = ProbeSample.objects.for_user(user, key).filter(server=server, at__gte=now - timedelta(hours=24))
    totals = samples.aggregate(n=Count("id"), up=Count("id", filter=Q(api_ok=True, site_ok=True, dashboard_ok=True)))
    out = {"24h": round(100 * totals["up"] / totals["n"], 3) if totals["n"] else None}
    days = UptimeDay.objects.for_user(user, key).filter(server=server)
    for name, span in (("7d", 7), ("30d", 30), ("365d", 365)):
        sums = days.filter(day__gt=(now - timedelta(days=span)).date()).aggregate(up=Sum("up"), probed=Sum("probed"))
        out[name] = round(100 * sums["up"] / sums["probed"], 3) if sums["probed"] else None
    return out


def open_alerts(server_ids) -> list[Alert]:
    ids = list(server_ids)
    # guard: unscoped-ok: the open alerts of servers the caller found through Server.objects.for_user
    found = Alert.objects.filter(subject_type=Subject.SERVER, subject_id__in=ids, resolved_at__isnull=True)
    return list(found)


def open_alert_counts(server_ids) -> dict:
    """``{server id: {critical, warning, info}}`` of the open alerts; zeros for a server with none."""
    counts: dict = defaultdict(lambda: {"critical": 0, "warning": 0, "info": 0})
    for alert in open_alerts(server_ids):
        counts[alert.subject_id][alert.severity] += 1
    return counts


def _inventory(server: Server, health: ServerHealth | None, costs: bool) -> dict:
    client = server.client if server.client_id else None
    data = {
        "id": str(server.pk),
        "label": server.label,
        "status": server.status,
        "archived": server.archived_at is not None,
        "client_id": str(client.pk) if client else None,
        "client_name": client.name if client else None,
        "stage": client.stage if client else None,
        "domain": client.domain if client else "",
        "provider": server.provider,
        "provider_ref": server.provider_ref,
        "plan": server.plan,
        "region": server.region,
        "address": server.address,
        "os": server.os,
        "vcpu": server.vcpu,
        "ram_mb": server.ram_mb,
        "disk_gb": server.disk_gb,
        "renewal_date": server.renewal_date.isoformat() if server.renewal_date else None,
        "ssh_host_key_fingerprint": server.ssh_host_key_fingerprint,
        "installed_release_tag": server.installed_release.tag if server.installed_release_id else None,
        "drift": (health.drift if health else None) or {},
    }
    if costs:
        data["cost"] = cost_of(server)
    return data


def cost_of(server: Server) -> dict | None:
    if server.cost_amount is None:
        return None
    monthly = server.cost_amount if server.cost_period == Server.CostPeriod.MONTH else server.cost_amount / 12
    return {
        "amount": str(server.cost_amount),
        "currency": server.cost_currency,
        "period": server.cost_period,
        "monthly": str(Decimal(monthly).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
    }


def server_status(user, key: str, server: Server, *, costs: bool, now: datetime | None = None) -> dict:
    """Everything the per-server page shows, but the charts and the slowest routes (their own endpoints)."""
    now = now or clock()
    health = ServerHealth.objects.for_user(user, key).filter(server=server).first()
    effective = limits_service.effective(server.pk)
    alerts = open_alerts([server.pk])
    ctx = Context(server, health, now, effective, alerts)
    latest_probe = ProbeSample.objects.for_user(user, key).filter(server=server).order_by("-at").first()
    runs = list(BackupRun.objects.for_user(user, key).filter(server=server).order_by("-stamp")[:BACKUPS_LISTED])
    newest: dict = {}
    for kind in BackupRun.Kind.values:
        newest[kind] = BackupRun.objects.for_user(user, key).filter(server=server, kind=kind).order_by("-stamp").first()
        newest[f"{kind}_ok"] = (
            BackupRun.objects.for_user(user, key).filter(server=server, kind=kind, ok=True).order_by("-stamp").first()
        )
    windows = list(MaintenanceWindow.objects.for_user(user, key).filter(server=server).order_by("-started_at")[:LISTED])
    server.open_windows = [window for window in windows if window.ended_at is None]
    outages = list(Outage.objects.for_user(user, key).filter(server=server).order_by("-started_at")[:LISTED])

    tabs = {
        "overview": [*_probe_rows(ctx, latest_probe), _tls_row(ctx), _agent_row(ctx), _renewal_row(ctx)],
        "infrastructure": _infrastructure(ctx),
        "database": _database(ctx),
        "app": _app(ctx),
        "errors": _errors(ctx),
        "security": _security(ctx),
        "backups": _backup_rows(ctx, newest),
        "deploy": _deploy(ctx),
        "jobs": _jobs(ctx),
        "runtime": _runtime(ctx),
    }
    dots = _dots(tabs)
    dots["limits"] = None
    detail = ctx.detail
    release = detail.get("release") or {}
    last_check = max((at for at in (ctx.report_at, ctx.probe_at) if at), default=None)
    return {
        "server": _inventory(server, health, costs),
        "state": health.state if health else State.UNKNOWN,
        "since": _iso(health.since) if health else None,
        "target_error": health.target_error if health else "",
        "last_check": _iso(last_check),
        "last_report_at": _iso(ctx.report_at),
        "last_probe_at": _iso(ctx.probe_at),
        "now": now.isoformat(),
        "tabs": {tab: [row.data() for row in rows] for tab, rows in tabs.items()},
        "dots": dots,
        "uptime": _uptime(user, key, server, now),
        "outages": [
            {
                "started_at": _iso(o.started_at),
                "ended_at": _iso(o.ended_at),
                "probe": o.probe,
                "cause": o.cause,
                "seconds": int(((o.ended_at or now) - o.started_at).total_seconds()),
            }
            for o in outages
        ],
        "alerts": [
            {
                "kind": a.kind,
                "severity": a.severity,
                "text": a.text,
                "opened_at": _iso(a.opened_at),
                "last_seen_at": _iso(a.last_seen_at),
                "acknowledged": a.acknowledged_at is not None,
            }
            for a in sorted(alerts, key=lambda a: (-RANK.get(a.severity, 0), a.opened_at), reverse=False)[:LISTED]
        ],
        "containers": [
            {
                "name": c.get("name"),
                "image": c.get("image"),
                "digest": c.get("digest"),
                "state": c.get("state"),
                "health": c.get("health"),
                "started_at": c.get("started_at"),
                "restarts": c.get("restarts"),
                "restarts_24h": c.get("restarts_24h"),
                "cpu_pct": c.get("cpu_pct"),
                "mem_used": c.get("mem_used"),
                "mem_limit": c.get("mem_limit"),
            }
            for c in detail.get("containers") or []
        ],
        "mounts": [
            {
                "path": m.get("path"),
                "used": m.get("used"),
                "total": m.get("total"),
                "inodes_used": m.get("inodes_used"),
                "inodes_total": m.get("inodes_total"),
            }
            for m in detail.get("mounts") or []
        ],
        "network": _network(ctx),
        "errors": sorted(
            [e for e in detail.get("errors") or [] if (e.get("status") or 0) >= 500],
            key=lambda e: -(e.get("count") or 0),
        ),
        "backups": [
            {
                "kind": r.kind,
                "stamp": _iso(r.stamp),
                "ok": r.ok,
                "size": r.size_bytes,
                "dump_entries": r.dump_entries,
            }
            for r in runs
        ],
        "maintenance": [
            {
                "started_at": _iso(w.started_at),
                "planned_end": _iso(w.planned_end),
                "ended_at": _iso(w.ended_at),
                "reason": w.reason,
                "ended_by_system": w.ended_at is not None and w.ended_by_id is None,
            }
            for w in windows
        ],
        "release": {
            "version": release.get("version"),
            "images": release.get("images") or [],
            "features": _features(ctx),
        },
        "deploys": [],  # recorded by the deploy engine (3f); the tab shows an empty state until then
    }


def _network(ctx: Context) -> list[dict]:
    """The agent reports the active interfaces together (§2.2): one row for all of them."""
    v = ctx.values
    if all(v.get(k) is None for k in ("net_rx_bps", "net_tx_bps", "net_errors", "net_drops")):
        return []
    return [
        {
            "name": "active interfaces",
            "rx_bps": v.get("net_rx_bps"),
            "tx_bps": v.get("net_tx_bps"),
            "errors": v.get("net_errors"),
            "drops": v.get("net_drops"),
        }
    ]


# --- charts ----------------------------------------------------------------------------------------------------------

RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
GROUPS = {
    "infrastructure": (
        "cpu_pct",
        "mem_pct",
        "disk_pct_max",
        "load1",
        "load5",
        "load15",
        "disk_read_bps",
        "disk_write_bps",
        "net_rx_bps",
        "net_tx_bps",
    ),
    "database": ("db_conn_used", "db_active", "db_cache_hit_pct", "db_size", "db_ms"),
    "app": ("app_rpm", "app_p50_ms", "app_p95_ms", "app_p99_ms"),
    "errors": ("app_5xx", "app_4xx", "timeouts_cancelled"),
}
DERIVED = {
    "mem_pct": (("mem_used", "mem_total"), lambda used, total: round(100 * used / total, 2) if total else None),
    "timeouts_cancelled": (("app_timeouts", "app_cancelled"), lambda a, b: (a or 0) + (b or 0)),
}


def _columns(group: str) -> list[str]:
    columns: list[str] = []
    for name in GROUPS[group]:
        for column in DERIVED[name][0] if name in DERIVED else (name,):
            if column not in columns:
                columns.append(column)
    return columns


def _point(group: str, row: dict) -> dict:
    out = {}
    for name in GROUPS[group]:
        if name in DERIVED:
            sources, combine = DERIVED[name]
            values = [row.get(column) for column in sources]
            out[name] = None if all(value is None for value in values) else _safe(combine, values)
        else:
            out[name] = row.get(name)
    return out


def _safe(combine, values):
    try:
        return combine(*values)
    except TypeError:
        return None


def history(user, key: str, server: Server, range_name: str, group: str, now: datetime | None = None) -> dict:
    """The series of one tab's charts: 24 h from the samples (one point per report), 7 and 30 days from the hourly
    rollups (the hour's mean), as §4 says."""
    now = now or clock()
    start = now - RANGES[range_name]
    columns = _columns(group)
    at: list[str] = []
    series: dict[str, list] = {name: [] for name in GROUPS[group]}
    if range_name == "24h":
        rows = (
            ReportSample.objects.for_user(user, key)
            .filter(server=server, sampled_at__gte=start, sampled_at__lte=now)
            .order_by("sampled_at")
            .values("sampled_at", *columns)
        )
        resolution = "report"
        for row in rows:
            at.append(row["sampled_at"].isoformat())
            for name, value in _point(group, row).items():
                series[name].append(_round(value))
    else:
        rows = (
            MetricHour.objects.for_user(user, key)
            .filter(server=server, hour__gte=start, hour__lte=now)
            .order_by("hour")
            .values("hour", "stats")
        )
        resolution = "hour"
        for row in rows:
            means = {column: (row["stats"].get(column) or [None, None, None])[1] for column in columns}
            at.append(row["hour"].isoformat())
            for name, value in _point(group, means).items():
                series[name].append(_round(value))
    return {"range": range_name, "group": group, "resolution": resolution, "at": at, "series": series}


def _round(value):
    return None if value is None else round(float(value), 3)


# --- slowest routes --------------------------------------------------------------------------------------------------

ROUTE_SORTS = ("route", "requests", "p95_ms", "mean_ms", "max_ms", "http_4xx", "http_5xx")
ROUTES_PAGE = 10
WINDOWS = ("hour", "day")


def routes(user, key: str, server: Server, *, window: str, sort: str, order: str, page: int, now=None) -> dict:
    """The slowest routes: the last hour (the newest hour's table, the agent's top 50 by p95 over its last hour) or the
    last day (the day's hours together: requests and errors summed, the mean weighted by requests, p95 and max the
    worst hour's). Sorted on any column, 10 a page."""
    now = now or clock()
    rows = RouteStatHour.objects.for_user(user, key).filter(server=server, hour__lte=now)
    if window == "hour":
        newest = rows.filter(hour__gte=now - timedelta(hours=2)).order_by("-hour").values_list("hour", flat=True)
        hour = newest.first()
        items = [_route(r) for r in rows.filter(hour=hour)] if hour else []
    else:
        merged: dict[str, dict] = defaultdict(
            lambda: {"requests": 0, "weighted": 0.0, "p95_ms": 0.0, "max_ms": 0.0, "http_4xx": 0, "http_5xx": 0}
        )
        for r in rows.filter(hour__gt=now - timedelta(hours=24)):
            item = merged[r.route]
            item["requests"] += r.requests
            item["weighted"] += r.mean_ms * r.requests
            item["p95_ms"] = max(item["p95_ms"], r.p95_ms)
            item["max_ms"] = max(item["max_ms"], r.max_ms)
            item["http_4xx"] += r.http_4xx
            item["http_5xx"] += r.http_5xx
        items = [
            {
                "route": route,
                "requests": item["requests"],
                "p95_ms": round(item["p95_ms"], 1),
                "mean_ms": round(item["weighted"] / item["requests"], 1) if item["requests"] else 0.0,
                "max_ms": round(item["max_ms"], 1),
                "http_4xx": item["http_4xx"],
                "http_5xx": item["http_5xx"],
            }
            for route, item in merged.items()
        ]
    items.sort(key=lambda item: item["route"])  # ties keep the route order
    items.sort(key=lambda item: item[sort], reverse=order == "desc")
    total = len(items)
    pages = max(1, -(-total // ROUTES_PAGE))
    page = min(max(1, page), pages)
    return {
        "window": window,
        "sort": sort,
        "order": order,
        "page": page,
        "pages": pages,
        "count": total,
        "page_size": ROUTES_PAGE,
        "results": items[(page - 1) * ROUTES_PAGE : page * ROUTES_PAGE],
    }


def _route(r: RouteStatHour) -> dict:
    return {
        "route": r.route,
        "requests": r.requests,
        "p95_ms": r.p95_ms,
        "mean_ms": r.mean_ms,
        "max_ms": r.max_ms,
        "http_4xx": r.http_4xx,
        "http_5xx": r.http_5xx,
    }


# --- the fleet -------------------------------------------------------------------------------------------------------


def _worst(state: str, critical: int, warning: int) -> int:
    weight = STATE_WEIGHT.get(state, 1)
    if critical:
        weight = max(weight, 3)
    elif warning:
        weight = max(weight, 2)
    return weight


def running_version(server: Server, health: ServerHealth | None) -> tuple[str | None, str | None]:
    """What runs on a server and who says so: the version its agent ``reported``, else the release staff ``recorded``
    (the queryset must ``select_related("installed_release")``), else ``(None, None)``."""
    detail = (health.current.get("detail") if health and health.current else None) or {}
    if reported := (detail.get("release") or {}).get("version"):
        return reported, "reported"
    if server.installed_release_id:
        return server.installed_release.tag, "recorded"
    return None, None


def days_until(at: datetime | None, now: datetime) -> int | None:
    """Whole days left, rounded down: 0 on the last day, negative once ``at`` has passed; None when it is unknown."""
    return None if at is None else int((at - now).total_seconds() // 86400)


def certificate_at(health: ServerHealth | None) -> datetime | None:
    """The stored expiry the TLS alert counts from: the last certificate that was read. A later check that fails keeps
    it (an expired certificate is itself a failed check); a server without a probe target has none."""
    return None if health is None or health.target_error else health.tls_not_after


def fleet(user, key: str, servers, *, costs: bool, filters: dict, now: datetime | None = None) -> dict:
    """One row per server the reader may read (not archived, not decommissioned), worst first; the stat cards count
    the same servers before the filters. ``servers`` are the ones the reader finds with a server-reader key, the rule
    ``/api/servers/`` shows the address and the specs by, so a row carries them too."""
    now = now or clock()
    servers = list(
        servers.filter(archived_at__isnull=True)
        .exclude(status=Server.Status.DECOMMISSIONED)
        .select_related("client", "installed_release")
    )
    ids = [server.pk for server in servers]
    healths = {h.server_id: h for h in ServerHealth.objects.for_user(user, key).filter(server_id__in=ids)}
    since = (now - timedelta(days=30)).date()
    uptimes = {
        row["server_id"]: row
        for row in UptimeDay.objects.for_user(user, key)
        .filter(server_id__in=ids, day__gt=since)
        .values("server_id")
        .annotate(up=Sum("up"), probed=Sum("probed"))
    }
    alert_counts = open_alert_counts(ids)
    today = timezone.localdate(now)
    rows = []
    for server in servers:
        health = healths.get(server.pk)
        values = (health.current.get("values") if health and health.current else None) or {}
        detail = (health.current.get("detail") if health and health.current else None) or {}
        state = health.state if health else State.UNKNOWN
        counts = alert_counts[server.pk]
        uptime = uptimes.get(server.pk)
        features = (detail.get("release") or {}).get("features") or {}
        row = {
            "id": str(server.pk),
            "label": server.label,
            "client_id": str(server.client_id) if server.client_id else None,
            "client_name": server.client.name if server.client_id else None,
            "stage": server.client.stage if server.client_id else None,
            "provider": server.provider,
            "address": server.address,
            "vcpu": server.vcpu,
            "ram_mb": server.ram_mb,
            "disk_gb": server.disk_gb,
            "status": server.status,
            "state": state,
            "since": _iso(health.since) if health else None,
            "version": running_version(server, health)[0],
            "cpu_pct": values.get("cpu_pct"),
            "mem_pct": rules.RULES["memory"].value(values, detail),
            "disk_pct": values.get("disk_pct_max"),
            "p95_ms": values.get("app_p95_ms"),
            "errors_5xx_pct": rules.RULES["app_5xx"].value(values, detail),
            "uptime_30d": round(100 * uptime["up"] / uptime["probed"], 3) if uptime and uptime["probed"] else None,
            "last_report_at": _iso(health.last_report_at) if health else None,
            "report_fresh": fresh(health.last_report_at if health else None, REPORT_EVERY, now),
            "probe_fresh": fresh(health.last_probe_at if health else None, PROBE_EVERY, now),
            "alerts": dict(counts),
            "features_days_left": days_until(stamp(features.get("expires_at")), now),
            "certificate_days_left": days_until(certificate_at(health), now),
            "renewal_date": server.renewal_date.isoformat() if server.renewal_date else None,
            "worst": _worst(state, counts["critical"], counts["warning"]),
        }
        if costs:
            cost = cost_of(server)
            # the cost a month, and the amount as billed each period, so the page can say "billed yearly: USD 540.00"
            row["monthly_cost"] = (
                {
                    "amount": cost["monthly"],
                    "currency": cost["currency"],
                    "period": cost["period"],
                    "billed": cost["amount"],
                }
                if cost
                else None
            )
        rows.append(row)

    summary = {
        "servers": len(rows),
        "by_state": {state: sum(1 for row in rows if row["state"] == state) for state in State.values},
        "critical_alerts": sum(row["alerts"]["critical"] for row in rows),
        "warning_alerts": sum(row["alerts"]["warning"] for row in rows),
        "renewing_soon": sum(
            1
            for server in servers
            if server.renewal_date is not None and (server.renewal_date - today).days <= RENEWAL_SOON
        ),
    }
    if filters.get("state"):
        rows = [row for row in rows if row["state"] == filters["state"]]
    if filters.get("client"):
        rows = [row for row in rows if row["client_id"] == filters["client"]]
    if filters.get("provider"):
        wanted = filters["provider"].lower()
        rows = [row for row in rows if row["provider"].lower() == wanted]
    rows.sort(
        key=lambda row: (
            -row["worst"],
            -row["alerts"]["critical"],
            -row["alerts"]["warning"],
            STATE_ORDER.index(row["state"]) if row["state"] in STATE_ORDER else len(STATE_ORDER),
            row["label"],
        )
    )
    providers = sorted({server.provider for server in servers if server.provider})
    clients = sorted(
        {(str(server.client_id), server.client.name) for server in servers if server.client_id}, key=lambda c: c[1]
    )
    return {
        "results": rows,
        "summary": summary,
        "providers": providers,
        "clients": [{"id": pk, "name": name} for pk, name in clients],
        "now": now,
    }
