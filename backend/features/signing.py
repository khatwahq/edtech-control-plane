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

from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet.models import Client
from notifications import services as notifications
from notifications.models import Severity, Subject
from rbac import services as rbac

from . import tasks
from .exceptions import Conflict, Forbidden
from .models import SIGN, SignEvent, SigningRequest
from .services import _check_version, _clean_reason, _lock_choice, _lock_client, _require, _require_client_reader
from .services import check_set as _check_set

logger = logging.getLogger("features.signing")

SIGN_PURPOSE = "features.sign"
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
        choice = _lock_choice(client.pk)
        _check_version(version, choice.version if choice else 0)
        if choice is None:
            raise Conflict("Choose a package for this client first.", "no_chosen_package")
        reason = _clean_reason(reason)
        features = _check_set(list(choice.features))  # the catalog may have changed since it was chosen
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
        Client.objects.select_for_update(no_key=True).filter(pk=signing_request.client_id).first()
        # guard: unscoped-ok: the request the Owner named, locked
        row = SigningRequest.objects.select_for_update(no_key=True).get(pk=signing_request.pk)
        if row.state not in (SigningRequest.State.PENDING, SigningRequest.State.HELD):
            raise Conflict("This request is already decided.", "not_cancellable")
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), CANCEL_PURPOSE)
        row.state, row.cancelled_by, row.decided_at = SigningRequest.State.CANCELLED, actor, timezone.now()
        row.save(update_fields=["state", "cancelled_by", "decided_at", "updated_at"])
        notifications.resolve_alert(hold_dedupe(row.pk))
        audit.record(
            "features.sign_cancelled",
            actor=actor,
            target_type="client",
            target_id=row.client_id,
            request=request,
            details={"request_id": row.pk, "kind": row.kind},
        )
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
