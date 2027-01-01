"""The data of one server's "Server page": identity, resources, backups and metric series. Read only, from what the
panel already stores (fleet's record, the agent's reports, the reported backup runs, the provider snapshot); nothing
here calls Contabo or a server. A value that is not stored is ``null``, and ``NOT_COLLECTED`` names those that nothing
collects at all.

Every row is read with ``for_user``: the server and monitoring rows with the caller's server-reader key, the provider
snapshot only for a holder of ``servers.provider`` (``monitoring.provider``), the cost only for ``servers.costs``.
No alert text, error, note, maintenance reason, mount path or container name leaves here: numbers, dates, fixed codes,
and the identity strings of the record (the reported OS name is held to a short charset by the report schema).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from django.db.models import Avg, DateTimeField, F, Func, Value

from fleet.models import Server
from notifications import services as notifications
from notifications.models import Subject
from rbac import services as rbac

from . import provider, status
from .models import BackupRun, MetricDay, MetricHour, ProbeSample, ReportSample, ServerHealth, State

NOT_COLLECTED = ("hostname", "agent_version")  # no report field, column or provider value holds them
BACKUPS_PAGE = 30
ALERTS_PAGE = 20
DUMP_KINDS = (BackupRun.Kind.NIGHTLY, BackupRun.Kind.PREDEPLOY)  # ``kind=dump``: the backups themselves
FORECAST_PCT, FORECAST_BASIS_DAYS, FORECAST_MIN_DAYS, FORECAST_MAX_DAYS = 80, 30, 7, 365
# range -> (span, bucket): a fixed grid, so an answer has 288 (24 h) or 168 (7 days) points whatever was reported
METRIC_RANGES = {"24h": (timedelta(hours=24), timedelta(minutes=5)), "7d": (timedelta(days=7), timedelta(hours=1))}
METRIC_COLUMNS = (
    "cpu_pct", "load1", "load5", "load15", "mem_used", "mem_total", "swap_used", "disk_pct_max", "disk_busy_pct",
    "disk_read_bps", "disk_write_bps", "net_rx_bps", "net_tx_bps",
)  # fmt: skip
_GRID_ORIGIN = datetime(2000, 1, 1, tzinfo=UTC)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# --- identity and resources ------------------------------------------------------------------------------------------


def _provider(user, key: str, server: Server) -> dict:
    """What the Contabo snapshot says of the server's instance; every value null while no single instance matches."""
    view = provider.instance_link(user, key, server)
    instance = view["instance"] or {}
    fields = ("instance_id", "status", "product_name", "region_name", "data_center", "vcpu", "ram_mb", "disk_mb")
    return {
        **{name: instance.get(name) for name in fields},
        "created_date": instance.get("created_date") or None,
        "cancel_date": instance.get("cancel_date") or None,
        "fetched_at": instance.get("fetched_at"),
        "matched_by": view["matched_by"],
        "ambiguous": view["ambiguous"],
    }


def _resources(health: ServerHealth | None, now: datetime) -> dict:
    reported_at = health.last_report_at if health else None
    current = health.current if health and reported_at else {}
    v = current.get("values") or {}
    detail = current.get("detail") or {}
    mounts = [m for m in detail.get("mounts") or [] if m.get("total") and m.get("used") is not None]
    fullest = max(mounts, key=lambda m: m["used"] / m["total"], default={})
    containers = detail.get("containers")

    def pick(**names):
        return {name: v.get(column) for name, column in names.items()}

    return {
        "reported_at": _iso(reported_at),
        "fresh": status.fresh(reported_at, status.REPORT_EVERY, now),
        "uptime_s": v.get("uptime_s"),
        "cpu": pick(used_pct="cpu_pct", cores="cores", load1="load1", load5="load5", load15="load15"),
        "memory": pick(used_bytes="mem_used", total_bytes="mem_total"),
        "swap": pick(used_bytes="swap_used", total_bytes="swap_total"),
        "disk": {
            **pick(used_pct_max="disk_pct_max", inode_pct_max="inode_pct_max", busy_pct="disk_busy_pct"),
            **pick(read_bps="disk_read_bps", write_bps="disk_write_bps"),
            "fullest_used_bytes": fullest.get("used"),
            "fullest_total_bytes": fullest.get("total"),
        },
        "network": pick(rx_bps="net_rx_bps", tx_bps="net_tx_bps", errors="net_errors", drops="net_drops"),
        "database": pick(size_bytes="db_size", connections_used="db_conn_used", connections_max="db_conn_max"),
        "containers": {
            "running": None if containers is None else sum(1 for c in containers if c.get("state") == "running"),
            "total": None if containers is None else len(containers),
        },
    }


