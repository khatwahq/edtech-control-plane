"""The contact details and payment numbers of a client's site, read from its servers over the edtech-ops forced command
``client-config show`` (platform v1.4.3; its EDTECH_OPS.md "client-config"). Nothing on a server changes here
(``deployments.site_changes`` does that).

**Refresh** (:func:`request_refresh`): one read per server of the client, sent to the ssh-worker. It needs one of the
two edit permissions, no fresh code. A read never blocks a deployment and waits for none.

**What is kept** (``SiteSettings``, one row per server): the values of the newest answer that was understood, when they
were read, and whether an earlier change was cut off on the server. A read that fails keeps the old values with their
old time; the job says why it failed.

**Who sees what** (:func:`view`): contacts, every reader of the client; payment numbers, holders of
``clients.payment_edit``. The values themselves stand in no log line, audit entry, alert, mail or task argument."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from audit import services as audit
from fleet.models import DELIVERY_STATUSES, Client, Server
from rbac import services as rbac

from . import prechecks
from .exceptions import CheckRefused, Conflict, Forbidden
from .models import SiteSettings, SiteSettingsJob

logger = logging.getLogger(__name__)

J, SHOW = SiteSettingsJob.State, SiteSettingsJob.Action.SHOW
CONTACT_EDIT, PAYMENT_EDIT = "clients.contact_edit", "clients.payment_edit"
CONTACT = ("phone", "whatsapp", "email", "address", "address_en")
PAYMENT = ("instapay", "wallet", "instructions")
SSH_SHOW = "remote.site_settings_jobs.show"
QUEUE_LIMIT = timedelta(hours=1)  # the ssh-worker runs one task at a time: a read may wait behind deploys
RUN_LIMIT = timedelta(minutes=5)  # from the claim: the transport's 90 seconds, and a margin
VALUE_MAX = 4000  # characters of one value: more than the platform accepts, and a file edited by hand may hold
DISPATCH_REJECTED = 126

# Why a read failed, in the words of the API (the screen has a sentence for each).
NOT_OFFERED, UNREACHABLE, CONFIG = "not_offered", "unreachable", "config"
NO_ANSWER, INTERNAL = "no_answer", "internal"
DEPLOY_RUNNING = "deploy_running"  # a deployment, or a change of these values, is at work there: read again in a minute
REASONS = (NOT_OFFERED, UNREACHABLE, CONFIG, NO_ANSWER, INTERNAL, DEPLOY_RUNNING)
# No connection was made, or none may be made now: the panel's checks and remote.services' refusals.
_NO_CONNECTION = (
    "host_key_not_pinned", "host_hold", "no_ssh_key", "no_key", "server_state", "server_archived", "address_not_public",
    "host_key_unknown", "host_key_mismatch", "auth_refused", "unreachable", "timeout",
)  # fmt: skip


# --- what the servers hold -------------------------------------------------------------------------------------------


def servers_of(client: Client) -> list[Server]:
    """The client's servers that the panel can reach over SSH, in a fixed order."""
    # guard: unscoped-ok: the servers of a client the caller already read through for_user
    rows = Server.objects.filter(client=client, archived_at__isnull=True, status__in=DELIVERY_STATUSES)
    return list(rows.order_by("label", "pk"))


def stored(client: Client, servers: list[Server]) -> dict:
    """server id -> what was read from it while it belonged to this client."""
    # guard: unscoped-ok: what was read from the servers of a client found through for_user
    rows = SiteSettings.objects.filter(server__in=servers, client=client).select_related("changed_by")
    return {row.server_id: row for row in rows}


def version_of(servers: list[Server], kept: dict) -> int:
    """One number for what a form was opened on: it differs as soon as a server, a value or a cut-off change does, and
    a read that finds the same values leaves it alone. Keyed, so that it tells nobody a payment number."""
    seen = []
    for server in servers:
        row = kept.get(server.pk)
        known = None if row is None or row.read_at is None else [row.contact, row.payment, row.unfinished]
        seen.append([str(server.pk), known])
    text = json.dumps(seen, sort_keys=True, separators=(",", ":"))
    return int(salted_hmac("deployments.site_settings", text, algorithm="sha256").hexdigest()[:12], 16)


