"""Allocating a payment to an invoice (design/finance.md §1.9): the rules and the rows. ``finance.payments`` calls it,
after its own permission check and under the client's row lock (taken first, as every finance write does); what the rows
mean for an invoice is ``finance.settlement``'s.

**Nothing is matched by itself.** ``open_invoices`` offers a client's open invoices, the exact amount first, as data
only: linking is always a person's act.

- the invoice is issued or overdue, of the payment's client and currency (no conversion);
- the payment is a ``payment`` and not reversed;
- the allocations of a payment never exceed its amount, and those of an invoice never what is open on it (its total
  less its credit notes, less what is paid). Each is a refusal with its own code, never cut to fit.

Database triggers (migration 0029) keep the same rules for a writer that skips this service.

**Hidden totals.** Whether an amount fits an invoice tells its total. So for an invoice with a commission line the
writer also needs ``clients.business_metrics`` (403 ``business_numbers_hidden``, before any comparison), as issuing or
crediting one does; and so for a payment already on such an invoice, whose remainder tells the same.

Audited with ids and the invoice's number, never an amount or the reason.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from audit import services as audit

from . import invoices, overdue, settlement
from .exceptions import Conflict, NotFound
from .models import READERS, SALES_LINES, Invoice, InvoiceLine, Payment, PaymentAllocation
from .server_costs import exponent

COUNTED, CANCELLED, PAYMENT_REVERSED = "counted", "cancelled", "payment_reversed"


def lock_invoice(permissions: dict, client, invoice_id) -> Invoice:
    """The invoice named, locked after its client, when the writer may compare with its total."""
    # guard: unscoped-ok: the invoice the caller named; the caller holds finance.record_payment (scope all)
    invoice = Invoice.objects.select_for_update().filter(pk=invoice_id).first()
    if invoice is None:
        raise NotFound("This invoice does not exist.", "invoice_not_found")
    if invoice.client_id != client.pk:
        raise Conflict("This invoice is another client's.", "other_client")
    invoices._require_sales_if_commission(permissions, invoice)
    return invoice


def left_of(permissions: dict, payment: Payment) -> int:
    """What of the locked payment is on no invoice."""
    if payment.kind != Payment.Kind.PAYMENT:
        raise Conflict("Only a payment pays an invoice.", "not_a_payment")
    # guard: unscoped-ok: whether the locked payment was reversed
    if Payment.objects.filter(reverses=payment).exists():
        raise Conflict("This payment was reversed: it pays nothing.", "payment_reversed")
    # guard: unscoped-ok: the invoices the locked payment already pays
    held = Invoice.objects.filter(pk__in=payment.allocations.filter(settlement.COUNTS).values("invoice_id"))
    for invoice in held:
        invoices._require_sales_if_commission(permissions, invoice)
    return settlement.unallocated(payment)


def check(permissions: dict, invoice: Invoice, amount: int, *, currency: str, left: int) -> None:
    """Refuses an allocation the rules do not allow. ``left``: what the payment has on no invoice."""
    if invoice.status == Invoice.Status.VOID:
        raise Conflict("This invoice is void: nothing is owed on it.", "invoice_void")
    if invoice.status not in settlement.LIVE:
        raise Conflict("Only an issued invoice is paid: issue this draft first.", "not_issued")
    if invoice.currency != currency:
        raise Conflict("The payment and the invoice are in two currencies: nothing is converted.", "currency_mismatch")
    if amount > left:
        error = Conflict("This is more than the payment has left.", "exceeds_payment")
        error.extra = {"unallocated_minor": left}
        raise error
    still_open = settlement.of(invoice).open_minor
    if amount > still_open:
        error = Conflict("This is more than the invoice has open.", "exceeds_open")
        if any(key in permissions for key in READERS):  # a person who only records payments reads no invoice
            error.extra = {"open_minor": still_open}
        raise error


def _details(row: PaymentAllocation, payment: Payment, invoice: Invoice) -> dict:
    return {
        "allocation_id": str(row.pk),
        "payment_id": str(payment.pk),
        "invoice_id": str(invoice.pk),
        "client_id": str(payment.client_id),
        "number": invoice.number,
    }


def write(actor, payment: Payment, invoice: Invoice, amount: int, *, request) -> PaymentAllocation:
    # guard: unscoped-ok: system write under the client, invoice and payment locks
    row = PaymentAllocation.objects.create(
        payment=payment, invoice=invoice, amount_minor=amount, recorded_by=actor, recorded_at=timezone.now()
    )
    settled = settlement.is_settled(invoice)
    if settled:  # nothing is owed any more: the warning and the proposal resolve
        overdue.clear(invoice)
    audit.record(
        "finance.payment_allocated",
        actor=actor,
        target_type="payment",
        target_id=payment.pk,
        request=request,
        details={**_details(row, payment, invoice), "settled": settled},
    )
    return row


def check_cancel(row: PaymentAllocation) -> None:
    if row.cancels_id is not None:
        raise Conflict("A cancellation is not cancelled: link the payment again.", "cannot_cancel_cancellation")
    # guard: unscoped-ok: whether the allocation, held by its payment's lock, was cancelled
    if PaymentAllocation.objects.filter(cancels=row).exists():
        raise Conflict("This link has already been cancelled.", "already_cancelled")
    # guard: unscoped-ok: whether its payment was reversed
    if Payment.objects.filter(reverses_id=row.payment_id).exists():
        raise Conflict("This payment was reversed, so the link no longer counts.", "payment_reversed")


def cancel(actor, payment: Payment, invoice: Invoice, row: PaymentAllocation, reason: str, *, request):
    try:
        with transaction.atomic():
            # guard: unscoped-ok: system write under the client, invoice and payment locks
            undone = PaymentAllocation.objects.create(
                payment=payment,
                invoice=invoice,
                amount_minor=row.amount_minor,
                cancels=row,
                reason=reason,
                recorded_by=actor,
                recorded_at=timezone.now(),
            )
    except IntegrityError:
        raise Conflict("This link has already been cancelled.", "already_cancelled") from None
    audit.record(
        "finance.payment_allocation_cancelled",
        actor=actor,
        target_type="payment",
        target_id=payment.pk,
        request=request,
        details={
            **_details(undone, payment, invoice),
            "cancelled_allocation_id": str(row.pk),
            "reason_given": True,
        },
    )
    return undone


# --- reading ----------------------------------------------------------------------------------------------------------


def sales_invoices(invoice_ids) -> set:
    """Of these invoices, the ones whose totals tell the client's sales (hidden without the business numbers)."""
    # guard: unscoped-ok: which invoices to hide from the reader; no value of a line is read
    lines = InvoiceLine.objects.filter(invoice_id__in=set(invoice_ids), kind__in=SALES_LINES)
    return set(lines.values_list("invoice_id", flat=True))


