"""The panel's own fetch of each server's sealed env files into the vault (``envbackup``), over the edtech-ops forced
command ``server-env seal`` (the platform's EDTECH_OPS.md, "Sealed env files"). Ciphertext only: a server seals to the
recipient that root fixed on it, and the panel has no key that opens the result.

**When** (:func:`tick`, every minute on the default worker): a server in service is asked once a day, soon after a job
that changes its env files ended (:func:`_changed_at`), and an hour after a try that found no connection, a busy server
or no answer. Nobody has to press anything. Without the company's recovery key set, nothing is asked.

**What is kept:** a new version in the vault when the file differs from the newest one there, checked like an upload
(``envbackup.services.store_fetched``). An unchanged file adds nothing.

**When it does not work:** the old copies stay, ``EnvCopyFetch`` holds a fixed code, and a server that gave no copy for
three days opens the warning ``env_backup.copy_missing``."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from core.security import constant_time_equals
from envbackup import services as envbackup
from fleet import services as fleet
from fleet.models import DELIVERY_STATUSES, Client, Server, SshEvent
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import prechecks
from .exceptions import CheckRefused
from .models import EndpointsJob, EnvCopyFetch, ServerPrepareStage

logger = logging.getLogger(__name__)

S = EnvCopyFetch.State
SSH_FETCH = "remote.env_copy_jobs.fetch"
ALERT_KIND = "env_backup.copy_missing"
QUEUE_LIMIT = timedelta(hours=1)  # the ssh-worker runs one task at a time
RUN_LIMIT = timedelta(minutes=10)
DAILY = timedelta(hours=24)
RETRY = timedelta(hours=1)
PATIENCE = timedelta(days=3)
DISPATCH_REJECTED = 126

UNREACHABLE, NO_ANSWER, BUSY = "unreachable", "no_answer", "busy"
# The codes of a fetch that failed, with what a person reads in the alert.
REASONS = {
    UNREACHABLE: "the panel cannot reach the server",
    NO_ANSWER: "the server gave no clear answer",
    BUSY: "the server was busy each time",
    "scripts_too_old": "its server scripts do not know this command yet: refresh them",
    "no_recipient": "the recovery key is not fixed on the server: run env-seal.sh --set-recipient there as root, "
    "with a file that holds only the key's type and the key, no comment",
    "recipient_differs": "it seals to another key than the panel's recovery key, or the key was fixed there with a "
    "comment behind it: run env-seal.sh --set-recipient there with only the key's type and the key",
    "config": "its configuration is not what the command expects: somebody must look",
    "seal_failed": "the server could not seal its files",
    "bad_file": "the file it sent is not one sealed to the company's recovery key",
}
SOON = (UNREACHABLE, NO_ANSWER, BUSY)  # worth another try within the day
_FROM_SERVER = {
    "busy": BUSY,
    "deploy_running": BUSY,
    "no_recipient": "no_recipient",
    "recipient_differs": "recipient_differs",
    "seal_failed": "seal_failed",
    "too_large": "bad_file",
}


# --- asking ----------------------------------------------------------------------------------------------------------


def _servers():
    # guard: unscoped-ok: a system sweep over the servers in service (no user, no listing)
    rows = Server.objects.filter(
        archived_at__isnull=True, status__in=DELIVERY_STATUSES, client__isnull=False
    )  # a copy is a client's: a server without one has nothing to ask for
    return rows.exclude(client__status=Client.Status.ARCHIVED).select_related("client")


def _changed_at(server_ids) -> dict:
    """server id -> when the last job that may have changed its env files ended."""
    # guard: unscoped-ok: a system read: times only
    steps = ServerPrepareStage.objects.filter(
        prepare__server__in=server_ids, name=ServerPrepareStage.Name.ENV, finished_at__isnull=False
    )
    found = dict(steps.order_by().values_list("prepare__server_id").annotate(at=Max("finished_at")))
    # guard: unscoped-ok: a system read: times only
    jobs = EndpointsJob.objects.filter(server__in=server_ids, action=EndpointsJob.Action.SET, finished_at__isnull=False)
    for server_id, at in jobs.order_by().values_list("server_id").annotate(at=Max("finished_at")):
        found[server_id] = max(at, found.get(server_id, at))
    return found


def _due(row: EnvCopyFetch | None, client_id, changed_at, now) -> bool:
    if row is None or row.client_id != client_id:
        return True
    if row.state in EnvCopyFetch.ACTIVE:
        return False
    if changed_at is not None and changed_at > row.asked_at:
        return True
    wait = RETRY if row.state == S.FAILED and row.reason in SOON else DAILY
    return now >= row.asked_at + wait


def _send(row: EnvCopyFetch) -> None:
    """Sends the task by name (deployments never imports remote). Ids only."""
    from celery import current_app

    try:
        current_app.send_task(SSH_FETCH, args=[str(row.pk), str(row.request)])
    except Exception:  # the broker is down: the tick ends the try at its deadline; nothing ran
        logger.warning("could not queue the env copy fetch of server %s", row.server_id)


def _ask(server: Server, changed_at, now) -> bool:
    try:
        with transaction.atomic():
            row = _lock(server_id=server.pk)
            if not _due(row, server.client_id, changed_at, now):  # another tick was faster
                return False
            if row is None:
                row = EnvCopyFetch(server=server, client_id=server.client_id)
            elif row.client_id != server.client_id:  # nothing of the client before counts
                row.client_id, row.failing_since, row.reason = server.client_id, None, ""
            row.request, row.state, row.asked_at = uuid.uuid4(), S.QUEUED, now
            row.deadline = now + QUEUE_LIMIT
            row.save()
            transaction.on_commit(lambda: _send(row))
    except IntegrityError:
        return False
    return True


def _lock(**found) -> EnvCopyFetch | None:
    rows = EnvCopyFetch.objects.select_for_update(no_key=True)  # guard: unscoped-ok: a system read of one server's row
    return rows.filter(**found).first()


# --- the worker's side -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    row_id: object
    server_id: object
    request: object


def _fail(row: EnvCopyFetch, reason: str) -> None:
    now = timezone.now()
    row.state, row.reason, row.deadline = S.FAILED, reason, None
    row.failing_since = row.failing_since or now
    row.save()


def claim(row_id, request) -> Claim | None:
    """The ssh-worker takes the try once. The server must still be the client's and its channel usable."""
    with transaction.atomic():
        row = _lock(pk=row_id, request=request)
        if row is None or row.state != S.QUEUED:
            return None
        # guard: unscoped-ok: the server of the system's own row
        server = Server.objects.select_related("client").get(pk=row.server_id)
        if server.client_id != row.client_id:
            _fail(row, UNREACHABLE)
            return None
        try:
            prechecks.check_channel(server.client, server)
        except CheckRefused:
            _fail(row, UNREACHABLE)
            return None
        row.state, row.deadline = S.RUNNING, timezone.now() + RUN_LIMIT
        row.save()
        return Claim(row.pk, row.server_id, row.request)


