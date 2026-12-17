"""Which invoice a payment pays (design/finance.md §1.3), PR F4b. No gateway, no allocation table.

**The decision (written PROPOSED for the owner; the neutral F4 default):** one payment pays **at most one** invoice; one
invoice may be paid by **several** payments (partials). A payment that is too big for any open invoice stays unlinked
(it is never split automatically); an overpayment is the owner's to decide.

**The record.** A link is its own append-only row (``PaymentLink``), never a column on the immutable ``Payment``.
Unlinking writes ``unlinked_at``, ``unlinked_by`` and a reason **once** on that row (the way a payment is reversed
once), and the database refuses every other change, any delete, and a second active link of the same payment (a partial
unique index); relinking is a new row, so the history of who linked what stays. Whether an invoice is paid is
**computed** from the active links of payments not reversed (``finance.settlement``): reversing a linked payment
reopens what is owed with nothing to update.

**The rules**, checked under the locks (the payment's ``Client``, the invoice, the payment) and backed by a database
trigger:

- the invoice and the payment belong to the same client (409 ``different_client``) and share a currency (409
  ``different_currency``; no exchange rate here);
- the invoice is issued or overdue: not a draft (409 ``invoice_not_issued``), not void (409 ``invoice_void``);
- the payment is a ``payment``, not a refund or a reversal (409 ``not_a_payment``), is not reversed (409
  ``payment_reversed``) and is not linked yet (409 ``already_linked``);
- the invoice's linked payments never exceed its total minus its credit notes (409 ``would_overpay``; nothing is split);
- an invoice that carries a commission line is compared against its total, which reveals the client's sales, so linking
  it also needs ``clients.business_metrics`` (403 ``business_numbers_hidden``, as issuing and crediting do): else the
  refusals would let the total be probed.

**Permissions.** No new permission. A link or an unlink needs ``finance.record_payment`` (as recording or reversing a
payment does) and the right to read invoices (``finance.view`` or ``finance.manage``), because the person is shown, and
decides on, the invoices of the client. The step-up purpose is the payment's, ``finance.payment`` (single use). Every
query is scoped with ``for_user``.

**Audit** (``finance.payment_linked`` and ``finance.payment_unlinked``): ids, the invoice's number and a flag that a
reason was given: **never an amount, a reference or the reason's words**.

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row (step 2b), the invoice, the payment
and the link, then the session (step 3), the step-up, the writes, the alerts (step 2d) and the audit event (last).
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from rbac import services as rbac

from . import invoices, overdue, settlement
from .exceptions import Conflict, Forbidden, Invalid, NotFound
from .models import (
    NOTE_MAX,
    READERS,
    RECORD_PAYMENT,
    CreditNote,
    Invoice,
    InvoiceLine,
    Payment,
    PaymentLink,
)
from .payments import _lock_client

PURPOSE = "finance.payment"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES): the payment's, reused
BUSINESS = "clients.business_metrics"
Kind = Payment.Kind
LIVE = invoices.LIVE


def _invoice_reader(permissions: dict) -> str | None:
    return next((key for key in READERS if key in permissions), None)


def _require(permissions: dict) -> str:
    """The payment write permission and a way to read invoices; returns the key to read invoices with."""
    if RECORD_PAYMENT not in permissions:
        raise Forbidden(f"You need the {RECORD_PAYMENT} permission.", "permission_denied")
    reader = _invoice_reader(permissions)
    if reader is None:
        raise Forbidden(
            "You need to be allowed to see invoices (finance.view) to link a payment to one.", "permission_denied"
        )
    return reader


def _gate(actor) -> None:
    _require(rbac.effective_permissions(actor))


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited), never a
# 400 or a 404 that would say whether a payment or an invoice exists. The service checks again under its locks.
@audit.refusals("finance.payment_linked", target_type="payment")
def may_link(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.payment_unlinked", target_type="payment")
def may_unlink(actor, *, request=None) -> None:
    _gate(actor)


def _step_up(actor, request) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)


def _reason(value) -> str:
    text = (value or "").strip()
    if not text:
        raise Invalid("Give the reason for unlinking.", "reason_required")
    if len(text) > NOTE_MAX:
        raise Invalid(f"At most {NOTE_MAX} characters.", "too_long")
    return text


def _commission_hidden(permissions: dict, invoice: Invoice) -> bool:
    """The invoice carries a commission line and the reader lacks the business numbers: its total reveals them."""
    return BUSINESS not in permissions and any(
        line.kind == InvoiceLine.Kind.COMMISSION for line in invoices._lines_of(invoice)
    )


# --- link ------------------------------------------------------------------------------------------------------------


@audit.refusals("finance.payment_linked", target_type="payment")
def link(actor, payment_id, invoice_id, *, request=None) -> PaymentLink:
    """Marks the payment as paying the invoice (one payment, at most one invoice): every rule above, under the locks."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        reader = _require(permissions)
        found = (
            Payment.objects.for_user(actor, RECORD_PAYMENT).filter(pk=payment_id).values_list("client_id", flat=True)
        )
        client_id = found.first()
        if client_id is None:
            raise NotFound("This payment does not exist.", "not_found")
        invoice_client = (
            Invoice.objects.for_user(actor, reader).filter(pk=invoice_id).values_list("client_id", flat=True).first()
        )
        if invoice_client is None:
            raise NotFound("This invoice does not exist.", "not_found")
        client = _lock_client(client_id)
        invoice = Invoice.objects.for_user(actor, reader).select_for_update().get(pk=invoice_id)
        payment = Payment.objects.for_user(actor, RECORD_PAYMENT).select_for_update(no_key=True).get(pk=payment_id)
        if invoice.client_id != payment.client_id:
            raise Conflict("This invoice belongs to another client than this payment.", "different_client")
        if payment.kind != Kind.PAYMENT:
            raise Conflict("Only a payment received pays an invoice, not a refund or a reversal.", "not_a_payment")
        if Payment.objects.for_user(actor, RECORD_PAYMENT).filter(reverses=payment).exists():
            raise Conflict("This payment was reversed: it pays nothing.", "payment_reversed")
        if (
            PaymentLink.objects.for_user(actor, RECORD_PAYMENT)
            .filter(payment=payment, unlinked_at__isnull=True)
            .exists()
        ):
            raise Conflict("This payment is linked to an invoice already: unlink it first.", "already_linked")
        if invoice.status == Invoice.Status.DRAFT:
            raise Conflict("This invoice is a draft: it is paid once it is issued.", "invoice_not_issued")
        if invoice.status not in LIVE:
            raise Conflict("This invoice is void: nothing pays it.", "invoice_void")
        if payment.currency != invoice.currency:
            raise Conflict("The payment and the invoice are in different currencies.", "different_currency")
        if _commission_hidden(permissions, invoice):
            raise Forbidden(
                f"This invoice carries a commission line: you also need the {BUSINESS} permission.",
                "business_numbers_hidden",
            )
        paid = settlement.paid_minor(actor, invoice, reader)
        if paid + payment.amount_minor > invoice.total_minor - invoices.credited(invoice):
            raise Conflict("This payment is more than what is still owed on the invoice.", "would_overpay")
        _step_up(actor, request)
        try:
            with transaction.atomic():
                row = PaymentLink.objects.create(
                    payment=payment, invoice=invoice, linked_by=actor, linked_at=timezone.now()
                )
        except IntegrityError:  # the database says no (a second active link, or a rule above): nothing was written
            raise Conflict("This payment cannot be linked to this invoice.", "link_refused") from None
        invoice.version += 1
        invoice.save()
        if overdue.settled(invoice, paid + payment.amount_minor):
            overdue.clear(invoice)  # the warning and the proposal resolve once nothing is owed (design/finance.md §5)
        audit.record(
            "finance.payment_linked",
            actor=actor,
            target_type="payment",
            target_id=payment.pk,
            request=request,
            details={
                "payment_id": str(payment.pk),
                "invoice_id": str(invoice.pk),
                "invoice_number": invoice.number,
                "client_id": str(client.pk),
            },
        )
    return row


