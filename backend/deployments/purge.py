"""The demo purge inside go-live: each server of the client deletes its own demo data before the client goes live.

**Contract** (demo purge v1; the server side is the platform's). ``ssh edtech-ops@<server> purge-demo dry-run|apply``
with one JSON line on stdin; the server answers ONE JSON line with ``"step": "purge_demo"``. ``apply`` takes a database
backup first and carries the dry run's digest, so a different plan is refused. Only the checked fields of that line are
kept: counts by model, the digest, the backup's id. Exit 126 is the dispatcher's rejection (the server's scripts are
older than the command).

**First, every server proves it can finish** (contract v1.2). ``set-stage check`` is read only and ships in the script
that has ``set-stage live``. Go-live is refused without such an answer of the last 24 hours
(``golive_scripts_too_old``), and the run asks again. The same task then does the dry run, where a server refuses what
it would refuse later (``real_lock_rule``, ``real_usage``). No apply is sent, to any server, before each of them passed
both.

**After the apply, the server proves that nothing is left**: a second dry run must answer ``nothing``, which it does
only with no demo row to remove (demo courses that real users use stay, counted in ``kept``). Only that makes a row
``purged``, and only purged rows are told ``set-stage live``, which itself does not look for demo data.

**Then the server is marked Live** (contract v1.1). Only when every server of the run has removed its demo data,
``set-stage live`` goes to each (``{"schema":"edtech-set-stage/1",...}`` on stdin, one line with ``"step":
"set_stage"`` back). From then on the server refuses a purge (``not_uat``).

**Retry.** Go-live asked again after a failure starts a new run over every server. A server an EARLIER run of the client
purged may already be Live (also when the answer was lost): its dry run answers ``not_uat``, which counts as purged,
and ``set-stage live`` follows; the server answers ``already`` if it is Live, and refuses ``not_uat`` if it was never
marked, so an unmarked server is never taken for a Live one. For any other server ``not_uat`` fails the run.

``deployments.golive`` creates the rows once every gate passed. The ssh-worker claims a row (``claim``), and records
the dry run, the apply and the stage; anything that is not the expected answer fails the row. When no row is left to
run, the default worker finishes the go-live (``golive.finish``), which writes the audit events: the ssh-worker writes
rows only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from fleet.models import Client, Server
from rbac import services as rbac

from . import prechecks
from .models import DemoPurge, DemoPurgeServer, Deployment, FeatureDelivery, ServerPrepare, StageCheck

P = DemoPurge.State
S = DemoPurgeServer.State
PERMISSION = "clients.go_live"
SSH_CHECK = "remote.purge_jobs.check"
SSH_READY = "remote.purge_jobs.ready"
SSH_RUN = "remote.purge_jobs.run"
SSH_LIVE = "remote.purge_jobs.set_live"
FINISH = "deployments.tasks.finish_golive"
NOT_RUN = "aborted"  # the failure code of a server on which nothing ran, because the run ended elsewhere
QUEUE_LIMIT = timedelta(hours=1)  # the ssh-worker runs one task at a time: a row may wait behind deploys
RUN_LIMIT = timedelta(minutes=30)  # from the claim: at most an apply with its backup, and a dry run
CHECK_WAIT = timedelta(minutes=10)  # how long a question may wait before it can be asked again (its task may be lost)
CHECK_FRESH = timedelta(hours=24)  # how long a server's answer to the check counts
DISPATCH_REJECTED = 126
RESULT_STEP = "purge_demo"
STAGE_STEP = "set_stage"
STAGE_STATUSES = ("set", "already", "ready", "refused", "failed")
STATUSES = ("planned", "applied", "nothing", "refused", "failed")
REASON = re.compile(r"[a-z0-9_]{1,40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
LABEL = re.compile(r"[a-z_]+\.[a-z_]+")
BACKUP_ID = re.compile(r"[A-Za-z0-9._-]{1,120}")
MAX_LABELS = 64
MAX_COUNT = 10**9


@dataclass(frozen=True)
class Result:
    status: str
    exit_code: int
    plan_sha256: str
    counts: dict
    kept: int
    backup_id: str
    reason: str


def _count(value) -> bool:
    return type(value) is int and 0 <= value <= MAX_COUNT


def _one_line(lines: list[str], step: str) -> dict | None:
    """The one JSON object of ``step``; None when there is none or more than one. Every other line is skipped."""
    found = []
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("step") == step:
            found.append(data)
    return found[0] if len(found) == 1 else None


def _reason(data: dict) -> str:
    reason = data.get("reason")
    if reason is not None and (not isinstance(reason, str) or not REASON.fullmatch(reason)):
        reason = "unreadable"
    return reason or ""


def parse_result(lines: list[str], *, mode: str, request_id: str) -> Result | None:
    """The one result line, checked field by field against the job; None when there is no such line, more than one, or
    any field is off. Every other line is skipped and never kept."""
    data = _one_line(lines, RESULT_STEP)
    if data is None:
        return None
    status, code = data.get("status"), data.get("exit_code")
    if data.get("mode") != mode or data.get("request_id") != request_id or status not in STATUSES:
        return None
    if type(code) is not int:
        return None
    counts, kept = data.get("counts"), data.get("kept")
    if not isinstance(counts, dict) or len(counts) > MAX_LABELS or not _count(kept):
        return None
    if not all(LABEL.fullmatch(label) and len(label) <= 100 and _count(n) for label, n in counts.items()):
        return None
    digest = data.get("plan_sha256")
    digest = digest if isinstance(digest, str) and SHA256.fullmatch(digest) else ""
    backup = data.get("backup")
    backup_id = ""
    if isinstance(backup, dict):
        value, size, sha = backup.get("id"), backup.get("bytes"), backup.get("sha256")
        ok = isinstance(value, str) and BACKUP_ID.fullmatch(value) and type(size) is int and size > 0
        if ok and isinstance(sha, str) and SHA256.fullmatch(sha):
            backup_id = value
    return Result(status, code, digest, counts, kept, backup_id, _reason(data))


def _failure(outcome, refusal: str, *, mode: str, request_id: str) -> tuple[str, Result | None]:
    """(failure code, result): the code is "" only for an exit 0 answer whose line agrees with the job. The result is
    the server's own line; None when there is none that can be read."""
    if outcome is None:
        return refusal or "worker_error", None
    if outcome.lost:
        return "lost", None
    if outcome.exit_status == DISPATCH_REJECTED:
        return "scripts_too_old", None
    result = parse_result(outcome.lines, mode=mode, request_id=request_id)
    if result is None:
        return "no_result_line", None
    if result.exit_code != outcome.exit_status:
        return "result_mismatch", None
    ok = ("planned", "nothing") if mode == "dry-run" else ("applied", "nothing")
    if result.exit_code != 0 or result.status not in ok:
        return (result.reason or "unexpected_result"), result
    return "", result


