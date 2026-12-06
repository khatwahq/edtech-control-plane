"""The probe cycle and the alerts it raises (design/observability.md §2.1, §6; PR O1).

Every minute (``tasks.probe_cycle``):

1. The probe targets: servers that are ``ready`` or in ``maintenance`` and not archived. A target needs an IP address
   on the server and a domain on its client; without one the server's health is ``unknown`` with the reason in
   ``target_error``, and nothing is sent.
2. The three probes of each target run in a small thread pool (network only; no database in the threads). The TLS
   certificate is read in the same pass when the last reading is a day old or missing.
3. For each server, in its own transaction: the streaks, a ``ProbeSample``, the day's uptime, the down rule and its
   ``Outage``, the state, then the alerts. One server's failure is logged and does not stop the others.

Rules (design/observability.md §6.1):

- **down**, critical: a probe failed 3 times in a row; it clears when every probe has answered twice in a row.
- **TLS expiry**: under 14 days warning, under 3 days critical. **TLS names**: a name of the four missing, warning.
- **renewal**: the provider renewal date 14 days away or less warning, 3 days or less (or passed) critical.
- **maintenance excess**: more than 48 h of maintenance in 7 days, warning (never muted).

Muting: while a server is in ``maintenance`` the down, TLS and renewal alerts are not opened or raised; conditions are
still recorded. When maintenance ends, the next cycle opens whatever is still true. Resolving is never muted.
Features, image-digest and backup alerts (later PRs) are never muted.

Lock order (DEVELOPMENT.md): the ``ServerHealth`` row, then ``Outage`` and ``UptimeDay`` rows, then the alert rows
(step 2d). The ``Server`` row is read, not locked.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.utils import timezone

from audit import services as audit
from fleet.models import Server
from fleet.services import maintenance_hours, open_window
from notifications import services as alerts
from notifications.models import RANK, Alert, Severity, Subject

from . import probes
from .models import Outage, ProbeSample, ServerHealth, State, UptimeDay

logger = logging.getLogger(__name__)

DOWN_AFTER = 3  # failures in a row of one probe
UP_AFTER = 2  # answers in a row of every probe, to clear
TLS_EVERY = timedelta(hours=24)
TLS_WARNING_DAYS, TLS_CRITICAL_DAYS = 14, 3
RENEWAL_WARNING_DAYS, RENEWAL_CRITICAL_DAYS = 14, 3
MAINTENANCE_EXCESS_HOURS = 48
SAMPLES_KEPT = timedelta(days=30)
POOL = 32
CYCLE_BUDGET = timedelta(seconds=45)  # every probe ends within 10 s; this bounds a cycle however many servers
TLS_JOB = "tls"
CYCLE_LOCK = 734_001  # pg advisory lock: one probe cycle at a time
PROBED = (Server.Status.READY, Server.Status.MAINTENANCE)
WATCHED = (Server.Status.PROVISIONED, Server.Status.READY, Server.Status.MAINTENANCE)  # renewal dates

DOWN, TLS_EXPIRY, TLS_NAMES, RENEWAL, MAINTENANCE_EXCESS = (
    "health.down",
    "tls.expiry",
    "tls.names",
    "renewal.due",
    "maintenance.excess",
)
MUTED_IN_MAINTENANCE = frozenset({DOWN, TLS_EXPIRY, TLS_NAMES, RENEWAL})
LABELS = {probes.API: "the API health check", probes.SITE: "the website", probes.DASHBOARD: "the dashboard"}


@dataclass
class Target:
    server_id: object
    address: str
    domain: str
    error: str = ""


@dataclass
class Outcome:
    results: dict
    tls: probes.TlsResult | None = None


def dedupe(kind: str, server_id) -> str:
    return alerts.default_dedupe(kind, Subject.SERVER, server_id)


# --- targets and the network part (threads) ----------------------------------------------------------------------


def targets() -> list[Target]:
    # guard: unscoped-ok: system read of every server the probe watches
    rows = Server.objects.filter(status__in=PROBED, archived_at__isnull=True).values_list(
        "pk", "address", "client__domain", "client_id"
    )
    found = []
    for pk, address, domain, client_id in rows:
        error = ""
        if client_id is None:
            error = "no_client"
        else:
            try:
                probes.target(address, domain or "")
            except probes.TargetError as exc:
                error = exc.code
        found.append(Target(pk, address, domain or "", error))
    return found


def _probe_all(probed: list, tls_due: set) -> tuple[dict, set]:
    """Every probe of every server, in parallel, within CYCLE_BUDGET. Each probe ends by itself within its 10 s
    (probes' watchdog); the budget is a second wall so one slow target, or a long queue, never holds the cycle and with
    it every other server's alerts. A probe still running at the budget counts as ``timeout``; a server none of whose
    probes started is skipped this cycle (its state and streaks untouched) and logged."""
    jobs: dict = {}
    pool = ThreadPoolExecutor(max_workers=min(POOL, 4 * len(probed)))
    try:
        for target in probed:
            for kind in probes.KINDS:
                jobs[(target.server_id, kind)] = pool.submit(probes.probe, target.address, target.domain, kind)
            if target.server_id in tls_due:
                jobs[(target.server_id, TLS_JOB)] = pool.submit(probes.tls_info, target.address, target.domain)
        wait(jobs.values(), timeout=CYCLE_BUDGET.total_seconds())
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    outcomes, skipped = {}, set()
    for target in probed:
        results, started = {}, False
        for kind in probes.KINDS:
            future = jobs[(target.server_id, kind)]
            if future.done() and not future.cancelled():
                results[kind], started = future.result(), True
            elif future.cancelled():
                results[kind] = None
            else:
                results[kind], started = probes.Result(False, error=probes.TIMEOUT), True
        if not started or None in results.values():
            skipped.add(target.server_id)
            continue
        tls_future = jobs.get((target.server_id, TLS_JOB))
        tls = (
            tls_future.result() if tls_future is not None and tls_future.done() and not tls_future.cancelled() else None
        )
        outcomes[target.server_id] = Outcome(results, tls)
    return outcomes, skipped


def run_cycle(now: datetime | None = None) -> int:
    """One probe cycle. Returns how many servers were probed; 0 when another cycle holds the lock."""
    # guard: unscoped-ok: an advisory lock, no rows read
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [CYCLE_LOCK])
        if not cursor.fetchone()[0]:
            logger.warning("a probe cycle is still running; this one is skipped")
            return 0
    try:
        return _cycle(now or timezone.now())
    finally:
        # guard: unscoped-ok: an advisory lock, no rows read
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [CYCLE_LOCK])


def _cycle(now: datetime) -> int:
    found = targets()
    probed = [target for target in found if not target.error]
    ids = [target.server_id for target in probed]
    # guard: unscoped-ok: system read of the TLS readings of the servers just listed
    readings = ServerHealth.objects.filter(server_id__in=ids).values_list("server_id", "tls_checked_at")
    checked = dict(readings)
    outcomes, skipped = {}, set()
    if probed:
        due = {pk for pk in ids if checked.get(pk) is None or now - checked[pk] >= TLS_EVERY}
        outcomes, skipped = _probe_all(probed, due)
    if skipped:
        logger.warning("the probe cycle ran out of time before %d server(s); they are probed next cycle", len(skipped))
    for target in found:
        if target.server_id in skipped:
            continue
        try:
            # every alert of this server is opened or resolved in one transaction: their audit events are appended
            # at the end, so the audit head stays the last lock (DEVELOPMENT.md, 'Lock order')
            with transaction.atomic(), audit.batch():
                _record(target, outcomes.get(target.server_id), now)
        except Exception:
            logger.exception("the probe cycle failed for server %s; the next cycle tries again", target.server_id)
    _sweep_others({target.server_id for target in found}, now)
    return len(probed)


# --- one server: streaks, sample, uptime, down rule, state, alerts ------------------------------------------------


def _health(server_id) -> ServerHealth:
    try:
        with transaction.atomic():
            ServerHealth.objects.get_or_create(server_id=server_id)  # guard: unscoped-ok: system write
    except IntegrityError:
        pass  # created meanwhile
    # guard: unscoped-ok: the one health row of a server, locked first (lock order)
    return ServerHealth.objects.select_for_update().get(server_id=server_id)


def _record(target: Target, outcome: Outcome | None, now: datetime) -> None:
    health = _health(target.server_id)
    server = Server.objects.select_related("client").get(pk=target.server_id)  # guard: unscoped-ok: system read
    health.target_error = target.error
    if outcome is not None:
        _streaks(health, outcome.results, now)
        _sample(target.server_id, outcome.results, now)
        _uptime(target.server_id, all(result.ok for result in outcome.results.values()), now)
        if outcome.tls is not None:
            _tls(health, outcome.tls, now)
        health.last_probe_at = now
    else:  # no target: nothing is known about the server from outside
        _reset_streaks(health)
    _down_rule(health, server, now)
    _state(health, server, now)
    health.save()
    _alerts(health, server, now)


def _streaks(health: ServerHealth, results: dict, now: datetime) -> None:
    for kind, result in results.items():
        if result.ok:
            setattr(health, f"{kind}_ok", getattr(health, f"{kind}_ok") + 1)
            setattr(health, f"{kind}_fail", 0)
            setattr(health, f"{kind}_since", None)
            setattr(health, f"{kind}_error", "")
        else:
            setattr(health, f"{kind}_fail", getattr(health, f"{kind}_fail") + 1)
            setattr(health, f"{kind}_ok", 0)
            if getattr(health, f"{kind}_since") is None:
                setattr(health, f"{kind}_since", now)
            setattr(health, f"{kind}_error", result.error)


def _reset_streaks(health: ServerHealth) -> None:
    for kind in probes.KINDS:
        setattr(health, f"{kind}_fail", 0)
        setattr(health, f"{kind}_ok", 0)
        setattr(health, f"{kind}_since", None)
        setattr(health, f"{kind}_error", "")


def _sample(server_id, results: dict, now: datetime) -> None:
    values = {}
    for kind, result in results.items():
        values.update(
            {
                f"{kind}_ok": result.ok,
                f"{kind}_status": result.status,
                f"{kind}_ms": result.ms,
                f"{kind}_error": result.error,
            }
        )
    ProbeSample.objects.create(server_id=server_id, at=now, **values)  # guard: unscoped-ok: system write


def _uptime(server_id, up: bool, now: datetime) -> None:
    day = now.date()
    try:
        with transaction.atomic():
            UptimeDay.objects.get_or_create(server_id=server_id, day=day)  # guard: unscoped-ok: system write
    except IntegrityError:
        pass
    # guard: unscoped-ok: system write to the day's counter of this server
    UptimeDay.objects.filter(server_id=server_id, day=day).update(probed=F("probed") + 1, up=F("up") + (1 if up else 0))


def _tls(health: ServerHealth, result: probes.TlsResult, now: datetime) -> None:
    health.tls_checked_at = now
    health.tls_error = result.error
    if result.ok:
        health.tls_not_after = result.not_after
        health.tls_missing = list(result.missing)


def _failing(health: ServerHealth) -> list[str]:
    return [kind for kind in probes.KINDS if getattr(health, f"{kind}_fail") >= DOWN_AFTER]


def _down_rule(health: ServerHealth, server: Server, now: datetime) -> None:
    if health.target_error:
        if health.down:
            _end_outage(server.pk, now)
        health.down = False
        return
    failing = _failing(health)
    if not health.down and failing:
        health.down = True
        first = min(failing, key=lambda kind: getattr(health, f"{kind}_since"))
        # guard: unscoped-ok: system write
        Outage.objects.create(server=server, started_at=getattr(health, f"{first}_since"), probe=first)
    elif health.down and all(getattr(health, f"{kind}_ok") >= UP_AFTER for kind in probes.KINDS):
        health.down = False
        _end_outage(server.pk, now)


def _end_outage(server_id, now: datetime) -> None:
    # guard: unscoped-ok: system write to the open outage of the server whose health row is locked
    Outage.objects.filter(server_id=server_id, ended_at__isnull=True).update(ended_at=now)


def _state(health: ServerHealth, server: Server, now: datetime) -> None:
    if server.status == Server.Status.MAINTENANCE:
        state = State.MAINTENANCE
    elif health.target_error or health.last_probe_at is None:
        state = State.UNKNOWN
    elif health.down:
        state = State.DOWN
    else:
        state = State.OK
    if state != health.state or health.since is None:
        health.state, health.since = state, now


# --- alerts ----------------------------------------------------------------------------------------------------------


def _label(server: Server) -> str:
    client = server.client.name if server.client_id else "no client"
    return f"{server.label} ({client})"


def _open(kind: str, severity: str, server: Server, text: str, muted: bool) -> None:
    """Opens or raises the alert unless it is muted or already open at this severity or higher (so a steady condition
    does not write every minute)."""
    if muted and kind in MUTED_IN_MAINTENANCE:
        return
    key = dedupe(kind, server.pk)
    # guard: unscoped-ok: system read of one open alert
    current = Alert.objects.filter(dedupe=key, resolved_at__isnull=True).values_list("severity", flat=True).first()
    if current is not None and RANK[current] >= RANK[severity]:
        return
    alerts.open_alert(kind, severity, subject_type=Subject.SERVER, subject_id=server.pk, text=text)


def _clear(kind: str, server_id) -> None:
    alerts.resolve_alert(dedupe(kind, server_id))


def _alerts(health: ServerHealth, server: Server, now: datetime) -> None:
    # muted only inside a window that has not run out: if the expiry sweep fails, muting still ends at the planned end
    window = open_window(server) if server.status == Server.Status.MAINTENANCE else None
    muted = window is not None and window.planned_end > now
    if health.down:
        failing = _failing(health) or [kind for kind in probes.KINDS if getattr(health, f"{kind}_fail")]
        first = min(failing, key=lambda kind: getattr(health, f"{kind}_since") or now) if failing else probes.API
        since = getattr(health, f"{first}_since") or now
        error = getattr(health, f"{first}_error") or "unknown"
        text = (
            f"Server {_label(server)} is down: {LABELS[first]} has failed {getattr(health, f'{first}_fail')} checks "
            f"in a row since {since:%Y-%m-%d %H:%M} UTC ({error})."
        )
        _open(DOWN, Severity.CRITICAL, server, text, muted)
    else:
        _clear(DOWN, server.pk)
    _tls_alerts(health, server, now, muted)
    _renewal_alert(server, now, muted)
    _excess_alert(server, now)


def _tls_alerts(health: ServerHealth, server: Server, now: datetime, muted: bool) -> None:
    if health.target_error:
        _clear(TLS_EXPIRY, server.pk)
        _clear(TLS_NAMES, server.pk)
        return
    if health.tls_not_after is not None:
        days = (health.tls_not_after - now).total_seconds() / 86400
        if days < TLS_WARNING_DAYS:
            severity = Severity.CRITICAL if days < TLS_CRITICAL_DAYS else Severity.WARNING
            when = "has expired" if days <= 0 else f"expires in {max(0, int(days))} days"
            text = f"The TLS certificate of server {_label(server)} {when} ({health.tls_not_after:%Y-%m-%d})."
            _open(TLS_EXPIRY, severity, server, text, muted)
        else:
            _clear(TLS_EXPIRY, server.pk)
    if health.tls_checked_at is not None and not health.tls_error:
        if health.tls_missing:
            names = ", ".join(health.tls_missing)
            text = f"The TLS certificate of server {_label(server)} does not cover: {names}."
            _open(TLS_NAMES, Severity.WARNING, server, text, muted)
        else:
            _clear(TLS_NAMES, server.pk)


def _renewal_alert(server: Server, now: datetime, muted: bool) -> None:
    if server.renewal_date is None or server.status not in WATCHED or server.archived_at is not None:
        _clear(RENEWAL, server.pk)
        return
    days = (server.renewal_date - timezone.localdate(now)).days
    if days > RENEWAL_WARNING_DAYS:
        _clear(RENEWAL, server.pk)
        return
    severity = Severity.CRITICAL if days <= RENEWAL_CRITICAL_DAYS else Severity.WARNING
    when = "has passed: record the new date" if days < 0 else ("is today" if days == 0 else f"is in {days} days")
    text = f"The provider renewal of server {_label(server)} {when} ({server.renewal_date:%Y-%m-%d})."
    _open(RENEWAL, severity, server, text, muted)


def _excess_alert(server: Server, now: datetime) -> None:
    hours = maintenance_hours(server.pk, now)
    if hours > MAINTENANCE_EXCESS_HOURS:
        text = f"Server {_label(server)} has been in maintenance {int(hours)} hours in the last 7 days (alerts muted)."
        _open(MAINTENANCE_EXCESS, Severity.WARNING, server, text, muted=False)
    else:
        _clear(MAINTENANCE_EXCESS, server.pk)


def _sweep_others(probed_ids: set, now: datetime) -> None:
    """Servers the probe does not watch: renewal alerts for provisioned servers; every alert of this module closed
    for a server that left (archived, decommissioned, back to an earlier status)."""
    # guard: unscoped-ok: system sweep over servers outside the probe set
    others = Server.objects.select_related("client").exclude(pk__in=probed_ids)
    kinds = [DOWN, TLS_EXPIRY, TLS_NAMES, RENEWAL]
    # guard: unscoped-ok: system read: the servers that have an open alert of this module
    open_alerts = Alert.objects.filter(resolved_at__isnull=True, subject_type=Subject.SERVER, kind__in=kinds)
    with_alerts = set(open_alerts.values_list("subject_id", flat=True))
    for server in others.filter(pk__in=with_alerts) | others.filter(
        status=Server.Status.PROVISIONED, renewal_date__isnull=False, archived_at__isnull=True
    ):
        try:
            with transaction.atomic(), audit.batch():
                health = _health(server.pk)
                if health.down:
                    _end_outage(server.pk, now)
                    health.down = False
                if health.state != State.UNKNOWN:
                    health.state, health.since = State.UNKNOWN, now
                health.save()
                for kind in (DOWN, TLS_EXPIRY, TLS_NAMES):
                    _clear(kind, server.pk)
                _renewal_alert(server, now, muted=False)
        except Exception:
            logger.exception("the alert sweep failed for server %s", server.pk)


def prune(now: datetime | None = None, batch: int = 10_000) -> int:
    """Daily: probe samples older than 30 days, in batches. Returns how many were deleted."""
    cutoff = (now or timezone.now()) - SAMPLES_KEPT
    deleted = 0
    while True:
        # guard: unscoped-ok: system retention sweep
        ids = list(ProbeSample.objects.filter(at__lt=cutoff).values_list("pk", flat=True)[:batch])
        if not ids:
            return deleted
        deleted += ProbeSample.objects.filter(pk__in=ids).delete()[0]  # guard: unscoped-ok: system retention sweep