def _forecast(user, key: str, server: Server, current: float | None, reported_at: datetime | None, now) -> dict:
    """When the fullest mount passes ``FORECAST_PCT``: a straight line through the daily means of the last 30 days,
    from the last known value on **its** day. A silent server's days since then are taken off; once the line has passed
    the threshold meanwhile, nothing is known (``not_enough_data``) until it reports again."""
    today = now.astimezone(UTC).date()
    rows = MetricDay.objects.for_user(user, key).filter(
        server=server, day__gt=today - timedelta(days=FORECAST_BASIS_DAYS), day__lte=today
    )
    points = []
    for day, stats in rows.order_by("day").values_list("day", "stats"):
        mean = (stats.get("disk_pct_max") or [None, None, None])[1]
        if mean is not None:
            points.append((day.toordinal(), mean))
    now_pct, age = (points[-1][1], today.toordinal() - points[-1][0]) if points else (None, 0)
    if current is not None:
        now_pct, age = current, (today - reported_at.astimezone(UTC).date()).days
    return disk_outlook(points, now_pct, age)


def disk_outlook(points: list[tuple[int, float]], now_pct: float | None, age: int) -> dict:
    """The line through ``points`` (the day's ordinal and its mean use in %), from ``now_pct``, which is ``age`` days
    old (``_forecast``)."""
    days = None
    if now_pct is not None and now_pct >= FORECAST_PCT:
        outlook = "passed"
    elif len(points) < FORECAST_MIN_DAYS:
        outlook = "not_enough_data"
    else:
        mean_x = sum(x for x, _ in points) / len(points)
        mean_y = sum(y for _, y in points) / len(points)
        slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / sum((x - mean_x) ** 2 for x, _ in points)
        # rounded first: 11.000000000000002 days are 11, not 12
        left = math.ceil(round((FORECAST_PCT - now_pct) / slope, 6)) - age if slope > 0 else None
        if left is not None and left < 1:
            outlook = "not_enough_data"
        else:
            outlook = "growing" if left is not None and left <= FORECAST_MAX_DAYS else "not_growing"
        days = left if outlook == "growing" else None
    return {"threshold_pct": FORECAST_PCT, "status": outlook, "days": days, "basis_days": len(points)}


def _certificate(health: ServerHealth | None, domain: str, now: datetime) -> dict:
    """The daily TLS probe's reading and the reported renewal timer. The probe keeps no issuer or issue date. The
    expiry is the fleet list's (``status.certificate_at``): a check that failed keeps the last date read, since an
    expired certificate is itself a failed check, and ``days_left`` is negative once it has passed."""
    not_after = status.certificate_at(health)
    values = (health.current.get("values") or {}) if health else {}
    checked = health.tls_checked_at if health else None
    return {
        "domain": domain or None,
        "expires_at": _iso(not_after),
        "days_left": status.days_until(not_after, now),
        "checked_at": _iso(checked),
        "error": (health.tls_error or None) if health else None,
        "names_missing": health.tls_missing if checked else None,
        "renewal_timer_enabled": values.get("acme_timer"),
        "renews_at_days": None,
        "issuer": None,
        "issued_at": None,
    }


def _health(user, key: str, server: Server, health: ServerHealth | None, now: datetime) -> dict:
    probe = ProbeSample.objects.for_user(user, key).filter(server=server).order_by("-at").first()
    good = BackupRun.objects.for_user(user, key).filter(server=server, kind__in=DUMP_KINDS, ok=True)
    last_ok = good.order_by("-stamp").first()
    release = ((health.current.get("detail") or {}).get("release") or {}) if health else {}
    reported_at = health.last_report_at if health else None
    return {
        "platform": {
            "installed_version": server.installed_release.tag if server.installed_release_id else None,
            "reported_version": release.get("version"),
            "answering": probe.api_ok if probe else None,
            "response_ms": probe.api_ms if probe and probe.api_ok else None,
            "checked_at": _iso(probe.at) if probe else None,
        },
        "reports": {
            "last_received_at": _iso(reported_at),
            "fresh": status.fresh(reported_at, status.REPORT_EVERY, now),
        },
        "backup": {"last_ok": _run(last_ok) if last_ok else None},
    }


