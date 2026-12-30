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
- **agent silent** (O2): no live report for 5 minutes makes the state ``silent``; 15 minutes warning, 60 minutes
  critical. Counted from the last live report, or from the issue of the oldest live token if it is newer; a server
  with no live token expects no report. Not opened while the probe's down alert holds (the server is dead, not just
  its agent), and muted in maintenance.

Each cycle also ends tokens that need it (a rotation unconfirmed for 7 days, a server out of service), closes the
"wrong source" alert after an hour without one, and the "guessing" alert after an hour under its limit.

Muting: while a server is in ``maintenance`` the down, TLS and renewal alerts are not opened or raised; conditions are
still recorded. When maintenance ends, the next cycle opens whatever is still true. Resolving is never muted. During a
deployment's window (``Deployment.mute_until``: from the run's start until 5 minutes after its result; PR 3f,
WORKFLOWS.md §2.4 step 3) the down alert alone is muted the same way: a deploy's 15-25 s of downtime is expected.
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
from deployments.models import Deployment
from fleet.models import IN_SERVICE, Server
from fleet.services import maintenance_hours, open_window
from notifications import services as alerts
from notifications.models import RANK, Alert, Severity, Subject

from . import probes, rules
from .models import (
    NUMBER_COLUMNS,
    MetricDay,
    MetricHour,
    Outage,
    ProbeSample,
    ReportSample,
    ReportToken,
    ServerHealth,
    State,
    UptimeDay,
)

logger = logging.getLogger(__name__)