# --- unlink ----------------------------------------------------------------------------------------------------------


@audit.refusals("finance.payment_unlinked", target_type="payment")
def unlink(actor, payment_id, *, reason: str, request=None) -> PaymentLink:
    """Ends the payment's active link, once, with a reason (kept on the row, never audited). Nothing is deleted: the
    row stays, unlinked, and the payment may be linked again by a new one."""
    reason = _reason(reason)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        reader = _require(permissions)
        found = PaymentLink.objects.for_user(actor, RECORD_PAYMENT).filter(
            payment_id=payment_id, unlinked_at__isnull=True
        )
        seen = found.values_list("invoice_id", "payment__client_id").first()
        if seen is None:
            exists = Payment.objects.for_user(actor, RECORD_PAYMENT).filter(pk=payment_id).exists()
            if not exists:
                raise NotFound("This payment does not exist.", "not_found")
            raise Conflict("This payment is not linked to an invoice.", "not_linked")
        invoice_id, client_id = seen
        client = _lock_client(client_id)
        invoice = Invoice.objects.for_user(actor, reader).select_for_update().get(pk=invoice_id)
        Payment.objects.for_user(actor, RECORD_PAYMENT).select_for_update(no_key=True).get(pk=payment_id)
        row = found.filter(invoice_id=invoice_id).select_for_update(of=("self",)).first()
        if row is None:  # unlinked, or unlinked and linked to another invoice, while this waited for the locks
            if found.exists():
                raise Conflict("This payment's link changed while you were deciding: look again.", "link_changed")
            raise Conflict("This payment is not linked to an invoice.", "not_linked")
        _step_up(actor, request)
        row.unlinked_at = timezone.now()
        row.unlinked_by = actor
        row.unlink_reason = reason
        row.save()
        invoice.version += 1
        invoice.save()
        audit.record(
            "finance.payment_unlinked",
            actor=actor,
            target_type="payment",
            target_id=row.payment_id,
            request=request,
            details={
                "payment_id": str(row.payment_id),
                "invoice_id": str(invoice.pk),
                "invoice_number": invoice.number,
                "client_id": str(client.pk),
                "reason_given": True,
            },
        )
    return row