def _security(health: ServerHealth | None, now: datetime) -> dict:
    """What the agent reports of the firewall and updates; sshd settings and firewall rules are not reported."""
    reported_at = health.last_report_at if health else None
    current = health.current if health and reported_at else {}
    values = current.get("values") or {}
    unknown = (
        "ssh_port", "ssh_allowed_from", "default_inbound", "firewall_changed_at", "ssh_keys_count", "password_login",
        "root_login", "last_update_at", "automatic_updates",
    )  # fmt: skip
    return {
        "reported_at": _iso(reported_at),
        "fresh": status.fresh(reported_at, status.REPORT_EVERY, now),
        "firewall_active": values.get("ufw_active"),
        "public_ports": (current.get("detail") or {}).get("public_ports"),
        "updates_pending": values.get("sec_updates"),
        "reboot_required": values.get("reboot_required"),
        **dict.fromkeys(unknown),
    }


def overview(user, key: str, server: Server, now: datetime) -> dict:
    """``server`` comes from ``Server.objects.for_user(user, key)``, with its client and installed release."""
    held = rbac.effective_permissions(user)
    health = ServerHealth.objects.for_user(user, key).filter(server=server).first()
    resources = _resources(health, now)
    resources["disk"]["forecast"] = _forecast(
        user, key, server, resources["disk"]["used_pct_max"], health.last_report_at if health else None, now
    )
    resources["traffic"] = {"used_bytes": None, "limit_bytes": None, "resets_on": None}
    client = server.client if server.client_id else None
    identity = {
        "id": str(server.pk),
        "label": server.label,
        "status": server.status,
        "state": health.state if health else State.UNKNOWN,
        "archived": server.archived_at is not None,
        "client_id": str(client.pk) if client else None,
        "client_name": client.name if client else None,
        "client_stage": client.stage if client else None,
        "client_kind": client.kind if client else None,
        "domains": [client.domain] if client and client.domain else [],
        "hostname": None,
        "agent_version": None,
        "provider": server.provider or None,
        "provider_ref": server.provider_ref or None,
        "plan": server.plan or None,
        "vcpu": server.vcpu,
        "ram_mb": server.ram_mb,
        "disk_gb": server.disk_gb,
        "os": server.os or None,
        "reported_os": ((health.current.get("detail") or {}).get("os") if health else None),
        "region": server.region or None,
        "address": server.address or None,
        "added_at": _iso(server.created_at),  # when the panel's record was made, not the VPS
        "renewal_date": server.renewal_date.isoformat() if server.renewal_date else None,
        "ssh_host_key_fingerprint": server.ssh_host_key_fingerprint or None,
        "installed_release_tag": server.installed_release.tag if server.installed_release_id else None,
        "version_since": _iso(server.installed_recorded_at),
        "uptime_s": resources["uptime_s"],
    }
    allowed = provider.PERMISSION in held
    data = {
        "server": identity,
        "provider_access": allowed,
        "provider": _provider(user, key, server) if allowed else None,
        "resources": resources,
        "health": _health(user, key, server, health, now),
        "security": _security(health, now),
        "certificate": _certificate(health, client.domain if client else "", now),
        "alerts": status.open_alert_counts([server.pk])[server.pk],  # open ones, counted as the fleet list does
        "not_collected": list(NOT_COLLECTED),
        "now": now.isoformat(),
    }
    if "servers.costs" in held:
        data["cost"] = status.cost_of(server)
    return data


# --- backups ---------------------------------------------------------------------------------------------------------


def _run(run: BackupRun) -> dict:
    return {
        "kind": run.kind,
        "stamp": _iso(run.stamp),
        "ok": run.ok,
        "size_bytes": run.size_bytes,
        "dump_entries": run.dump_entries,
        "reported_at": _iso(run.reported_at),
    }


