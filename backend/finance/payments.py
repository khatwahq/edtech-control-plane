"""Payments recorded by hand (design/finance.md §1.3, §7, §9.3), PR F4. No gateway, no card data, no receipt file.

Every write needs ``finance.record_payment`` and a **fresh step-up** (purpose ``finance.payment``, single use, spent
only on a write that would happen), and is audited with ids, the kind, the method and flags. **Never an amount, a
reference or a free text** (§7.3: ``audit.view`` holders are not finance readers).

- **record** a ``payment`` or a ``refund`` against a client. A payment received is applied, in the same transaction,
  to the client's oldest open invoices in its currency (``finance.allocations``; the person is asked first only when
  that is not obvious: ``apply`` true or false). A refund needs no earlier payment: the panel does not define that
  rule yet.
- **duplicates** (§9.3, decision 45): two warnings, each recorded only when the person confirms
  (``confirm_duplicate``) with a reason code, which is stored on the row and audited as a code. Reversed rows and
  reversals never count.
  - with a reference: another row of the client of the **same kind** whose reference is the same once normalised
    (NFKC, every whitespace removed, casefolded), received at any time: 409 ``duplicate_reference``.
  - without one: a ``payment`` of the same amount, currency and method, or any ``refund`` (refunds match on kind, not
    on amount), received within 7 days either side: 409 ``possible_duplicate``.
- **reverse** a payment or a refund: a ``reversal`` row names it, with a reason, and copies its amount, currency and
  method. A row is reversed at most once (409 ``already_reversed``: its lock here, a unique constraint below) and a
  reversal is never reversed (409 ``cannot_reverse_reversal``; an insert trigger too). Nothing is ever edited or
  deleted (the model, its queryset and triggers).

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row (step 2b), the client's issued and
overdue invoices by ascending id (a payment received, step 2f), the reversed ``Payment`` row, then the session (step
3), the step-up, the writes, the alerts (step 2d) and the audit events (last). The client lock serialises every write
of one client, so two submissions cannot both pass the duplicate checks, nor apply the same money twice.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet.models import Client
from rbac import services as rbac

from . import allocations
from .exceptions import Conflict, Forbidden, Invalid, NotFound
from .models import CURRENCY, NOTE_MAX, RECORD_PAYMENT, REFERENCE_MAX, Payment
from .serializers import MAX_MINOR
from .server_costs import cairo_today

PURPOSE = "finance.payment"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
DUPLICATE_WINDOW = timedelta(days=7)  # §9.3
Kind = Payment.Kind
RECORDABLE = (Kind.PAYMENT, Kind.REFUND)  # a reversal has its own route


def _require(permissions: dict) -> None:
    if RECORD_PAYMENT not in permissions:
        raise Forbidden(f"You need the {RECORD_PAYMENT} permission.", "permission_denied")


def _gate(actor) -> None:
    _require(rbac.effective_permissions(actor))


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited), never a
# 400 or a 404 that would say whether a client or a payment exists. The service checks again under its locks.
@audit.refusals("finance.payment_recorded", target_type="client")
def may_record(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.payment_reversed", target_type="payment")
def may_reverse(actor, *, request=None) -> None:
    _gate(actor)


# --- shared steps ----------------------------------------------------------------------------------------------------


def _step_up(actor, request) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)


def _lock_client(pk) -> Client:
    # guard: unscoped-ok: the client the caller named, locked (step 2b); the caller holds finance.record_payment (all)
    client = Client.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if client is None:
        raise NotFound("This client does not exist.", "not_found")
    return client


def _whole(value) -> int:
    """An amount as stored: a Python ``int`` (never a float, a string or a bool), above zero, within bounds."""
    if type(value) is not int or not 0 < value <= MAX_MINOR:
        raise Invalid("Give the amount as a whole number of minor units, above zero.", "invalid_amount")
    return value


def _text(value, limit: int) -> str:
    text = (value or "").strip()
    if len(text) > limit:
        raise Invalid(f"At most {limit} characters.", "too_long")
    return text


def _checked(*, kind, method, amount_minor, currency, received_on, reference, note) -> dict:
    if kind not in RECORDABLE:
        raise Invalid("Record a payment or a refund; a reversal has its own action.", "invalid_kind")
    if method not in Payment.Method.values:
        raise Invalid("Choose a known method.", "invalid_method")
    if not isinstance(currency, str) or not re.fullmatch(CURRENCY, currency):
        raise Invalid("Give an ISO 4217 currency code.", "invalid_currency")
    if not isinstance(received_on, date):
        raise Invalid("Give the day the money was received.", "invalid_date")
    if received_on > cairo_today():
        raise Invalid("The day received cannot be in the future (Cairo).", "received_in_future")
    return {
        "kind": kind,
        "method": method,
        "amount_minor": _whole(amount_minor),
        "currency": currency,
        "received_on": received_on,
        "reference": _text(reference, REFERENCE_MAX),
        "note": _text(note, NOTE_MAX),
    }


def normalised_reference(reference: str) -> str:
    """A reference as the duplicate check compares it (decision 45): NFKC first, so a full-width or other compatibility
    form reads as its plain letter and a no-break space as a space; then every whitespace removed (``str.split`` with
    no argument splits on all Unicode whitespace); then casefolded, which also folds ``ß`` to ``ss`` where ``lower``
    would not."""
    return "".join(unicodedata.normalize("NFKC", reference).split()).casefold()


def _duplicates(client: Client, values: dict) -> list[tuple[str, date]]:
    """The client's rows of the same kind, not reversed, that this one may repeat (§9.3, decision 45), as (id, day
    received), oldest first: with a reference, the same normalised reference, at any time; with none, for a payment
    the same amount, currency and method, for a refund any refund, received within 7 days either side."""
    # guard: unscoped-ok: the locked client's own rows, read by the service that writes them
    rows = Payment.objects.filter(client=client, kind=values["kind"], reversed_by__isnull=True)
    rows = rows.order_by("received_on", "recorded_at", "id")
    if values["reference"]:
        # compared here, not in SQL: the database has no casefold. A client's referenced rows are few.
        wanted = normalised_reference(values["reference"])
        found = rows.exclude(reference="").values_list("pk", "received_on", "reference").iterator()
        return [(str(pk), received) for pk, received, ref in found if normalised_reference(ref) == wanted][:20]
    day = values["received_on"]
    rows = rows.filter(received_on__range=(day - DUPLICATE_WINDOW, day + DUPLICATE_WINDOW))
    if values["kind"] == Kind.PAYMENT:
        rows = rows.filter(amount_minor=values["amount_minor"], currency=values["currency"], method=values["method"])
    return [(str(pk), received) for pk, received in rows.values_list("pk", "received_on")[:20]]


def _possible_duplicate(values: dict, found: list[tuple[str, date]]) -> Conflict:
    kind, first = values["kind"], found[0][1].isoformat()
    if values["reference"]:
        error = Conflict(
            f"Another {kind} with the same reference was received on {first}: "
            "confirm this is a separate one, with a reason.",
            "duplicate_reference",
        )
    elif kind == Kind.REFUND:
        error = Conflict(
            f"Another refund was received on {first}, within 7 days: confirm this is a separate one, with a reason.",
            "possible_duplicate",
        )
    else:
        error = Conflict(
            f"A payment of the same amount, currency and method was received on {first}, within 7 days: "
            "confirm this is a separate one, with a reason.",
            "possible_duplicate",
        )
    error.extra = {"payments": [pk for pk, _ in found]}
    return error


# --- record a payment or a refund ------------------------------------------------------------------------------------


@audit.refusals("finance.payment_recorded", target_type="client")
def _record_payment(actor, client_id, values: dict, *, confirm: bool, reason: str, apply: bool | None, request=None):
    return _record(actor, client_id, values, confirm=confirm, reason=reason, apply=apply, request=request)


@audit.refusals("finance.refund_recorded", target_type="client")
def _record_refund(actor, client_id, values: dict, *, confirm: bool, reason: str, request=None):
    return _record(actor, client_id, values, confirm=confirm, reason=reason, apply=None, request=request)


def record(
    actor,
    client_id,
    *,
    kind: str,
    method: str,
    amount_minor,
    currency: str,
    received_on,
    reference: str | None = None,
    note: str = "",
    confirm_duplicate: bool = False,
    duplicate_reason: str | None = None,
    apply: bool | None = None,
    request=None,
) -> tuple[Payment, allocations.Result | None]:
    """Records money received from (``payment``) or returned to (``refund``) a client. A payment received is applied
    to the client's oldest open invoices in its currency in the same transaction (``finance.allocations``): ``apply``
    None lets the panel decide and ask (409 ``apply_choice`` / ``currency_not_open``), true applies, false keeps it as
    credit. Returns the row and what happened to it (None for a refund)."""
    values = _checked(
        kind=kind,
        method=method,
        amount_minor=amount_minor,
        currency=currency,
        received_on=received_on,
        reference=reference,
        note=note,
    )
    reason = duplicate_reason or ""
    if confirm_duplicate is not True and confirm_duplicate is not False:
        raise Invalid("confirm_duplicate is true or false.", "invalid_confirmation")
    if reason and reason not in Payment.DuplicateReason.values:
        raise Invalid("Choose a known reason.", "invalid_duplicate_reason")
    if confirm_duplicate and not reason:
        raise Invalid("Say why this is not a duplicate.", "duplicate_reason_required")
    if confirm_duplicate and reason == Payment.DuplicateReason.OTHER and not values["note"]:
        raise Invalid("Explain the reason in the note.", "note_required")
    if apply is not None and apply is not True and apply is not False:
        raise Invalid("apply is true, false or left out.", "invalid_apply")
    if apply is not None and kind == Kind.REFUND:
        raise Invalid("Only a payment received is applied to invoices.", "invalid_apply")
    if kind == Kind.REFUND:
        return _record_refund(actor, client_id, values, confirm=bool(confirm_duplicate), reason=reason, request=request)
    return _record_payment(
        actor, client_id, values, confirm=bool(confirm_duplicate), reason=reason, apply=apply, request=request
    )


def _record(actor, client_id, values: dict, *, confirm: bool, reason: str, apply: bool | None, request):
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client = _lock_client(client_id)
        found = _duplicates(client, values)
        if found and not confirm:
            raise _possible_duplicate(values, found)  # a warning, never a silent block: confirm with a reason
        flagged = bool(found)
        planned = None
        if values["kind"] == Kind.PAYMENT:  # locks the client's open invoices; may ask first (before the step-up)
            planned = allocations.prepare(
                actor, permissions, client, currency=values["currency"], amount=values["amount_minor"], apply=apply
            )
        _step_up(actor, request)
        # guard: unscoped-ok: system write under the client lock
        payment = Payment.objects.create(
            client=client,
            recorded_by=actor,
            recorded_at=timezone.now(),
            duplicate_confirmed=flagged,
            duplicate_reason=reason if flagged else "",
            **values,
        )
        details = {
            "payment_id": str(payment.pk),
            "client_id": str(client.pk),
            "kind": payment.kind,
            "method": payment.method,
            "has_reference": bool(payment.reference),
            "duplicate_confirmed": flagged,
            "duplicate_reason": payment.duplicate_reason or None,
        }
        if payment.kind == Kind.REFUND:
            audit.record(
                "finance.refund_recorded",
                actor=actor,
                target_type="client",
                target_id=client.pk,
                request=request,
                details=details,
            )
        else:
            audit.record(
                "finance.payment_recorded",
                actor=actor,
                target_type="client",
                target_id=client.pk,
                request=request,
                details=details,
            )
        if planned is not None:
            allocations.write(actor, payment, planned, how="on_record", request=request)
    return payment, planned


# --- reverse ---------------------------------------------------------------------------------------------------------


@audit.refusals("finance.payment_reversed", target_type="payment")
def reverse(actor, payment_id, *, reason: str, request=None) -> Payment:
    """Cancels a payment or a refund with a ``reversal`` row: the same amount, currency and method, dated the Cairo
    day it is recorded. Ends any active allocations before inserting the reversal."""
    reason = _text(reason, NOTE_MAX)
    if not reason:
        raise Invalid("Give the reason for the reversal.", "reason_required")
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        # guard: unscoped-ok: the payment the caller named; the caller holds finance.record_payment (scope all)
        client_id = Payment.objects.filter(pk=payment_id).values_list("client_id", flat=True).first()
        if client_id is None:
            raise NotFound("This payment does not exist.", "not_found")
        client = _lock_client(client_id)
        allocations.lock_payment_invoices(actor, payment_id)  # the invoices it touched, before the payment
        # guard: unscoped-ok: the payment named, locked after its client: a second reversal waits here, then sees this
        original = Payment.objects.select_for_update(no_key=True).get(pk=payment_id)
        if original.kind == Kind.REVERSAL:
            raise Conflict("A reversal cannot be reversed: record the payment again.", "cannot_reverse_reversal")
        # guard: unscoped-ok: whether the locked payment was reversed already
        if Payment.objects.filter(reverses=original).exists():
            raise Conflict("This payment has already been reversed.", "already_reversed")
        rows = allocations.lock_active(actor, original)
        allocations.require_no_newer(actor, rows, show_invoices=allocations._reader(permissions) is not None)
        _step_up(actor, request)
        allocations.end_allocations(actor, rows)
        try:
            with transaction.atomic():
                # guard: unscoped-ok: system write under the client and payment locks
                reversal = Payment.objects.create(
                    client=client,
                    kind=Kind.REVERSAL,
                    method=original.method,
                    amount_minor=original.amount_minor,
                    currency=original.currency,
                    received_on=cairo_today(),
                    reverses=original,
                    reason=reason,
                    recorded_by=actor,
                    recorded_at=timezone.now(),
                )
        except IntegrityError:
            raise Conflict("This payment has already been reversed.", "already_reversed") from None
        audit.record(
            "finance.payment_reversed",
            actor=actor,
            target_type="payment",
            target_id=original.pk,
            request=request,
            details={
                "payment_id": str(reversal.pk),
                "reversed_payment_id": str(original.pk),
                "client_id": str(client.pk),
                "kind": reversal.kind,
                "reversed_kind": original.kind,
                "method": reversal.method,
                "reason_given": True,
            },
        )
    return reversal
