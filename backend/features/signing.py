"""Signing requests on the web side, and the signer's events on the default worker (decision 36, design/signer.md §4).

``web`` never signs (it has no ``SIGN_KEK``): ``request_signing`` turns a client's chosen package (#48) into a
``SigningRequest`` and queues ``features.sign(id)`` on the signer's queue; ``cancel`` lets an Owner cancel one that is
waiting or held. Both are audited here (web has ``DATA_KEK``). The signer re-checks everything itself
(``features.signer``).

``chain_sign_events`` runs in the default ``worker``: each ``SignEvent`` row the signer (or a features host command)
wrote becomes one audit event, and where the row says so the critical alert (the hold notice, with Telegram) and the
notice to every Owner (in-app and email).

Lock order: the actor (step 1), the ``Client`` row, the ``ChosenPackage`` or ``SigningRequest`` row (step 2), the
session (step 3), the step-up, then the audit event.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet.models import Client
from notifications import services as notifications
from notifications.models import Severity, Subject
from rbac import services as rbac

from . import screens, tasks
from .exceptions import Conflict, Forbidden, RotationRefused
from .models import SIGN, MacRotation, SignEvent, SigningRequest
from .services import _check_version, _clean_reason, _lock_choice, _lock_client, _require, _require_client_reader
from .services import check_set as _check_set
from .suspension import waiting as suspension_waiting

logger = logging.getLogger("features.signing")

SIGN_PURPOSE = "features.sign"
MAC_ROTATION_PURPOSE = "features.mac_rotation"  # GAP 7: an Owner moves a client from the Mac key (owner answer Q1)
CANCEL_PURPOSE = "features.hold_cancel"
HOLD_ALERT = "features.hold"


def hold_dedupe(request_id) -> str:
    return f"{HOLD_ALERT}:request:{request_id}"  # the same value as features.signer.hold_dedupe


def _queue(request_id) -> None:
    try:
        tasks.sign.delay(str(request_id))
    except Exception:  # the broker is down: the signer's sweep (features.sign_due) takes it within minutes
        logger.warning("could not queue features.sign for %s; the signer's sweep will take it", request_id)


@audit.refusals("features.sign_requested", target_type="client", target_arg="client")
def request_signing(actor, client: Client, *, reason: str, version: int | None, request=None) -> SigningRequest:
    """Asks the signer to sign ``client``'s chosen set (``kind=sign``). Needs ``features.sign``, a client reader, the
    chosen package's version (428 / 409), a written reason and a fresh step-up (purpose ``features.sign``), whose time
    is recorded: the signer checks it was fresh now, not when it signs."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, SIGN)
        _require_client_reader(permissions)
        client = _lock_client(client.pk)
        if suspension_waiting(client) is not None:  # the signer refuses it too (``signer.plan``)
            raise Conflict(
                "A suspend or un-suspend of this client is still waiting for the signer, and it goes first. Ask for "
                "the file again once the client is active: a suspended client's suspension has to be ended first.",
                "suspension_waiting",
            )
        if client.status == Client.Status.SUSPENDED:  # also after a suspend was cancelled: the status stays
            raise Conflict(
                "This client is suspended. End the suspension first, then ask for the file.", "end_suspension_first"
            )
        choice = _lock_choice(client.pk)
        _check_version(version, choice.version if choice else 0)
        if choice is None:
            raise Conflict("Choose a package for this client first.", "no_chosen_package")
        reason = _clean_reason(reason)
        features = _check_set(list(choice.features))  # the catalog may have changed since it was chosen
        screens.check(client, features)  # and so may the screens of its servers
        rbac.require_session(actor, request)
        session = getattr(request, "staff_session", None)
        step_up_at = accounts.take_step_up(session, SIGN_PURPOSE)
        row = SigningRequest.objects.create(  # guard: unscoped-ok: system write under the actor and client locks
            client=client,
            kind=SigningRequest.Kind.SIGN,
            features=features,
            package_id=choice.package_id,
            package_version=choice.package_version,
            reason=reason,
            requested_by=actor,
            step_up_session_ref=session.pk,
            step_up_at=step_up_at,
        )
        audit.record(
            "features.sign_requested",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={
                "request_id": row.pk,
                "kind": row.kind,
                "features": features,
                "package_id": row.package_id,
                "package_version": row.package_version,
                "reason_given": True,
            },
        )
        transaction.on_commit(lambda: _queue(row.pk))
    return row


