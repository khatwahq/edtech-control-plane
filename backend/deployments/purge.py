"""The demo purge inside go-live: each server of the client deletes its own demo data before the client goes live.

**Contract** (demo purge v1; the server side is the platform's). ``ssh edtech-ops@<server> purge-demo dry-run|apply``
with one JSON line on stdin; the server answers ONE JSON line with ``"step": "purge_demo"``. ``apply`` takes a database
backup first and carries the dry run's digest, so a different plan is refused. Only the checked fields of that line are
kept: counts by model, the digest, the backup's id. Exit 126 is the dispatcher's rejection (the server's scripts are
older than the command).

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
from django.utils import timezone

from fleet.models import Client, Server
from rbac import services as rbac

from . import prechecks
from .models import DemoPurge, DemoPurgeServer, Deployment, FeatureDelivery, ServerPrepare

P = DemoPurge.State
S = DemoPurgeServer.State
PERMISSION = "clients.go_live"
SSH_RUN = "remote.purge_jobs.run"
SSH_LIVE = "remote.purge_jobs.set_live"
FINISH = "deployments.tasks.finish_golive"
QUEUE_LIMIT = timedelta(hours=1)  # the ssh-worker runs one task at a time: a row may wait behind deploys
RUN_LIMIT = timedelta(minutes=30)  # from the claim: a dry run and an apply with its backup
DISPATCH_REJECTED = 126
RESULT_STEP = "purge_demo"
STAGE_STEP = "set_stage"
STAGE_STATUSES = ("set", "already", "refused", "failed")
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
    """(failure code, result): the code is "" only for an exit 0 answer whose line agrees with the job."""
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
        return (result.reason or "unexpected_result"), None
    return "", result


def _stage_failure(outcome, refusal: str, *, request_id: str) -> str:
    """The failure code of a ``set-stage live`` answer; "" only when the server says it is Live, and exit 0."""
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
    if exit_status != 0 or data["status"] not in ("set", "already") or data.get("stage") != "live":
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


def _purged(row: DemoPurgeServer) -> None:
    """This server's demo data is gone: it waits for the others."""
    row.purged = True
    _end(row, S.PURGED)


def _advance(purge: DemoPurge) -> None:
    """With no server queued or running: the purged ones are all told to go Live, unless one failed (then they stay as
    they are, and the run ends). With nothing left, the default worker finishes. The caller holds the client's lock."""
    # guard: unscoped-ok: the rows of the purge (a system read)
    rows = list(purge.servers.order_by("server_id"))
    if any(row.state in (S.QUEUED, S.RUNNING) for row in rows):
        return
    waiting = [row for row in rows if row.state == S.PURGED]
    if waiting and not any(row.state == S.FAILED for row in rows):
        for row in waiting:
            row.state, row.deadline = S.QUEUED, timezone.now() + QUEUE_LIMIT
            row.save()
        ids = [row.pk for row in waiting]
        transaction.on_commit(lambda: [_send(SSH_LIVE, pk) for pk in ids])
        return
    for row in waiting:
        row.state = S.DONE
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


def claim(row_id, *, purged: bool = False) -> Claim | None:
    """The ssh-worker takes a queued row once: the purge still running and no server of it failed, the requester still
    allowed, the server still the client's with a usable channel. ``purged``: which of the row's two tasks asks, the
    purge or ``set-stage live``."""
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.QUEUED or row.purged != purged:
            return None
        purge, server = row.purge, row.server
        code = ""
        # guard: unscoped-ok: the other servers of the same purge (a system read)
        if purge.state != P.RUNNING or purge.servers.filter(state=S.FAILED).exists():
            code = "aborted"
        elif not _requester_may(purge.actor):
            code = "requester_not_allowed"
        elif server.client_id != purge.client_id:
            code = "server_not_of_client"
        else:
            try:
                prechecks.check_channel(purge.client, server)
            except prechecks.CheckRefused as exc:
                code = exc.code
        if code:
            _end(row, S.FAILED, code)
            return None
        row.state, row.deadline = S.RUNNING, timezone.now() + RUN_LIMIT
        row.save()
        return Claim(str(row.pk), row.server_id)


def record_dry_run(row_id, outcome, *, refusal: str = "") -> bool:
    """True when there is a plan to apply; False when there is nothing more to do (failed, or nothing to remove)."""
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.RUNNING:
            return False
        code, result = _failure(outcome, refusal, mode="dry-run", request_id=str(row.pk))
        if code in ("not_uat",) and _purged_before(row):  # the retry rule (module docstring)
            _purged(row)
            return False
        if not code and result.status == "planned" and not result.plan_sha256:
            code = "no_result_line"
        if code:
            _end(row, S.FAILED, code)
            return False
        row.planned, row.kept, row.plan_sha256 = result.counts, result.kept, result.plan_sha256
        if result.status == "nothing":
            _purged(row)
            return False
        row.save()
        return True


def record_apply(row_id, outcome, *, refusal: str = "") -> None:
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.RUNNING:
            return
        code, result = _failure(outcome, refusal, mode="apply", request_id=str(row.pk))
        # deleted without a backup to name is not an answer the panel accepts
        if not code and result.status == "applied" and not result.backup_id:
            code = "no_backup_id"
        if code:
            _end(row, S.FAILED, code)
            return
        if result.status == "applied":
            row.applied, row.deleted, row.kept, row.backup_id = True, result.counts, result.kept, result.backup_id
        _purged(row)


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
            _end(row, S.FAILED, code)
            return
        row.stage_live = True
        _end(row, S.DONE)


def start(purge: DemoPurge, servers: list[Server]) -> None:
    """One row and one ssh task per server, inside go-live's transaction."""
    ids = []
    for server in servers:
        row = DemoPurgeServer.objects.create(  # guard: unscoped-ok: system write under go-live's locks
            purge=purge, server=server, deadline=timezone.now() + QUEUE_LIMIT
        )
        ids.append(row.pk)
    transaction.on_commit(lambda: [_send(SSH_RUN, pk) for pk in ids])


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
            _end(row, S.FAILED, "timeout")
            done += 1
    # guard: unscoped-ok: purges with no server left to run that were never finished
    waiting = DemoPurge.objects.filter(state=P.RUNNING).exclude(servers__state__in=DemoPurgeServer.ACTIVE)
    for pk in waiting.values_list("pk", flat=True):
        _send(FINISH, pk)
    return done


def data(purge: DemoPurge | None) -> dict | None:
    """What the go-live screen shows of the latest attempt."""
    if purge is None:
        return None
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
            }
            for row in purge.servers.select_related("server")  # guard: unscoped-ok: of a purge found for the view
        ],
    }
