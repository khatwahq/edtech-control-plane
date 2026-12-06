"""Report tokens (design/observability.md §5.1, as decided on 2026-12-06): issue, rotate, revoke.

A token is ``<key_id>.<secret>``: ``key_id`` 12 random letters and digits (public, the lookup key), ``secret`` 32
random bytes in base64url. The panel stores the key id and ``SHA-256(secret)`` only; the bearer string exists in the
panel's memory while the answer that carries it is built, and nowhere else: never logged, audited or put in an alert.

Until the SSH delivery exists (O2b), a new token is **shown once to an Owner** who installs it on the server by hand:
issue and rotate need ``servers.secrets`` (dangerous), an Owner, and a fresh step-up (purpose ``servers.secrets``)
each time. Revoke needs ``servers.secrets`` and a fresh step-up, not an Owner, so a suspected compromise can be cut by
whoever holds the permission. All three are audited with the server and key ids only.

Rotation: the new token is live next to the old one; the old one is revoked by the system when the first report signed
with the new one arrives. No report within 24 h opens a warning; none within 7 days revokes the new token (the old one
keeps working) and opens a warning (decided 2026-12-06, PR #29 note 3).

Lock order: the actor (step 1), the ``Server`` row (step 2b), then the server's ``ReportToken`` rows (step 2e), the
session (step 3), then the audit event.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
import string
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet.models import Server
from rbac import services as rbac

from .exceptions import Conflict, Forbidden
from .models import ReportToken

PURPOSE = "servers.secrets"
PERMISSION = "servers.secrets"
IN_SERVICE = (Server.Status.PROVISIONED, Server.Status.READY, Server.Status.MAINTENANCE)
_ALPHABET = string.ascii_letters + string.digits
BEARER = re.compile(r"^Bearer (?P<key_id>[A-Za-z0-9]{12})\.(?P<secret>[A-Za-z0-9_-]{43})$")


@dataclass(frozen=True)
class Issued:
    """What issue and rotate return: the row, and the bearer string to show once."""

    token: ReportToken
    bearer: str


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("ascii")).hexdigest()


def _new(server: Server, actor, replaces: ReportToken | None = None) -> Issued:
    secret = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
    while True:
        key_id = "".join(secrets.choice(_ALPHABET) for _ in range(12))
        # guard: unscoped-ok: a uniqueness check on a random id
        if not ReportToken.objects.filter(key_id=key_id).exists():
            break
    token = ReportToken.objects.create(  # guard: unscoped-ok: system write under the server lock
        server=server, key_id=key_id, secret_sha256=digest(secret), created_by=actor, replaces=replaces
    )
    return Issued(token, f"{key_id}.{secret}")


def _session(request):
    return getattr(request, "staff_session", None)


def _require(permissions: dict, key: str) -> None:
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _lock_server(server_id) -> Server:
    # guard: unscoped-ok: the server the caller found through for_user, locked (step 2b)
    server = Server.objects.select_for_update(no_key=True).filter(pk=server_id).first()
    if server is None:
        raise Conflict("The server no longer exists.", "not_found")
    return server


def live_tokens(server_id, *, lock: bool = False) -> list[ReportToken]:
    # guard: unscoped-ok: the tokens of a server the caller holds locked, or a system read
    rows = ReportToken.objects.filter(server_id=server_id, revoked_at__isnull=True).order_by("created_at", "id")
    return list(rows.select_for_update(no_key=True) if lock else rows)


def _in_service(server: Server) -> None:
    if server.archived_at is not None or server.status not in IN_SERVICE:
        raise Conflict("Only a provisioned, ready or maintenance server can have a report token.", "not_in_service")


def _owner_step(actor, permissions: dict, request) -> None:
    _require(permissions, PERMISSION)
    if not rbac.is_owner(actor):
        raise Forbidden("Until tokens are delivered over SSH, only an Owner can see a new one.", "token_owner_required")


@audit.refusals("report_token.issued", target_type="server", target_arg="server")
def issue(actor, server: Server, *, request=None) -> Issued:
    """The server's first token (or a new one after a revoke), shown once."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _owner_step(actor, permissions, request)
        server = _lock_server(server.pk)
        _in_service(server)
        if live_tokens(server.pk, lock=True):
            raise Conflict("The server already has a report token: rotate or revoke it.", "token_exists")
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        issued = _new(server, actor)
        audit.record(
            "report_token.issued",
            actor=actor,
            target_type="server",
            target_id=server.pk,
            request=request,
            details={"public_id": issued.token.key_id},
        )
    return issued


@audit.refusals("report_token.rotated", target_type="server", target_arg="server")
def rotate(actor, server: Server, *, request=None) -> Issued:
    """A replacement for the server's live token, shown once; the old one ends when the new one first reports."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _owner_step(actor, permissions, request)
        server = _lock_server(server.pk)
        _in_service(server)
        live = live_tokens(server.pk, lock=True)
        if not live:
            raise Conflict("The server has no report token: issue one.", "no_token")
        if len(live) > 1:
            raise Conflict("A rotation is already waiting for its first report.", "rotation_pending")
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        issued = _new(server, actor, replaces=live[0])
        audit.record(
            "report_token.rotated",
            actor=actor,
            target_type="server",
            target_id=server.pk,
            request=request,
            details={"public_id": issued.token.key_id, "replaces": live[0].key_id},
        )
    return issued


@audit.refusals("report_token.revoked", target_type="server", target_arg="server")
def revoke(actor, server: Server, *, request=None) -> list[str]:
    """Every live token of the server, at once (a suspected compromise). The server is silent until a new one is
    installed. Returns the key ids revoked."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, PERMISSION)
        server = _lock_server(server.pk)
        live = live_tokens(server.pk, lock=True)
        if not live:
            raise Conflict("The server has no live report token.", "no_token")
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        ended = end(live, ReportToken.End.REVOKED)
        audit.record(
            "report_token.revoked",
            actor=actor,
            target_type="server",
            target_id=server.pk,
            request=request,
            details={"public_ids": ended, "reason": ReportToken.End.REVOKED},
        )
    return ended


def end(tokens: list[ReportToken], reason: str) -> list[str]:
    """Revokes ``tokens`` (rows the caller holds locked) with ``reason``. The caller records the audit event."""
    now = timezone.now()
    for token in tokens:
        token.revoked_at, token.ended = now, reason
        token.save(update_fields=["revoked_at", "ended", "updated_at"])
    return [token.key_id for token in tokens]


def end_by_system(server_id, tokens: list[ReportToken], reason: str) -> None:
    """The system's revoke (a confirmed rotation, an unconfirmed one after 7 days, a server out of service)."""
    if not tokens:
        return
    ended = end(tokens, reason)
    audit.record(
        "report_token.revoked",
        actor=audit.SYSTEM,
        target_type="server",
        target_id=server_id,
        details={"public_ids": ended, "reason": reason},
    )