@audit.refusals("features.sign_cancelled", target_type="signing_request", target_arg="signing_request")
def cancel(actor, signing_request: SigningRequest, *, request=None) -> SigningRequest:
    """An Owner cancels a request the signer has not decided yet (waiting, or in its hold), with a step-up (purpose
    ``features.hold_cancel``). The signer takes the client's lock first too, so a cancel and a signing never cross."""
    with transaction.atomic():
        actor, _ = rbac.lock_actor(actor)
        if not rbac.is_owner(actor):
            raise Forbidden("Only an Owner can cancel a signing request.", "owner_required")
        # guard: unscoped-ok: the request's client, locked first (the signer's lock order)
        client = Client.objects.select_for_update(no_key=True).filter(pk=signing_request.client_id).first()
        # guard: unscoped-ok: the request the Owner named, locked
        row = SigningRequest.objects.select_for_update(no_key=True).get(pk=signing_request.pk)
        if row.state not in (SigningRequest.State.PENDING, SigningRequest.State.HELD):
            raise Conflict("This request is already decided.", "not_cancellable")
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), CANCEL_PURPOSE)
        row.state, row.cancelled_by, row.decided_at = SigningRequest.State.CANCELLED, actor, timezone.now()
        row.save(update_fields=["state", "cancelled_by", "decided_at", "updated_at"])
        # GAP 7: an uploaded Mac rotation is cancelled with its request (nothing was signed or sent)
        # guard: unscoped-ok: the rotation of the request the Owner cancelled, under the same locks
        MacRotation.objects.filter(request=row, state=MacRotation.State.HELD).update(
            state=MacRotation.State.CANCELLED, updated_at=timezone.now()
        )
        notifications.resolve_alert(hold_dedupe(row.pk))
        audit.record(
            "features.sign_cancelled",
            actor=actor,
            target_type="client",
            target_id=row.client_id,
            request=request,
            details={"request_id": row.pk, "kind": row.kind},
        )
        if row.kind in CANCEL_NOTICE_KINDS and client is not None:
            subject, text = _cancel_notice(client, row, actor)
            # every Owner, on the request notice's channels: in-app and email, and Telegram (owner, 17 Dec 12:29)
            transaction.on_commit(lambda: accounts.notify_owners(subject, text))
            transaction.on_commit(lambda: accounts.alert_telegram(Severity.CRITICAL, text))
    return row


# A cancelled suspend or un-suspend is told to every Owner, like the request itself (owner, 17 Dec 12:29). The other
# kinds (a removal, a rotation) are audited and shown on the Features file tab, as before.
CANCEL_NOTICE_KINDS = (SigningRequest.Kind.SUSPEND, SigningRequest.Kind.UNSUSPEND)


def _cancel_notice(client: Client, row: SigningRequest, actor) -> tuple[str, str]:
    """The cancel notice: the client, who cancelled and when (Cairo time). Never a reason: a cancel has none."""
    what = "Suspension" if row.kind == SigningRequest.Kind.SUSPEND else "Un-suspension"
    when = timezone.localtime(row.decided_at).strftime("%-d %b %Y, %H:%M")
    subject = f"{what} of {client.name} cancelled"[:200]
    text = (
        f"{what} of {client.name} ({client.slug}) cancelled by {actor.email} on {when} (Cairo time), before the "
        "signer signed it. Nothing was signed or sent: the client's servers keep their current features file."
    )
    return subject, text