def _stage_failure(outcome, refusal: str, *, request_id: str, check: bool = False) -> str:
    """The failure code of a ``set-stage live`` answer; "" only when the server says it is Live, and exit 0.
    ``check``: of a ``set-stage check`` answer; "" only when the server says it is ready, in UAT or Live."""
    if outcome is None:
        return refusal or "worker_error"
    if outcome.lost:
        return "lost"
    if outcome.exit_status == DISPATCH_REJECTED:
        return "scripts_too_old"
    data = _one_line(outcome.lines, STAGE_STEP)
    if data is None or data.get("request_id") != request_id or data.get("status") not in STAGE_STATUSES:
        return "no_result_line"
    exit_status = data.get("exit_code")
    if type(exit_status) is not int:
        return "no_result_line"
    if exit_status != outcome.exit_status:
        return "result_mismatch"
    statuses, stages = (("ready",), ("uat", "live")) if check else (("set", "already"), ("live",))
    if exit_status != 0 or data["status"] not in statuses or data.get("stage") not in stages:
        return _reason(data) or "unexpected_result"
    return ""


def server_taken(server: Server) -> bool:
    """Another job holds the server: a deployment, a features delivery, a prepare, an endpoints job or a purge."""
    # guard: unscoped-ok: system reads for the one-job-per-server rule, the server locked
    deployments = Deployment.objects.filter(server=server, state__in=Deployment.ACTIVE)
    # guard: unscoped-ok: the same rule
    deliveries = FeatureDelivery.objects.filter(server=server, state__in=FeatureDelivery.ACTIVE)
    # guard: unscoped-ok: the same rule
    prepares = ServerPrepare.objects.filter(server=server, state__in=ServerPrepare.ACTIVE)
    held = deployments.exists() or deliveries.exists() or prepares.exists()
    return held or prechecks.endpoints_busy(server)


