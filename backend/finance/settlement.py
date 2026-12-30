"""What is paid on an invoice (design/finance.md §1.9). The one place that holds the rule. Read only, and **derived,
never stored**: an issued invoice and a payment never change, so nothing on them can say "paid".

- An allocation **counts** when no later row cancels it and its payment is not reversed: reversing a payment frees its
  allocations by itself.
- ``due`` = the invoice's total - its credit notes; ``paid`` = the allocations that count.
- ``open_minor`` = what is still to pay, ``overpaid_minor`` = paid above what is due (a credit note written after the
  payment). Neither is ever below zero.
- ``settlement`` of an issued or overdue invoice (a draft and a void one have none, null):

  ===============  ===================================================================================
  ``credited``     its credit notes cover the whole total: nothing was left to pay (``overpaid_minor`` says if money
                   is linked all the same)
  ``paid``         nothing is open
  ``partly_paid``  something is paid and something is open
  ``unpaid``       nothing is paid and something is open
  ===============  ===================================================================================

A **refund** changes none of this: it names no payment, so which invoice it gives back is never guessed. The person who
refunds cancels the allocation when the invoice is to be paid again.

Whoever asks "is this invoice late?" asks for an open amount too (``owing``): the stored status ``overdue`` stays on an
invoice paid after its due date (the status moves are fixed, §1.2).
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import BigIntegerField, Case, CharField, F, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Cast, Coalesce, Greatest

from .models import CreditNote, Invoice, PaymentAllocation

UNPAID, PARTLY_PAID, PAID, CREDITED = "unpaid", "partly_paid", "paid", "credited"
SETTLEMENTS = (UNPAID, PARTLY_PAID, PAID, CREDITED)
LIVE = (Invoice.Status.ISSUED, Invoice.Status.OVERDUE)  # issued and not void

COUNTS = Q(cancels__isnull=True, cancelled_by__isnull=True, payment__reversed_by__isnull=True)


@dataclass(frozen=True)
class Settlement:
    word: str | None
    credited_minor: int
    paid_minor: int
    open_minor: int
    overpaid_minor: int


def _sum(rows, by: str):
    total = rows.order_by().values(by).annotate(total=Sum("amount_minor")).values("total")
    return Coalesce(Cast(Subquery(total), BigIntegerField()), Value(0), output_field=BigIntegerField())


def with_settlement(invoices):
    """``invoices`` with ``credited_sum``, ``paid_sum``, ``open_sum`` and ``settlement`` (null: a draft or a void one),
    in the database."""
    # guard: unscoped-ok: sums on the invoices the caller scoped; the views hide what tells a client's sales
    notes = CreditNote.objects.filter(invoice=OuterRef("pk"))
    # guard: unscoped-ok: as the credit notes above
    links = PaymentAllocation.objects.filter(COUNTS, invoice=OuterRef("pk"))
    rows = invoices.annotate(credited_sum=_sum(notes, "invoice"), paid_sum=_sum(links, "invoice"))
    rows = rows.annotate(open_sum=Greatest(F("total_minor") - F("credited_sum") - F("paid_sum"), Value(0)))
    return rows.annotate(
        settlement=Case(
            When(~Q(status__in=LIVE), then=Value(None)),
            When(Q(credited_sum__gt=0, credited_sum__gte=F("total_minor")), then=Value(CREDITED)),
            When(open_sum=0, then=Value(PAID)),
            When(paid_sum__gt=0, then=Value(PARTLY_PAID)),
            default=Value(UNPAID),
            output_field=CharField(null=True),
        )
    )


def owing(invoices):
    """The issued and overdue ``invoices`` with something still to pay."""
    return with_settlement(invoices).filter(settlement__in=(UNPAID, PARTLY_PAID))


def read(row: Invoice) -> Settlement:
    """The settlement of a row of ``with_settlement``."""
    due = row.total_minor - row.credited_sum
    return Settlement(row.settlement, row.credited_sum, row.paid_sum, row.open_sum, max(row.paid_sum - due, 0))


def of(invoice: Invoice) -> Settlement:
    """The invoice's settlement now, read again: under the caller's lock when it decides a write."""
    # guard: unscoped-ok: one invoice the caller holds or may read
    return read(with_settlement(Invoice.objects.filter(pk=invoice.pk)).get())


def is_settled(invoice: Invoice) -> bool:
    """Nothing is owed on this issued invoice: paid, or credited."""
    return of(invoice).open_minor == 0


def unallocated(payment) -> int:
    """What of a payment is on no invoice."""
    # guard: unscoped-ok: the allocations of the payment the caller holds or may read
    used = PaymentAllocation.objects.filter(COUNTS, payment=payment).aggregate(total=Sum("amount_minor"))["total"]
    return payment.amount_minor - int(used or 0)