_SHA256 = re.compile(r"[0-9a-f]{64}")


def parse_answer(lines: list[str], request: str) -> tuple[str, int, str, str] | None:
    """``(status, exit code, reason, file)`` of the answer to this very request; the file is "" without a success, and
    with one it has exactly the announced size and digest. None when anything is off."""
    try:
        data = json.loads(lines[-1])
        if (data["step"], data["request_id"]) != ("env-seal", request) or type(data["exit_code"]) is not int:
            return None
        status, reason = data["status"], data["reason"]
        if not isinstance(status, str) or not (reason is None or isinstance(reason, str)):
            return None
        if status not in ("sealed", "unchanged"):
            return status, data["exit_code"], reason or "", ""
        text = "".join(line + "\n" for line in lines[:-1])
        raw = text.encode("ascii")
        if not _SHA256.fullmatch(data["sealed_sha256"]) or not constant_time_equals(
            hashlib.sha256(raw).hexdigest(), data["sealed_sha256"]
        ):
            return None
        if data["size"] != len(raw):
            return None
    except (IndexError, KeyError, TypeError, ValueError, RecursionError):  # UnicodeEncodeError is a ValueError
        return None
    return status, data["exit_code"], reason or "", text


def _understand(outcome, request: str) -> tuple[str, str]:
    """The file, or why there is none."""
    if outcome is None:
        return "", UNREACHABLE
    if outcome.lost:
        return "", NO_ANSWER
    if outcome.exit_status == DISPATCH_REJECTED:
        return "", "scripts_too_old"
    answer = parse_answer(outcome.lines, request)
    if answer is None or answer[1] != outcome.exit_status:
        return "", NO_ANSWER
    _status, code, reason, text = answer
    if text and code == 0:
        return text, ""
    return "", _FROM_SERVER.get(reason, "config")


