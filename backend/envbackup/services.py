"""The sealed env backup vault (R27, decision 51). Writes run in one transaction in the global lock order
(DEVELOPMENT.md, "Lock order"): the actor's account row, the client row, the actor's session confirmed live, the audit
event last. Nothing here decrypts anything, and no error, log line or audit detail carries any part of an upload."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.security import constant_time_equals
from fleet.models import Client, Server
from notifications import services as alerts
from notifications.models import Severity, Subject
from rbac import services as rbac

from . import age
from .exceptions import Conflict, Forbidden, Invalid, NotFound
from .models import RestoreDrill, SealedCopy

UPLOAD_PURPOSE = "env_backups.upload"
DOWNLOAD_PURPOSE = "env_backups.download"
ALERT_KIND = "env_backup.drill_overdue"


def configured_tag() -> str:
    """The stanza tag of the company recovery key, or "" when ENV_BACKUP_RECIPIENT is unset or is not an ssh-ed25519
    public key (both turn uploading off)."""
    try:
        return age.recipient_tag(settings.ENV_BACKUP_RECIPIENT)
    except ValueError:
        return ""


def recovery_key_invalid() -> bool:
    """Something is set as the company recovery key, and it is not a public key that can be used."""
    return bool((settings.ENV_BACKUP_RECIPIENT or "").strip()) and not configured_tag()


def recovery_key() -> dict | None:
    """The company recovery key as the wizard names it: its public half's fingerprint, or None while it is not set."""
    try:
        return {"fingerprint": age.fingerprint(settings.ENV_BACKUP_RECIPIENT)}
    except ValueError:
        return None


def newest_copies(client_id, server_ids) -> dict:
    """``{server id: when its newest copy was stored}``, of this client's copies sealed to the key that is set
    now: what a server held for the client it was with before is not this one's."""
    # guard: unscoped-ok: a day for each server, for a caller that reads those servers; nothing of the copy
    rows = SealedCopy.objects.filter(client=client_id, server_id__in=server_ids, recipient_tag=configured_tag())
    return dict(rows.order_by().values("server_id").annotate(at=Max("created_at")).values_list("server_id", "at"))


def _require(permissions: dict, key: str) -> None:
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _step_up(actor, request, purpose: str) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), purpose)


def _lock_client(pk) -> Client:
    # guard: unscoped-ok: the actor's env_backups permission (scope all) was checked under the account lock
    client = Client.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if client is None:
        raise NotFound("This client does not exist.", "client_not_found")
    return client


def _scope(copy_or_client_id, server_id):
    # guard: unscoped-ok: the copies of one client and server, for a caller whose permission was checked
    return SealedCopy.objects.filter(client_id=copy_or_client_id, server_id=server_id)


@audit.refusals("env_backup.uploaded", target_type="client")
def upload(actor, client_id, *, blob: str, server_id=None, request=None) -> SealedCopy:
    try:
        return _upload(actor, client_id, blob=blob, server_id=server_id, request=request)
    except Invalid as exc:  # a plaintext or wrong-key upload is worth knowing about; only the code is kept
        audit.record(
            "env_backup.uploaded",
            actor=actor,
            target_type="client",
            target_id=client_id,
            outcome=audit.REFUSED,
            request=request,
            details={"refusal": exc.code},
        )
        raise