# --- GAP 7: a rotation the owner signed on his Mac (design/signer.md §6.4, §6.6) -------------------------------------

# A plain sentence per refusal code (the screen shows its own copy of these, frontend packages/refusals.ts).
MAC_ROTATION_MESSAGES = {
    "too_large": "The file is larger than 65 536 bytes: it is not a rotation file.",
    "bad_json": "The file is not readable JSON: upload the rotation.json the Mac wrote, unchanged.",
    "bad_format": "This is not a key rotation file (edtech-features-rotation/1).",
    "unsigned": "The file has no signature.",
    "bad_encoding": "The file's payload or signature is damaged.",
    "no_envelope_end": "The file was reformatted: upload the rotation.json the Mac wrote, byte for byte.",
    "no_mac_key": "The panel has no copy of the Mac's public key yet (features_key add-external).",
    "mac_key_retired": "The Mac key is recorded as destroyed: the panel accepts nothing it signs.",
    "bad_signature": "The signature does not verify with the Mac's public key: this file was not signed by the Mac "
    "key, or it was changed.",
    "bad_payload": "The rotation's content is malformed.",
    "wrong_client": "This rotation was signed for another client.",
    "stale_rotation": "The rotation names another old key than the Mac key that signed it.",
    "bad_new_key": "The rotation's new key is malformed, or its fingerprint does not match it.",
    "same_key": "The rotation moves to the key it was signed with.",
    "not_yet_valid": "The rotation is dated in the future: check the Mac's clock and sign it again.",
    "expired": "The rotation has expired: sign a new one on the Mac.",
    "lifetime_too_long": "The rotation is valid for more than 7 days, which the servers refuse.",
    "no_active_key": "The panel has no active signing key yet.",
    "not_panel_key": "The rotation's new key is not the panel's active signing key: sign it again on the Mac with the "
    "panel's public key.",
    "expires_too_soon": "The rotation expires before its hold ends and it can be delivered: sign a new one on the Mac.",
    "already_uploaded": "This exact rotation file was already uploaded: it cannot be used twice.",
    "rotation_pending": "A key move for this client is already under way.",
    "already_on_panel_key": "This client's servers already trust the panel's key.",
    "client_suspended": "This client is suspended: move it to the panel's key after the suspension ends.",
    "file_pending": "A features file for this client is still waiting for its delivery.",
    "request_pending": "A signing request for this client is still waiting.",
    "no_server": "This client has no server in service to move.",
    "archived": "An archived client cannot be moved.",
    "base_not_genuine": "The client's current features file does not verify with a known key. Nothing was stored.",
}
# the hold, and an hour for the delivery after it, must fit before the rotation expires
DELIVERY_MARGIN = timedelta(hours=1)


def _rotation_refused(code: str) -> RotationRefused:
    return RotationRefused(MAC_ROTATION_MESSAGES.get(code, "The rotation was refused."), code)


def _require_owner_signer(permissions: dict, actor) -> None:
    """``features.sign`` and a client reader, and an Owner (owner answer Q1): checked before the upload is read."""
    _require(permissions, SIGN)
    _require_client_reader(permissions)
    if not rbac.is_owner(actor):
        raise Forbidden("Only an Owner can move a client to the panel's key.", "owner_required")


