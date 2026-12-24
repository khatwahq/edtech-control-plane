"""The demo purge inside go-live: each server of the client deletes its own demo data before the client goes live.

**Contract** (demo purge v1; the server side is the platform's). ``ssh edtech-ops@<server> purge-demo dry-run|apply``
with one JSON line on stdin; the server answers ONE JSON line with ``"step": "purge_demo"``. ``apply`` takes a database
backup first and carries the dry run's digest, so a different plan is refused. Only the checked fields of that line are
kept: counts by model, the digest, the backup's id. Exit 126 is the dispatcher's rejection (the server's scripts are
older than the command).

``deployments.golive`` creates the rows once every gate passed. The ssh-worker claims a row (``claim``), and records the
dry run and the apply; anything that is not the expected answer fails the row. When no row is left to run, the default
worker finishes the go-live (``golive.finish``), which writes the audit events: the ssh-worker writes rows only.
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
FINISH = "deployments.tasks.finish_golive"
QUEUE_LIMIT = timedelta(hours=1)  # the ssh-worker runs one task at a time: a row may wait behind deploys
RUN_LIMIT = timedelta(minutes=30)  # from the claim: a dry run and an apply with its backup
DISPATCH_REJECTED = 126
RESULT_STEP = "purge_demo"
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


def parse_result(lines: list[str], *, mode: str, request_id: str) -> Result | None:
    """The one result line, checked field by field against the job; None when there is no such line, more than one, or
    any field is off. Every other line is skipped and never kept."""
    found = []
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("step") == RESULT_STEP:
            found.append(data)
    if len(found) != 1:
        return None
    data = found[0]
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
    reason = data.get("reason")
    if reason is not None and (not isinstance(reason, str) or not REASON.fullmatch(reason)):
        reason = "unreadable"
    backup = data.get("backup")
    backup_id = ""
    if isinstance(backup, dict):
        value, size, sha = backup.get("id"), backup.get("bytes"), backup.get("sha256")
        ok = isinstance(value, str) and BACKUP_ID.fullmatch(value) and type(size) is int and size > 0
        if ok and isinstance(sha, str) and SHA256.fullmatch(sha):
            backup_id = value
    return Result(status, code, digest, counts, kept, backup_id, reason or "")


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
    # guard: unscoped-ok: whether the purge still has a server to run (a system read)
    if not row.purge.servers.filter(state__in=DemoPurgeServer.ACTIVE).exists():
        transaction.on_commit(lambda: _send(FINISH, row.purge_id))


def _send(task: str, pk) -> None:
    from celery import current_app

    current_app.send_task(task, args=[str(pk)])


def _requester_may(actor) -> bool:
    return actor.is_active and PERMISSION in rbac.effective_permissions(actor)


@dataclass(frozen=True)
class Claim:
    row_id: str
    server_id: object


def claim(row_id) -> Claim | None:
    """The ssh-worker takes a queued row once: the purge still running and no server of it failed, the requester still
    allowed, the server still the client's with a usable channel."""
    with transaction.atomic():
        row = _lock(row_id)
        if row is None or row.state != S.QUEUED:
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
        if not code and result.status == "planned" and not result.plan_sha256:
            code = "no_result_line"
        if code:
            _end(row, S.FAILED, code)
            return False
        row.planned, row.kept, row.plan_sha256 = result.counts, result.kept, result.plan_sha256
        if result.status == "nothing":
            _end(row, S.DONE)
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