def _upload(actor, client_id, *, blob, server_id, request) -> SealedCopy:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "env_backups.upload")
        tag = configured_tag()
        if not tag:
            raise Conflict(
                "The vault is off: ENV_BACKUP_RECIPIENT is not set to the company's ssh-ed25519 public key.",
                "env_backup_off",
            )
        try:
            sealed = age.check(blob, tag)
        except age.Refused as exc:
            raise Invalid(exc.message, exc.code) from None
        client = _lock_client(client_id)
        # guard: unscoped-ok: a server of the locked client
        if server_id is not None and not Server.objects.filter(pk=server_id, client=client).exists():
            raise NotFound("This client has no such server.", "server_not_found")
        newest = _scope(client.pk, server_id).defer("armored").order_by("-number").first()
        if newest is not None and newest.sha256 == sealed.sha256:
            raise Conflict("This file is already the newest recovery copy.", "already_stored")
        _step_up(actor, request, UPLOAD_PURPOSE)
        copy = SealedCopy.objects.create(  # guard: unscoped-ok: system write under the actor and client locks
            client=client,
            server_id=server_id,
            number=newest.number + 1 if newest else 1,
            armored=sealed.text,
            sha256=sealed.sha256,
            size=sealed.size,
            recipient_tag=tag,
            uploaded_by=actor,
        )
        audit.record(
            "env_backup.uploaded",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details=details(copy),
        )
    return copy


def store_fetched(client_id, server_id, *, blob: str) -> SealedCopy | None:
    """A file the panel fetched from the client's server itself: the same checks as an upload, with no person and no
    code. None when it is the newest copy already. The caller records it (the ssh-worker writes no audit event)."""
    tag = configured_tag()
    if not tag:
        raise Conflict("The vault is off.", "env_backup_off")
    try:
        sealed = age.check(blob, tag)
    except age.Refused as exc:
        raise Invalid(exc.message, exc.code) from None
    with transaction.atomic():
        client = _lock_client(client_id)
        # guard: unscoped-ok: a server of the locked client
        if not Server.objects.filter(pk=server_id, client=client).exists():
            raise NotFound("This client has no such server.", "server_not_found")
        newest = _scope(client.pk, server_id).defer("armored").order_by("-number").first()
        if newest is not None and newest.sha256 == sealed.sha256:
            return None
        return SealedCopy.objects.create(  # guard: unscoped-ok: system write under the client lock
            client=client,
            server_id=server_id,
            number=newest.number + 1 if newest else 1,
            armored=sealed.text,
            sha256=sealed.sha256,
            size=sealed.size,
            recipient_tag=tag,
        )


def details(copy: SealedCopy) -> dict:
    return {
        "copy_id": str(copy.pk),
        "client_id": str(copy.client_id),
        "server_id": str(copy.server_id) if copy.server_id else None,
        "number": copy.number,
        "sha256": copy.sha256,
        "size": copy.size,
    }


