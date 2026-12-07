"""A realistic, invented fleet for the status pages (PR O4): the picture the tests check and the dev fixture
``seed_status_demo`` shows before any real agent reports.

Eight servers of six invented clients, in these states: healthy, warnings, down, in maintenance with a muted
warning, an agent gone silent, a failed backup, and a planned server with no data yet. Every server that reports has
48 h of samples (one a minute), 30 days of hourly and daily summaries, two days of route statistics, 48 h of probe
samples, a year of daily uptime, its outages, backups and maintenance windows, and open alerts that match its state.

**Business numbers** (O5, owner's review 2026-12-07): each demo client's business source is set as the app sets it, by
the business-source rule of ``fleet.services`` (audited as the system; the beat that runs the rule is not running in
the demo), and every client with a source gets 30 Africa/Cairo days of ``BusinessDay`` rows from that server. One
client, Foxglove, has two servers in service and so no source: its page shows the "no business source" warning and
no numbers. The business rows are written once per seed; ``tick`` leaves them as they are.

Everything is computed from the time ``now`` with fixed formulas (no randomness), so the same call gives the same
rows; a second call replaces the first's. Names are invented and the addresses are documentation addresses
(203.0.113.0/24), which the probe refuses as targets: nothing here is contacted. No user and no credential is created.
Rows are written directly: this is test and dev data, never a path for real reports (they come through ``ingest``).

**Demo rows are marked** (O4 review, c): every demo client and server carries ``MARK`` in its ``notes``. Before writing,
``seed`` refuses (``Unmarked``, nothing written) if a client or server with one of the demo's slugs, domains or labels
exists without the mark, so a real row that happens to share a name is never overwritten. ``tick`` and ``remove``
touch marked rows only.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from audit import services as audit
from fleet import services as fleet_services
from fleet.models import Client, MaintenanceWindow, Server
from notifications.models import Alert, Notification, Severity, Subject
from notifications.services import default_dedupe

from . import limits, rules
from .business import day_of
from .models import (
    NUMBER_COLUMNS,
    BackupRun,
    BusinessDay,
    MetricDay,
    MetricHour,
    Outage,
    ProbeSample,
    ReportSample,
    RouteStatHour,
    ServerHealth,
    State,
    UptimeDay,
)

PREFIX = "demo-"
# In ``notes`` of every demo client and server: what makes a row the demo's own (an existing field, no migration).
MARK = "seed_status_demo: an invented demo row for development. Remove this note and the demo leaves the row alone."
GIB, MIB = 2**30, 2**20
STREAM = "demo-stream-0000000000"
VERSION = "v1.8.2"


@dataclass(frozen=True)
class Profile:
    """One demo server: its record and the shape of its numbers."""

    label: str
    client: str | None  # a key of CLIENTS
    status: str = Server.Status.READY
    provider: str = "Contabo"
    plan: str = "VPS M"
    region: str = "Frankfurt"
    address: str = "203.0.113.10"
    vcpu: int = 4
    ram_gb: int = 8
    disk_gb: int = 160
    cost: tuple | None = None  # (amount, currency, period)
    renewal_days: int | None = 90
    age_days: int = 400  # how long it has been watched
    scenario: str = "healthy"  # healthy, warnings, down, maintenance, silent, backup_failed, planned
    cpu: float = 18.0
    mem: float = 0.46  # share of RAM used
    disk: float = 0.42  # share of the root disk used
    rpm: float = 180.0
    p95: float = 240.0
    cores: int | None = None  # reported, when it differs from vcpu (drift)
    version: str = VERSION
    features_days: int = 210
    outages: tuple = ()  # (days ago, minutes, probe)
    silent_minutes: int = 0  # minutes since the last report (0: reporting)


CLIENTS = {
    "northwind": {"name": "Northwind Learning", "stage": "live", "kind": "customer"},
    "bluebird": {"name": "Bluebird Tutors", "stage": "live", "kind": "customer"},
    "cedar": {"name": "Cedar Lane Courses", "stage": "uat", "kind": "customer"},
    "orchid": {"name": "Orchid Study Hub", "stage": "live", "kind": "customer"},
    "foxglove": {"name": "Foxglove Classes", "stage": "live", "kind": "customer"},
    "staging": {"name": "Khatwa staging", "stage": "uat", "kind": "internal"},
}

PROFILES = (
    Profile(
        "demo-northwind-1",
        "northwind",
        address="203.0.113.11",
        vcpu=8,
        ram_gb=16,
        disk_gb=320,
        cost=(Decimal("26.99"), "EUR", "month"),
        cpu=21,
        mem=0.41,
        disk=0.38,
        rpm=420,
        p95=310,
        outages=((19, 6, "api"), (143, 41, "site")),
    ),
    Profile(
        "demo-bluebird-1",
        "bluebird",
        provider="Hetzner",
        plan="CPX31",
        region="Helsinki",
        address="203.0.113.12",
        cost=(Decimal("540.00"), "USD", "year"),
        renewal_days=10,
        scenario="warnings",
        cpu=47,
        mem=0.71,
        disk=0.84,
        rpm=260,
        p95=1450,
        cores=6,
        version="v1.8.1",
        outages=((3, 4, "dashboard"), (27, 12, "api")),
    ),
    Profile(
        "demo-cedar-1",
        "cedar",
        provider="Hostinger",
        plan="KVM 2",
        region="Amsterdam",
        address="203.0.113.13",
        vcpu=2,
        ram_gb=8,
        disk_gb=100,
        cost=(Decimal("11.49"), "EUR", "month"),
        age_days=40,
        scenario="down",
        cpu=12,
        rpm=35,
        p95=380,
        silent_minutes=14,
    ),
    Profile(
        "demo-orchid-1",
        "orchid",
        provider="AWS",
        plan="t3.large",
        region="eu-central-1",
        address="203.0.113.14",
        vcpu=2,
        ram_gb=8,
        disk_gb=120,
        cost=(Decimal("68.40"), "USD", "month"),
        scenario="maintenance",
        cpu=34,
        mem=0.58,
        rpm=150,
        p95=420,
        outages=((61, 18, "api"),),
    ),
    Profile(
        "demo-foxglove-1",
        "foxglove",
        address="203.0.113.15",
        cost=(Decimal("14.99"), "EUR", "month"),
        renewal_days=45,
        scenario="silent",
        cpu=15,
        rpm=90,
        p95=290,
        silent_minutes=27,
    ),
    Profile(
        # Foxglove's second server in service: with two and none chosen, the client has no business source and its
        # business page shows the "no business source" warning (owner's review, 2026-12-07)
        "demo-foxglove-2",
        "foxglove",
        plan="VPS S",
        address="203.0.113.17",
        vcpu=3,
        ram_gb=4,
        disk_gb=80,
        cost=(Decimal("9.49"), "EUR", "month"),
        age_days=60,
        cpu=11,
        mem=0.52,
        disk=0.31,
        rpm=70,
        p95=260,
    ),
    Profile(
        "demo-staging-1",
        "staging",
        provider="Contabo",
        plan="VPS S",
        address="203.0.113.16",
        vcpu=4,
        ram_gb=8,
        disk_gb=200,
        cost=(Decimal("8.99"), "EUR", "month"),
        age_days=200,
        scenario="backup_failed",
        cpu=9,
        mem=0.37,
        rpm=12,
        p95=210,
        version="v1.9.0",
        features_days=20,
    ),
    Profile(
        "demo-spare-1",
        None,
        status=Server.Status.PLANNED,
        provider="Contabo",
        plan="VPS M",
        address="",
        renewal_days=None,
        scenario="planned",
    ),
)

PROFILE_BY_LABEL = {profile.label: profile for profile in PROFILES}

ROUTES = (
    # (route template, share of requests, p95 factor, 4xx share)
    ("GET /api/courses/<id>/lessons/", 0.18, 0.8, 0.002),
    ("GET /api/dashboard/overview/", 0.12, 1.4, 0.0),
    ("POST /api/auth/login/", 0.05, 0.9, 0.08),
    ("GET /api/videos/<id>/stream/", 0.09, 0.6, 0.001),
    ("POST /api/exams/<id>/submit/", 0.03, 2.6, 0.01),
    ("GET /api/exams/<id>/attempts/", 0.04, 1.9, 0.0),
    ("GET /api/reports/monthly/", 0.01, 5.8, 0.0),
    ("POST /api/orders/", 0.015, 2.1, 0.02),
    ("GET /api/orders/<id>/", 0.02, 0.7, 0.01),
    ("GET /api/students/me/progress/", 0.07, 1.1, 0.0),
    ("PUT /api/students/me/profile/", 0.01, 1.3, 0.03),
    ("GET /api/notifications/", 0.08, 0.5, 0.0),
    ("POST /api/answers/", 0.06, 1.2, 0.005),
    ("GET /api/live-sessions/upcoming/", 0.03, 0.9, 0.0),
    ("GET /api/certificates/<id>/", 0.005, 3.4, 0.0),
    ("POST /api/uploads/assignment/", 0.008, 4.2, 0.04),
    ("GET /api/search/", 0.04, 2.2, 0.0),
    ("GET /api/catalog/categories/", 0.03, 0.4, 0.0),
    ("DELETE /api/students/me/sessions/<id>/", 0.002, 0.8, 0.0),
    ("PATCH /api/lessons/<id>/bookmark/", 0.02, 0.6, 0.0),
    ("GET /api/payments/<id>/receipt/", 0.004, 2.8, 0.0),
    ("POST /api/coupons/check/", 0.006, 1.0, 0.12),
    ("GET /api/teachers/<id>/schedule/", 0.012, 1.6, 0.0),
    ("GET /api/health/", 0.05, 0.1, 0.0),
)
CONTAINERS = (
    # (name, image, memory limit in MB, share of the limit used, cpu %)
    ("platform-backend-1", "backend", 2048, 0.38, 6.0),
    ("platform-worker-1", "backend", 1536, 0.31, 3.0),
    ("platform-beat-1", "backend", 256, 0.22, 0.2),
    ("platform-frontend-1", "frontend", 512, 0.09, 0.1),
    ("platform-nginx-1", "nginx", 256, 0.05, 0.4),
    ("platform-postgres-1", "postgres", 4096, 0.27, 4.5),
    ("platform-redis-1", "redis", 512, 0.11, 0.6),
)


# --- the numbers: smooth daily curves with fixed ripples (no randomness) ------------------------------------------


def _ripple(minute: int, salt: int) -> float:
    """A fixed pseudo-random number in [0, 1) for a minute."""
    return ((minute * 2654435761 + salt * 40503) % 10007) / 10007


def _daily(minute: int) -> float:
    """-1 at 04:00 UTC, +1 at 16:00 UTC: the day's rhythm of a teaching platform."""
    return math.sin(2 * math.pi * ((minute % 1440) - 600) / 1440)