def _lock(row_id) -> DemoPurgeServer | None:
    """The row with its purge, client first (the lock order of go-live)."""
    # guard: unscoped-ok: the ssh-worker's or the sweep's own row, ids only
    found = DemoPurgeServer.objects.filter(pk=row_id).values("purge__client_id", "purge_id", "server_id").first()
    if found is None:
        return None
    # guard: unscoped-ok: system locks, in the order client, server, purge row
    Client.objects.select_for_update(no_key=True).filter(pk=found["purge__client_id"]).first()
    # guard: unscoped-ok: the same system lock, the server next
    Server.objects.select_for_update(no_key=True).filter(pk=found["server_id"]).first()
    # guard: unscoped-ok: the ssh-worker's or the sweep's own row
    rows = DemoPurgeServer.objects.select_related("purge", "purge__client", "purge__actor", "server")
    return rows.select_for_update(of=("self",)).filter(pk=row_id).first()  # guard: unscoped-ok: the task's row


def _end(row: DemoPurgeServer, state: str, code: str = "") -> None:
    row.state, row.failure_code, row.deadline = state, code[:48], None
    row.save()
    _advance(row.purge)


def _next(rows: list[DemoPurgeServer], task: str) -> None:
    for row in rows:
        row.state, row.deadline = S.QUEUED, timezone.now() + QUEUE_LIMIT
        row.save()
    ids = [row.pk for row in rows]
    transaction.on_commit(lambda: [_send(task, pk) for pk in ids])


def _purged(row: DemoPurgeServer) -> None:
    """This server's demo data is gone: it waits for the others."""
    row.purged = True
    _end(row, S.PURGED)


def in_service(client_id):
    # guard: unscoped-ok: the servers in service of one client, for go-live's own rules
    return Server.objects.filter(client_id=client_id, archived_at__isnull=True, status__in=prechecks.IN_SERVICE)


def same_servers(purge: DemoPurge, rows: list[DemoPurgeServer]) -> bool:
    return set(in_service(purge.client_id).values_list("pk", flat=True)) == {row.server_id for row in rows}


def _advance(purge: DemoPurge) -> None:
    """With no server queued or running: the ready ones all start their purge; once none is left, the purged ones are
    all told to go Live; unless one failed or the client's servers are others by now (then the run ends: a ready one
    says that nothing ran on it, a purged one stays purged and is not marked Live). With nothing left, the default
    worker finishes. The caller holds the client's lock."""
    # guard: unscoped-ok: the rows of the purge (a system read)
    rows = list(purge.servers.order_by("server_id"))
    if any(row.state in (S.QUEUED, S.RUNNING) for row in rows):
        return
    waiting = [row for row in rows if row.state in (S.READY, S.PURGED)]
    if waiting and not any(row.state == S.FAILED for row in rows) and same_servers(purge, rows):
        # one that had nothing to remove is purged already, and waits for the others
        ready = [row for row in waiting if row.state == S.READY]
        _next(ready or waiting, SSH_RUN if ready else SSH_LIVE)
        return
    for row in waiting:
        if row.purged:
            row.state = S.DONE
        else:
            row.state, row.failure_code = S.FAILED, NOT_RUN
        row.save()
    transaction.on_commit(lambda: _send(FINISH, purge.pk))


def _send(task: str, pk) -> None:
    from celery import current_app

    current_app.send_task(task, args=[str(pk)])