def _job_data(row: SiteSettingsJob | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": str(row.pk),
        "action": row.action,
        "state": row.state,
        "result": row.result or None,
        "reason": row.reason or None,
        "field": row.field or None,
        "at": row.finished_at or row.created_at,
    }


def _server_data(
    server: Server, row: SiteSettings | None, job: SiteSettingsJob | None, change, *, payment: bool
) -> dict:
    last = row.last_read if row is not None else ""
    if last == NOT_OFFERED:
        state = "not_offered"
    elif last:  # the newest read failed
        state = "unreachable"
    else:
        state = "never_read" if row is None or row.read_at is None else "known"
    known = row is not None and row.read_at is not None
    return {
        "server": str(server.pk),
        "name": server.label,
        "stage": server.client.stage,
        "state": state,
        "read_at": row.read_at if known else None,
        "contact": row.contact if known else None,
        "payment": row.payment if known and payment else None,
        "unfinished_change": row.unfinished if state == "known" else None,
        "open_timed_exams": row.open_timed_exams if state == "known" else None,
        "changed_at": row.changed_at if row is not None else None,
        "changed_by": row.changed_by.name or row.changed_by.email if row is not None and row.changed_by else None,
        "job": _job_data(job),
        "last_change": _job_data(change),
    }


def view(user, client: Client) -> dict:
    held = rbac.effective_permissions(user)
    can = {"contact": CONTACT_EDIT in held, "payment": PAYMENT_EDIT in held}
    servers = servers_of(client)
    for server in servers:
        server.client = client
    kept = stored(client, servers)
    # guard: unscoped-ok: the newest job and the newest change of each server of a client found through for_user
    rows = SiteSettingsJob.objects.filter(client=client, server__in=servers)
    rows = rows.order_by("server_id", "-created_at").distinct("server_id")
    jobs = {job.server_id: job for job in rows}
    changes = {job.server_id: job for job in rows.filter(action=SiteSettingsJob.Action.SET)}
    return {
        "version": version_of(servers, kept),
        "can_edit": can,
        "servers": [
            _server_data(
                server, kept.get(server.pk), jobs.get(server.pk), changes.get(server.pk), payment=can["payment"]
            )
            for server in servers
        ],
    }


# --- asking ----------------------------------------------------------------------------------------------------------


def send(name: str, job_id) -> None:
    """Sends a task by name (deployments never imports remote). The id only."""
    from celery import current_app

    try:
        current_app.send_task(name, args=[str(job_id)])
    except Exception:  # the broker is down: the tick ends the job at its deadline; nothing ran
        logger.warning("could not queue %s for site settings job %s", name, job_id)


def queue_show(server: Server, client: Client, actor) -> SiteSettingsJob | None:
    """A read of one server, or None when one is under way already."""
    try:
        with transaction.atomic():
            row = SiteSettingsJob.objects.create(  # guard: unscoped-ok: the read of a server the caller may see
                server=server,
                client=client,
                action=SHOW,
                requested_by=actor,
                deadline=timezone.now() + QUEUE_LIMIT,
            )
    except IntegrityError:
        return None
    transaction.on_commit(lambda: send(SSH_SHOW, row.pk))
    return row


