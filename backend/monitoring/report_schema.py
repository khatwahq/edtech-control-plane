"""The agent's report, schema ``edtech-report/4`` (design/observability.md §2.2, §3, §5.3).

Strict: an unknown key, a missing key, a wrong type, a number out of its bounds, a string that is not an enum value or
does not match its pattern, or a list over its cap refuses the whole report, with one fixed error code and never an
echo of the input. Every object key is required; a number may be ``null`` (not measured). There is no free text but
one, a course's public title (``/4``; ``null`` when it is not sent): the other strings are enums, names with strict
patterns, route templates, exception class names, image references and timestamps. Business values are counts and sums
only (§3).

Versions (§5.3): ``edtech-report/4`` is the current one. It is ``/3`` plus the detailed counts inside ``business``
(``BUSINESS_DETAIL``: active and paying students, courses, enrolments, lectures, exams, orders by gateway and status,
and Speaking). ``/3`` is ``/2`` plus ``release.ui``: the values the running
backend really uses for its two screen flags (``student_v2`` is ``ui_v2``, ``staff_v2`` is ``staff_ui_v2``), or ``null``
when the agent could not read them (never a guess). ``/2`` is ``/1`` plus three nullable database values
(``backup_role_dedicated``, ``backup_session_s``, ``backup_overdue``) and a ``security.public_ports`` that may be
``null`` (unknown: the agent could not read the ports). The panel accepts all four; a value an older version does not
have is absent, read as ``null``. Each version is strict on its own keys: one with a newer version's key, or without
one of its own, is refused. So an agent may send a version only once its panel accepts it.

The shared test vectors are ``monitoring/schema/report-v4.json`` (current) and ``report-v3.json`` to ``report-v1.json``
(the platform keeps a copy of this module and of the vectors, and its agent tests against the same files).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

SCHEMA_V1 = "edtech-report/1"
SCHEMA_V2 = "edtech-report/2"
SCHEMA_V3 = "edtech-report/3"
SCHEMA = "edtech-report/4"  # the current version
BACKUP_SESSION = ("backup_role_dedicated", "backup_session_s", "backup_overdue")  # added in /2
MAX_BYTES = 64 * 1024

BIG = 2**53  # counts and byte sizes fit a JSON number exactly
COLUMN = 2**31 - 1  # the limit of a count that is stored in a 32-bit column (RouteStatHour, BackupRun)
PCT = (0, 100)


@dataclass(frozen=True)
class Num:
    low: float
    high: float
    integer: bool = False
    nullable: bool = True


@dataclass(frozen=True)
class Flag:
    nullable: bool = True


@dataclass(frozen=True)
class Enum:
    values: tuple[str, ...]


@dataclass(frozen=True)
class Text:
    pattern: re.Pattern
    nullable: bool = False


@dataclass(frozen=True)
class Stamp:
    nullable: bool = False


@dataclass(frozen=True)
class Seq:
    cap: int
    item: Any
    nullable: bool = False  # null: unknown (never read as an empty list)


@dataclass(frozen=True)
class Obj:
    fields: dict
    nullable: bool = False


def _p(pattern: str) -> re.Pattern:
    return re.compile(pattern)


def count(high: float = BIG) -> Num:
    return Num(0, high, integer=True)


def pct() -> Num:
    return Num(*PCT)


def ms() -> Num:
    return Num(0, 3_600_000)


ROUTE = _p(r"^(GET|POST|PUT|PATCH|DELETE) /[a-z0-9/_<>:-]{0,120}$")
EXCEPTION = _p(r"^[A-Za-z_][A-Za-z0-9_.]{0,80}$")
NAME = _p(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
IMAGE = _p(r"^[a-z0-9][a-z0-9._/-]{0,127}(:[A-Za-z0-9._-]{1,64})?$")
DIGEST = _p(r"^(sha256:[0-9a-f]{64})?$")
VERSION = _p(r"^v\d{1,4}\.\d{1,4}\.\d{1,4}$")
MOUNT = _p(r"^/[A-Za-z0-9/_.-]{0,100}$")
SYSTEM = _p(r"^[A-Za-z0-9 ._()/+~-]{1,80}$")  # an OS name or a kernel release
STREAM = _p(r"^[A-Za-z0-9_-]{16,64}$")
UUID = _p(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
FEATURE = _p(r"^[a-z][a-z0-9_.]{0,63}$")
CURRENCY = _p(r"^[A-Z]{3}$")
# a course's public title: one line that is not blank, no control, invisible or direction-changing character, no angle
# bracket
TITLE = _p(
    r"^(?=.*[^\s\u115f\u1160\u2800\u3164\uffa0\ufe00-\ufe0f])[^\x00-\x1f\x7f-\x9f<>\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ufff9-\ufffb"
    r"\ud800-\udfff\U000e0000-\U000e007f]{1,120}$"
)

# added to ``business`` in /4. A ``*_day`` value is the Cairo day so far; every count of students is of distinct ones.
BUSINESS_DETAIL = {
    "active_1d": count(),
    "paying_students": count(),
    "courses_published": count(),
    "enrollments_total": count(),
    "enrollments_day": count(),
    "lectures_watched_day": count(),
    "lecture_completions_day": count(),
    "exam_submissions_day": count(),
    "courses": Seq(  # those with the most active enrolments
        20,
        Obj(
            {"id": Num(1, BIG, integer=True, nullable=False), "title": Text(TITLE, nullable=True), "enrolled": count()}
        ),
        nullable=True,
    ),
    "orders_by": Seq(
        60,
        Obj(
            {
                "gateway": Text(NAME),
                "status": Text(NAME),
                "currency": Text(CURRENCY),
                "count": count(),
                "amount": Num(0, 1e12),
            }
        ),
        nullable=True,
    ),
    "speaking": Obj(  # null: the module is off, or could not be read
        {
            "students_day": count(),
            "students_30d": count(),
            "students_month": count(),
            "students_total": count(),
            "attempts_day": count(),
            "minutes_day": Num(0, 1e9),
            "refused_no_minutes_day": count(),
            "refused_service_day": count(),
            "score_avg_day": pct(),
        },
        nullable=True,
    ),
}

REPORT = Obj(
    {
        "schema": Enum((SCHEMA,)),
        "server": Text(UUID),
        "stream": Text(STREAM),
        "seq": Num(1, BIG, integer=True, nullable=False),
        "sent_at": Stamp(),
        "age_s": Num(0, 86_400, integer=True, nullable=False),
        "late": Flag(nullable=False),
        "host": Obj(
            {
                "cpu_pct": pct(),
                "cores": Num(1, 1024, integer=True),
                "load1": Num(0, 10_000),
                "load5": Num(0, 10_000),
                "load15": Num(0, 10_000),
                "mem_used": count(),
                "mem_total": count(),
                "swap_used": count(),
                "swap_total": count(),
                "mounts": Seq(
                    10,
                    Obj(
                        {
                            "path": Text(MOUNT),
                            "used": count(),
                            "total": count(),
                            "inodes_used": count(),
                            "inodes_total": count(),
                        }
                    ),
                ),
                "disk_busy_pct": pct(),
                "disk_read_bps": count(),
                "disk_write_bps": count(),
                "net_rx_bps": count(),
                "net_tx_bps": count(),
                "net_errors": count(),
                "net_drops": count(),
                "uptime_s": count(),
                "os": Text(SYSTEM),
                "kernel": Text(SYSTEM),
                "reboot_required": Flag(),
            }
        ),
        "containers": Seq(
            30,
            Obj(
                {
                    "name": Text(NAME),
                    "image": Text(IMAGE),
                    "digest": Text(DIGEST),
                    "state": Enum(("running", "exited", "restarting", "paused", "created", "dead", "removing")),
                    "health": Enum(("healthy", "unhealthy", "starting", "none")),
                    "started_at": Stamp(nullable=True),
                    "restarts": count(),
                    "restarts_24h": count(),
                    "cpu_pct": Num(0, 100_000),
                    "mem_used": count(),
                    "mem_limit": count(),
                }
            ),
        ),
        "docker": Obj({"images": count(), "volumes": count(), "build_cache": count()}),
        "database": Obj(
            {
                "connected": Flag(),
                "select1_ms": ms(),
                "connections_used": count(),
                "connections_max": count(),
                "active": count(),
                "idle": count(),
                "idle_in_tx": count(),
                "long_queries": count(),
                "cache_hit_pct": pct(),
                "deadlocks_24h": count(),
                "size": count(),
                "oldest_tx_s": count(),
                "locks_waiting": count(),
                "unapplied_migrations": count(),
                "backup_role_dedicated": Flag(),
                "backup_session_s": count(),
                "backup_overdue": Flag(),
            }
        ),
        "app": Obj(
            {
                "rpm": count(),
                "p50_ms": ms(),
                "p95_ms": ms(),
                "p99_ms": ms(),
                "mean_ms": ms(),
                "http_4xx": count(),
                "http_5xx": count(),
                "exceptions": count(),
                "timeouts": count(),
                "cancelled": count(),
                "active_sessions": count(),
                "routes": Seq(
                    50,
                    Obj(
                        {
                            "route": Text(ROUTE),
                            "requests": count(COLUMN),
                            "p95_ms": ms(),
                            "mean_ms": ms(),
                            "max_ms": ms(),
                            "http_4xx": count(COLUMN),
                            "http_5xx": count(COLUMN),
                        }
                    ),
                ),
                "errors": Seq(
                    50,
                    Obj(
                        {
                            "route": Text(ROUTE),
                            "status": Num(100, 599, integer=True, nullable=False),
                            "exception": Text(EXCEPTION, nullable=True),
                            "count": count(),
                        }
                    ),
                ),
            }
        ),
        "jobs": Obj(
            {
                "queues": Seq(10, Obj({"name": Text(NAME), "length": count()})),
                "tasks_failed_1h": count(),
                "beat_last_run": Stamp(nullable=True),
                "redis_connected": Flag(),
                "redis_mem": count(),
                "nginx_up": Flag(),
                "certbot_timer": Flag(),
            }
        ),
        "security": Obj(
            {
                "ssh_auth_failures_1h": count(),
                "fail2ban_banned": count(),
                "security_updates": count(),
                "reboot_required": Flag(),
                "ufw_active": Flag(),
                "public_ports": Seq(32, Num(1, 65_535, integer=True, nullable=False), nullable=True),
                "app_failed_signins_1h": count(),
                "app_locked_accounts_1h": count(),
            }
        ),
        "backups": Seq(
            3,
            Obj(
                {
                    "kind": Enum(("nightly", "predeploy", "offsite")),
                    "stamp": Stamp(),
                    "ok": Flag(nullable=False),
                    "size": count(),
                    "dump_entries": count(COLUMN),
                }
            ),
        ),
        "release": Obj(
            {
                "version": Text(VERSION, nullable=True),
                "images": Seq(30, Obj({"name": Text(IMAGE), "digest": Text(DIGEST)})),
                "features": Obj(
                    {
                        "version": Num(0, BIG, integer=True),
                        "expires_at": Stamp(nullable=True),
                        "keys": Seq(100, Text(FEATURE)),
                        "state": Enum(("valid", "invalid", "missing", "expired")),
                    },
                    nullable=True,
                ),
                "ui": Obj({"student_v2": Flag(nullable=False), "staff_v2": Flag(nullable=False)}, nullable=True),
            }
        ),
        "business": Obj(
            {
                "students_total": count(),
                "active_7d": count(),
                "active_30d": count(),
                "registrations_day": count(),
                "orders": Seq(
                    10,
                    Obj({"currency": Text(CURRENCY), "count": count(), "amount": Num(0, 1e12)}),
                    nullable=True,  # from /4: not measured ([] is "no paid order")
                ),
                "watch_hours_day": Num(0, 1e9),
                "exam_attempts_day": count(),
                "interactive_answers_day": count(),
                "daily_actions": count(),
                **BUSINESS_DETAIL,
            },
            nullable=True,
        ),
    }
)


def _v3(report: Obj) -> Obj:
    """``edtech-report/3``: the current report without the detailed business counts."""
    business = report.fields["business"]
    fields = {k: spec for k, spec in business.fields.items() if k not in BUSINESS_DETAIL}
    fields["orders"] = replace(fields["orders"], nullable=False)
    business = replace(business, fields=fields)
    return replace(report, fields=dict(report.fields, schema=Enum((SCHEMA_V3,)), business=business))


def _v2(report: Obj) -> Obj:
    """``edtech-report/2``: the ``/3`` report without the screen flags."""
    release = report.fields["release"]
    release = replace(release, fields={key: spec for key, spec in release.fields.items() if key != "ui"})
    return replace(report, fields=dict(report.fields, schema=Enum((SCHEMA_V2,)), release=release))


def _v1(report: Obj) -> Obj:
    """``edtech-report/1``: the ``/2`` report without the backup-session values and with a port list never null."""
    fields = dict(report.fields, schema=Enum((SCHEMA_V1,)))
    database, security = fields["database"], fields["security"]
    fields["database"] = replace(
        database, fields={key: spec for key, spec in database.fields.items() if key not in BACKUP_SESSION}
    )
    ports = replace(security.fields["public_ports"], nullable=False)
    fields["security"] = replace(security, fields={**security.fields, "public_ports": ports})
    return replace(report, fields=fields)


REPORT_V3 = _v3(REPORT)
REPORT_V2 = _v2(REPORT_V3)
REPORT_V1 = _v1(REPORT_V2)
SPECS = {SCHEMA_V1: REPORT_V1, SCHEMA_V2: REPORT_V2, SCHEMA_V3: REPORT_V3, SCHEMA: REPORT}


class ReportInvalid(Exception):
    """The report is refused whole. ``code`` is fixed; the input is never echoed."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _no_constant(value: str):
    raise ValueError("non-standard JSON constant")


