"""Suspending and un-suspending a client (design/phase-3.md §4.1, §4.4; PR 3i, the CLIENT LOCK epic's MAIN step).

A suspension is a signed features file whose ``enabled`` list is the client's current set **plus ``suspended_mode``**;
an un-suspension is a new, higher version without it, so the client gets back exactly its set. Both are signing
requests (``kind`` ``suspend`` / ``unsuspend``) that the signer (``features.signer``) re-checks and signs; the default
worker then delivers the file (``deployments.delivery``, PR 3h), retrying every hour until every server in service
installed it. Until then the client shows "suspension pending" (``deployments.suspension``).

**The hold** (design/signer.md §5; owner, 17 Dec): a suspend waits ``FEATURES_SUSPEND_HOLD_MINUTES`` (15) in the
signer's hold, with every Owner told; any Owner may cancel it (``features.signing.cancel``), and a **second, different
Owner** may approve it now (``approve``: step-up ``features.suspend_approve``), after which the signer verifies that
approval again and signs at once. An un-suspend is not held: the signer re-checks it and signs it at once.

Each action needs ``clients.suspend`` (dangerous), a client reader, the client's version, a written reason and a fresh
step-up (purpose ``clients.suspend``), whose time the request records. In ONE transaction it sets ``Client.status``
(``suspended`` or ``active``), writes the signing request and the audit event (``client.suspended`` /
``client.unsuspended``; the reason's text is never audited: ``reason_given``), and opens the critical
``clients.suspension_pending`` alert (in-app, email and Telegram). At commit it queues the signer and tells every Owner.

**Restoring agreement** (§4.1): the action is allowed when the status already shows its target (a suspend of a client
the panel shows as suspended whose server is not, and the reverse), with the same ceremony; the status stays.

**One at a time:** a second suspend or un-suspend of a client is refused (``suspension_waiting``) while the signer has
not decided the last one (waiting, or a suspend in its hold); an Owner may cancel that one
(``features.signing.cancel``). An un-suspend waits only for the signer's next run (seconds). Once it is signed, a new
action is allowed at once, even while its file is still being delivered: the new file has a higher version, and only
the newest file is delivered.

**The set:** the client's newest signed file's product keys (the latest intent: signed, delivered, confirmed or failed,
never one a confirmed file superseded), else its chosen package (#48). A pending change is never a reason to refuse a
suspension: the suspension is built on top of it, so the un-suspension restores it (PR 3i review). The signer reads the
same source again under its locks (``signer.intent_of``: the newest file above its base, verified, else the base), so
this is what the request asks for and what the Owners are told. A client with neither is refused
(``no_features_set``): there is nothing to sign. Never refused for a server's screens (``features.screens``): a
feature that needs them is left out when no server of the client may hold it and its newest confirmed file does not
have it; the notice names it, and the file names no package.

Lock order: the actor (step 1), the ``Client`` row, the reads of the client's requests, files and choice (step 2), the
session (step 3), the step-up, the audit event, then the alert.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from audit import services as audit
from core.security import constant_time_equals
from fleet.models import CLIENT_READERS, Client
from notifications import services as notifications
from notifications.models import Severity, Subject
from rbac import services as rbac

from . import catalog
from .exceptions import Conflict, Forbidden, StaleVersion, VersionRequired
from .models import APPROVE_PURPOSE, SUSPEND, SigningRequest, hold_minutes
from .services import current_features, still_left_out

PERMISSION = SUSPEND  # "clients.suspend"
PURPOSE = "clients.suspend"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
PENDING_ALERT = "clients.suspension_pending"
KINDS = (SigningRequest.Kind.SUSPEND, SigningRequest.Kind.UNSUSPEND)
UNDECIDED = (SigningRequest.State.PENDING, SigningRequest.State.HELD)


def pending_dedupe(client_id) -> str:
    return f"{PENDING_ALERT}:client:{client_id}"


def _lock_client(client_id) -> Client:
    # guard: unscoped-ok: the client the view found through for_user, locked (step 2)
    client = Client.objects.select_for_update(no_key=True).filter(pk=client_id).first()
    if client is None:
        raise Conflict("The client no longer exists.", "not_found")
    return client


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _clean_reason(reason: str) -> str:
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": ["Give a reason."]})
    return reason


def waiting(client: Client) -> SigningRequest | None:
    """The client's suspend or un-suspend the signer has not decided yet (waiting or in its hold), if any."""
    # guard: unscoped-ok: the client's undecided suspension requests, read under its lock
    return SigningRequest.objects.filter(client=client, kind__in=KINDS, state__in=UNDECIDED).first()