@audit.refusals("client.site_settings_read", target_type="client", target_arg="client")
def request_refresh(actor, client: Client, *, request=None) -> int:
    """Reads every server of the client again; returns how many reads were started. One that is under way already is
    left to finish."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if CONTACT_EDIT not in permissions and PAYMENT_EDIT not in permissions:
            raise Forbidden("You may not read the servers of this client.", "permission_denied")
        # guard: unscoped-ok: the client the view found through for_user, read again
        client = Client.objects.filter(pk=client.pk).first()
        if client is None:
            raise Conflict("The client no longer exists.", "not_found")
        if client.status == Client.Status.ARCHIVED:
            raise CheckRefused("This client is archived.", "client_archived")
        rbac.require_session(actor, request)
        started = [row for server in servers_of(client) if (row := queue_show(server, client, actor)) is not None]
        if started:
            audit.record(
                "client.site_settings_read", actor=actor, target_type="client", target_id=client.pk, request=request,
                details={"server_ids": [str(row.server_id) for row in started]},
            )  # fmt: skip
    return len(started)


# --- the worker's side -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    job_id: object
    server_id: object


def lock(pk) -> SiteSettingsJob | None:
    rows = SiteSettingsJob.objects.select_related("server", "client")  # guard: unscoped-ok: the task's own job
    return rows.select_for_update(no_key=True, of=("self",)).filter(pk=pk).first()


def reason_of(code: str) -> str:
    return UNREACHABLE if code in _NO_CONNECTION else INTERNAL


def _end(row: SiteSettingsJob, state: str, reason: str = "") -> None:
    row.state, row.reason = state, reason
    row.finished_at, row.deadline = timezone.now(), None
    row.save()


def _fail_read(row: SiteSettingsJob, reason: str) -> None:
    """The read failed: the values stay as they were, with their old time, and the server's line says so."""
    _end(row, J.FAILED, reason)
    read_failed(row, reason)


def read_failed(row: SiteSettingsJob, reason: str) -> None:
    # guard: unscoped-ok: system write of what the ssh-worker found on the job's server
    kept = SiteSettings.objects.filter(server_id=row.server_id, client_id=row.client_id)
    if not kept.update(last_read=reason, updated_at=timezone.now()):
        _save(row, last_read=reason, contact=None, payment=None, sha256="", unfinished=None, open_timed_exams=None,
              read_at=None, changed_at=None, changed_by=None)  # fmt: skip


def _save(row: SiteSettingsJob, **values) -> None:
    # guard: unscoped-ok: system write of what the ssh-worker found on the job's server
    SiteSettings.objects.update_or_create(server_id=row.server_id, defaults={"client_id": row.client_id, **values})


def claim(job_id) -> Claim | None:
    """The ssh-worker takes the job once. The server must still be the client's and its channel usable; otherwise the
    job ends and nothing is sent."""
    with transaction.atomic():
        row = lock(job_id)
        if row is None or row.state != J.QUEUED or row.action != SHOW:
            return None
        server, client = row.server, row.client
        if server.client_id != client.pk:  # moved meanwhile: nothing about it is this client's any more
            _end(row, J.FAILED, INTERNAL)
            return None
        try:
            prechecks.check_channel(client, server)
        except CheckRefused as exc:
            _fail_read(row, reason_of(exc.code))
            return None
        row.state = J.RUNNING
        row.deadline = timezone.now() + RUN_LIMIT
        row.save()
        return Claim(row.pk, row.server_id)


@dataclass(frozen=True)
class Answer:
    """The server's result line, checked. ``contact`` and ``payment`` are None together."""

    status: str
    exit_code: int
    reason: str
    contact: dict | None
    payment: dict | None
    sha256: str
    open_timed_exams: int | None
    field: str = ""


_WORD = re.compile(r"[a-z_]{1,48}")
_FIELD = re.compile(r"(contact|payment)\.[a-z_]{1,20}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")  # PostgreSQL keeps neither in JSON


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _block(value, names: tuple[str, ...]) -> dict:
    """A complete block: every name, each a text or None."""
    if not isinstance(value, dict) or set(value) != set(names):
        raise ValueError("block")
    for item in value.values():
        if item is not None and not (isinstance(item, str) and len(item) <= VALUE_MAX and not _UNSTORABLE.search(item)):
            raise ValueError("value")
    return {name: value[name] for name in names}


