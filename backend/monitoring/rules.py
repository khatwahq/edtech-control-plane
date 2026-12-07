"""The alert rules on the agent's reports (design/observability.md §6.1, §6.2; PR O3).

Each rule has a code default (``RULES``): a warning and a critical value, a "sustained for" time, and the hard bounds
inside which ``monitoring.limits`` may move them (§6.2). An Owner-visible fleet value and a per-server override live in
``AlertRule`` rows; the effective value is the server's override, else the fleet value, else the default.

Evaluated on every **live** report (``ingest``), never on a late one. Per rule the server's ``ServerHealth.rules`` keeps
the level of the last report and since when it has held:

- a level holds for the rule's sustained time before its alert opens (0: at the first report that shows it);
- warning escalates to critical when the critical level has held for the sustained time;
- the alert clears once the value has been back under the warning level for the **clear time**: the sustained time,
  at most 5 minutes (0: at the first good report). A spike neither opens nor closes anything;
- a report without the value (``null``) changes nothing.

**Backup-session rules** (``edtech-report/2``; a ``/1`` report has no value for them): the backup database role not
dedicated, a backup session running 6 h or more, and the platform's own "past its ceiling" flag; each a warning.

**Duration rules** (pending security updates, reboot required) count days the condition has held; their limits are in
days. **Fixed rules** (backups, unexpected public port) cannot be changed. In ``maintenance`` every rule is muted except
a failed backup (§6.2: never muted); a muted condition is still recorded, with ``muted`` set, for the pages.

Deferred (owner's decision, 2026-12-06): the version, image-digest, unapplied-migrations and features rules and the
deploy-window muting need 3d, 3f or 3h; the container rule uses "any reported container not running" until the
platform names its container set (docs/PHASES.md).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from notifications.models import Severity

OK, WARNING, CRITICAL = "ok", Severity.WARNING, Severity.CRITICAL
CLEAR_MAX = 300  # seconds
ALLOWED_PORTS = frozenset({22, 80, 443})
DAY = 86_400
MIN = 60

Value = Callable[[dict, dict], float | None]


@dataclass(frozen=True)
class Bounds:
    """Where ``monitoring.limits`` may move a rule: each a closed (low, high) range, or None (not editable)."""

    warning: tuple[float, float] | None = None
    critical: tuple[float, float] | None = None
    sustained: tuple[int, int] | None = None


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    unit: str  # "%", "ms", "s", "count", "ratio", "days", "flag"
    value: Value
    warning: float | None
    critical: float | None
    sustained: int = 0  # seconds
    low: bool = False  # True: lower is worse (the cache hit ratio)
    days: bool = False  # a duration rule: the limits are days the condition has held
    bounds: Bounds = field(default_factory=Bounds)
    muted_in_maintenance: bool = True

    @property
    def kind(self) -> str:
        return f"rule.{self.key}"

    @property
    def editable(self) -> bool:
        return any((self.bounds.warning, self.bounds.critical, self.bounds.sustained))


def _col(name: str) -> Value:
    return lambda values, _detail: values.get(name)


def _ratio(part: str, whole: str, scale: float = 100.0) -> Value:
    def value(values, _detail):
        top, bottom = values.get(part), values.get(whole)
        if top is None or not bottom:
            return None
        return round(scale * top / bottom, 3)

    return value


def _load_per_core(values, _detail):
    load, cores = values.get("load5"), values.get("cores")
    return None if load is None or not cores else round(load / cores, 3)


def _five_xx_share(values, _detail):
    """5xx share of the last hour: 5xx count over the hour's requests (``rpm`` is the hour's average per minute)."""
    errors, rpm = values.get("app_5xx"), values.get("app_rpm")
    if errors is None or not rpm:
        return None
    return round(100.0 * errors / (rpm * 60), 3)


def _timeouts(values, _detail):
    timeouts, cancelled = values.get("app_timeouts"), values.get("app_cancelled")
    if timeouts is None and cancelled is None:
        return None
    return (timeouts or 0) + (cancelled or 0)


def _containers_down(_values, detail):
    containers = detail.get("containers")
    if not containers:  # nothing reported (Docker unreadable): unknown, never "all running"
        return None
    return float(sum(1 for item in containers if item.get("state") != "running"))


def _container_restarts(_values, detail):
    counts = [
        item.get("restarts_24h") for item in detail.get("containers") or [] if item.get("restarts_24h") is not None
    ]
    return float(max(counts)) if counts else None


def _container_memory(_values, detail):
    shares = [
        100.0 * item["mem_used"] / item["mem_limit"]
        for item in detail.get("containers") or []
        if item.get("mem_used") is not None and item.get("mem_limit")
    ]
    return round(max(shares), 3) if shares else None


def _db_down(values, _detail):
    connected = values.get("db_connected")
    return None if connected is None else float(not connected)


def _flag(name: str) -> Value:
    def value(values, _detail):
        flag = values.get(name)
        return None if flag is None else float(bool(flag))

    return value


def _updates_pending(values, _detail):
    count = values.get("sec_updates")
    return None if count is None else float(count > 0)


def _unexpected_ports(_values, detail):
    ports = detail.get("public_ports")  # None: unknown (a /2 null, or no report): never raises or clears
    return None if ports is None else float(len(set(ports) - ALLOWED_PORTS))


def _detail_flag(name: str) -> Value:
    def value(_values, detail):
        flag = detail.get(name)
        return None if flag is None else float(bool(flag))

    return value


def _backup_role(_values, detail):
    """1 when the platform's backup database role is the app's own user (no exclusion possible), 0 when dedicated."""
    dedicated = detail.get("backup_role_dedicated")
    return None if dedicated is None else float(not dedicated)


def _backup_session(_values, detail):
    """Seconds the oldest backup session has run. The platform sends ``null`` when no backup session is open; that is
    a known 0 only while it also says the role is dedicated (it measures sessions only then), else unknown."""
    seconds = detail.get("backup_session_s")
    if seconds is None:
        return 0.0 if detail.get("backup_role_dedicated") is True else None
    return float(seconds)


def _pct(warning: tuple, critical: tuple, sustained: tuple | None = None) -> Bounds:
    return Bounds(warning=warning, critical=critical, sustained=sustained)


# The table of §6.1 for report data, with the bounds drafted for the owner's review (PR O3).
RULES: dict[str, Rule] = {
    rule.key: rule
    for rule in [
        Rule("cpu", "CPU", "%", _col("cpu_pct"), 80, 95, 5 * MIN, bounds=_pct((50, 95), (70, 100), (60, 3600))),
        Rule(
            "memory",
            "Memory",
            "%",
            _ratio("mem_used", "mem_total"),
            85,
            95,
            5 * MIN,
            bounds=_pct((50, 95), (70, 100), (60, 3600)),
        ),
        Rule("disk", "Disk (fullest mount)", "%", _col("disk_pct_max"), 80, 90, bounds=_pct((50, 95), (85, 98))),
        Rule("inodes", "Inodes (fullest mount)", "%", _col("inode_pct_max"), 80, 90, bounds=_pct((50, 95), (85, 98))),
        Rule(
            "disk_busy",
            "Disk busy",
            "%",
            _col("disk_busy_pct"),
            80,
            95,
            10 * MIN,
            bounds=_pct((50, 99), (70, 100), (60, 3600)),
        ),
        Rule(
            "load",
            "Load per core",
            "ratio",
            _load_per_core,
            1.5,
            3,
            10 * MIN,
            bounds=_pct((0.5, 5), (1, 10), (60, 3600)),
        ),
        Rule(
            "containers_down",
            "Containers not running",
            "count",
            _containers_down,
            None,
            1,
            2 * MIN,
            bounds=Bounds(sustained=(60, 900)),
        ),
        Rule(
            "container_restarts",
            "Container restarts (24 h)",
            "count",
            _container_restarts,
            1,
            5,
            bounds=_pct((1, 20), (2, 50)),
        ),
        Rule(
            "container_memory",
            "Container memory of its limit",
            "%",
            _container_memory,
            85,
            95,
            5 * MIN,
            bounds=_pct((50, 95), (70, 100), (60, 3600)),
        ),
        Rule(
            "db_down", "Database not connected", "flag", _db_down, None, 1, 2 * MIN, bounds=Bounds(sustained=(60, 900))
        ),
        Rule(
            "db_ms",
            "Database response",
            "ms",
            _col("db_ms"),
            200,
            1000,
            5 * MIN,
            bounds=_pct((50, 2000), (200, 10000), (60, 3600)),
        ),
        Rule(
            "db_connections",
            "Database connections of max",
            "%",
            _ratio("db_conn_used", "db_conn_max"),
            70,
            90,
            5 * MIN,
            bounds=_pct((50, 95), (70, 100), (60, 3600)),
        ),
        Rule(
            "db_long_queries",
            "Long-running queries",
            "count",
            _col("db_long_queries"),
            1,
            3,
            5 * MIN,
            bounds=_pct((1, 20), (2, 50), (60, 3600)),
        ),
        Rule(
            "db_cache_hit",
            "Database cache hit ratio",
            "%",
            _col("db_cache_hit_pct"),
            95,
            90,
            30 * MIN,
            low=True,
            bounds=_pct((80, 99.9), (70, 99), (300, 7200)),
        ),
        Rule(
            "db_deadlocks", "Deadlocks (24 h)", "count", _col("db_deadlocks_24h"), 1, 10, bounds=_pct((1, 50), (2, 200))
        ),
        Rule(
            "db_locks",
            "Locks waiting",
            "count",
            _col("db_locks_waiting"),
            1,
            5,
            5 * MIN,
            bounds=_pct((1, 50), (2, 200), (60, 3600)),
        ),
        Rule(
            "db_oldest_tx",
            "Oldest open transaction",
            "s",
            _col("db_oldest_tx_s"),
            600,
            3600,
            bounds=_pct((60, 7200), (300, 86400)),
        ),
        Rule(
            "backup_role",
            "Backup role not dedicated",
            "flag",
            _backup_role,
            1,
            None,
            5 * MIN,
            bounds=Bounds(sustained=(60, 3600)),
        ),
        Rule(
            "backup_session",
            "Backup session running",
            "s",
            _backup_session,
            6 * 3600,
            None,
            5 * MIN,
            bounds=Bounds(warning=(3600, 43200), sustained=(60, 3600)),
        ),
        Rule(
            "backup_overdue",
            "Backup session past its ceiling",
            "flag",
            _detail_flag("backup_overdue"),
            1,
            None,
            5 * MIN,
            bounds=Bounds(sustained=(60, 3600)),
        ),
        Rule(
            "app_p95",
            "p95 latency (last hour)",
            "ms",
            _col("app_p95_ms"),
            1000,
            3000,
            10 * MIN,
            bounds=_pct((200, 5000), (500, 10000), (60, 3600)),
        ),
        Rule(
            "app_5xx",
            "5xx share (last hour)",
            "%",
            _five_xx_share,
            1,
            5,
            5 * MIN,
            bounds=_pct((0.1, 10), (0.5, 50), (60, 3600)),
        ),
        Rule(
            "app_exceptions",
            "Unexpected exceptions (last hour)",
            "count",
            _col("app_exceptions"),
            1,
            10,
            bounds=_pct((1, 100), (2, 1000)),
        ),
        Rule(
            "app_timeouts",
            "Timeouts and cancelled (last hour)",
            "count",
            _timeouts,
            5,
            50,
            bounds=_pct((1, 500), (2, 5000)),
        ),
        Rule(
            "jobs_failed",
            "Celery tasks failed (last hour)",
            "count",
            _col("jobs_failed_1h"),
            1,
            10,
            bounds=_pct((1, 100), (2, 1000)),
        ),
        Rule(
            "security_updates",
            "Pending security updates",
            "days",
            _updates_pending,
            7,
            30,
            days=True,
            bounds=_pct((1, 30), (7, 90)),
        ),
        Rule(
            "reboot",
            "Reboot required",
            "days",
            _flag("reboot_required"),
            7,
            30,
            days=True,
            bounds=_pct((1, 30), (7, 90)),
        ),
        Rule("public_port", "Unexpected public port", "count", _unexpected_ports, None, 1),
    ]
}

# Backup rules: fixed (§6.2), evaluated from BackupRun rows, not editable. A failed run is never muted.
BACKUP_FAILED, BACKUP_STALE, BACKUP_OFFSITE = "backup.failed", "backup.stale", "backup.offsite"
BACKUP_KINDS = (BACKUP_FAILED, BACKUP_STALE, BACKUP_OFFSITE)
NIGHTLY_LIMIT, OFFSITE_LIMIT = timedelta(hours=26), timedelta(hours=48)
KINDS = tuple(rule.kind for rule in RULES.values()) + BACKUP_KINDS
MUTED_KINDS = frozenset(
    [rule.kind for rule in RULES.values() if rule.muted_in_maintenance] + [BACKUP_STALE, BACKUP_OFFSITE]
)


@dataclass(frozen=True)
class Limit:
    warning: float | None
    critical: float | None
    sustained: int


def default(rule: Rule) -> Limit:
    return Limit(rule.warning, rule.critical, rule.sustained)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _at(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def level(rule: Rule, limit: Limit, value: float) -> str:
    def past(threshold):
        if threshold is None:
            return False
        return value <= threshold if rule.low else value >= threshold

    if past(limit.critical):
        return CRITICAL
    if past(limit.warning):
        return WARNING
    return OK


def step(rule: Rule, limit: Limit, state: dict, value: float | None, now: datetime) -> tuple[dict, str | None, bool]:
    """One report for one rule: the new state, the severity to open (None: nothing to open), and whether to clear.

    A duration rule's "value" is 1 while its condition holds; its level comes from how many days it has held."""
    state = dict(state)
    if value is None:
        return state, None, False
    state["value"] = value
    if rule.days:
        holding = value > 0
        since = _at(state.get("since")) if holding else None
        since = since or (now if holding else None)
        state.update(since=_iso(since), warn_since=None, crit_since=None)
        held_days = (now - since).total_seconds() / DAY if since else 0
        current = OK if not holding else level(rule, limit, held_days)
        state["level"] = current
        if current == OK:
            return state, None, True
        return state, current, False

    current = level(rule, limit, value)
    state["level"] = current
    warn_since, crit_since, ok_since = (_at(state.get(name)) for name in ("warn_since", "crit_since", "ok_since"))
    if current == OK:
        warn_since = crit_since = None
        ok_since = ok_since or now
    else:
        ok_since = None
        warn_since = warn_since or now
        crit_since = (crit_since or now) if current == CRITICAL else None
    state.update(warn_since=_iso(warn_since), crit_since=_iso(crit_since), ok_since=_iso(ok_since))
    held = timedelta(seconds=limit.sustained)
    if crit_since is not None and now - crit_since >= held:
        return state, CRITICAL, False
    if warn_since is not None and limit.warning is not None and now - warn_since >= held:
        return state, WARNING, False
    if ok_since is not None and now - ok_since >= timedelta(seconds=min(limit.sustained, CLEAR_MAX)):
        return state, None, True
    return state, None, False


def text(rule: Rule, limit: Limit, value: float, severity: str, server_label: str) -> str:
    unit = {"%": " %", "ms": " ms", "s": " s", "days": " days"}.get(rule.unit, "")
    if rule.days:
        held = limit.warning if severity == WARNING else limit.critical
        return f"{rule.label} on server {server_label} for at least {held:g} days."
    if rule.unit == "flag":
        return f"{rule.label} on server {server_label}."
    threshold = limit.critical if severity == CRITICAL else limit.warning
    word = "at most" if rule.low else "at least"
    return f"{rule.label} on server {server_label} is {value:g}{unit} ({severity}: {word} {threshold:g}{unit})."