def with_parties(rows):
    """``rows`` (allocations) as ``data`` needs them; a cancellation is shown on the row it cancels."""
    return (
        rows.filter(cancels__isnull=True)
        .select_related("payment__reversed_by", "invoice", "cancelled_by")
        .order_by("recorded_at", "id")
    )


def state(row: PaymentAllocation) -> str:
    if _related(row, "cancelled_by") is not None:
        return CANCELLED
    return PAYMENT_REVERSED if _related(row.payment, "reversed_by") is not None else COUNTED


def _related(row, name: str):
    return getattr(row, name, None)  # a missing one-to-one row raises an AttributeError too


def data(row: PaymentAllocation) -> dict:
    undone = _related(row, "cancelled_by")
    return {
        "id": str(row.pk),
        "payment": str(row.payment_id),
        "invoice": {"id": str(row.invoice_id), "number": row.invoice.number},
        "amount_minor": row.amount_minor,
        "currency": row.invoice.currency,
        "state": state(row),
        "recorded_by": str(row.recorded_by_id),
        "recorded_at": row.recorded_at,
        "cancelled": (
            {"by": str(undone.recorded_by_id), "at": undone.recorded_at, "reason": undone.reason} if undone else None
        ),
    }


def open_invoices(user, permission: str, client_id, *, sales: bool, amount: int | None, currency: str | None) -> list:
    """The client's invoices with something to pay, as suggestions: those whose open amount is exactly ``amount`` first,
    then the ones due first. An invoice whose total is hidden from the reader never says that it is an exact match."""
    rows = settlement.owing(Invoice.objects.for_user(user, permission).filter(client_id=client_id))
    if currency is not None:
        rows = rows.filter(currency=currency)
    rows = list(rows.order_by("due_on", "number"))
    hidden = set() if sales else sales_invoices(row.pk for row in rows)
    found = []
    for row in rows:
        hide = row.pk in hidden
        found.append(
            {
                "id": str(row.pk),
                "number": row.number,
                "period": f"{row.period:%Y-%m}",
                "due_on": row.due_on,
                "days_overdue": invoices.days_overdue(row),
                "currency": row.currency,
                "exponent": exponent(row.currency),
                "settlement": row.settlement,
                "open_minor": None if hide else row.open_sum,
                "exact": None if hide or amount is None else row.open_sum == amount,
            }
        )
    return sorted(found, key=lambda entry: entry["exact"] is not True)