def backups(user, key: str, server: Server, *, kind: str | None, page: int) -> dict:
    """The reported runs, newest first, ``BACKUPS_PAGE`` a page, and each kind's newest run and newest good one.
    ``kind="dump"`` lists the nightly and pre-deploy runs. Nothing says where a run's file is kept, for how long, or
    whether a person started it."""
    rows = BackupRun.objects.for_user(user, key).filter(server=server)
    newest = list(rows.order_by("kind", "ok", "-stamp").distinct("kind", "ok"))
    latest = {}
    for name in BackupRun.Kind.values:
        runs = [run for run in newest if run.kind == name]
        last = max(runs, key=lambda run: run.stamp, default=None)
        good = next((run for run in runs if run.ok), None)
        latest[name] = {"run": _run(last) if last else None, "last_ok": _run(good) if good else None}
    if kind:
        rows = rows.filter(kind__in=DUMP_KINDS if kind == "dump" else [kind])
    total = rows.count()
    pages = max(1, -(-total // BACKUPS_PAGE))
    page = min(page, pages)
    found = rows.order_by("-stamp", "kind")[(page - 1) * BACKUPS_PAGE : page * BACKUPS_PAGE]
    return {
        "latest": latest,
        "retention_days": None,
        "results": [{**_run(run), "on_server": None, "offsite": None, "trigger": None} for run in found],
        "page": page,
        "pages": pages,
        "count": total,
        "page_size": BACKUPS_PAGE,
    }


# --- metric series ---------------------------------------------------------------------------------------------------


def _number(value) -> float | None:
    return None if value is None else round(float(value), 3)


def _floor(at: datetime, step: timedelta) -> datetime:
    return at - (at - _GRID_ORIGIN) % step


def _buckets(user, key: str, server: Server, range_name: str, start: datetime, end: datetime) -> dict:
    """``{bucket start: {column: value}}``: 24 h averages the reports of each 5 minutes in the database; 7 days reads
    the hourly rollups' means."""
    if range_name == "7d":
        rows = MetricHour.objects.for_user(user, key).filter(server=server, hour__gte=start, hour__lt=end)
        return {
            hour: {column: (stats.get(column) or [None, None, None])[1] for column in METRIC_COLUMNS}
            for hour, stats in rows.values_list("hour", "stats")
        }
    step = METRIC_RANGES[range_name][1]
    bucket = Func(Value(step), F("sampled_at"), Value(_GRID_ORIGIN), function="date_bin", output_field=DateTimeField())
    rows = (
        ReportSample.objects.for_user(user, key)
        .filter(server=server, sampled_at__gte=start, sampled_at__lt=end)
        .values(bucket=bucket)
        .annotate(**{f"avg_{column}": Avg(column) for column in METRIC_COLUMNS})
    )
    return {row["bucket"]: {column: row[f"avg_{column}"] for column in METRIC_COLUMNS} for row in rows}


def _response_times(user, key: str, server: Server, range_name: str, start: datetime, end: datetime) -> dict:
    """``{bucket start: mean ms}`` of the answered API probes (probe samples are kept 30 days)."""
    step = METRIC_RANGES[range_name][1]
    bucket = Func(Value(step), F("at"), Value(_GRID_ORIGIN), function="date_bin", output_field=DateTimeField())
    rows = ProbeSample.objects.for_user(user, key).filter(server=server, api_ok=True, at__gte=start, at__lt=end)
    return dict(rows.values(bucket=bucket).annotate(ms=Avg("api_ms")).values_list("bucket", "ms"))


def metrics(user, key: str, server: Server, range_name: str, now: datetime) -> dict:
    """Aligned series on a fixed grid ending with the bucket that holds ``now``; a bucket without data is null."""
    span, step = METRIC_RANGES[range_name]
    end = _floor(now, step) + step
    start = end - span
    found = _buckets(user, key, server, range_name, start, end)
    answered = _response_times(user, key, server, range_name, start, end)
    at = [start + step * i for i in range(span // step)]
    names = [name for name in METRIC_COLUMNS if name not in ("mem_used", "mem_total")]
    series: dict[str, list] = {name: [] for name in [*names, "mem_used", "mem_pct"]}
    for moment in at:
        row = found.get(moment, {})
        for name in [*names, "mem_used"]:
            series[name].append(_number(row.get(name)))
        used, total = row.get("mem_used"), row.get("mem_total")
        series["mem_pct"].append(_number(100 * used / total) if used is not None and total else None)
    series["response_ms"] = [_number(answered.get(moment)) for moment in at]
    return {
        "range": range_name,
        "bucket_seconds": int(step.total_seconds()),
        "at": [moment.isoformat() for moment in at],
        "series": series,
    }


# --- the alert log ---------------------------------------------------------------------------------------------------


def alerts(user, server: Server, *, page: int, now: datetime) -> dict:
    """The server's alerts, newest first, as the alerts page shows them to this reader: codes, never the text."""
    visible = notifications.visible_alerts(user, notifications.reader_key(user))
    rows = visible.filter(subject_type=Subject.SERVER, subject_id=server.pk)
    total = rows.count()
    pages = max(1, -(-total // ALERTS_PAGE))
    page = min(page, pages)
    results = []
    for alert in rows.order_by("-opened_at", "id")[(page - 1) * ALERTS_PAGE : page * ALERTS_PAGE]:
        state = "resolved" if alert.resolved_at else "acknowledged" if alert.acknowledged_at else "open"
        results.append(
            {
                "id": str(alert.pk),
                "kind": alert.kind,
                "severity": alert.severity,
                "state": state,
                "opened_at": _iso(alert.opened_at),
                "resolved_at": _iso(alert.resolved_at),
                "duration_s": int(((alert.resolved_at or now) - alert.opened_at).total_seconds()),
            }
        )
    return {"results": results, "page": page, "pages": pages, "count": total, "page_size": ALERTS_PAGE}