def _requester_may(actor) -> bool:
    return actor.is_active and PERMISSION in rbac.effective_permissions(actor)


@dataclass(frozen=True)
class Claim:
    row_id: str
    server_id: object


def claim(row_id, *, ready: bool = True, purged: bool = False) -> Claim | None:
    """The ssh-worker takes a queued row once: the purge still running and no server of it failed, the requester still
    allowed, the server still the client's with a usable channel, and the client's servers those of the run. ``ready``
    and ``purged``: which of the row's three tasks asks, the check with the dry run (neither), the purge (``ready``) or
    ``set-stage live`` (both)."""
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.QUEUED or (row.ready, row.purged) != (ready, purged):
            return None
        purge, server = row.purge, row.server
        code = ""
        # guard: unscoped-ok: the other servers of the same purge (a system read)
        if purge.state != P.RUNNING or purge.servers.filter(state=S.FAILED).exists():
            code = NOT_RUN
        elif not _requester_may(purge.actor):
            code = "requester_not_allowed"
        elif server.client_id != purge.client_id:
            code = "server_not_of_client"
        else:
            try:
                prechecks.check_channel(purge.client, server)
            except prechecks.CheckRefused as exc:
                code = exc.code
        # a server may come or go while this task waits: one that proved nothing must stop the others here too
        # guard: unscoped-ok: the rows of the same purge (a system read)
        if not code and not same_servers(purge, list(purge.servers.all())):
            code = "servers_changed"
        if code:
            _end(row, S.FAILED, code)
            return None
        row.state, row.deadline = S.RUNNING, timezone.now() + RUN_LIMIT
        row.save()
        return Claim(str(row.pk), row.server_id)


def _learn(row: DemoPurgeServer, stage: str) -> None:
    """What the server's own stage is known to be. One that said ``live`` in this run already stays so when the answer
    to the next command is lost: marking it Live twice changes nothing."""
    # guard: not-a-secret: a stage's word
    if stage == "maybe" and row.stage_known == "live":
        return
    row.stage_known, row.stage_known_at = stage, timezone.now()


def record_ready(row_id, outcome, *, refusal: str = "") -> bool:
    """The server's own answer that it can be marked Live: True when it is, and its dry run is next. Already Live counts
    only where an earlier run purged it: its dry run would be refused, after other servers lost their demo data."""
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.RUNNING or row.ready:
            return False
        code = _stage_failure(outcome, refusal, request_id=str(row.pk), check=True)
        if not code:
            _learn(row, _one_line(outcome.lines, STAGE_STEP)["stage"])
            row.save()
        # guard: not-a-secret: a stage's word
        if not code and row.stage_known != "uat" and not _purged_before(row):
            code = "not_uat"
        if code:
            _end(row, S.FAILED, code)
        return not code


def record_dry_run(row_id, outcome, *, refusal: str = "") -> None:
    """The row is ready with a plan to apply, purged with nothing to remove, or failed."""
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.RUNNING or row.ready:
            return
        code, result = _failure(outcome, refusal, mode="dry-run", request_id=str(row.pk))
        # guard: not-a-secret: one of the fixed failure codes
        if code == "not_uat" and _purged_before(row):  # the retry rule (module docstring)
            row.ready = True
            _purged(row)
            return
        if not code and result.status == "planned" and not result.plan_sha256:
            code = "no_result_line"
        if code:
            _end(row, S.FAILED, code)
            return
        row.ready = True
        row.planned, row.kept, row.plan_sha256 = result.counts, result.kept, result.plan_sha256
        if result.status == "nothing":
            row.none_left = True
            _purged(row)
            return
        _end(row, S.READY)


def record_left(row_id, outcome, *, refusal: str = "") -> None:
    """The dry run after the apply: only ``nothing`` says that the demo data is gone."""
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.RUNNING or row.purged:
            return
        code, result = _failure(outcome, refusal, mode="dry-run", request_id=str(row.pk))
        if not code and result.status != "nothing":
            code = "demo_data_left"
        if code:
            _end(row, S.FAILED, code)
            return
        row.none_left, row.kept = True, max(row.kept, result.kept)
        _purged(row)