@audit.refusals("env_backup.downloaded", target_type="env_backup")
def download(actor, copy_id, *, request=None) -> tuple[SealedCopy, str]:
    """The copy and its armored text, as stored. Audited before it is returned. Needs no recipient setting: recovering
    must not depend on the panel's configuration."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "env_backups.download")
        # guard: unscoped-ok: env_backups.download (scope all) checked under the account lock
        copy = SealedCopy.objects.select_related("client").filter(pk=copy_id).first()
        if copy is None:
            raise NotFound("This recovery copy does not exist.", "not_found")
        if not constant_time_equals(hashlib.sha256(copy.armored.encode()).hexdigest(), copy.sha256):
            raise Conflict("The stored file no longer matches its sha256. Do not rely on it.", "corrupt")
        _step_up(actor, request, DOWNLOAD_PURPOSE)
        audit.record(
            "env_backup.downloaded",
            actor=actor,
            target_type="env_backup",
            target_id=copy.pk,
            request=request,
            details=details(copy),
        )
    return copy, copy.armored


@audit.refusals("env_backup.drill_recorded", target_type="env_backup")
def record_drill(actor, copy_id, *, result: str, performed_on: date | None = None, request=None) -> RestoreDrill:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "env_backups.drill")
        # guard: unscoped-ok: env_backups.drill (scope all) checked under the account lock
        found = SealedCopy.objects.defer("armored").filter(pk=copy_id).first()
        if found is None:
            raise NotFound("This recovery copy does not exist.", "not_found")
        _lock_client(found.client_id)
        today = timezone.localdate()
        performed_on = performed_on or today
        if not timezone.localdate(found.created_at) <= performed_on <= today:
            raise Invalid("A drill is dated between the day the copy was uploaded and today.", "bad_date")
        rbac.require_session(actor, request)
        drill = RestoreDrill.objects.create(  # guard: unscoped-ok: system write under the actor and client locks
            copy=found, result=result, performed_on=performed_on, recorded_by=actor
        )
        audit.record(
            "env_backup.drill_recorded",
            actor=actor,
            target_type="env_backup",
            target_id=found.pk,
            request=request,
            details={**details(found), "result": result, "performed_on": performed_on.isoformat()},
        )
        _sync_alert(found.client_id, found.server_id, found.client.name)
    return drill


# --- drill state and alerts ------------------------------------------------------------------------------------------


def drill_state(first_uploaded: date, last: RestoreDrill | None, today: date) -> dict:
    """A scope (client and server) is due ENV_BACKUP_DRILL_DAYS after its last passed drill, or after its first upload
    when none was recorded; a failed last drill is overdue at once. A drill of any version counts."""
    days = timedelta(days=settings.ENV_BACKUP_DRILL_DAYS)
    if last is None:
        due = first_uploaded + days
    elif last.result == RestoreDrill.Result.PASSED:
        due = last.performed_on + days
    else:
        due = last.performed_on
    failed = last is not None and last.result == RestoreDrill.Result.FAILED
    return {"drill_due_on": due, "drill_overdue": failed or today > due}


def scope_states(copies, drills) -> dict[tuple, dict]:
    """By (client_id, server_id): the newest copy, its status and the drill state. ``copies`` and ``drills`` are the
    caller's own (scoped) querysets."""
    today = timezone.localdate()
    tag = configured_tag()
    found: dict[tuple, dict] = {}
    for copy in copies.defer("armored").order_by("number"):
        entry = found.setdefault((copy.client_id, copy.server_id), {"first": timezone.localdate(copy.created_at)})
        entry["latest"], entry["last"] = copy, None
    for drill in drills.select_related("copy").defer("copy__armored").order_by("performed_on", "created_at"):
        entry = found.get((drill.copy.client_id, drill.copy.server_id))
        if entry is not None:
            entry["last"] = drill
    for entry in found.values():
        entry.update(drill_state(entry.pop("first"), entry["last"], today))
        entry["recipient_current"] = entry["latest"].recipient_tag == tag if tag else None
    return found


def _dedupe(client_id, server_id) -> str:
    return f"{ALERT_KIND}:{client_id}:{server_id or '-'}"


def _sync_alert(client_id, server_id, client_name: str, *, state: dict | None = None, archived: bool = False) -> None:
    if state is None:
        copies = _scope(client_id, server_id)
        # guard: unscoped-ok: a system read of the drills of one scope, to open or close its alert
        drills = RestoreDrill.objects.filter(copy__client_id=client_id, copy__server_id=server_id)
        state = scope_states(copies, drills).get((client_id, server_id))
    if state is None or archived or not state["drill_overdue"]:
        alerts.resolve_alert(_dedupe(client_id, server_id))
        return
    alerts.open_alert(
        ALERT_KIND,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=client_id,
        dedupe=_dedupe(client_id, server_id),
        text=f"The restore drill of {client_name}'s sealed env backup is overdue or failed.",
    )


def check_drills() -> int:
    """The daily sweep: opens or closes each scope's overdue alert. Returns the number of overdue scopes."""
    # guard: unscoped-ok: a system sweep over every recovery copy (no user, no listing)
    states = scope_states(SealedCopy.objects.all(), RestoreDrill.objects.all())
    overdue = 0
    for (client_id, server_id), state in states.items():
        # guard: unscoped-ok: the client of a swept scope, for its name in the alert
        client = Client.objects.get(pk=client_id)
        archived = client.status == Client.Status.ARCHIVED
        _sync_alert(client_id, server_id, client.name, state=state, archived=archived)
        overdue += state["drill_overdue"] and not archived
    return overdue