DOWN_AFTER = 3  # failures in a row of one probe
UP_AFTER = 2  # answers in a row of every probe, to clear
TLS_EVERY = timedelta(hours=24)
TLS_WARNING_DAYS, TLS_CRITICAL_DAYS = 14, 3
RENEWAL_WARNING_DAYS, RENEWAL_CRITICAL_DAYS = 14, 3
MAINTENANCE_EXCESS_HOURS = 48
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
SILENT = "agent.silent"
ROTATION, WRONG_SOURCE, GUESSING = "token.rotation", "report.source", "ingest.guessing"
NO_TARGET = "probe.no_target"
SCREENS_OFF = "features.screens_off"  # opened and closed by the reports (monitoring.screens)
# every alert of this module about one server: closed by the sweep when the server leaves service. Not the
# rotation and wrong-source alerts: their own sweeps (_sweep_tokens, _sweep_ingest_alerts) open and end them.
SERVER_KINDS = (
    DOWN,
    TLS_EXPIRY,
    TLS_NAMES,
    RENEWAL,
    MAINTENANCE_EXCESS,
    SILENT,
    NO_TARGET,
    "agent.refused",
    "agent.ignored",
    "agent.reset",
    "clock.skew",
    SCREENS_OFF,
    *rules.KINDS,
)
# of those, the ones the probe cycle itself opens; the rest come from the agent's reports
PROBE_KINDS = (DOWN, TLS_EXPIRY, TLS_NAMES, MAINTENANCE_EXCESS, SILENT, NO_TARGET)
TARGET_ERRORS = {
    "no_client": "it has no client",
    "no_ip": "its address is not an IP address",
    "no_domain": "its client has no domain",
    "not_public": "its address is not a public IP address",
}
GUESS_LIMIT = 100
# O3: and every rule on report data except a failed backup (rules.MUTED_KINDS; §6.2)
MUTED_IN_MAINTENANCE = frozenset({DOWN, TLS_EXPIRY, TLS_NAMES, RENEWAL, SILENT}) | rules.MUTED_KINDS
SILENT_STATE, SILENT_WARNING, SILENT_CRITICAL = timedelta(minutes=5), timedelta(minutes=15), timedelta(minutes=60)
ROTATION_WARNING, ROTATION_LIMIT = timedelta(hours=24), timedelta(days=7)
WRONG_SOURCE_QUIET = timedelta(hours=1)
ROLLUP_CATCH_UP = timedelta(hours=48)  # the furthest back an hourly rollup goes after the worker was off
REVOKED_HASH_KEPT = timedelta(days=365)
BLANK_HASH = "0" * 64  # passes the column's 64-hex check; no secret is known to hash to it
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
        # The queue starts one place further each minute, so when the budget runs out it is not always the same
        # servers at the end that are skipped or timed out (PR #30 note 1).
        offset = int(now.timestamp() // 60) % len(probed)
        outcomes, skipped = _probe_all(probed[offset:] + probed[:offset], due)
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
    try:
        _sweep_others({target.server_id for target in found}, now)  # isolated like the others (PR #31 note 9)
    except Exception:
        logger.exception("the sweep of servers outside the probe set failed")
    for sweep in (_sweep_tokens, _sweep_ingest_alerts):
        try:
            sweep(now)
        except Exception:
            logger.exception("the %s sweep failed", sweep.__name__)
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
    _no_target(server, target.error)
    _down_rule(health, server, now)
    silent_for = _silent_for(health, server.pk, now)
    _state(health, server, now, silent=silent_for is not None and silent_for >= SILENT_STATE)
    health.save()
    _alerts(health, server, now)
    _silent_alert(health, server, silent_for, now)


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


def _state(health: ServerHealth, server: Server, now: datetime, *, silent: bool = False) -> None:
    if server.status == Server.Status.MAINTENANCE:
        state = State.MAINTENANCE
    elif health.target_error or health.last_probe_at is None:
        state = State.UNKNOWN
    elif health.down:
        state = State.DOWN
    elif silent:
        state = State.SILENT  # it answers from outside, but its agent has not reported for 5 minutes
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


def _no_target(server: Server, error: str) -> None:
    """A ready server the probe cannot watch is a warning, not a silence (PR #30 note 3)."""
    if error and server.status == Server.Status.READY:
        reason = TARGET_ERRORS.get(error, error)
        text = f"Server {_label(server)} is not probed from outside: {reason}. A down server would go unnoticed."
        _open(NO_TARGET, Severity.WARNING, server, text, muted=False)
    else:
        _clear(NO_TARGET, server.pk)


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
        _open(DOWN, Severity.CRITICAL, server, text, muted or deploying(server.pk, now))
    else:
        _clear(DOWN, server.pk)
    _tls_alerts(health, server, now, muted)
    _renewal_alert(server, now, muted)
    _excess_alert(server, now)


def deploying(server_id, now: datetime) -> bool:
    """True inside a deployment's mute window for this server (PR 3f)."""
    # guard: unscoped-ok: a system read of the server's deployment windows, for the probe cycle
    return Deployment.objects.filter(server_id=server_id, mute_until__gt=now, started_at__isnull=False).exists()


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
    for a server that left (archived, decommissioned, back to an earlier status). A ``provisioned`` server with a live
    report token is not one that left: the alerts and rule state its reports produced are kept (decision 54), or each
    cycle would close what the next report opens again; only the probe's own alerts are closed."""
    from . import tokens  # local, as in _sweep_tokens

    # guard: unscoped-ok: system sweep over servers outside the probe set
    others = Server.objects.select_related("client").exclude(pk__in=probed_ids)
    kinds = list(SERVER_KINDS)
    # guard: unscoped-ok: system read: the servers that have an open alert of this module
    open_alerts = Alert.objects.filter(resolved_at__isnull=True, subject_type=Subject.SERVER, kind__in=kinds)
    with_alerts = set(open_alerts.values_list("subject_id", flat=True))
    for server in others.filter(pk__in=with_alerts) | others.filter(
        status=Server.Status.PROVISIONED, renewal_date__isnull=False, archived_at__isnull=True
    ):
        try:
            with transaction.atomic(), audit.batch():
                health = _health(server.pk)
                # The status read again under the health lock (PR #32 note 2): a server made ready (or put in
                # maintenance) since the list above is in the probe set now, and its alerts are the next cycle's.
                # guard: unscoped-ok: the server whose health row is locked
                current = Server.objects.select_related("client").get(pk=server.pk)
                if current.status in PROBED and current.archived_at is None:
                    continue
                if health.down:
                    _end_outage(current.pk, now)
                    health.down = False
                if health.state != State.UNKNOWN:
                    health.state, health.since = State.UNKNOWN, now
                # The rule state goes with the alerts (PR #32 note 7): a server back after weeks starts every rule
                # afresh, so its first report cannot open critical on a level it held before it left.
                reporting = (
                    current.status == Server.Status.PROVISIONED
                    and current.archived_at is None
                    and bool(tokens.live_tokens(current.pk))
                )
                if not reporting:
                    health.rules = {}
                health.save()
                for kind in PROBE_KINDS if reporting else SERVER_KINDS:
                    if kind != RENEWAL:
                        _clear(kind, current.pk)  # maintenance.excess and the report rules too (PR #30 note 4)
                _renewal_alert(current, now, muted=False)
        except Exception:
            logger.exception("the alert sweep failed for server %s", server.pk)


def prune(now: datetime | None = None, batch: int = 10_000) -> int:
    """Daily cleanup, in batches: a year after a report token was revoked, its secret hash is blanked. Returns how many
    tokens were blanked.

    No row is deleted (owner's rule, 24 Dec): a token's deletion would cascade to its ``ReportStream`` rows, which are
    agent-report data, and probe and report samples, route statistics, hourly metrics and backup runs are kept too. A
    retention for any of them needs the Supervisor's OK first."""
    now = now or timezone.now()
    blanked = 0
    while True:
        # guard: unscoped-ok: system retention sweep
        old = ReportToken.objects.filter(revoked_at__lt=now - REVOKED_HASH_KEPT).exclude(secret_sha256=BLANK_HASH)
        ids = list(old.values_list("pk", flat=True)[:batch])
        if not ids:
            return blanked
        rows = ReportToken.objects.filter(pk__in=ids)  # guard: unscoped-ok: system retention sweep
        blanked += rows.update(secret_sha256=BLANK_HASH, updated_at=now)


# --- the agent's silence and the token sweeps (O2) ----------------------------------------------------------------


def _silent_for(health: ServerHealth, server_id, now: datetime) -> timedelta | None:
    """How long the agent has been silent, or None when no report is expected (no live token)."""
    # guard: unscoped-ok: system read of the server's live tokens
    issued = ReportToken.objects.filter(server_id=server_id, revoked_at__isnull=True).values_list(
        "created_at", flat=True
    )
    oldest = min(issued, default=None)
    if oldest is None:
        return None
    since = max(oldest, health.last_report_at) if health.last_report_at else oldest
    return now - since


def _silent_alert(health: ServerHealth, server: Server, silent_for: timedelta | None, now: datetime) -> None:
    window = open_window(server) if server.status == Server.Status.MAINTENANCE else None
    muted = window is not None and window.planned_end > now
    if silent_for is None or silent_for < SILENT_WARNING or health.down:
        _clear(SILENT, server.pk)  # nothing expected, recent enough, or dead: the down alert speaks instead
        return
    severity = Severity.CRITICAL if silent_for >= SILENT_CRITICAL else Severity.WARNING
    minutes = int(silent_for.total_seconds() // 60)
    text = f"The agent of server {_label(server)} has sent no report for {minutes} minutes; the server still answers."
    _open(SILENT, severity, server, text, muted)


def _sweep_tokens(now: datetime) -> None:
    """Rotations unconfirmed for 24 h (warning) or 7 days (the new token revoked, warning); every live token of a
    server out of service (archived, decommissioned, back before ``provisioned``) revoked."""
    from . import tokens  # tokens imports nothing of this module; local to keep the import order simple

    # guard: unscoped-ok: system sweep over pending rotations
    pending = ReportToken.objects.select_related("server", "server__client").filter(
        revoked_at__isnull=True, replaces__isnull=False, created_at__lte=now - ROTATION_WARNING
    )
    for token in pending:
        try:
            with transaction.atomic(), audit.batch():
                # guard: unscoped-ok: the pending token, locked
                rows = ReportToken.objects.select_for_update(no_key=True).filter(pk=token.pk)
                locked = list(rows.filter(revoked_at__isnull=True))
                if not locked or locked[0].replaces_id is None:
                    continue
                if now - token.created_at >= ROTATION_LIMIT:
                    tokens.end_by_system(token.server_id, locked, ReportToken.End.UNCONFIRMED)
                    _clear(ROTATION, token.server_id)  # the 24-hour warning gives way to a new one that says so
                    text = (
                        f"The new report token of server {_label(token.server)} sent no report within 7 days and was "
                        "revoked; the old token keeps working. Rotate again and check the delivery."
                    )
                else:
                    text = (
                        f"The new report token of server {_label(token.server)} has sent no report for 24 hours: the "
                        "delivery may have failed (the old token keeps working)."
                    )
                _open(ROTATION, Severity.WARNING, token.server, text, muted=False)
        except Exception:
            logger.exception("the token sweep failed for token %s", token.pk)
    # guard: unscoped-ok: system sweep over the live tokens of servers out of service
    stray = ReportToken.objects.filter(revoked_at__isnull=True).exclude(
        server__status__in=tokens.REPORTING, server__archived_at__isnull=True
    )
    for server_id in set(stray.values_list("server_id", flat=True)):
        try:
            with transaction.atomic(), audit.batch():
                tokens.end_by_system(server_id, tokens.live_tokens(server_id, lock=True), ReportToken.End.RETIRED)
        except Exception:
            logger.exception("retiring the report tokens of server %s failed", server_id)


def _sweep_ingest_alerts(now: datetime) -> None:
    from django.core.cache import cache

    # guard: unscoped-ok: system read of the servers whose last wrong-source report is an hour old
    quiet = ServerHealth.objects.filter(wrong_source_at__lte=now - WRONG_SOURCE_QUIET).values_list(
        "server_id", flat=True
    )
    for server_id in list(quiet):
        try:
            with transaction.atomic(), audit.batch():
                # The UPDATE takes the row lock itself and re-checks the age: a wrong-source report that committed
                # after the read above (or holds the row while this waits) moves wrong_source_at forward, and then
                # nothing is updated and the alert stays open (PR #31 notes 7 and 8).
                # guard: unscoped-ok: the health row, updated only if still quiet
                row = ServerHealth.objects.filter(server_id=server_id, wrong_source_at__lte=now - WRONG_SOURCE_QUIET)
                if row.update(wrong_source_at=None):
                    _clear(WRONG_SOURCE, server_id)
        except Exception:
            logger.exception("closing the wrong-source alert of server %s failed", server_id)
    hour = int(now.timestamp() // 3600)
    recent = [cache.get(f"ingest:fail:total:{h}") or 0 for h in (hour, hour - 1)]
    if max(recent) < GUESS_LIMIT:
        alerts.resolve_alert(alerts.default_dedupe(GUESSING, Subject.PANEL, None))


# --- rollups (hourly, nightly) -------------------------------------------------------------------------------------


def rollup(now: datetime | None = None, hours: int = 3) -> int:
    """Hourly: ``MetricHour`` for the last ``hours`` hours (the current one included), rebuilt from the samples so a
    late report still counts, and further back to the last hour written when the task did not run for a while (at most
    the 48 h the samples are kept; PR #31 note 3); then ``MetricDay`` for every day touched. Returns the hour rows
    written."""
    from django.db.models import Avg, Count, Max, Min
    from django.db.models.functions import TruncHour

    now = now or timezone.now()
    start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=hours - 1)
    # guard: unscoped-ok: system read of the newest hour summarised
    last = MetricHour.objects.order_by("-hour").values_list("hour", flat=True).first()
    if last is not None and last < start:
        start = max(last, now.replace(minute=0, second=0, microsecond=0) - ROLLUP_CATCH_UP)
    aggregates = {"n": Count("id")}
    for column in NUMBER_COLUMNS:
        aggregates |= {f"{column}__min": Min(column), f"{column}__avg": Avg(column), f"{column}__max": Max(column)}
    # guard: unscoped-ok: system rollup over every server's samples
    recent = ReportSample.objects.filter(sampled_at__gte=start)
    rows = recent.annotate(bucket=TruncHour("sampled_at")).values("server_id", "bucket").annotate(**aggregates)
    written = 0
    for row in rows:
        stats = {
            column: [_round(row[f"{column}__min"]), _round(row[f"{column}__avg"]), _round(row[f"{column}__max"])]
            for column in NUMBER_COLUMNS
            if row[f"{column}__avg"] is not None
        }
        # guard: unscoped-ok: system write
        MetricHour.objects.update_or_create(
            server_id=row["server_id"], hour=row["bucket"], defaults={"samples": row["n"], "stats": stats}
        )
        written += 1
    day = start.date()
    while day <= now.date():
        _rollup_day(day)
        day += timedelta(days=1)
    return written


def _round(value):
    return None if value is None else round(float(value), 3)


def _rollup_day(day) -> None:
    # guard: unscoped-ok: system rollup over every server's hours of one day
    hours = MetricHour.objects.filter(hour__date=day).order_by("server_id", "hour")
    by_server: dict = {}
    for hour in hours:
        by_server.setdefault(hour.server_id, []).append(hour)
    for server_id, rows in by_server.items():
        samples = sum(row.samples for row in rows)
        stats = {}
        for column in NUMBER_COLUMNS:
            parts = [(row.samples, row.stats[column]) for row in rows if column in row.stats]
            if not parts:
                continue
            weight = sum(n for n, _ in parts)
            stats[column] = [
                min(value[0] for _, value in parts),
                round(sum(n * value[1] for n, value in parts) / weight, 3),
                max(value[2] for _, value in parts),
            ]
        # guard: unscoped-ok: system write
        MetricDay.objects.update_or_create(server_id=server_id, day=day, defaults={"samples": samples, "stats": stats})


# --- the agent's channel, for the other paths of the hooks host (design/finance.md §2.1) ---------------------------


def report_sender(request, now: datetime, path: str):
    """The live report's steps 1 to 3 for another path of the agent's channel (the monthly report): the same token,
    checked before the body, the same limits on requests without a valid token (counted under ``path``) and the same
    source-address rule with its critical alert. Only a server ``ready`` or in ``maintenance`` may use these paths (the
    live report also takes a ``provisioned`` one; a money report never does). Returns ``(token, refusal)`` as
    ``ingest.sender`` does."""
    from . import ingest  # ingest imports this module: imported here, when the request comes

    return ingest.sender(request, now, path, IN_SERVICE)


def report_body_problem(request, max_bytes: int, encodings: tuple[str, ...] = ("identity",)):
    """The live report's step 4 (JSON, no encoding, a length, at most ``max_bytes``) for another path, or None. A path
    that names other ``encodings`` unpacks the body itself, within its own limit."""
    from . import ingest

    return ingest.body_problem(request, max_bytes, encodings)


# --- the clients list (clientlist) -----------------------------------------------------------------------------------


def client_states(user, key: str, client_ids=None, *, now: datetime | None = None) -> dict:
    """The health status and the running version of many clients (``client_health.client_states``)."""
    from . import client_health  # client_health imports this module

    return client_health.client_states(user, key, client_ids, now=now)


# --- the Reports section (docs/design/reports.md) --------------------------------------------------------------------


def students_near(user, day, client=None) -> tuple[dict, int, int]:
    """``business.students_near``: the caller holds ``clients.business_metrics``."""
    from . import business

    return business.students_near(user, day, client)


def daily_reports(user, clients: list, first, last) -> dict:
    from . import business

    return business.daily_reports(user, clients, first, last)


def last_report_days(user, clients: list, day) -> dict:
    from . import business

    return business.last_report_days(user, clients, day)


def newest_report(reports: dict, day) -> dict | None:
    from . import business

    return business.newest_report(reports, day)


def features_used(reports: dict, day, days: int) -> dict:
    from . import business

    return business.features_used(reports, day, days)


def speaking_minutes(reports: dict, day, days: int) -> float | None:
    from . import business

    return business.speaking_minutes(reports, day, days)


def newest_speaking(reports: dict, day) -> dict | None:
    from . import business

    return business.newest_speaking(reports, day)


def first_speaking_day(user, client=None):
    from . import business

    return business.first_speaking_day(user, client)


def uptime_of(user, key: str, servers: list, first, last) -> dict:
    from . import report_operations

    return report_operations.uptime(user, key, servers, first, last)


def outages_of(user, key: str, servers: list, start, end) -> list:
    from . import report_operations

    return report_operations.outages(user, key, servers, start, end)


def daily_means_of(user, key: str, servers: list, first, last) -> dict:
    from . import report_operations

    return report_operations.daily_means(user, key, servers, first, last)


def first_probed_day(user, key: str):
    from . import report_operations

    return report_operations.first_probed_day(user, key)


def disk_outlook(points: list, now_pct: float | None, age: int) -> dict:
    """``server_page.disk_outlook``: when the fullest disk passes the limit."""
    from . import server_page

    return server_page.disk_outlook(points, now_pct, age)


def last_good_backups(user, key: str, servers: list) -> dict:
    from . import report_operations

    return report_operations.last_good_backups(user, key, servers)


def backup_alert_kinds() -> tuple[str, ...]:
    from . import rules

    return rules.BACKUP_KINDS