def parse_answer(lines: list[str], action: str, request_id: str) -> Answer | None:
    """The LAST line, one JSON object that answers this very request. None when anything is off."""
    try:
        data = json.loads(lines[-1], parse_constant=_reject_constant)
        if (data["step"], data["action"], data["request_id"]) != ("client-config", action, request_id):
            return None
        status, reason, code, exams = data["status"], data["reason"], data["exit_code"], data["open_timed_exams"]
        if not _WORD.fullmatch(status) or type(code) is not int:
            return None
        if reason is not None and not _WORD.fullmatch(reason):
            return None
        if exams is not None and (type(exams) is not int or not 0 <= exams < 10**9):
            return None
        field = data["field"]
        if field is not None and not _FIELD.fullmatch(field):
            return None
        contact = payment = None
        sha256 = ""
        if data["contact"] is not None or data["payment"] is not None:
            contact, payment = _block(data["contact"], CONTACT), _block(data["payment"], PAYMENT)
            sha256 = data["sha256"]
            if not _SHA256.fullmatch(sha256):
                return None
    except (IndexError, KeyError, TypeError, ValueError, RecursionError):
        return None
    return Answer(status, code, reason or "", contact, payment, sha256, exams, field or "")


UNFINISHED = "unfinished_change"  # an earlier change was cut off: the site may still run with the values before it


def understand(row: SiteSettingsJob, outcome, refusal: str, *, action: str) -> tuple[Answer | None, str]:
    """The answer of a read, or why there is none. 126 is the dispatcher's refusal: the server's scripts do not know the
    command."""
    if outcome is None:
        return None, reason_of(refusal)
    if outcome.lost:
        return None, NO_ANSWER
    if outcome.exit_status == DISPATCH_REJECTED:
        return None, NOT_OFFERED
    answer = parse_answer(outcome.lines, action, str(row.pk))
    if answer is None or answer.exit_code != outcome.exit_status:
        return None, NO_ANSWER
    if answer.status != "ok" or answer.exit_code != 0 or answer.contact is None or (
        answer.reason not in ("", UNFINISHED)
    ):  # fmt: skip
        known = {"release_too_old": NOT_OFFERED, "config": CONFIG, "wrong_client": CONFIG,
                 "deploy_running": DEPLOY_RUNNING}  # fmt: skip
        return None, known.get(answer.reason, INTERNAL)
    return answer, ""


def keep(row: SiteSettingsJob, answer: Answer, *, unfinished: bool | None = None) -> None:
    """The values of an answer are what the server has now."""
    # a server that another client had before: who changed its values there is not this client's business
    # guard: unscoped-ok: system read of the job's own server
    moved = SiteSettings.objects.filter(server_id=row.server_id).exclude(client_id=row.client_id).exists()
    _save(
        row, last_read="", contact=answer.contact, payment=answer.payment, sha256=answer.sha256,
        unfinished=answer.reason == UNFINISHED if unfinished is None else unfinished,
        open_timed_exams=answer.open_timed_exams, read_at=timezone.now(),
        **({"changed_at": None, "changed_by": None} if moved else {}),
    )  # fmt: skip


def record(job_id, outcome, *, refusal: str = "") -> None:
    """What the session of a read returned."""
    from . import site_changes

    with transaction.atomic():
        row = lock(job_id)
        if row is None or row.state != J.RUNNING or row.action != SHOW:
            return
        if row.server.client_id != row.client_id:
            _end(row, J.FAILED, INTERNAL)
            return
        answer, reason = understand(row, outcome, refusal, action=SHOW)
        if reason:
            _fail_read(row, reason)
            return
        keep(row, answer)
        _end(row, J.DONE)
        site_changes.settle(row)


def tick(now=None) -> int:
    """Beat, every minute: a read past its deadline ends ``no_answer``."""
    now = now or timezone.now()
    # guard: unscoped-ok: system sweep over the jobs past their deadline
    late = SiteSettingsJob.objects.filter(action=SHOW, state__in=SiteSettingsJob.ACTIVE, deadline__lte=now)
    done = 0
    for pk in list(late.values_list("pk", flat=True)):
        with transaction.atomic():
            row = lock(pk)
            if row is None or row.state not in SiteSettingsJob.ACTIVE or row.deadline > now:
                continue
            _fail_read(row, NO_ANSWER)
            done += 1
    return done