def record_apply(row_id, outcome, *, refusal: str = "") -> bool:
    """True when the server says it is done: what is left is asked next."""
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.RUNNING:
            return False
        code, result = _failure(outcome, refusal, mode="apply", request_id=str(row.pk))
        # not sent, not known there, or refused: nothing was deleted. Any other failure leaves it open
        told = result is not None and (result.status == "refused" or result.reason in _BEFORE_DELETING)
        sent = outcome is not None or refusal == "worker_error"
        # guard: not-a-secret: one of the fixed failure codes
        maybe = sent and not told and code != "scripts_too_old"
        # deleted without a backup to name is not an answer the panel accepts
        if not code and result.status == "applied" and not result.backup_id:
            code = "no_backup_id"
        if code:
            row.may_have_removed = maybe
            row.backup_id = result.backup_id if result is not None else ""
            _end(row, S.FAILED, code)
            return False
        if result.status == "applied":
            row.applied, row.deleted, row.kept, row.backup_id = True, result.counts, result.kept, result.backup_id
        row.save()
        return True


_BEFORE_DELETING = ("backup_failed", "config_error")  # the server's reasons of a failure before the deletion


def _purged_before(row: DemoPurgeServer) -> bool:
    """An earlier run of this client removed this server's demo data."""
    # guard: unscoped-ok: the earlier rows of the same server and client (a system read)
    earlier = DemoPurgeServer.objects.filter(
        server_id=row.server_id, purge__client_id=row.purge.client_id, purged=True
    ).exclude(purge_id=row.purge_id)
    return earlier.exists()


def record_stage(row_id, outcome, *, refusal: str = "") -> None:
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.RUNNING or not row.purged:
            return
        code = _stage_failure(outcome, refusal, request_id=str(row.pk))
        if code:
            if code in _STAGE_UNCLEAR:
                _learn(row, "maybe")
            _end(row, S.FAILED, code)
            return
        row.stage_live = True
        _learn(row, "live")
        _end(row, S.DONE)


# ``set-stage live`` was sent, and nothing the server said tells whether it did it. Any other failure is the server's
# own refusal, or a command that never reached it
_STAGE_UNCLEAR = ("lost", "no_result_line", "result_mismatch", "unexpected_result", "worker_error")


def start(purge: DemoPurge, servers: list[Server]) -> None:
    """One row and one ssh task per server, inside go-live's transaction."""
    ids = []
    for server in servers:
        row = DemoPurgeServer.objects.create(  # guard: unscoped-ok: system write under go-live's locks
            purge=purge, server=server, deadline=timezone.now() + QUEUE_LIMIT
        )
        ids.append(row.pk)
    transaction.on_commit(lambda: [_send(SSH_READY, pk) for pk in ids])


# --- the check asked for before go-live -------------------------------------------------------------------------------


def _newest_checks(client: Client, servers) -> dict:
    """server id -> its newest check for this client."""
    # guard: unscoped-ok: of the servers of a client the caller found
    rows = StageCheck.objects.filter(client=client, server__in=servers).order_by("server_id", "-created_at", "-id")
    return {row.server_id: row for row in rows.distinct("server_id")}


def _waiting(row: StageCheck | None) -> bool:
    open_ = row is not None and row.state in (StageCheck.State.QUEUED, StageCheck.State.RUNNING)
    return open_ and row.created_at > timezone.now() - CHECK_WAIT


def _fresh(row: StageCheck | None) -> bool:
    done = row is not None and row.state == StageCheck.State.OK
    return done and row.checked_at > timezone.now() - CHECK_FRESH


def can_be_marked_live(client: Client, servers: list[Server]) -> bool:
    """Every one of them said so in the last 24 hours. No answer, an old one or any other counts as no."""
    newest = _newest_checks(client, servers)
    return bool(servers) and all(_fresh(newest.get(server.pk)) for server in servers)