@audit.refusals("client.suspended", target_type="client", target_arg="client")
def suspend(actor, client: Client, *, reason: str, version: int | None, request=None) -> SigningRequest:
    return _change(actor, client, suspend=True, reason=reason, version=version, request=request)


@audit.refusals("client.unsuspended", target_type="client", target_arg="client")
def unsuspend(actor, client: Client, *, reason: str, version: int | None, request=None) -> SigningRequest:
    return _change(actor, client, suspend=False, reason=reason, version=version, request=request)


def _change(actor, client: Client, *, suspend: bool, reason: str, version: int | None, request) -> SigningRequest:
    kind = SigningRequest.Kind.SUSPEND if suspend else SigningRequest.Kind.UNSUSPEND
    target = Client.Status.SUSPENDED if suspend else Client.Status.ACTIVE
    with transaction.atomic(), audit.batch():  # the audit events (this one, the alert's) are appended last
        actor, permissions = rbac.lock_actor(actor)
        if PERMISSION not in permissions:
            raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
        if not any(key in permissions for key in CLIENT_READERS):
            raise Forbidden("You need to be able to see clients to suspend one.", "client_reader_required")
        client = _lock_client(client.pk)
        _check_version(version, client.version)
        if client.status == Client.Status.ARCHIVED:
            raise Conflict("An archived client cannot be suspended or un-suspended.", "client_archived")
        reason = _clean_reason(reason)
        if waiting(client) is not None:
            raise Conflict(
                "A suspend or un-suspend of this client is still waiting for the signer. Cancel it first, or wait.",
                "suspension_waiting",
            )
        found = current_features(client)
        if found is None:
            raise Conflict(
                "This client has no features file and no chosen package, so there is nothing to sign. "
                "Choose its package first.",
                "no_features_set",
            )
        features, package_id, package_version, left_out = found
        if not suspend:  # also what the suspension's own file left out before
            left_out = catalog.ordered({*left_out, *still_left_out(client, features)})
        rbac.require_session(actor, request)
        session = getattr(request, "staff_session", None)
        step_up_at = accounts.take_step_up(session, PURPOSE)
        previous = client.status
        if previous != target:
            client.status = target
        client.version += 1
        client.save(update_fields=["status", "version", "updated_at"])
        row = SigningRequest.objects.create(  # guard: unscoped-ok: system write under the actor and client locks
            client=client,
            kind=kind,
            features=features,
            package_id=package_id,
            package_version=package_version,
            reason=reason,
            requested_by=actor,
            step_up_session_ref=session.pk,
            step_up_at=step_up_at,
        )
        details = {
            "request_id": row.pk,
            "previous_status": previous,
            "restores_agreement": previous == target,
            "features": features,
            "reason_given": True,
        }
        if suspend:
            audit.record("client.suspended", actor=actor, target_type="client", target_id=client.pk,
                         request=request, details=details)  # fmt: skip
        else:
            audit.record("client.unsuspended", actor=actor, target_type="client", target_id=client.pk,
                         request=request, details=details)  # fmt: skip
        text = _text(
            client, suspend=suspend, actor=actor, reason=reason, restores=previous == target, left_out=left_out
        )
        # a new action replaces the last one's alert, so every action pages (Telegram) once
        notifications.resolve_alert(pending_dedupe(client.pk))
        notifications.open_alert(
            PENDING_ALERT,
            Severity.CRITICAL,
            subject_type=Subject.CLIENT,
            subject_id=client.pk,
            text=text,
            dedupe=pending_dedupe(client.pk),
        )
        subject = f"{'Suspension' if suspend else 'Un-suspension'} of {client.name}"[:200]
        transaction.on_commit(lambda: accounts.notify_owners(subject, text))
        transaction.on_commit(lambda: _queue(row.pk))
    return row


