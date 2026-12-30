"""Making a server's two SSH keys from the panel (docs/design/prepare-server.md §2): the one-time provisioning key and
the lasting ``edtech-ops`` key.

An Owner asks (:func:`request`, step-up ``deploy.provision``). The ssh-worker, the only process with ``SSH_KEK``,
generates and encrypts them (``remote.prepare_jobs.make_keys`` → :func:`make`), so a private half never leaves it: the
web sees the public line and the fingerprint only. The host command ``ssh_key`` still works and is still the only way to
rotate or destroy a key.

Only what is missing is made: a working key is never replaced, except the provisioning key when the Owner asks for a new
one. Refused while the server is being prepared or deployed: replacing the key then could leave the old line on it."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator

from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet import services as fleet
from fleet.models import Server, ServerCredential
from rbac import services as rbac

from . import provisioning
from .exceptions import Conflict
from .models import ServerKeyRequest

logger = logging.getLogger(__name__)

TASK = "remote.prepare_jobs.make_keys"
S = ServerKeyRequest.State
KINDS = {ServerCredential.Kind.SSH_BOOTSTRAP: "bootstrap", ServerCredential.Kind.SSH_EDTECH_OPS: "edtech-ops"}
# Every ``failure_code`` a request can end with (the frontend has a sentence for each).
FAILURE_CODES = (
    "timeout", "requester_not_owner", "server_archived", "server_state", "prepare_in_progress", "server_busy",
    "not_ssh_worker", "worker_error",
)  # fmt: skip


def _problems(server: Server) -> Iterator[Conflict]:
    """A key may be made before the server has a client or an address: the provider asks for it when it is ordered."""
    if server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED:
        yield Conflict("An archived or decommissioned server gets no SSH key.", "server_archived")
    elif server.status not in provisioning.STATES:
        yield Conflict("Only a planned or provisioned server gets its keys here.", "server_state")
    yield from provisioning._busy_problems(server)


def _missing(server_id, *, new_provisioning_key: bool) -> list[str]:
    now = timezone.now()
    out = []
    key = fleet.active_ssh_key(server_id, ServerCredential.Kind.SSH_BOOTSTRAP)
    if key is None or new_provisioning_key or key.expires_at is None or key.expires_at <= now:
        out.append(ServerCredential.Kind.SSH_BOOTSTRAP)
    if fleet.active_ssh_key(server_id, ServerCredential.Kind.SSH_EDTECH_OPS) is None:
        out.append(ServerCredential.Kind.SSH_EDTECH_OPS)
    return out


@audit.refusals("server.ssh_keys_requested", target_type="server", target_arg="server")
def request(actor, server: Server, *, new_provisioning_key: bool = False, request=None) -> ServerKeyRequest:
    """Queues the making of the server's missing keys. Asking again while one waits sends the same request again (the
    queue may have lost it): the ssh-worker does it once."""
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        provisioning._owner(actor)
        server = provisioning._lock_server(server.pk)
        problem = next(_problems(server), None)
        if problem is not None:
            raise problem
        if not _missing(server.pk, new_provisioning_key=new_provisioning_key):
            raise Conflict("This server already has both keys.", "keys_ready")
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), provisioning.PURPOSE)
        now = timezone.now()
        # guard: unscoped-ok: the waiting request of the server, under the server's lock
        row = ServerKeyRequest.objects.filter(server=server, state=S.REQUESTED).first()
        if row is None:
            row = ServerKeyRequest(server=server)
        row.requested_by, row.deadline = actor, now + provisioning.QUEUE_LIMIT
        row.replace_root = row.replace_root or new_provisioning_key
        row.save()
        audit.record(
            "server.ssh_keys_requested", actor=actor, target_type="server", target_id=server.pk, request=request,
            details={"request_id": str(row.pk), "replace": row.replace_root},
        )  # fmt: skip
        transaction.on_commit(lambda: _send(row.pk))
    return row


def _send(request_id) -> None:
    from celery import current_app

    try:
        current_app.send_task(TASK, args=[str(request_id)])
    except Exception:  # the broker is down: nothing was made; the Owner asks again
        logger.warning("could not queue the SSH keys of request %s", request_id)


def latest(server: Server) -> dict | None:
    """The server's newest request for the dialog. One that waited past its deadline reads as failed: the ssh-worker
    would refuse it."""
    # guard: unscoped-ok: an Owner (checked by the view) reads any server
    row = ServerKeyRequest.objects.filter(server=server).order_by("-created_at").first()
    if row is None:
        return None
    late = row.state == S.REQUESTED and row.deadline <= timezone.now()
    return {
        "state": S.FAILED.value if late else row.state,
        "failure_code": "timeout" if late else row.failure_code,
        "requested_at": row.updated_at if row.state == S.REQUESTED else row.created_at,
        "finished_at": row.finished_at,
    }


# --- the ssh-worker ---------------------------------------------------------------------------------------------------


def _end(row: ServerKeyRequest, code: str = "") -> None:
    row.state, row.failure_code, row.finished_at = S.FAILED if code else S.OK, code, timezone.now()
    row.save(update_fields=["state", "failure_code", "finished_at", "updated_at"])
    audit.record(
        "server.ssh_keys_ended", actor=audit.SYSTEM, target_type="server", target_id=row.server_id,
        outcome=audit.REFUSED if code else audit.SUCCESS,
        details={"request_id": str(row.pk), "result": code or S.OK.value},
    )  # fmt: skip


def _lock(request_id) -> ServerKeyRequest | None:
    # guard: unscoped-ok: the ssh-worker's own task, by its id
    rows = ServerKeyRequest.objects.select_for_update(no_key=True, of=("self",)).select_related("requested_by")
    return rows.filter(pk=request_id, state=S.REQUESTED).first()


def make(request_id, generate: Callable) -> None:
    """In the ssh-worker: everything is checked again, then the missing keys are made and stored, with the request's
    end, in one transaction: both or none. ``generate(comment)`` is ``remote.keys.generate``. A repeated task does
    nothing."""
    # guard: unscoped-ok: the ssh-worker's own task, by its id; locked below, after the server (the web's order)
    server_id = ServerKeyRequest.objects.filter(pk=request_id).values_list("server_id", flat=True).first()
    if server_id is None:
        return
    with transaction.atomic():
        server = provisioning._lock_server(server_id)
        row = _lock(request_id)
        if row is None:
            return
        if row.deadline <= timezone.now():
            return _end(row, "timeout")
        if not rbac.is_owner(row.requested_by):
            return _end(row, "requester_not_owner")
        problem = next(_problems(server), None)
        if problem is not None:
            return _end(row, problem.code)
        for kind in _missing(server.pk, new_provisioning_key=row.replace_root):
            new = generate(f"cp-{KINDS[kind]}-{server.label}")
            fleet.add_ssh_key(
                server.pk, kind, public_key=new.public_key, fingerprint=new.fingerprint, private_key=new.private_key,
                replace=kind in (ServerCredential.Kind.SSH_BOOTSTRAP,), actor=audit.SYSTEM,
            )  # fmt: skip
        _end(row)


def fail(request_id, code: str) -> None:
    with transaction.atomic():
        row = _lock(request_id)
        if row is not None:
            _end(row, code)