def _check_upload(client: Client, raw: bytes, now: datetime):
    """The upload's verification and the panel's rules (``MAC_ROTATION_MESSAGES``), under the client's lock: the
    platform's rotation checks against the Mac key (``signer.verify_mac_rotation``), then: the hold and an hour fit
    before it expires, these bytes were never stored before (any upload not cancelled or refused: the reuse rule), no
    other key move under way, the servers do not trust the panel's key yet, the client is not suspended, has a server in
    service, and has no file or request waiting."""
    from fleet.models import Server

    from . import signer  # the verifier (public keys only; no SIGN_KEK here)
    from .models import FeatureFile

    try:
        checked = signer.verify_mac_rotation(raw, client.slug, now=now)
    except signer.Refusal as refusal:
        raise _rotation_refused(refusal.code) from None
    hold = timedelta(minutes=int(settings.FEATURES_HOLD_MINUTES))
    if datetime.fromtimestamp(checked.expires_at, tz=UTC) <= now + hold + DELIVERY_MARGIN:
        raise _rotation_refused("expires_too_soon")
    # guard: unscoped-ok: the reuse rule over every stored rotation (a system check under the client's lock)
    if MacRotation.objects.filter(sha256=checked.sha256, state__in=MacRotation.USED).exists():
        raise _rotation_refused("already_uploaded")
    # guard: unscoped-ok: the client's key move under way, under its lock
    if MacRotation.objects.filter(client=client, state__in=MacRotation.OPEN).exists():
        raise _rotation_refused("rotation_pending")
    if signer.trusts_panel_key(client) and not signer.servers_on_mac_key(client):
        raise _rotation_refused("already_on_panel_key")
    if client.status == Client.Status.SUSPENDED:
        raise _rotation_refused("client_suspended")
    in_service = (Server.Status.PROVISIONED, Server.Status.READY, Server.Status.MAINTENANCE)
    # guard: unscoped-ok: whether the client has a server in service (a system check under its lock)
    if not Server.objects.filter(client=client, archived_at__isnull=True, status__in=in_service).exists():
        raise _rotation_refused("no_server")
    # guard: unscoped-ok: the pending rule, under the client's lock
    if FeatureFile.objects.filter(client=client, state__in=("signed", "delivered")).exists():
        raise _rotation_refused("file_pending")
    # guard: unscoped-ok: a request of this client that waits, under its lock
    if SigningRequest.objects.filter(client=client, state__in=("pending", "held")).exists():
        raise _rotation_refused("request_pending")
    return checked


def _rotation_modules(client: Client) -> list[str]:
    from . import signer

    try:
        modules = signer.rotation_modules(client)
    except signer.Refusal as refusal:  # the client's confirmed file does not verify: the signer alerts on it too
        raise _rotation_refused(refusal.code) from None
    screens.check(client, modules)  # a later move pairs the set the other servers run (``rotation_modules``)
    return modules


def _rotation_bytes(text) -> bytes:
    """The upload's exact bytes: the text as sent, UTF-8, unchanged (no strip, no newline added), at most 65 536."""
    from .signer import MAX_FILE_BYTES

    if not isinstance(text, str):
        raise _rotation_refused("bad_json")
    raw = text.encode("utf-8")
    if len(raw) > MAX_FILE_BYTES:
        raise _rotation_refused("too_large")
    return raw


def _summary(checked, enabled: list[str]) -> dict:
    return {
        "old_fingerprint": checked.old_fingerprint,
        "new_fingerprint": checked.new_fingerprint,
        "issued_at": datetime.fromtimestamp(checked.issued_at, tz=UTC),
        "expires_at": datetime.fromtimestamp(checked.expires_at, tz=UTC),
        "sha256": checked.sha256,
        "features": enabled,
        "hold_minutes": int(settings.FEATURES_HOLD_MINUTES),
    }


@audit.refusals("features.mac_rotation_checked", target_type="client", target_arg="client")
def check_mac_rotation(actor, client: Client, *, rotation: str, request=None) -> dict:
    """GAP 7, step 1 (no rotation is stored): an Owner with ``features.sign`` uploads the Mac-signed rotation and sees
    what it says and what the paired file will turn on (every released module, owner answer Q3; for a partly moved
    client the set its other servers run) before confirming. The permission is checked before the upload is read (403
    first). Audited either way: a refused upload (a forged or
    wrong file) leaves its refusal code, a passed one its sha256 and fingerprints (never the bytes)."""

    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require_owner_signer(permissions, actor)
        raw = _rotation_bytes(rotation)
        client = _lock_client(client.pk)
        checked = _check_upload(client, raw, timezone.now())
        audit.record(
            "features.mac_rotation_checked",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={"sha256": checked.sha256, "old_fingerprint": checked.old_fingerprint,
                     "new_fingerprint": checked.new_fingerprint},
        )  # fmt: skip
        return _summary(checked, _rotation_modules(client))