def said_live(client: Client, servers: list[Server]) -> dict:
    """server id -> the check of the last 24 hours in which that server said it is Live; the others are left out."""
    newest = _newest_checks(client, servers)
    return {pk: row for pk, row in newest.items() if _fresh(row) and row.stage in ("live",)}


def ask_servers(actor, client: Client, servers: list[Server]) -> None:
    """One question per server, in the caller's transaction, the client locked. One still waiting is not repeated."""
    newest = _newest_checks(client, servers)
    asked = [server for server in servers if not _waiting(newest.get(server.pk))]
    # guard: unscoped-ok: system write under the client's lock
    ids = [StageCheck.objects.create(client=client, server=server, actor=actor).pk for server in asked]
    transaction.on_commit(lambda: [_send(SSH_CHECK, pk) for pk in ids])


def claim_check(row_id) -> Claim | None:
    with transaction.atomic():
        # guard: unscoped-ok: the ssh-worker's own row, the id only
        rows = StageCheck.objects.select_related("client", "server", "actor").select_for_update(of=("self",))
        row = rows.filter(pk=row_id, state=StageCheck.State.QUEUED).first()  # guard: unscoped-ok: the task's row
        if row is None:
            return None
        code = ""
        if not _requester_may(row.actor):
            code = "requester_not_allowed"
        else:
            try:
                prechecks.check_channel(row.client, row.server)
            except prechecks.CheckRefused as exc:
                code = exc.code
        if row.server.client_id != row.client_id:
            code = "server_not_of_client"
        row.state = StageCheck.State.FAILED if code else StageCheck.State.RUNNING
        row.failure_code, row.checked_at = code[:48], timezone.now() if code else None
        row.asked_at = timezone.now()
        row.save()
        return None if code else Claim(str(row.pk), row.server_id)


def record_check(row_id, outcome, *, refusal: str = "") -> None:
    with transaction.atomic():
        # guard: unscoped-ok: the ssh-worker's own row, the id only
        row = StageCheck.objects.select_for_update().filter(pk=row_id, state=StageCheck.State.RUNNING).first()
        if row is None:
            return
        code = _stage_failure(outcome, refusal, request_id=str(row.pk), check=True)
        row.state = StageCheck.State.FAILED if code else StageCheck.State.OK
        row.stage = "" if code else _one_line(outcome.lines, STAGE_STEP)["stage"]
        row.failure_code, row.checked_at = code[:48], timezone.now()
        row.save()


def checks_data(client: Client, servers: list[Server]) -> list[dict]:
    """What the go-live screen shows of each server's answer. ``none``: not asked, or an answer that counts no more."""
    newest, found = _newest_checks(client, servers), []
    for server in servers:
        row = newest.get(server.pk)
        old = row is None or not (_waiting(row) or _fresh(row) or row.state == StageCheck.State.FAILED)
        found.append(
            {
                "server": str(server.pk),
                "label": server.label,
                "state": "none" if old else row.state,
                "failure_code": "" if old else row.failure_code,
                "checked_at": row.checked_at if row is not None else None,
                # the server's own word, "uat" or "live"; "" when it is not known now
                "stage": row.stage if _fresh(row) else "",
            }
        )
    return found


def tick(now=None) -> int:
    """Beat: a row past its deadline ends ``failed`` / ``timeout`` (after an apply that may have run: a new dry run
    tells), and a finish that was lost is sent again."""
    now = now or timezone.now()
    # guard: unscoped-ok: system sweep over purge rows past their deadline
    rows = DemoPurgeServer.objects.filter(state__in=DemoPurgeServer.ACTIVE, deadline__lte=now)
    late = list(rows.values_list("pk", flat=True))
    done = 0
    for pk in late:
        with transaction.atomic():
            row = _lock(pk)
            if row is None or row.state not in DemoPurgeServer.ACTIVE:
                continue
            # its plan is known and its purge was running: the apply may have been sent
            row.may_have_removed = row.state == S.RUNNING and bool(row.plan_sha256) and not (row.applied or row.purged)
            if row.state == S.RUNNING and row.purged:  # ``set-stage live`` may have been sent
                _learn(row, "maybe")
            _end(row, S.FAILED, "timeout")
            done += 1
    # guard: unscoped-ok: purges with no server left to run that were never finished
    waiting = DemoPurge.objects.filter(state=P.RUNNING).exclude(servers__state__in=DemoPurgeServer.ACTIVE)
    for pk in waiting.values_list("pk", flat=True):
        _send(FINISH, pk)
    return done