def parse(body: bytes) -> dict:
    """The report, checked against its own version's spec. Raises ``ReportInvalid``."""
    if len(body) > MAX_BYTES:
        raise ReportInvalid("too_large")
    try:
        data = json.loads(body.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ReportInvalid("not_json") from None
    version = data.get("schema") if isinstance(data, dict) else None
    spec = SPECS.get(version) if isinstance(version, str) else None
    if spec is None:
        raise ReportInvalid("schema_version")
    _check(spec, data)
    return data


def _check(spec, value) -> None:
    if isinstance(spec, Obj):
        if value is None and spec.nullable:
            return
        if not isinstance(value, dict) or set(value) != set(spec.fields):
            raise ReportInvalid("bad_shape")
        for key, child in spec.fields.items():
            _check(child, value[key])
        return
    if isinstance(spec, Seq):
        if value is None and spec.nullable:
            return
        if not isinstance(value, list) or len(value) > spec.cap:
            raise ReportInvalid("bad_list")
        for item in value:
            _check(spec.item, item)
        return
    if isinstance(spec, Num):
        if value is None and spec.nullable:
            return
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ReportInvalid("bad_number")
        if spec.integer and not isinstance(value, int):
            raise ReportInvalid("bad_number")
        if not spec.low <= value <= spec.high:
            raise ReportInvalid("out_of_range")
        return
    if isinstance(spec, Flag):
        if (value is None and spec.nullable) or isinstance(value, bool):
            return
        raise ReportInvalid("bad_flag")
    if isinstance(spec, Enum):
        if value not in spec.values:
            raise ReportInvalid("bad_enum")
        return
    if isinstance(spec, Text):
        if value is None and spec.nullable:
            return
        if not isinstance(value, str) or not spec.pattern.fullmatch(value):
            raise ReportInvalid("bad_text")
        return
    if isinstance(spec, Stamp):
        if value is None and spec.nullable:
            return
        if stamp(value) is None:
            raise ReportInvalid("bad_time")
        return
    raise AssertionError(spec)  # pragma: no cover


_STAMP = _p(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")


def stamp(value) -> datetime | None:
    """A UTC timestamp written ``YYYY-MM-DDTHH:MM:SS[.ffffff]Z``, or None."""
    if not isinstance(value, str) or not _STAMP.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value[:-1]).replace(tzinfo=UTC)
    except ValueError:
        return None


# --- the typed columns of a sample (models.NUMBER_COLUMNS, FLAG_COLUMNS) ---------------------------------------------


def _ratio_max(items: list, used: str, total: str) -> float | None:
    values = [100 * item[used] / item[total] for item in items if item[used] is not None and item[total]]
    return round(max(values), 2) if values else None


def columns(report: dict) -> dict:
    """The typed column values of a report: what the sample stores, the pages show and the rollups summarise."""
    host, db, app = report["host"], report["database"], report["app"]
    jobs, security = report["jobs"], report["security"]
    queued = [queue["length"] for queue in jobs["queues"] if queue["length"] is not None]
    return {
        "cpu_pct": host["cpu_pct"],
        "cores": host["cores"],
        "load1": host["load1"],
        "load5": host["load5"],
        "load15": host["load15"],
        "mem_used": host["mem_used"],
        "mem_total": host["mem_total"],
        "swap_used": host["swap_used"],
        "swap_total": host["swap_total"],
        "disk_pct_max": _ratio_max(host["mounts"], "used", "total"),
        "inode_pct_max": _ratio_max(host["mounts"], "inodes_used", "inodes_total"),
        "disk_busy_pct": host["disk_busy_pct"],
        "disk_read_bps": host["disk_read_bps"],
        "disk_write_bps": host["disk_write_bps"],
        "net_rx_bps": host["net_rx_bps"],
        "net_tx_bps": host["net_tx_bps"],
        "net_errors": host["net_errors"],
        "net_drops": host["net_drops"],
        "uptime_s": host["uptime_s"],
        "reboot_required": host["reboot_required"],
        "db_connected": db["connected"],
        "db_ms": db["select1_ms"],
        "db_conn_used": db["connections_used"],
        "db_conn_max": db["connections_max"],
        "db_active": db["active"],
        "db_idle": db["idle"],
        "db_idle_in_tx": db["idle_in_tx"],
        "db_long_queries": db["long_queries"],
        "db_cache_hit_pct": db["cache_hit_pct"],
        "db_deadlocks_24h": db["deadlocks_24h"],
        "db_size": db["size"],
        "db_oldest_tx_s": db["oldest_tx_s"],
        "db_locks_waiting": db["locks_waiting"],
        "db_unapplied": db["unapplied_migrations"],
        "app_rpm": app["rpm"],
        "app_p50_ms": app["p50_ms"],
        "app_p95_ms": app["p95_ms"],
        "app_p99_ms": app["p99_ms"],
        "app_mean_ms": app["mean_ms"],
        "app_4xx": app["http_4xx"],
        "app_5xx": app["http_5xx"],
        "app_exceptions": app["exceptions"],
        "app_timeouts": app["timeouts"],
        "app_cancelled": app["cancelled"],
        "app_sessions": app["active_sessions"],
        "jobs_queued": sum(queued) if queued else None,
        "jobs_failed_1h": jobs["tasks_failed_1h"],
        "redis_connected": jobs["redis_connected"],
        "redis_mem": jobs["redis_mem"],
        "nginx_up": jobs["nginx_up"],
        "acme_timer": jobs["certbot_timer"],
        "sec_ssh_failures_1h": security["ssh_auth_failures_1h"],
        "sec_banned": security["fail2ban_banned"],
        "sec_updates": security["security_updates"],
        "ufw_active": security["ufw_active"],
        "sec_failed_signins_1h": security["app_failed_signins_1h"],
        "sec_locked_1h": security["app_locked_accounts_1h"],
    }


def detail(report: dict) -> dict:
    """The lists a sample keeps as JSON (no business values, no route statistics: those go to their own tables), and
    the backup-session values of ``/2`` (``None`` when absent: a ``/1`` report). ``public_ports`` ``None`` = unknown.
    ``release`` is kept as sent: read its screen flags with ``screens``."""
    database = report["database"]
    return {
        "os": report["host"]["os"],
        "kernel": report["host"]["kernel"],
        "mounts": report["host"]["mounts"],
        "containers": report["containers"],
        "docker": report["docker"],
        "queues": report["jobs"]["queues"],
        "beat_last_run": report["jobs"]["beat_last_run"],
        "public_ports": report["security"]["public_ports"],
        "errors": report["app"]["errors"],
        "release": report["release"],
        **{key: database.get(key) for key in BACKUP_SESSION},
    }


def screens(detail: dict) -> dict | None:
    """The screen flags (``release.ui``) of a stored detail: ``{"student_v2": bool, "staff_v2": bool}``, or None when
    the agent could not read them or the report is older than ``/3``."""
    return (detail.get("release") or {}).get("ui")