def record(claim: Claim, outcome) -> None:
    """What the session returned: a copy the vault does not have yet is stored, and the audit log is told."""
    text, reason = _understand(outcome, str(claim.request))
    with transaction.atomic():
        row = _lock(pk=claim.row_id, request=claim.request)
        if row is None or row.state != S.RUNNING:  # ended at its deadline: the next try brings the file again
            return
        if not reason:
            try:
                copy = envbackup.store_fetched(row.client_id, row.server_id, blob=text)
            except envbackup.Invalid as exc:  # only the code: never a part of what came
                logger.error("server %s sent a file the vault refused (%s)", row.server_id, exc.code)
                reason = "bad_file"
            except (envbackup.Conflict, envbackup.NotFound):  # the key was taken out, or the server moved, meanwhile
                reason = UNREACHABLE
        if reason:
            _fail(row, reason)
            return
        row.state, row.reason, row.deadline, row.failing_since = S.OK, "", None, None
        row.ok_at = timezone.now()
        row.save()
        if copy is not None:
            fleet.ssh_event(
                SshEvent.Action.ENV_COPY_FETCHED, actor=SshEvent.Actor.SYSTEM, server_id=row.server_id,
                details=envbackup.details(copy),
            )  # fmt: skip


# --- the beat --------------------------------------------------------------------------------------------------------


def _dedupe(server_id) -> str:
    return f"{ALERT_KIND}:server:{server_id}"


def _sync_alert(row: EnvCopyFetch, label: str | None, now) -> None:
    """Open while a server in service gave no copy for three days; closed by a copy, or when it left service."""
    wanted = label is not None and row.failing_since is not None and now >= row.failing_since + PATIENCE
    if wanted == row.alerted:
        return
    if wanted:
        why = REASONS.get(row.reason, REASONS[NO_ANSWER])
        alerts.open_alert(
            ALERT_KIND, Severity.WARNING, subject_type=Subject.SERVER, subject_id=row.server_id,
            dedupe=_dedupe(row.server_id),
            text=f"The panel could not get {label}'s sealed settings file for three days: {why}.",
        )  # fmt: skip
    else:
        alerts.resolve_alert(_dedupe(row.server_id))
    # guard: unscoped-ok: the system's own row; only this field, so that a fetch under way is not touched
    EnvCopyFetch.objects.filter(pk=row.pk).update(alerted=wanted)


def tick(now=None) -> int:
    """Beat, every minute: ends the tries past their deadline, keeps the alerts right and asks the servers that are due.
    Returns how many were asked."""
    now = now or timezone.now()
    # guard: unscoped-ok: a system sweep over the tries past their deadline
    late = EnvCopyFetch.objects.filter(state__in=EnvCopyFetch.ACTIVE, deadline__lte=now)
    for pk in list(late.values_list("pk", flat=True)):
        with transaction.atomic():
            row = _lock(pk=pk)
            if row is not None and row.state in EnvCopyFetch.ACTIVE and row.deadline <= now:
                _fail(row, NO_ANSWER)
    servers = {server.pk: server for server in _servers()} if envbackup.configured_tag() else {}
    # guard: unscoped-ok: a system sweep: one row a server
    rows = {row.server_id: row for row in EnvCopyFetch.objects.all()}
    for server_id, row in rows.items():
        server = servers.get(server_id)
        _sync_alert(row, server.label if server is not None and server.client_id == row.client_id else None, now)
    changed = _changed_at(list(servers))
    due = [server for pk, server in servers.items() if _due(rows.get(pk), server.client_id, changed.get(pk), now)]
    return sum(_ask(server, changed.get(server.pk), now) for server in due)


def failures(client_id, server_ids) -> dict:
    """server id -> the code of a newest try that failed, for a caller that reads those servers."""
    # guard: unscoped-ok: a fixed code for each server the caller reads
    rows = EnvCopyFetch.objects.filter(client=client_id, server__in=server_ids, failing_since__isnull=False).exclude(
        reason=""
    )
    return dict(rows.values_list("server_id", "reason"))