def demo_data_removed(client: Client) -> str:
    """Over every go-live attempt of the client, not the latest alone: a retry may end before it deletes anything, after
    an earlier run did. ``yes``: a server confirmed it. ``maybe``: an answer that did not say, or an apply that may be
    running now. ``no``: only when it is certain."""
    # guard: unscoped-ok: every purge row of a client the caller found
    rows = DemoPurgeServer.objects.filter(purge__client=client)
    if rows.filter(applied=True).exists():
        return "yes"
    running = Q(state=S.RUNNING, purged=False) & ~Q(plan_sha256="")
    return "maybe" if rows.filter(Q(may_have_removed=True) | running).exists() else "no"


def marked_live(client_id) -> dict:
    """``{server id: "yes" | "maybe" | "no"}`` over every go-live attempt of the client and every check a person asked
    for: the newest thing that was learned of the server's stage. A retry may end before it asks a server that an
    earlier run marked Live. ``maybe``: ``set-stage live`` was sent and its answer did not say, or it may be running
    now. A check counts from the moment it was asked: its answer may be older than what a run did meanwhile."""
    # guard: unscoped-ok: every purge row of a client the caller found
    rows = DemoPurgeServer.objects.filter(purge__client_id=client_id)
    learned: dict = {}  # server id -> (when, what)
    fields = ("server_id", "stage_known", "stage_known_at", "state", "purged", "created_at")
    for server_id, known, at, state, purged, created in rows.values_list(*fields):
        # guard: not-a-secret: a stage's word
        if state == S.RUNNING and purged and known != "live":
            known, at = "maybe", timezone.now()
        if known:
            learned.setdefault(server_id, []).append((at or created, known))
        else:
            learned.setdefault(server_id, [])
    # guard: unscoped-ok: every check of the same client
    checks = StageCheck.objects.filter(client_id=client_id).exclude(stage="")
    for server_id, at, stage in checks.values_list("server_id", "asked_at", "stage"):
        if at is not None:
            learned.setdefault(server_id, []).append((at, stage))
    words = {"live": "yes", "maybe": "maybe", "uat": "no"}
    return {pk: words[max(found)[1]] if found else "no" for pk, found in learned.items()}


def clients_with_live_servers() -> set:
    """The clients that are not Live and have a server that some run or check found, or left, perhaps Live."""
    waiting = ~Q(client__stage=Client.Stage.LIVE)
    # guard: unscoped-ok: a system read of ids alone, for the watch
    checked = StageCheck.objects.filter(waiting, stage="live").values_list("client_id", flat=True)
    # guard: unscoped-ok: a system read of ids alone, for the watch
    rows = DemoPurgeServer.objects.filter(stage_known__in=("maybe", "live"))
    ran = rows.exclude(purge__client__stage=Client.Stage.LIVE).values_list("purge__client_id", flat=True)
    return {*checked, *ran}


def data(purge: DemoPurge | None) -> dict | None:
    """What the go-live screen shows of the latest attempt."""
    if purge is None:
        return None
    live = marked_live(purge.client_id)
    return {
        "state": purge.state,
        "failure_code": purge.failure_code,
        "created_at": purge.created_at,
        "finished_at": purge.finished_at,
        "servers": [
            {
                "server": str(row.server_id),
                "label": row.server.label,
                "state": row.state,
                "failure_code": row.failure_code,
                "planned": row.planned,
                "deleted": row.deleted,
                "kept": row.kept,
                "backup_id": row.backup_id,
                "may_have_removed": row.may_have_removed,
                "applied": row.applied,
                "marked_live": live[row.server_id],
            }
            for row in purge.servers.select_related("server")  # guard: unscoped-ok: of a purge found for the view
        ],
    }