@audit.refusals("features.mac_rotation_requested", target_type="client", target_arg="client")
def request_mac_rotation(actor, client: Client, *, rotation: str, reason: str, request=None) -> MacRotation:
    """GAP 7, step 2: the Owner confirms. The rotation is verified again, stored byte for byte with a ``mac_rotation``
    signing request (every released module), with a fresh step-up (purpose ``features.mac_rotation``) whose time is
    recorded. The signer holds it (every Owner told, any Owner may cancel), verifies the bytes again, signs the paired
    file with the active key, and the delivery engine sends both with ``features rotate``."""

    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require_owner_signer(permissions, actor)
        raw = _rotation_bytes(rotation)
        client = _lock_client(client.pk)
        reason = _clean_reason(reason)
        now = timezone.now()
        checked = _check_upload(client, raw, now)
        enabled = _rotation_modules(client)
        rbac.require_session(actor, request)
        session = getattr(request, "staff_session", None)
        step_up_at = accounts.take_step_up(session, MAC_ROTATION_PURPOSE)
        # guard: unscoped-ok: system write under the actor and client locks
        req = SigningRequest.objects.create(
            client=client,
            kind=SigningRequest.Kind.MAC_ROTATION,
            features=enabled,
            reason=reason,
            requested_by=actor,
            step_up_session_ref=session.pk,
            step_up_at=step_up_at,
        )
        row = MacRotation.objects.create(  # guard: unscoped-ok: system write under the actor and client locks
            client=client,
            request=req,
            uploaded_by=actor,
            old_fingerprint=checked.old_fingerprint,
            new_fingerprint=checked.new_fingerprint,
            issued_at=datetime.fromtimestamp(checked.issued_at, tz=UTC),
            not_before=datetime.fromtimestamp(checked.not_before, tz=UTC),
            expires_at=datetime.fromtimestamp(checked.expires_at, tz=UTC),
            content=raw,
            sha256=checked.sha256,
        )
        audit.record(
            "features.mac_rotation_requested",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={
                "request_id": req.pk,
                "rotation_id": row.pk,
                "old_fingerprint": row.old_fingerprint,
                "new_fingerprint": row.new_fingerprint,
                "sha256": row.sha256,
                "expires_at": row.expires_at,
                "features": enabled,
                "reason_given": True,
            },
        )
        transaction.on_commit(lambda: _queue(req.pk))
    return row


# --- the default worker: the signer's events --------------------------------------------------------------------------


