"""What an invoice has been paid, **computed and never stored** (design/finance.md §1.2, §1.3; PR F4b).

An invoice is paid by the payments linked to it (``PaymentLink``: one payment pays at most one invoice, one invoice may
be paid by several). Its paid sum is the sum of its **active** links' payments that are **not reversed**: a reversal
takes a payment out of the sum at once, with nothing to recompute or store. What is still owed is the invoice's total
minus its credit notes minus that sum, never below zero (a credit note issued after a payment may leave the invoice
paid for more than it now costs: that excess is a credit on the client, settled by a refund, never lost).

The state shown for an issued invoice: ``unpaid`` (nothing linked), ``partly_paid``, ``paid`` (nothing left to pay) and
``credited`` (its credit notes cover it all: nothing was owed). A draft or a void invoice has none (``None``).

Integers in minor units only, never a float (design/finance.md §9.5).
"""

from __future__ import annotations

from django.db.models import Sum

from .models import PaymentLink

UNPAID = "unpaid"
PARTLY_PAID = "partly_paid"
PAID = "paid"
CREDITED = "credited"
STATES = (UNPAID, PARTLY_PAID, PAID, CREDITED)


def outstanding_minor(total: int, credited: int, paid: int) -> int:
    """What is still owed: the total minus the credit notes minus what was paid, never below zero."""
    return max(0, total - credited - paid)


def payment_state(total: int, credited: int, paid: int) -> str:
    """``unpaid`` / ``partly_paid`` / ``paid`` / ``credited`` of an issued invoice, from its three sums."""
    if outstanding_minor(total, credited, paid) > 0:
        return PARTLY_PAID if paid > 0 else UNPAID
    return CREDITED if total - credited <= 0 and paid == 0 else PAID


def paid_minor(user, invoice, key: str) -> int:
    """The sum of the invoice's active links' payments that are not reversed, read for ``user`` with the permission
    ``key`` (a payment reader or ``finance.manage``)."""
    links = PaymentLink.objects.for_user(user, key).filter(
        invoice=invoice, unlinked_at__isnull=True, payment__reversed_by__isnull=True
    )
    return links.aggregate(total=Sum("payment__amount_minor"))["total"] or 0
