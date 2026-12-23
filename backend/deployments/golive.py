"""The ``uat -> live`` transition (PHASES.md, "Gate: first live client"; SECURITY_AND_PERMISSIONS.md §4.4; DATA_MODEL.md
§2.1). ``go_live`` is the only caller of ``fleet.services.mark_live``, the only writer of ``stage = live`` and
``went_live_at``: it needs ``clients.go_live``, a fresh step-up, the client's slug typed, the UAT sign-off and:

| code | check |
| --- | --- |
| ``already_live`` | not live with a go-live record already |
| ``golive_client_not_active`` | the client is active |
| ``client_busy`` | no deployment of the client is unfinished, ``unknown`` and ``needs_human`` included: what was asked
for in UAT never runs on a live client |
| ``golive_no_server`` | at least one server in service |
| ``golive_server_unproven`` | **the gate**, on every server in service: its last run is ``verified``, of the release it
has installed, whose signed ``release.json`` the panel verified, and the server itself said it checked it (P10) |
| ``offsite_backup_missing`` | every server in service has an ok off-site backup of the last 26 hours. Not a hard block:
an Owner may go live without it with a written reason (``owner_required`` for anybody else) |
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from audit import services as audit
from core import mail_ar
from core.mail_ar import Ar
from fleet import services as fleet
from fleet.models import Client, Server
from monitoring.models import BackupRun
from rbac import services as rbac
from releases.models import SignatureState

from . import prechecks
from .exceptions import Conflict, Forbidden, Invalid
from .models import Deployment, GoLive
from .services import _audited, _lock_client, _require_readers, _session

PERMISSION = PURPOSE = "clients.go_live"
_MESSAGES = {
    "already_live": "This client is already live.",
    "golive_client_not_active": "Only an active client can go live.",
    "client_busy": "A deployment of this client is unfinished or unclear: settle it before the client goes live.",
    "golive_no_server": "The client has no server in service.",
    "golive_server_unproven": "A server has no verified deployment of its installed release with a signed "
    "release.json that the server itself checked: deploy a signed release to it in UAT first.",
    "offsite_backup_missing": "A server has no ok off-site backup in the last 26 hours. An Owner may go live anyway "
    "with a written reason.",
}


@dataclass(frozen=True)
class ServerState:
    server: Server
    deployment: Deployment | None  # the proof, or None
    offsite_backup: bool


def _proof(client: Client, server: Server) -> Deployment | None:
    last = (
        # guard: unscoped-ok: the last run on the server (a system read), for the go-live gate
        Deployment.objects.filter(client=client, server=server, started_at__isnull=False)
        .select_related("release")
        .order_by("-started_at", "-created_at")
        .first()
    )
    proven = (
        last is not None
        and last.state == Deployment.State.VERIFIED
        and last.server_verified
        and last.release_id == server.installed_release_id
        and last.release.release_signature in (SignatureState.VERIFIED,)
        and not last.release.integrity_alert
    )
    return last if proven else None


def _offsite_ok(server: Server) -> bool:
    since = timezone.now() - prechecks.BACKUP_FRESH
    # guard: unscoped-ok: the server's recent off-site backups (a system read), for the go-live checklist
    recent = BackupRun.objects.filter(server=server, kind=BackupRun.Kind.OFFSITE, ok=True, stamp__gte=since)
    return recent.exists()


def server_states(client: Client, *, lock: bool = False) -> list[ServerState]:
    # guard: unscoped-ok: the servers in service of a client the view found through for_user
    servers = Server.objects.filter(client=client, archived_at__isnull=True, status__in=prechecks.IN_SERVICE)
    if lock:
        servers = servers.select_for_update(no_key=True)
    return [ServerState(server, _proof(client, server), _offsite_ok(server)) for server in servers.order_by("pk")]


def _busy(client: Client) -> bool:
    # guard: unscoped-ok: whether any deployment of the client is unfinished (a system read)
    return Deployment.objects.filter(client=client, state__in=Deployment.ACTIVE).exists()


def checklist(client: Client) -> list[dict]:
    """What ``go_live`` would check now, for the screen. Read only; the sign-off is given with the request."""
    states = server_states(client)
    return [
        {"code": "golive_client_not_active", "ok": client.status == Client.Status.ACTIVE},
        {"code": "client_busy", "ok": not _busy(client)},
        {"code": "golive_no_server", "ok": bool(states)},
        {"code": "golive_server_unproven", "ok": bool(states) and all(s.deployment for s in states)},
        {"code": "offsite_backup_missing", "ok": bool(states) and all(s.offsite_backup for s in states),
         "owner_may_override": True},
    ]  # fmt: skip


def _entry(state: ServerState) -> dict:
    row = state.deployment
    return {"server": str(state.server.pk), "deployment": str(row.pk), "tag": row.release.tag}


def _refuse(code: str):
    raise prechecks.CheckRefused(_MESSAGES[code], code)


@_audited("client.went_live")
def go_live(
    actor, client: Client, *, confirm_slug: str, signed_off_on, signoff_note: str, override_reason: str = "",
    request=None,
) -> GoLive:  # fmt: skip
    """UAT -> Live, once. ``signed_off_on`` and ``signoff_note``: the client's UAT sign-off. ``override_reason``: an
    Owner's written reason to go live without a recent off-site backup (ignored when there is one)."""
    signoff_note, override_reason = (signoff_note or "").strip(), (override_reason or "").strip()
    errors = {}
    if not signoff_note:
        errors["signoff_note"] = ["Say who signed off the UAT, and how."]
    if signed_off_on > timezone.localdate():
        errors["signed_off_on"] = ["Cannot be in the future."]
    if errors:
        raise ValidationError(errors)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if PERMISSION not in permissions:
            raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
        _require_readers(permissions)
        client = _lock_client(client.pk)
        if (confirm_slug or "").strip() not in (client.slug,):
            raise Invalid("Type the client's slug exactly to confirm.", "confirmation_mismatch")
        if client.went_live_at is not None:
            _refuse("already_live")
        if client.status != Client.Status.ACTIVE:
            _refuse("golive_client_not_active")
        if _busy(client):
            _refuse("client_busy")
        states = server_states(client, lock=True)
        if not states:
            _refuse("golive_no_server")
        if not all(state.deployment for state in states):
            _refuse("golive_server_unproven")
        waived = not all(state.offsite_backup for state in states)
        if waived:
            if not override_reason:
                _refuse("offsite_backup_missing")
            if not rbac.is_owner(actor):
                raise Forbidden("Only an Owner may go live without an off-site backup.", "owner_required")
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        offsite = GoLive.OffsiteBackup.WAIVED if waived else GoLive.OffsiteBackup.OK
        try:
            with transaction.atomic():
                record = GoLive.objects.create(  # guard: unscoped-ok: system write under the locks
                    client=client, actor=actor, signed_off_on=signed_off_on, signoff_note=signoff_note,
                    offsite_backup=offsite, override_reason=override_reason if waived else "",
                    proof=[_entry(state) for state in states],
                )  # fmt: skip
        except IntegrityError:
            raise Conflict(_MESSAGES["already_live"], "already_live") from None
        fleet.mark_live(client, offsite_backup_waived=waived)
        audit.record(
            "client.went_live", actor=actor, target_type="client", target_id=client.pk, request=request,
            details={
                "gate": "passed", "signed_off_on": signed_off_on.isoformat(), "offsite_backup": str(offsite),
                "reason_given": waived, "server_ids": [str(s.server.pk) for s in states],
                "deployment_ids": [str(s.deployment.pk) for s in states],
            },
        )  # fmt: skip
        subject = f"{client.name} is now live"
        body = f"{actor.email} moved the client {client.name} from UAT to Live. UAT sign-off: {signed_off_on}."
        if waived:
            body += " WARNING: no recent off-site backup. The Owner's written reason is in the panel."
        body_ar = f"{actor.email} نقل العميل {client.name} من UAT إلى Live.\nتوقيع UAT: {mail_ar.ltr(signed_off_on)}"
        if waived:
            body_ar += "\nتحذير: مفيش نسخة احتياطية حديثة خارج السيرفر. سبب المالك مكتوب في اللوحة."
        ar = Ar(f"{client.name} بقى Live", body_ar)
        transaction.on_commit(lambda: accounts.notify_owners(subject, body, ar=ar))
    return record