# --- what a person may choose (reads) --------------------------------------------------------------------------------


def _scoped_invoices(user, reader: str, client_id):
    """The client's issued and overdue invoices with what pays them and what credits them, read for ``user``."""
    return (
        Invoice.objects.for_user(user, reader)
        .filter(client_id=client_id, status__in=LIVE)
        .prefetch_related(
            Prefetch(
                "payment_links",
                queryset=PaymentLink.objects.for_user(user, reader)
                .filter(unlinked_at__isnull=True)
                .select_related("payment", "payment__reversed_by"),
                to_attr="scoped_links",
            ),
            Prefetch("credit_notes", queryset=CreditNote.objects.for_user(user, reader), to_attr="scoped_credit_notes"),
            Prefetch("lines", queryset=InvoiceLine.objects.for_user(user, reader), to_attr="scoped_lines"),
        )
        .order_by("due_on", "number", "id")
    )


def owed(row: Invoice) -> tuple[int, int, int]:
    """(credited, paid, outstanding) of an invoice read with ``scoped_links`` and ``scoped_credit_notes``. A reversed
    payment is out of the sum: the payment's own ``reversed_by`` is read with it."""
    credited = sum(note.amount_minor for note in row.scoped_credit_notes)
    paid = sum(link.payment.amount_minor for link in row.scoped_links if not _reversed(link.payment))
    return credited, paid, settlement.outstanding_minor(row.total_minor, credited, paid)


def _reversed(payment: Payment) -> bool:
    try:
        return payment.reversed_by is not None
    except Payment.DoesNotExist:
        return False


def eligible_invoices(user, permissions: dict, client_id) -> list[dict]:
    """The client's issued invoices that still owe something, oldest first (by due date, then number): what a payment
    may be linked to. Each carries the invoice, its outstanding sum (None when the reader may not see the total, which
    reveals the commission) and ``locked``: it carries a commission line and the reader lacks the business numbers, so
    the server will refuse the link."""
    reader = _invoice_reader(permissions)
    if reader is None:
        return []
    found = []
    for row in _scoped_invoices(user, reader, client_id):
        _, _, outstanding = owed(row)
        if outstanding <= 0:
            continue
        hidden = BUSINESS not in permissions and any(
            line.kind == InvoiceLine.Kind.COMMISSION for line in row.scoped_lines
        )
        found.append(
            {
                "invoice": row,
                "outstanding_minor": None if hidden else outstanding,
                "locked": hidden,
                "outstanding": outstanding,
            }
        )
    return found


def suggestion(options: list[dict], payment: Payment) -> dict | None:
    """The oldest invoice (by due date, then number) in the payment's currency that owes something and that the reader
    may link to, or None. The payment need not fit it: linking says ``would_overpay`` if it does not."""
    for option in options:
        if option["invoice"].currency == payment.currency and not option["locked"]:
            return option
    return None


def linkable_payments(user, permissions: dict, invoice: Invoice) -> list[Payment]:
    """The invoice's client's payments (kind ``payment``) in its currency that are not reversed and not linked, oldest
    first (the day received, then recorded): what an invoice's "Record payment received" lists."""
    linked = (
        PaymentLink.objects.for_user(user, RECORD_PAYMENT)
        .filter(unlinked_at__isnull=True)
        .values_list("payment_id", flat=True)
    )
    rows = (
        Payment.objects.for_user(user, RECORD_PAYMENT)
        .filter(client_id=invoice.client_id, kind=Kind.PAYMENT, currency=invoice.currency, reversed_by__isnull=True)
        .exclude(pk__in=linked)
        .order_by("received_on", "recorded_at", "id")
    )
    return list(rows[:200])