def _spike(minute: int, salt: int, every: int = 397) -> float:
    return 1.0 if (minute + salt * 31) % every < 6 else 0.0


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def values_at(profile: Profile, at: datetime, now: datetime) -> dict:
    """Every typed column of a sample at ``at`` (models.NUMBER_COLUMNS and FLAG_COLUMNS)."""
    minute = int(at.timestamp() // 60)
    salt = sum(profile.label.encode())
    day, r1, r2, r3 = _daily(minute), _ripple(minute, salt), _ripple(minute, salt + 1), _ripple(minute, salt + 2)
    busy = 0.5 + 0.5 * day
    recent = (now - at) < timedelta(hours=3)
    cores = profile.cores or profile.vcpu
    cpu = profile.cpu * (0.65 + 0.6 * busy) + 6 * r1 + 30 * _spike(minute, salt)
    if profile.scenario == "maintenance" and (now - at) < timedelta(minutes=45):
        cpu = 89 + 5 * r1  # the upgrade at work
    mem_total = profile.ram_gb * GIB
    mem_used = mem_total * _clamp(profile.mem + 0.06 * busy + 0.02 * r2, 0.05, 0.97)
    rpm = max(0.0, profile.rpm * (0.25 + 0.95 * busy) * (0.9 + 0.2 * r2))
    p95 = profile.p95 * (0.8 + 0.35 * busy + 0.3 * r3) + 900 * _spike(minute, salt + 5, 521)
    if profile.scenario == "warnings":  # slow for the last three hours only, and steadily so
        p95 = profile.p95 * (0.95 + 0.1 * r3) if recent else 600 * (0.8 + 0.3 * busy + 0.3 * r3)
    disk_age_days = (now - at).total_seconds() / 86400
    disk = _clamp(100 * (profile.disk - 0.0015 * disk_age_days), 1, 99)
    errors_5xx = round(rpm * 60 * 0.0006 * (0.5 + r1)) if profile.scenario == "warnings" else 0
    load5 = cores * (cpu / 100) * (0.9 + 0.2 * r3)
    return {
        "cpu_pct": round(_clamp(cpu), 2),
        "cores": float(cores),
        "load1": round(load5 * (0.85 + 0.3 * r1), 2),
        "load5": round(load5, 2),
        "load15": round(load5 * 0.92, 2),
        "mem_used": float(round(mem_used)),
        "mem_total": float(mem_total),
        "swap_used": float(round(64 * MIB * r2)),
        "swap_total": float(2 * GIB),
        "disk_pct_max": round(disk, 2),
        "inode_pct_max": round(disk / 9, 2),
        "disk_busy_pct": round(_clamp(2 + 6 * busy + 25 * _spike(minute, salt + 9, 263)), 2),
        "disk_read_bps": float(round(20_000 + 180_000 * r1 * busy + 900_000 * _spike(minute, salt + 3, 181))),
        "disk_write_bps": float(round(40_000 + 140_000 * r2 * busy)),
        "net_rx_bps": float(round(rpm * 1800 * (0.8 + 0.4 * r3))),
        "net_tx_bps": float(round(rpm * 9_500 * (0.7 + 0.6 * r1))),
        "net_errors": 0.0,
        "net_drops": float(1 if r3 > 0.97 else 0),
        "uptime_s": float(round(36 * 86400 - (now - at).total_seconds())),
        "reboot_required": profile.scenario == "warnings",
        "db_connected": True,
        "db_ms": round(1.1 + 2.5 * busy + 3 * r1, 2),
        "db_conn_used": float(round(6 + 22 * busy + 4 * r2)),
        "db_conn_max": 100.0,
        "db_active": float(round(1 + 6 * busy * r1)),
        "db_idle": float(round(5 + 12 * busy)),
        "db_idle_in_tx": float(1 if r2 > 0.93 else 0),
        "db_long_queries": 0.0,
        "db_cache_hit_pct": round(99.2 + 0.7 * r3, 2),
        "db_deadlocks_24h": 0.0,
        "db_size": float(round((3.2 + 0.004 * (400 - disk_age_days)) * GIB)),
        "db_oldest_tx_s": float(round(2 + 6 * r1)),
        "db_locks_waiting": 0.0,
        "db_unapplied": 0.0,
        "app_rpm": round(rpm, 1),
        "app_p50_ms": round(p95 * 0.18, 1),
        "app_p95_ms": round(p95, 1),
        "app_p99_ms": round(p95 * 2.1, 1),
        "app_mean_ms": round(p95 * 0.34, 1),
        "app_4xx": float(round(rpm * 60 * 0.011 * (0.6 + r2))),
        "app_5xx": float(errors_5xx),
        "app_exceptions": float(errors_5xx),
        "app_timeouts": float(1 if r1 > 0.9 else 0),
        "app_cancelled": float(round(3 * r3 * busy)),
        "app_sessions": float(round(rpm * 0.55)),
        "jobs_queued": float(round(4 * r2 * busy)),
        "jobs_failed_1h": 0.0,
        "redis_connected": True,
        "redis_mem": float(round((48 + 20 * busy) * MIB)),
        "nginx_up": True,
        "acme_timer": True,
        "sec_ssh_failures_1h": float(round(4 + 40 * r1)),
        "sec_banned": float(round(2 + 6 * r2)),
        "sec_updates": 3.0 if profile.scenario == "warnings" else 0.0,
        "ufw_active": True,
        "sec_failed_signins_1h": float(round(3 * r3 * busy)),
        "sec_locked_1h": 0.0,
    }


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def detail_at(profile: Profile, values: dict, now: datetime) -> dict:
    """The lists of the last report (report_schema.detail)."""
    root_total = profile.disk_gb * GIB
    images = {name: f"registry.example.test/platform/{name}:{profile.version}" for name in ("backend", "frontend")}
    images |= {"nginx": "nginx:1.27-alpine", "postgres": "postgres:17-alpine", "redis": "redis:8-alpine"}
    containers = []
    for name, image, limit_mb, share, cpu in CONTAINERS:
        restarts = 2 if profile.scenario == "warnings" and name == "platform-worker-1" else 0
        containers.append(
            {
                "name": name,
                "image": images[image],
                "digest": _digest(images[image]),
                "state": "running",
                "health": "healthy" if image in ("backend", "postgres", "redis") else "none",
                "started_at": _stamp(now - timedelta(days=6, hours=3)),
                "restarts": restarts + 1,
                "restarts_24h": restarts,
                "cpu_pct": round(cpu * (0.6 + values["cpu_pct"] / 60), 1),
                "mem_used": round(limit_mb * MIB * share * (0.9 + values["mem_used"] / values["mem_total"] / 3)),
                "mem_limit": limit_mb * MIB,
            }
        )
    errors = []
    if values["app_5xx"]:
        errors = [
            {"route": "POST /api/exams/<id>/submit/", "status": 500, "exception": "IntegrityError", "count": 3},
            {"route": "GET /api/reports/monthly/", "status": 504, "exception": None, "count": 2},
            {"route": "POST /api/uploads/assignment/", "status": 502, "exception": "ConnectionError", "count": 1},
        ][: max(1, min(3, int(values["app_5xx"])))]
    return {
        "os": "Ubuntu 24.04.1 LTS",
        "kernel": "6.8.0-49-generic",
        "mounts": [
            {
                "path": "/",
                "used": round(root_total * values["disk_pct_max"] / 100),
                "total": root_total,
                "inodes_used": round(9_800_000 * values["inode_pct_max"] / 100),
                "inodes_total": 9_800_000,
            },
            {"path": "/boot", "used": 182 * MIB, "total": 1024 * MIB, "inodes_used": 340, "inodes_total": 65_536},
        ],
        "containers": containers,
        "docker": {"images": round(6.4 * GIB), "volumes": round(4.1 * GIB), "build_cache": round(0.8 * GIB)},
        "queues": [{"name": "celery", "length": int(values["jobs_queued"])}, {"name": "emails", "length": 0}],
        "beat_last_run": _stamp(now - timedelta(seconds=40)),
        "public_ports": [22, 80, 443],
        "errors": errors,
        "release": {
            "version": profile.version,
            "images": [{"name": images[name], "digest": _digest(images[name])} for name in ("backend", "frontend")],
            "features": {
                "version": 7,
                "expires_at": _stamp(now + timedelta(days=profile.features_days)),
                "keys": ["exams", "live_classes", "certificates", "payments", "assignments"],
                "state": "valid",
            },
        },
    }


# --- writing the picture ---------------------------------------------------------------------------------------------


@dataclass
class Seeded:
    servers: dict = field(default_factory=dict)  # label -> Server
    clients: dict = field(default_factory=dict)  # key -> Client
    business: dict = field(default_factory=dict)  # key -> business days written (clients with a source only)


class Unmarked(Exception):
    """A client or server the demo would write exists without the demo's mark: the seed writes nothing."""

    def __init__(self, names: list[str]):
        super().__init__(", ".join(names))
        self.names = names


def _domain(key: str) -> str:
    return f"{key}.demo.example.test"


def unmarked() -> list[str]:
    """The demo's slugs, domains and labels held by rows without ``MARK`` (sorted): rows the demo must not touch."""
    slugs = [f"{PREFIX}{key}" for key in CLIENTS]
    domains = [_domain(key) for key in CLIENTS]
    # guard: unscoped-ok: the demo's own names, checked before the seed writes anything
    clients = Client.objects.filter(Q(slug__in=slugs) | Q(domain__in=domains)).exclude(notes=MARK)
    # guard: unscoped-ok: the demo's own labels, checked before the seed writes anything
    servers = Server.objects.filter(label__in=[profile.label for profile in PROFILES]).exclude(notes=MARK)
    names = [f"client {slug}" for slug in clients.values_list("slug", flat=True)]
    names += [f"server {label}" for label in servers.values_list("label", flat=True)]
    return sorted(names)


def _client(key: str) -> Client:
    data = CLIENTS[key]
    client, _ = Client.objects.update_or_create(  # guard: unscoped-ok: the demo fixture's own rows, by slug
        slug=f"{PREFIX}{key}",
        defaults={
            "name": data["name"],
            "stage": data["stage"],
            "kind": data["kind"],
            "domain": _domain(key),
            "status": Client.Status.ACTIVE,
            "notes": MARK,
        },
    )
    return client


def _server(profile: Profile, client: Client | None, now: datetime) -> Server:
    amount, currency, period = profile.cost or (None, "", "")
    status = Server.Status.MAINTENANCE if profile.scenario == "maintenance" else profile.status
    server, _ = Server.objects.update_or_create(  # guard: unscoped-ok: the demo fixture's own rows, by label
        label=profile.label,
        defaults={
            "client": client,
            "status": status,
            "provider": profile.provider,
            "provider_ref": f"vps-{profile.label.removeprefix(PREFIX)}",
            "plan": profile.plan,
            "region": profile.region,
            "address": profile.address,
            "os": "Ubuntu 24.04 LTS",
            "vcpu": profile.vcpu,
            "ram_mb": profile.ram_gb * 1024,
            "disk_gb": profile.disk_gb,
            "renewal_date": (now + timedelta(days=profile.renewal_days)).date() if profile.renewal_days else None,
            "cost_amount": amount,
            "cost_currency": currency,
            "cost_period": period,
            "archived_at": None,
            "notes": MARK,
        },
    )
    return server


def _clear(server: Server) -> None:
    """The demo server's previous picture, removed so the next one replaces it (no duplicates)."""
    pk = server.pk
    for model in (ReportSample, ProbeSample, MetricHour, MetricDay, RouteStatHour, UptimeDay, BackupRun, Outage):
        model.objects.filter(server_id=pk).delete()  # guard: unscoped-ok: the demo fixture's own rows
    MaintenanceWindow.objects.filter(server_id=pk).delete()  # guard: unscoped-ok: the demo fixture's own rows
    ServerHealth.objects.filter(server_id=pk).delete()  # guard: unscoped-ok: the demo fixture's own rows
    # guard: unscoped-ok: the demo fixture's own alerts and their messages
    alerts = Alert.objects.filter(subject_type=Subject.SERVER, subject_id=pk)
    Notification.objects.filter(alert__in=alerts).delete()  # guard: unscoped-ok: the demo fixture's own rows
    alerts.delete()


def _alert(server: Server, kind: str, severity: str, text: str, opened: datetime) -> None:
    Alert.objects.create(  # guard: unscoped-ok: dev and test data only; real alerts go through open_alert
        kind=kind,
        severity=severity,
        subject_type=Subject.SERVER,
        subject_id=server.pk,
        dedupe=default_dedupe(kind, Subject.SERVER, server.pk),
        text=text,
        opened_at=opened,
        last_seen_at=opened,
    )


def _last_report(profile: Profile, now: datetime) -> datetime:
    return now - timedelta(minutes=profile.silent_minutes, seconds=0 if profile.silent_minutes else 25)


def _step(at: datetime, now: datetime) -> timedelta:
    """One a minute over the last 24 h (the 24-hour charts), one every 5 minutes before (the rest of the 48 h kept).
    The switch is on the 5-minute grid that starts 48 h back, so a run's row count depends only on ``now``'s minute."""
    return (
        timedelta(minutes=1)
        if now - at < timedelta(hours=24) + timedelta(minutes=5) - timedelta(seconds=1)
        else timedelta(minutes=5)
    )


def _samples(server: Server, profile: Profile, now: datetime) -> None:
    last = _last_report(profile, now)
    start = now - timedelta(hours=48)
    rows, seq = [], 0
    at = start.replace(second=5, microsecond=0)
    while at <= last:
        seq += 1
        values = values_at(profile, at, now)
        rows.append(
            ReportSample(
                server=server, sampled_at=at, received_at=at, stream=STREAM, seq=seq, late=False, detail={}, **values
            )
        )
        at += _step(at, now)
    ReportSample.objects.bulk_create(rows, batch_size=2000)  # guard: unscoped-ok: dev and test data only


def _hours(server: Server, profile: Profile, now: datetime) -> None:
    """30 days of hourly summaries (from four points an hour) and the daily ones from them."""
    last = _last_report(profile, now)
    first = (now - timedelta(days=min(30, profile.age_days))).replace(minute=0, second=0, microsecond=0)
    hour, rows = first, []
    while hour <= last:
        points = [values_at(profile, hour + timedelta(minutes=m), now) for m in (7, 22, 37, 52)]
        stats = {}
        for column in NUMBER_COLUMNS:
            series = [p[column] for p in points if p.get(column) is not None]
            if series:
                stats[column] = [round(min(series), 3), round(sum(series) / len(series), 3), round(max(series), 3)]
        rows.append(MetricHour(server=server, hour=hour, samples=60, stats=stats))
        hour += timedelta(hours=1)
    MetricHour.objects.bulk_create(rows, batch_size=2000)  # guard: unscoped-ok: dev and test data only
    by_day: dict = {}
    for row in rows:
        by_day.setdefault(row.hour.date(), []).append(row)
    days = []
    for day, hours in by_day.items():
        stats = {}
        for column in NUMBER_COLUMNS:
            parts = [h.stats[column] for h in hours if column in h.stats]
            if parts:
                stats[column] = [
                    min(p[0] for p in parts),
                    round(sum(p[1] for p in parts) / len(parts), 3),
                    max(p[2] for p in parts),
                ]
        days.append(MetricDay(server=server, day=day, samples=60 * len(hours), stats=stats))
    MetricDay.objects.bulk_create(days)  # guard: unscoped-ok: dev and test data only


def _routes(server: Server, profile: Profile, now: datetime) -> None:
    last = _last_report(profile, now)
    hour = (now - timedelta(hours=47)).replace(minute=0, second=0, microsecond=0)
    rows = []
    while hour <= last:
        values = values_at(profile, hour + timedelta(minutes=30), now)
        total = values["app_rpm"] * 60
        for index, (route, share, factor, four) in enumerate(ROUTES):
            requests = max(1, round(total * share))
            ripple = _ripple(int(hour.timestamp() // 3600), index)
            p95 = values["app_p95_ms"] * factor * (0.85 + 0.3 * ripple)
            five = 1 if values["app_5xx"] and route.startswith(("POST /api/exams", "GET /api/reports")) else 0
            rows.append(
                RouteStatHour(
                    server=server,
                    hour=hour,
                    route=route,
                    requests=requests,
                    p95_ms=round(p95, 1),
                    mean_ms=round(p95 * 0.38, 1),
                    max_ms=round(p95 * (1.6 + ripple), 1),
                    http_4xx=round(requests * four),
                    http_5xx=five,
                )
            )
        hour += timedelta(hours=1)
    RouteStatHour.objects.bulk_create(rows, batch_size=2000)  # guard: unscoped-ok: dev and test data only


def _outage_minutes(profile: Profile, now: datetime) -> dict:
    """Minutes down per UTC day, from the profile's past outages."""
    down: dict = {}
    for days_ago, minutes, _probe in profile.outages:
        day = (now - timedelta(days=days_ago)).date()
        down[day] = down.get(day, 0) + minutes
    return down


def _probes(server: Server, profile: Profile, now: datetime) -> None:
    down = profile.scenario == "down"
    failing_since = now - timedelta(minutes=profile.silent_minutes)
    rows = []
    at = (now - timedelta(hours=48)).replace(second=0, microsecond=0)
    while at <= now:
        minute = int(at.timestamp() // 60)
        bad = down and at >= failing_since
        ms = [int(90 + 120 * _ripple(minute, n)) for n in range(3)]
        rows.append(
            ProbeSample(
                server=server,
                at=at,
                api_ok=not bad,
                api_status=None if bad else 200,
                api_ms=10_000 if bad else ms[0],
                api_error="timeout" if bad else "",
                site_ok=not bad,
                site_status=None if bad else 200,
                site_ms=10_000 if bad else ms[1],
                site_error="timeout" if bad else "",
                dashboard_ok=not bad,
                dashboard_status=None if bad else 200,
                dashboard_ms=10_000 if bad else ms[2],
                dashboard_error="timeout" if bad else "",
            )
        )
        at += _step(at, now)
    ProbeSample.objects.bulk_create(rows, batch_size=2000)  # guard: unscoped-ok: dev and test data only
    lost = _outage_minutes(profile, now)
    today = now.date()
    days = []
    for back in range(min(365, profile.age_days)):
        day = today - timedelta(days=back)
        probed = int((now - datetime.combine(day, time(0), tzinfo=now.tzinfo)).total_seconds() // 60) + 1
        probed = min(1440, probed)
        missing = lost.get(day, 0)
        if down and day == today:
            missing += profile.silent_minutes
        days.append(UptimeDay(server=server, day=day, probed=probed, up=max(0, probed - missing)))
    UptimeDay.objects.bulk_create(days)  # guard: unscoped-ok: dev and test data only
    for days_ago, minutes, probe in profile.outages:
        started = (now - timedelta(days=days_ago)).replace(hour=3, minute=17, second=0, microsecond=0)
        Outage.objects.create(
            server=server, started_at=started, ended_at=started + timedelta(minutes=minutes), probe=probe
        )
    if down:
        Outage.objects.create(server=server, started_at=failing_since, probe="api")


def _backups(server: Server, profile: Profile, now: datetime) -> None:
    runs = []
    for back in range(30):
        day = (now - timedelta(days=back)).date()
        nightly = datetime.combine(day, time(2, 0), tzinfo=now.tzinfo)
        if nightly > now:
            continue
        ok = not (profile.scenario == "backup_failed" and back <= 1 and nightly > now - timedelta(hours=30))
        size = round((680 + 1.8 * (30 - back)) * MIB)
        runs.append(
            BackupRun(
                server=server,
                kind="nightly",
                stamp=nightly,
                ok=ok,
                size_bytes=size if ok else None,
                dump_entries=214 if ok else None,
                reported_at=nightly + timedelta(minutes=6),
            )
        )
        offsite = nightly + timedelta(hours=1, minutes=30)
        if offsite <= now and ok:
            runs.append(
                BackupRun(
                    server=server,
                    kind="offsite",
                    stamp=offsite,
                    ok=True,
                    size_bytes=size,
                    dump_entries=214,
                    reported_at=offsite + timedelta(minutes=4),
                )
            )
    for back in (4, 17):
        stamp = (now - timedelta(days=back)).replace(hour=14, minute=5, second=0, microsecond=0)
        runs.append(
            BackupRun(
                server=server,
                kind="predeploy",
                stamp=stamp,
                ok=True,
                size_bytes=round(700 * MIB),
                dump_entries=214,
                reported_at=stamp + timedelta(minutes=5),
            )
        )
    BackupRun.objects.bulk_create(runs)  # guard: unscoped-ok: dev and test data only


def _windows(server: Server, profile: Profile, now: datetime) -> None:
    past = {
        "demo-northwind-1": [(12, 35, "Kernel update and reboot", False)],
        "demo-bluebird-1": [
            (5, 90, "Disk resize at the provider", True),
            (33, 20, "Nightly backup test restore", False),
        ],
        "demo-orchid-1": [(21, 45, "Provider network maintenance", True)],
    }.get(profile.label, [])
    for days_ago, minutes, reason, by_system in past:
        started = (now - timedelta(days=days_ago)).replace(hour=22, minute=0, second=0, microsecond=0)
        planned = started + timedelta(minutes=minutes if by_system else minutes + 30)
        MaintenanceWindow.objects.create(
            server=server,
            started_at=started,
            planned_end=planned,
            ended_at=planned if by_system else started + timedelta(minutes=minutes),
            reason=reason,
        )
    if profile.scenario == "maintenance":
        MaintenanceWindow.objects.create(
            server=server,
            started_at=now - timedelta(minutes=40),
            planned_end=now + timedelta(hours=2, minutes=20),
            reason="Database upgrade to the new minor version",
        )


def _rule_states(server: Server, profile: Profile, values: dict, detail: dict, now: datetime) -> dict:
    muted = profile.scenario == "maintenance"
    states = {}
    for key, rule in rules.RULES.items():
        value = rule.value(values, detail)
        if value is None:
            continue
        if rule.days:
            held = 9 if value > 0 else 0  # pending for 9 days: past the 7-day warning
            level = rules.level(rule, rules.default(rule), held) if value > 0 else rules.OK
            since = (now - timedelta(days=held)).isoformat() if value > 0 else None
            states[key] = {"value": value, "level": level, "since": since, "muted": False}
            continue
        level = rules.level(rule, rules.default(rule), value)
        state = {"value": value, "level": level, "warn_since": None, "crit_since": None, "ok_since": None}
        if level == rules.OK:
            state["ok_since"] = (now - timedelta(hours=2)).isoformat()
        else:
            state["warn_since"] = (now - timedelta(minutes=40)).isoformat()
            if level == rules.CRITICAL:
                state["crit_since"] = state["warn_since"]
        state["muted"] = muted and rule.muted_in_maintenance and level != rules.OK
        states[key] = state
    return states


def _health(server: Server, profile: Profile, now: datetime) -> None:
    if profile.scenario == "planned":
        ServerHealth.objects.create(server=server, state=State.UNKNOWN, since=now - timedelta(days=2))
        return
    last = _last_report(profile, now)
    values = values_at(profile, last, now)
    detail = detail_at(profile, values, now)
    down = profile.scenario == "down"
    state = {
        "down": State.DOWN,
        "maintenance": State.MAINTENANCE,
        "silent": State.SILENT,
    }.get(profile.scenario, State.OK)
    failing = profile.silent_minutes if down else 0
    probe = {}
    for kind in ("api", "site", "dashboard"):
        probe |= {
            f"{kind}_fail": failing,
            f"{kind}_ok": 0 if down else 2880,
            f"{kind}_since": now - timedelta(minutes=failing) if down else None,
            f"{kind}_error": "timeout" if down else "",
        }
    ServerHealth.objects.create(
        server=server,
        state=state,
        since=now - timedelta(minutes=profile.silent_minutes or 40) if state != State.OK else now - timedelta(days=6),
        down=down,
        last_probe_at=now - timedelta(seconds=20),
        tls_checked_at=now - timedelta(hours=5),
        tls_not_after=now + timedelta(days=64),
        tls_missing=[],
        last_report_at=last,
        first_report_at=now - timedelta(days=profile.age_days),
        current={"at": last.isoformat(), "values": values, "detail": detail},
        rules=_rule_states(server, profile, values, detail, now),
        drift=limits.drift(server, values, detail),
        **probe,
    )
    name = f"{server.label} ({server.client.name})" if server.client_id else server.label
    opened = now - timedelta(minutes=35)
    if down:
        _alert(
            server,
            "health.down",
            Severity.CRITICAL,
            f"Server {name} is down: the API health check has failed {failing} checks in a row (timeout).",
            now - timedelta(minutes=failing - 3),
        )
    if profile.scenario == "warnings":
        disk = rules.RULES["disk"].value(values, detail)
        _alert(server, "rule.disk", Severity.WARNING, f"Disk (fullest mount) on server {name} is {disk:g} %.", opened)
        level = rules.level(rules.RULES["app_p95"], rules.default(rules.RULES["app_p95"]), values["app_p95_ms"])
        if level != rules.OK:
            _alert(
                server,
                "rule.app_p95",
                level,
                f"p95 latency (last hour) on server {name} is {values['app_p95_ms']:g} ms.",
                opened,
            )
        _alert(
            server,
            "rule.security_updates",
            Severity.WARNING,
            f"Pending security updates on server {name} for at least 7 days.",
            now - timedelta(days=2),
        )
        _alert(
            server,
            "rule.reboot",
            Severity.WARNING,
            f"Reboot required on server {name} for at least 7 days.",
            now - timedelta(days=2),
        )
        _alert(
            server,
            "renewal.due",
            Severity.WARNING,
            f"The provider renewal of server {name} is in {profile.renewal_days} days.",
            now - timedelta(days=4),
        )
    if profile.scenario == "silent":
        _alert(
            server,
            "agent.silent",
            Severity.WARNING,
            f"The agent of server {name} has not reported for {profile.silent_minutes} minutes.",
            now - timedelta(minutes=profile.silent_minutes - 15),
        )
    if profile.scenario == "backup_failed":
        _alert(
            server,
            "backup.failed",
            Severity.CRITICAL,
            f"The nightly backup of server {name} failed.",
            now - timedelta(hours=3),
        )


# --- business numbers (O5): 30 Cairo days for every demo client with a business source --------------------------------


@dataclass(frozen=True)
class Business:
    """The shape of one demo client's business numbers."""

    students: int  # the total 30 days before the newest day
    registrations: float  # new students on an ordinary weekday
    active_30d: float  # share of all students active in the last 30 days
    active_7d: float  # share of the 30-day actives also active in the last 7 days
    orders: tuple  # (currency, orders on an ordinary weekday, mean amount)


BUSINESS = {
    "northwind": Business(4800, 14, 0.61, 0.64, (("EGP", 9, 450.0), ("EUR", 1.5, 24.0))),
    "bluebird": Business(2100, 7, 0.55, 0.58, (("EGP", 5, 380.0), ("USD", 1.2, 19.0))),
    "cedar": Business(640, 3, 0.48, 0.52, (("EGP", 2, 300.0),)),
    "orchid": Business(3300, 10, 0.58, 0.61, (("EGP", 7, 420.0),)),
    "foxglove": Business(1500, 5, 0.5, 0.6, (("EGP", 4, 350.0),)),  # no source: never written
    "staging": Business(40, 0.6, 0.7, 0.7, (("EGP", 0.4, 10.0),)),
}
BUSINESS_DAYS = 30


def _weekday(day) -> float:
    """Cairo's weekend is Friday and Saturday: fewer lessons and orders."""
    return {4: 0.55, 5: 0.8}.get(day.weekday(), 1.0)


def business_rows(key: str, client: Client, server: Server, now: datetime) -> list[BusinessDay]:
    """The client's 30 newest Cairo days, oldest first, ending on the Cairo day of the source's last report (as the
    ingest stores them, ``business.day_of``). Every day carries its last report of the day; the newest is the day so
    far, its counters in proportion to the hours gone. Consistent as a real platform's: the total grows by each day's
    registrations, the 7-day actives are at most the 30-day ones and those at most the total, every order line has a
    count and an amount, and the day's actions are at least its answers and exam attempts."""
    shape = BUSINESS[key]
    last = _last_report(PROFILE_BY_LABEL[server.label], now)
    newest = day_of(last)
    zone = timezone.get_current_timezone()
    salt = sum(key.encode())
    total = shape.students
    rows = []
    for back in range(BUSINESS_DAYS - 1, -1, -1):
        day = newest - timedelta(days=back)
        sampled = last if back == 0 else datetime.combine(day, time(23, 58), tzinfo=zone)
        midnight = datetime.combine(day, time(0), tzinfo=zone)
        share = 1.0 if back else max(0.02, min(1.0, (sampled - midnight).total_seconds() / 86400))
        n = day.toordinal()
        r1, r2, r3, r4 = (_ripple(n, salt + k) for k in range(4))
        week = _weekday(day) * share
        registrations = round(shape.registrations * week * (0.6 + 0.8 * r1))
        total += registrations
        active_30d = min(total, round(total * (shape.active_30d + 0.04 * (r2 - 0.5))))
        active_7d = min(active_30d, round(active_30d * (shape.active_7d + 0.06 * (r3 - 0.5))))
        orders = []
        for index, (currency, count, mean) in enumerate(shape.orders):
            placed = round(count * week * (0.5 + _ripple(n, salt + 10 + index)))
            if placed:
                amount = placed * mean * (0.85 + 0.3 * _ripple(n, salt + 20 + index))
                orders.append({"currency": currency, "count": placed, "amount": round(amount, 2)})
        watch_hours = round(active_7d * 0.21 * week * (0.8 + 0.4 * r4), 1)
        exam_attempts = round(active_7d * 0.08 * week * (0.7 + 0.6 * r1))
        interactive_answers = round(exam_attempts * (9 + 4 * r2) + active_7d * 0.3 * week)
        daily_actions = (
            interactive_answers
            + exam_attempts
            + registrations
            + sum(order["count"] for order in orders)
            + round(watch_hours * (5 + 2 * r3))
            + round(active_7d * 1.4 * week)
        )
        rows.append(
            BusinessDay(
                client=client,
                day=day,
                server=server,
                sampled_at=sampled,
                students_total=total,
                active_7d=active_7d,
                active_30d=active_30d,
                registrations=registrations,
                orders=orders,
                watch_hours=watch_hours,
                exam_attempts=exam_attempts,
                interactive_answers=interactive_answers,
                daily_actions=daily_actions,
            )
        )
    return rows


def _business(seeded: Seeded, now: datetime) -> None:
    """Sets each demo client's business source by the rule (``fleet.services.settle_business_source``, audited as the
    system, chosen afresh so a choice made in an earlier demo is undone) and replaces its business numbers: 30 days
    from the source, or none without one."""
    by_server = {server.pk: label for label, server in seeded.servers.items()}
    for key, client in seeded.clients.items():
        fleet_services.settle_business_source(client.pk, fresh=True)
        client.refresh_from_db(fields=["business_source", "version"])
        BusinessDay.objects.filter(client=client).delete()  # guard: unscoped-ok: the demo fixture's own rows
        label = by_server.get(client.business_source_id)
        if label is None:
            continue
        rows = business_rows(key, client, seeded.servers[label], now)
        BusinessDay.objects.bulk_create(rows)  # guard: unscoped-ok: dev and test data only
        seeded.business[key] = len(rows)


@transaction.atomic
def seed(now: datetime | None = None) -> Seeded:
    """Writes the demo fleet as of ``now`` (to the minute); a second call replaces the first's rows. Raises
    ``Unmarked`` before writing anything if a row with a demo name is not the demo's own."""
    names = unmarked()
    if names:
        raise Unmarked(names)
    now = (now or timezone.now()).replace(second=0, microsecond=0)
    seeded = Seeded()
    with audit.batch():  # the business-source events are appended last, after every demo row (the lock order)
        for key in CLIENTS:
            seeded.clients[key] = _client(key)
        for profile in PROFILES:
            client = seeded.clients.get(profile.client) if profile.client else None
            server = _server(profile, client, now)
            _clear(server)
            seeded.servers[profile.label] = server
            if profile.scenario != "planned":
                _samples(server, profile, now)
                _hours(server, profile, now)
                _routes(server, profile, now)
                _probes(server, profile, now)
                _backups(server, profile, now)
            _windows(server, profile, now)
            _health(server, profile, now)
        _business(seeded, now)
    return seeded


@transaction.atomic
def remove() -> int:
    """Every row of the demo fleet, its servers and clients included (the tests' teardown). Returns servers removed."""
    # guard: unscoped-ok: the demo fixture's own servers, by label and mark
    servers = list(Server.objects.filter(label__in=list(PROFILE_BY_LABEL), notes=MARK))
    # guard: unscoped-ok: the demo fixture's own clients, by slug and mark
    clients = Client.objects.filter(slug__in=[f"{PREFIX}{key}" for key in CLIENTS], notes=MARK)
    BusinessDay.objects.filter(client__in=clients).delete()  # guard: unscoped-ok: the demo fixture's own rows
    clients.update(business_source=None)  # the teardown: the clients go next, so the change is not recorded
    for server in servers:
        _clear(server)
        server.delete()
    clients.delete()
    return len(servers)


@transaction.atomic
def tick(now: datetime | None = None) -> int:
    """One more minute of the demo, for ``seed_status_demo --follow``: every reporting demo server gets a new sample
    and probe answer, so its values stay fresh while the page is shown. Returns how many servers moved on."""
    now = (now or timezone.now()).replace(microsecond=0)
    moved = 0
    # guard: unscoped-ok: the demo fixture's own servers, by label and mark
    marked = Server.objects.filter(label__in=list(PROFILE_BY_LABEL), notes=MARK)
    for server in marked.select_related("client"):
        profile = PROFILE_BY_LABEL[server.label]
        if profile.scenario in ("planned", "down", "silent"):
            continue
        # guard: unscoped-ok: the demo fixture's own health row
        health = ServerHealth.objects.select_for_update().filter(server=server).first()
        if health is None:
            continue
        values = values_at(profile, now, now)
        detail = detail_at(profile, values, now)
        seq = int(now.timestamp() // 60)  # grows by one a minute, above the seeded samples' numbers
        ReportSample.objects.create(  # guard: unscoped-ok: dev data only
            server=server, sampled_at=now, received_at=now, stream=STREAM, seq=seq, late=False, detail={}, **values
        )
        ProbeSample.objects.create(  # guard: unscoped-ok: dev data only
            server=server,
            at=now,
            api_ok=True,
            api_status=200,
            api_ms=120,
            site_ok=True,
            site_status=200,
            site_ms=140,
            dashboard_ok=True,
            dashboard_status=200,
            dashboard_ms=135,
        )
        health.last_report_at = health.last_probe_at = now
        health.current = {"at": now.isoformat(), "values": values, "detail": detail}
        health.rules = _rule_states(server, profile, values, detail, now)
        health.save(update_fields=["last_report_at", "last_probe_at", "current", "rules", "updated_at"])
        moved += 1
    return moved
