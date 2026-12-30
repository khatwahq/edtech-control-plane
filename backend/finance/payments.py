"""Payments recorded by hand (design/finance.md §1.3, §7, §9.3), PR F4. No gateway, no card data, no receipt file.

Every write needs ``finance.record_payment`` and a **fresh step-up** (purpose ``finance.payment``, single use, spent
only on a write that would happen), and is audited with ids, the kind, the method and flags. **Never an amount, a
reference or a free text** (§7.3: ``audit.view`` holders are not finance readers).

- **record** a ``payment`` or a ``refund`` against a client. With ``invoice``, a payment is allocated to that invoice in
  the same transaction ("mark paid"). A refund needs no earlier payment: the panel does not define that rule yet.
- **allocate** a part of a payment to an invoice, or **cancel** an allocation with a reason: append-only rows beside the
  payment, always a person's act (``finance.allocations`` has the rules, ``finance.settlement`` what they mean).
- **purpose** (owner, 24 Dec): ``upfront``, ``revenue_share``, ``other``, or none ("not classified"), chosen when the
  row is recorded. Optional while the payment form has no field for it; never guessed. The row never changes, but
  ``tag_purpose`` classifies or corrects it with an append-only ``PaymentPurposeTag``: the newest counts, and every read
  uses it (``finance.payment_purpose``). A refund names no payment, so it states its own purpose; a reversal copies the
  one of the row it cancels, and follows its tags.
- **service** (``finance.payment_service`` has the rule): ``lms``, ``khatwa_ai``, ``vstream`` or none ("not said"),
  kept beside the row as a ``PaymentServiceTag``, so ``tag_service`` can correct it later without changing the row or
  its money: a new tag, the newest counts. The correction names the version it saw (428/409).
- **fx_rate** (``finance.payment_fx``): what one unit of the currency was worth in EGP that day. A new row in another
  currency needs it (400 ``fx_rate_required``, the last check: a duplicate or a missing step-up comes first), EGP none.
  A refund states its own; a reversal copies its row's. The profit and loss converts by it, no balance reads it, and the
  audit says only whether one was given.
- **duplicates** (§9.3, decision 45): two warnings, each recorded only when the person confirms
  (``confirm_duplicate``) with a reason code, which is stored on the row and audited as a code. Reversed rows and
  reversals never count.
  - with a reference: another row of the client of the **same kind** whose reference is the same once normalised
    (NFKC, every whitespace removed, casefolded), received at any time: 409 ``duplicate_reference``.
  - without one: a ``payment`` of the same amount, currency and method, or any ``refund`` (refunds match on kind, not
    on amount), received within 7 days either side: 409 ``possible_duplicate``.
- **reverse** a payment or a refund: a ``reversal`` row names it, with a reason, and copies its amount, currency,
  method, purpose and rate. A row is reversed at most once (409 ``already_reversed``: its lock here, a unique constraint
  below) and a reversal is never reversed (409 ``cannot_reverse_reversal``; an insert trigger too). Its allocations stop
  counting by themselves, so the invoices it paid are open again. Nothing is ever edited or deleted (the model, its
  queryset and triggers).

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row (step 2b), the reversed ``Payment``
row, or the allocated ``Invoice`` row then the ``Payment`` row, then the session (step 3), the step-up, the write, an
invoice's alerts (step 2d) and the audit event (last). The client lock serialises every
write of one client, so two submissions cannot both pass the duplicate checks.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.currencies import require_listed
from fleet.models import Client
from rbac import services as rbac

from . import allocations, payment_fx
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import (
    CURRENCY,
    NOTE_MAX,
    RECORD_PAYMENT,
    REFERENCE_MAX,
    ContractVersion,
    Invoice,
    Payment,
    PaymentAllocation,
    PaymentPurposeTag,
    PaymentServiceTag,
    Service,
)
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


@audit.refusals("finance.payment_service_tagged", target_type="payment")
def may_tag_service(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.payment_purpose_tagged", target_type="payment")
def may_tag_purpose(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.payment_allocated", target_type="payment")
def may_allocate(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.payment_allocation_cancelled", target_type="payment")
def may_cancel_allocation(actor, *, request=None) -> None:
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


def _lock_payment(pk) -> Payment:
    """The payment named, locked after its client."""
    # guard: unscoped-ok: the payment the caller named; the caller holds finance.record_payment (scope all)
    client_id = Payment.objects.filter(pk=pk).values_list("client_id", flat=True).first()
    if client_id is None:
        raise NotFound("This payment does not exist.", "not_found")
    client = _lock_client(client_id)
    # guard: unscoped-ok: the payment named, locked: a second write on it waits here, then sees this one
    payment = Payment.objects.select_for_update(no_key=True).get(pk=pk)
    payment.client = client
    return payment


def _service(value: str | None) -> str:
    if value is not None and value not in Service.values:
        raise Invalid("Choose a known service.", "invalid_service")
    return value or ""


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


def _checked(*, kind, method, purpose, amount_minor, currency, fx_rate, received_on, reference, note) -> dict:
    if kind not in RECORDABLE:
        raise Invalid("Record a payment or a refund; a reversal has its own action.", "invalid_kind")
    if method not in Payment.Method.values:
        raise Invalid("Choose a known method.", "invalid_method")
    if purpose is not None and purpose not in Payment.Purpose.values:
        raise Invalid("Choose a known purpose.", "invalid_purpose")
    if not isinstance(currency, str) or not re.fullmatch(CURRENCY, currency):
        raise Invalid("Give an ISO 4217 currency code.", "invalid_currency")
    if not isinstance(received_on, date):
        raise Invalid("Give the day the money was received.", "invalid_date")
    if received_on > cairo_today():
        raise Invalid("The day received cannot be in the future (Cairo).", "received_in_future")
    return {
        "kind": kind,
        "method": method,
        "purpose": purpose,
        "amount_minor": _whole(amount_minor),
        "currency": currency,
        "fx_rate": payment_fx.checked(fx_rate, currency),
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


def _deals_in(client: Client, code: str) -> bool:
    """Whether the client already has a contract, an invoice or a payment in this currency: what it owes or is owed can
    be recorded even when the currency is hidden now."""
    # guard: unscoped-ok: one fact about the locked client, for the currencies list's exception
    contract = ContractVersion.objects.filter(contract__client=client, currency=code)
    # guard: unscoped-ok: the same question about its invoices
    invoice = Invoice.objects.filter(client=client, currency=code)
    # guard: unscoped-ok: the same question about its payments
    payment = Payment.objects.filter(client=client, currency=code)
    return contract.exists() or invoice.exists() or payment.exists()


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
def _record_payment(actor, client_id, values: dict, *, request=None, **options) -> Payment:
    return _record(actor, client_id, values, request=request, **options)  # named: a refusal records it


@audit.refusals("finance.refund_recorded", target_type="client")
def _record_refund(actor, client_id, values: dict, *, request=None, **options) -> Payment:
    return _record(actor, client_id, values, request=request, **options)  # named: a refusal records it


def record(
    actor,
    client_id,
    *,
    kind: str,
    method: str,
    amount_minor,
    currency: str,
    received_on,
    fx_rate=None,
    purpose: str | None = None,
    service: str | None = None,
    reference: str | None = None,
    note: str = "",
    confirm_duplicate: bool = False,
    duplicate_reason: str | None = None,
    invoice=None,
    allocate_minor: int | None = None,
    request=None,
) -> Payment:
    """Records money received from (``payment``) or returned to (``refund``) a client. ``invoice`` (an id): the payment
    pays it, in this transaction, with its whole amount or with ``allocate_minor`` of it; more than the invoice has open
    is refused and nothing is recorded, so what is left over is always said by the person."""
    values = _checked(
        kind=kind,
        method=method,
        purpose=purpose,
        amount_minor=amount_minor,
        currency=currency,
        fx_rate=fx_rate,
        received_on=received_on,
        reference=reference,
        note=note,
    )
    said = _service(service)
    reason = duplicate_reason or ""
    if confirm_duplicate is not True and confirm_duplicate is not False:
        raise Invalid("confirm_duplicate is true or false.", "invalid_confirmation")
    if reason and reason not in Payment.DuplicateReason.values:
        raise Invalid("Choose a known reason.", "invalid_duplicate_reason")
    if confirm_duplicate and not reason:
        raise Invalid("Say why this is not a duplicate.", "duplicate_reason_required")
    if confirm_duplicate and reason == Payment.DuplicateReason.OTHER and not values["note"]:
        raise Invalid("Explain the reason in the note.", "note_required")
    if invoice is None and allocate_minor is not None:
        raise Invalid("Name the invoice this part of the payment is for.", "invoice_required")
    if invoice is not None and kind != Kind.PAYMENT:
        raise Invalid("Only a payment pays an invoice.", "refund_pays_nothing")
    part = values["amount_minor"] if allocate_minor is None else _whole(allocate_minor)
    pays = None if invoice is None else (invoice, part)
    writer = _record_refund if kind == Kind.REFUND else _record_payment
    return writer(
        actor,
        client_id,
        values,
        service=said,
        confirm=bool(confirm_duplicate),
        reason=reason,
        pays=pays,
        request=request,
    )


def _record(
    actor, client_id, values: dict, *, service: str, confirm: bool, reason: str, pays: tuple | None, request
) -> Payment:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client = _lock_client(client_id)
        code = values["currency"]
        require_listed(code, "currency", kept=code if _deals_in(client, code) else None)
        found = _duplicates(client, values)
        if found and not confirm:
            raise _possible_duplicate(values, found)  # a warning, never a silent block: confirm with a reason
        flagged = bool(found)
        paid = None
        if pays is not None:
            paid = allocations.lock_invoice(permissions, client, pays[0])
            allocations.check(permissions, paid, pays[1], currency=values["currency"], left=values["amount_minor"])
        _step_up(actor, request)
        # last, so every earlier refusal answers as before; it rolls back, so the step-up proof is kept
        payment_fx.require(values["fx_rate"], values["currency"])
        # guard: unscoped-ok: system write under the client lock
        payment = Payment.objects.create(
            client=client,
            recorded_by=actor,
            recorded_at=timezone.now(),
            duplicate_confirmed=flagged,
            duplicate_reason=reason if flagged else "",
            **values,
        )
        if service:
            # guard: unscoped-ok: system write beside the payment just created
            PaymentServiceTag.objects.create(payment=payment, number=1, service=service, tagged_by=actor)
        details = {
            "payment_id": str(payment.pk),
            "client_id": str(client.pk),
            "kind": payment.kind,
            "method": payment.method,
            "purpose": payment.purpose,
            "service": service or None,
            "has_reference": bool(payment.reference),
            "has_fx_rate": payment.fx_rate is not None,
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
        if paid is not None:
            allocations.write(actor, payment, paid, pays[1], request=request)
    return payment


# --- which invoices it pays ------------------------------------------------------------------------------------------


@audit.refusals("finance.payment_allocated", target_type="payment")
def allocate(actor, payment_id, *, invoice, amount_minor, request=None) -> PaymentAllocation:
    """``amount_minor`` of the payment pays ``invoice`` (an id). It names no version: an allocation changes no row, and
    what is left of the payment and open on the invoice is read under their locks."""
    amount = _whole(amount_minor)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        # guard: unscoped-ok: the payment the caller named; the caller holds finance.record_payment (scope all)
        client_id = Payment.objects.filter(pk=payment_id).values_list("client_id", flat=True).first()
        if client_id is None:
            raise NotFound("This payment does not exist.", "not_found")
        target = allocations.lock_invoice(permissions, _lock_client(client_id), invoice)
        payment = _lock_payment(payment_id)
        left = allocations.left_of(permissions, payment)
        allocations.check(permissions, target, amount, currency=payment.currency, left=left)
        _step_up(actor, request)
        return allocations.write(actor, payment, target, amount, request=request)


@audit.refusals("finance.payment_allocation_cancelled", target_type="payment")
def cancel_allocation(actor, allocation_id, *, reason: str, request=None) -> PaymentAllocation:
    """Takes an allocation back, once: a new row names it. The amount is free on the payment and open on the invoice
    again; if that is past its due date, the next sweep warns again."""
    reason = _text(reason, NOTE_MAX)
    if not reason:
        raise Invalid("Give the reason.", "reason_required")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        # guard: unscoped-ok: the allocation the caller named; the caller holds finance.record_payment (scope all)
        named = PaymentAllocation.objects.filter(pk=allocation_id).select_related("payment").first()
        if named is None:
            raise NotFound("This link does not exist.", "not_found")
        target = allocations.lock_invoice(permissions, _lock_client(named.payment.client_id), named.invoice_id)
        payment = _lock_payment(named.payment_id)
        allocations.check_cancel(named)
        _step_up(actor, request)
        return allocations.cancel(actor, payment, target, named, reason, request=request)


# --- reverse ---------------------------------------------------------------------------------------------------------


@audit.refusals("finance.payment_reversed", target_type="payment")
def reverse(actor, payment_id, *, reason: str, request=None) -> Payment:
    """Cancels a payment or a refund with a ``reversal`` row: the same amount, currency and method, dated the Cairo
    day it is recorded. The reason stays on the row; the audit event says only which rows."""
    reason = _text(reason, NOTE_MAX)
    if not reason:
        raise Invalid("Give the reason for the reversal.", "reason_required")
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        original = _lock_payment(payment_id)
        client = original.client
        if original.kind == Kind.REVERSAL:
            raise Conflict("A reversal cannot be reversed: record the payment again.", "cannot_reverse_reversal")
        # guard: unscoped-ok: whether the locked payment was reversed already
        if Payment.objects.filter(reverses=original).exists():
            raise Conflict("This payment has already been reversed.", "already_reversed")
        _step_up(actor, request)
        try:
            with transaction.atomic():
                # guard: unscoped-ok: system write under the client and payment locks
                reversal = Payment.objects.create(
                    client=client,
                    kind=Kind.REVERSAL,
                    method=original.method,
                    purpose=original.purpose,
                    amount_minor=original.amount_minor,
                    currency=original.currency,
                    fx_rate=original.fx_rate,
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
                "purpose": reversal.purpose,
                "reason_given": True,
            },
        )
    return reversal


# --- the service and the purpose, said or corrected after it was recorded ---------------------------------------------


def _open_tag(actor, payment_id, model, field: str, version: int | None):
    """Under the actor's, the client's and the payment's locks: ``(actor, payment, the newest tag's number, what it
    says)``, once the caller may write and has named that number (0 when there is no tag)."""
    actor, permissions = rbac.lock_actor(actor)
    _require(permissions)
    payment = _lock_payment(payment_id)
    if payment.kind == Kind.REVERSAL:
        raise Conflict("A reversal follows the payment it cancels: change that one.", "cannot_tag_reversal")
    # guard: unscoped-ok: the locked payment's own tags, read by the service that writes them
    newest = model.objects.filter(payment=payment).order_by("-number").values_list("number", field).first()
    number, before = newest or (0, "")
    if version is None:
        raise VersionRequired(f"Name the version of the payment's {field} you saw.", "version_required")
    if version != number:
        error = StaleVersion()
        error.extra = {"version": number}
        raise error
    return actor, payment, number, before


@audit.refusals("finance.payment_service_tagged", target_type="payment")
def tag_service(actor, payment_id, *, service: str | None, version: int | None, request=None) -> PaymentServiceTag:
    """Says, or corrects, which service a payment or refund is for, reversed or not: a new tag; the payment's row and
    the older tags stay as they are. ``service`` None takes the last tag back. ``version``: the number of the newest
    tag the person saw, 0 when there was none."""
    wanted = _service(service)
    with transaction.atomic():
        actor, payment, number, before = _open_tag(actor, payment_id, PaymentServiceTag, "service", version)
        if wanted == before:
            raise Conflict("The payment already says this.", "service_unchanged")
        _step_up(actor, request)
        # guard: unscoped-ok: system write under the client and payment locks
        tag = PaymentServiceTag.objects.create(payment=payment, number=number + 1, service=wanted, tagged_by=actor)
        audit.record(
            "finance.payment_service_tagged",
            actor=actor,
            target_type="payment",
            target_id=payment.pk,
            request=request,
            details={
                "payment_id": str(payment.pk),
                "client_id": str(payment.client_id),
                "service": wanted or None,
                "previous_service": before or None,
                "version": tag.number,
            },
        )
    return tag


@audit.refusals("finance.payment_purpose_tagged", target_type="payment")
def tag_purpose(actor, payment_id, *, purpose: str | None, version: int | None, request=None) -> PaymentPurposeTag:
    """Classifies a payment or refund recorded without a purpose, or corrects it, exactly as ``tag_service`` does.
    ``purpose`` None takes the last tag back: the purpose is again what the row itself says."""
    if purpose is not None and purpose not in Payment.Purpose.values:
        raise Invalid("Choose a known purpose.", "invalid_purpose")
    wanted = purpose or ""
    with transaction.atomic():
        actor, payment, number, before = _open_tag(actor, payment_id, PaymentPurposeTag, "purpose", version)
        if wanted == before:
            raise Conflict("The payment already says this.", "purpose_unchanged")
        _step_up(actor, request)
        # guard: unscoped-ok: system write under the client and payment locks
        tag = PaymentPurposeTag.objects.create(payment=payment, number=number + 1, purpose=wanted, tagged_by=actor)
        audit.record(
            "finance.payment_purpose_tagged",
            actor=actor,
            target_type="payment",
            target_id=payment.pk,
            request=request,
            details={
                "payment_id": str(payment.pk),
                "client_id": str(payment.client_id),
                "purpose": wanted or None,
                "previous_purpose": before or None,
                "version": tag.number,
            },
        )
    return tag