def _text(client: Client, *, suspend: bool, actor, reason: str, restores: bool, left_out: list[str]) -> str:
    what = "Suspension" if suspend else "Un-suspension"
    again = " (restores agreement: the panel already showed this status)" if restores else ""
    if suspend:
        when = (
            f"The features file is signed after the signer's {hold_minutes(SigningRequest.Kind.SUSPEND)}-minute hold, "
            "or sooner if another Owner approves it, then delivered"
        )
    else:
        when = "The features file is signed now (an un-suspension has no hold), then delivered"
    known = catalog.by_key()
    names = ", ".join(known[key].label if key in known else key for key in left_out)
    without = f" Not in this file (it needs its screens on, then a normal request): {names}." if names else ""
    return (
        f"{what} of {client.name} ({client.slug}) pending{again}. Asked by {actor.email}. Reason: {reason}. "
        f"{when}; this alert resolves once every server in service has installed it.{without}"
    )


def _queue(request_id) -> None:
    from .signing import _queue as queue_signing

    queue_signing(request_id)


# --- a second Owner approves a held suspend now (owner, 17 Dec; design/signer.md §5) ---------------------------------


@audit.refusals("features.suspend_approved", target_type="client", target_arg="client")
def approve(actor, client: Client, *, signing_request_id, reason: str = "", request=None) -> SigningRequest:
    """A second Owner approves the client's held suspend, so the signer signs it now instead of at the hold's end.
    Needs an Owner with ``clients.suspend`` and a client reader, who is NOT the one who asked (ids; 403
    ``self_approval``), on that very request (``signing_request_id``: the one the person saw) while it is a suspend in
    its hold (409 ``not_approvable``), not approved for this hold yet (409 ``already_approved``), and a fresh step-up
    with its own purpose (``features.suspend_approve``), whose time is recorded. The approval names the hold it
    approves (a copy of its seal); it is audited (``features.suspend_approved``: approver, requester, request, the
    hold's start, whether a note was given; never the note), every Owner is told, and the signer is queued. The signer
    re-checks all of it under its own locks before signing (``features.signer._approver``); this row alone signs
    nothing.

    Lock order: the actor (step 1), the ``Client`` row (step 2: the signer and a cancel take it first too, so an
    approval, a cancel and a signing never cross; whichever commits first wins), the session (step 3), the step-up,
    then the audit event."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if not rbac.is_owner(actor):
            raise Forbidden("Only an Owner can approve a held suspension.", "owner_required")
        if PERMISSION not in permissions:
            raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
        if not any(key in permissions for key in CLIENT_READERS):
            raise Forbidden("You need to be able to see clients to suspend one.", "client_reader_required")
        client = _lock_client(client.pk)
        row = waiting(client)
        held = row is not None and row.kind in (SigningRequest.Kind.SUSPEND,)
        held = held and row.state in (SigningRequest.State.HELD,)
        if not held or str(row.pk) != str(signing_request_id) or not row.hold_seal or row.hold_started_at is None:
            raise Conflict(
                "This suspension is no longer waiting in its hold: it was signed, cancelled or refused. Reload the "
                "page.",
                "not_approvable",
            )
        if row.requested_by_id is not None and row.requested_by_id == actor.pk:
            raise Forbidden("You asked for this suspension. Another Owner must approve it.", "self_approval")
        if row.approved_by_id is not None and constant_time_equals(row.approved_hold_seal, row.hold_seal):
            raise Conflict("Another Owner has already approved this suspension.", "already_approved")
        note = (reason or "").strip()
        rbac.require_session(actor, request)
        session = getattr(request, "staff_session", None)
        step_up_at = accounts.take_step_up(session, APPROVE_PURPOSE)
        row.approved_by, row.approved_at, row.approve_step_up_at = actor, timezone.now(), step_up_at
        row.approved_hold_seal, row.approval_reason = row.hold_seal, note
        row.save(update_fields=["approved_by", "approved_at", "approve_step_up_at", "approved_hold_seal",
                                "approval_reason", "updated_at"])  # fmt: skip
        requester = row.requested_by
        audit.record(
            "features.suspend_approved",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={
                "request_id": row.pk,
                "kind": row.kind,
                "requester_id": row.requested_by_id,
                "approver_id": actor.pk,
                "hold_started_at": row.hold_started_at,
                "reason_given": bool(note),
            },
        )
        text = (
            f"The suspension of {client.name} ({client.slug}) asked by {requester.email if requester else '-'} was "
            f"approved by {actor.email}: the signer signs it now instead of at the hold's end. "
            f"Note: {note or '-'}."
        )
        subject = f"Suspension of {client.name} approved"[:200]
        transaction.on_commit(lambda: accounts.notify_owners(subject, text))
        transaction.on_commit(lambda: _queue(row.pk))
    return row