def _record(row: SignEvent) -> None:
    """One audit event per row, the action written out (the audit call-site scan reads literal names)."""
    common = {
        "actor": row.actor,
        "target_type": row.target_type,
        "target_id": row.target_ref,
        "outcome": row.outcome,
        "details": row.details,
    }
    if row.action in (SignEvent.Action.FILE_SIGNED,):
        audit.record("features.file_signed", **common)
    elif row.action in (SignEvent.Action.SIGN_REFUSED,):
        audit.record("features.sign_refused", **common)
    elif row.action in (SignEvent.Action.HOLD_STARTED,):
        audit.record("features.hold_started", **common)
    elif row.action in (SignEvent.Action.HOLD_LINK_CHANGED,):
        audit.record("features.hold_link_changed", **common)
    elif row.action in (SignEvent.Action.HOLD_APPROVAL_REFUSED,):
        audit.record("features.hold_approval_refused", **common)
    elif row.action in (SignEvent.Action.CLIENT_HOLD_SET,):
        audit.record("features.client_hold_set", **common)
    elif row.action in (SignEvent.Action.KEY_GENERATED,):
        audit.record("features.key_generated", **common)
    elif row.action in (SignEvent.Action.KEY_RETIRED,):
        audit.record("features.key_retired", **common)
    elif row.action in (SignEvent.Action.KEY_EXTERNAL_ADDED,):
        audit.record("features.key_external_added", **common)
    elif row.action in (SignEvent.Action.ROTATION_REQUESTED,):
        audit.record("features.rotation_requested", **common)
    elif row.action in (SignEvent.Action.ROTATION_SIGNED,):
        audit.record("features.rotation_signed", **common)
    elif row.action in (SignEvent.Action.ROTATION_DELIVERED,):
        audit.record("features.rotation_delivered", **common)
    elif row.action in (SignEvent.Action.ROTATION_CONFIRMED,):
        audit.record("features.rotation_confirmed", **common)
    elif row.action in (SignEvent.Action.ROTATION_FAILED,):
        audit.record("features.rotation_failed", **common)
    elif row.action in (SignEvent.Action.ROTATION_FINISHED,):
        audit.record("features.rotation_finished", **common)
    elif row.action in (SignEvent.Action.RENEWAL_REQUESTED,):
        audit.record("features.renewal_requested", **common)
    elif row.action in (SignEvent.Action.MAC_KEY_RETIRED,):
        audit.record("features.mac_key_retired", **common)
    else:  # a value the model does not allow: never dropped silently
        raise ValueError(f"unknown sign event {row.action!r}")


def chain_sign_events(limit: int = 500) -> int:
    """The default worker (beat every minute, and a task the signer sends at commit): each pending row becomes its
    audit event, its alert and its Owner notice, in one transaction per row, oldest first. A row that fails stays
    pending for the next run and does not hold up the others."""
    # guard: unscoped-ok: system sweep over the signer's pending outbox rows
    ids = list(SignEvent.objects.filter(chained_at__isnull=True).values_list("pk", flat=True)[:limit])
    done = 0
    for pk in ids:
        try:
            done += _chain_one(pk)
        except Exception:
            logger.exception("could not record sign event %s; it stays pending", pk)
    return done


def _chain_one(pk) -> int:
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: one pending outbox row, locked; another worker chaining it skips it
        row = SignEvent.objects.select_for_update(skip_locked=True).filter(pk=pk, chained_at__isnull=True).first()
        if row is None:
            return 0
        if row.alert_kind:
            if row.action == SignEvent.Action.HOLD_STARTED and row.alert_dedupe:
                # a hold started again (its content changed): close the old alert first, so the new one pages
                notifications.resolve_alert(row.alert_dedupe)
            notifications.open_alert(
                row.alert_kind,
                Severity.CRITICAL,
                subject_type=Subject.CLIENT,
                subject_id=row.target_ref,
                text=row.alert_text,
                dedupe=row.alert_dedupe or None,
            )
        request_id = row.details.get("request_id")
        if request_id and row.action in (SignEvent.Action.FILE_SIGNED, SignEvent.Action.SIGN_REFUSED):
            notifications.resolve_alert(hold_dedupe(request_id))  # the hold is over: signed or refused
        row.chained_at = timezone.now()
        row.save(update_fields=["chained_at", "updated_at"])
        _record(row)
        if row.owners_subject:
            subject, body = row.owners_subject, row.owners_body
            transaction.on_commit(lambda: accounts.notify_owners(subject, body))
    return 1


# --- reads ------------------------------------------------------------------------------------------------------------


def reader_permission(permissions: dict) -> str | None:
    """The features permission a reader lists requests and files with: ``features.sign`` or ``features.manage``."""
    from .models import READERS

    return next((key for key in READERS if key in permissions), None)
