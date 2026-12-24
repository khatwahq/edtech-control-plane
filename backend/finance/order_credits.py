"""The credit for an order reversed after it was billed (design/finance.md §3.6). Read only: ``finance.invoices``
writes.

**What was billed** is a fact, not a recount: issuing an invoice stores one ``BilledOrder`` for each order its
``per_order`` commission line counted (append-only). An order whose signed ``reversed`` event comes after the ``paid``
event that was billed is credited; an order paid again later is a new payment, billed on its own day.

**How much.** For each billed line, what is owed back is

    the line's amount - what the line would have been without its reversed orders - what was credited already

with the line's own terms (append-only: the amount per order, the minimum, the cap and the days). So orders under a
minimum or over a cap give back only what the month would have cost less, and a line never gives back more than
it billed. "Credited already" is read from the ``order_credit`` lines of issued and overdue invoices, never stored: a
credit is given once, and a voided invoice's credits are owed again. Credit notes, and adjustments that lowered the
billed invoice, count too: an invoice never gives back more than was charged on it.

**Where.** On the contract draft of a later month, in the billed invoice's currency: one line for each billed line,
oldest first, before the adjustments. **No invoice goes below zero because of a credit**: the lines take at most what
the rest of the draft adds up to, and what is left stays owed, for the draft after (the draft says so:
``order_credit_carried``). With no later contract invoice in that currency the credit stays open, shown on the billed
invoice (``summary``): a person issues a credit note.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from django.db.models import Max

from . import commission
from .models import BilledOrder, CommissionTerms, CreditNote, Invoice, InvoiceLine, SalesEvent

LIVE = (Invoice.Status.ISSUED, Invoice.Status.OVERDUE)
CARRIED = "order_credit_carried"
NOTES = {CARRIED: "part of the credit for reversed orders does not fit on this invoice and stays for a later one"}


@dataclass(frozen=True)
class Owed:
    line: InvoiceLine  # the billed commission line, with its invoice
    reversed_count: int  # its orders reversed so far
    new_count: int  # of these, the ones no credit has covered yet
    amount_minor: int  # still to give back


def _reversed_by_line(client_id, **billed_on) -> dict:
    """``{line id: how many of the orders it billed are reversed}``, for the client's issued and overdue invoices."""
    # guard: unscoped-ok: system read by the billing service; its callers check who may see the result
    undone = SalesEvent.objects.filter(client_id=client_id, kind="reversed").order_by()
    # guard: unscoped-ok: system read by the billing service, as the events above
    billed = BilledOrder.objects.filter(
        line__invoice__client_id=client_id,
        line__invoice__status__in=LIVE,
        event__order_ref__in=undone.values("order_ref"),
        **billed_on,
    )
    rows = list(billed.order_by().values_list("line_id", "event__order_ref", "event__seq"))
    if not rows:
        return {}
    last = undone.filter(order_ref__in={ref for _line, ref, _seq in rows})
    last = dict(last.values_list("order_ref").annotate(Max("seq")))
    counts: dict = {}
    for line_id, ref, seq in rows:
        if last[ref] > seq:
            counts[line_id] = counts.get(line_id, 0) + 1
    return counts


def _reduction(line: InvoiceLine, reversed_count: int) -> int:
    """What the billed month costs less without ``reversed_count`` of the line's orders."""
    # guard: unscoped-ok: the append-only terms the line was billed under
    terms = CommissionTerms.objects.get(contract_version_id=line.basis["version_id"])
    corrected, _basis = commission.per_order_amount(
        count=line.basis["order_count"] - reversed_count,
        per_order_minor=line.basis["per_order_minor"],
        minimum_minor=terms.minimum_minor,
        cap_minor=terms.cap_minor,
        days=line.basis["days"],
        month_days=line.basis["month_days"],
    )
    return min(max(line.amount_minor - corrected, 0), line.amount_minor)


def _given(**corrected) -> list[InvoiceLine]:
    """The credit lines issued and overdue invoices carry for the billed lines named."""
    # guard: unscoped-ok: system read by the billing service
    return list(InvoiceLine.objects.filter(invoice__status__in=LIVE, corrects__isnull=False, **corrected))


def given_back(invoice: Invoice) -> int:
    """What later invoices credited for the orders this invoice billed."""
    return -sum(line.amount_minor for line in _given(corrects__invoice=invoice))


def _charged(invoice: Invoice) -> int:
    """What the invoice charged for its own month: its total without the credits it carries for earlier ones."""
    # guard: unscoped-ok: the credit lines of the invoice the service bills
    carried = InvoiceLine.objects.filter(invoice=invoice, corrects__isnull=False)
    return invoice.total_minor - sum(carried.values_list("amount_minor", flat=True))


def creditable(invoice: Invoice) -> int:
    """What may still be given back on an issued invoice, by a credit note or for its orders."""
    # guard: unscoped-ok: the credit notes of the invoice the service bills
    notes = sum(CreditNote.objects.filter(invoice=invoice).values_list("amount_minor", flat=True))
    return max(_charged(invoice) - notes - given_back(invoice), 0)


def owed(client_id, **billed_on) -> list[Owed]:
    """Each billed line with something to give back, oldest first. ``billed_on``: filters on ``BilledOrder``."""
    counts = _reversed_by_line(client_id, **billed_on)
    if not counts:
        return []
    # guard: unscoped-ok: the billed lines found above
    lines = InvoiceLine.objects.filter(pk__in=counts).select_related("invoice")
    room: dict = {}
    found = []
    for line in lines.order_by("invoice__period", "invoice__issued_at", "position"):
        given = _given(corrects=line)
        room.setdefault(line.invoice_id, creditable(line.invoice))
        due = _reduction(line, counts[line.pk]) + sum(row.amount_minor for row in given)
        due = min(max(due, 0), room[line.invoice_id])
        room[line.invoice_id] -= due
        if due:
            covered = max((row.basis["reversed_count"] for row in given), default=0)
            found.append(Owed(line, counts[line.pk], max(counts[line.pk] - covered, 0), due))
    return found


def fit(client_id, currency: str, period: date, lines: list[dict]) -> tuple[list[dict], bool]:
    """``lines`` (a contract draft's, without credits) with the credits owed from earlier months, and whether a part
    stays for a later invoice. A client with none gets the same list back."""
    due = owed(client_id, line__invoice__currency=currency, line__invoice__period__lt=period)
    if not due:
        return lines, False
    room = max(sum(line["amount_minor"] for line in lines), 0)
    credits, carried = [], False
    for row in due:
        taken = min(row.amount_minor, room)
        room -= taken
        carried = carried or taken < row.amount_minor
        if taken:
            credits.append(_line(row, taken))
    first = next((i for i, line in enumerate(lines) if line.get("adjustment") is not None), len(lines))
    return [*lines[:first], *credits, *lines[first:]], carried


def _line(row: Owed, taken: int) -> dict:
    billed, basis = row.line.invoice, row.line.basis
    return {
        "kind": InvoiceLine.Kind.ORDER_CREDIT,
        "description": f"Credit for orders reversed after invoice {billed.number}",
        "amount_minor": -taken,
        "basis": {
            "invoice_id": str(billed.pk),
            "invoice_number": billed.number,
            "period": f"{billed.period:%Y-%m}",
            "version_id": basis["version_id"],
            "per_order_minor": basis["per_order_minor"],
            "billed_count": basis["order_count"],
            "order_count": row.new_count,  # reversed since the last credit of this line
            "reversed_count": row.reversed_count,  # all of them so far
            "owed_minor": row.amount_minor,
            "carried_minor": row.amount_minor - taken,
        },
        "corrects": row.line,
    }


def summary(invoice: Invoice) -> dict | None:
    """For the billed invoice's own page: its orders, how many are reversed, what was credited on later invoices and
    what is still open. None when it billed no orders by the piece, or is not in force."""
    if invoice.status not in LIVE:
        return None
    # guard: unscoped-ok: a count on an invoice the caller may read; shown only with clients.business_metrics
    billed = BilledOrder.objects.filter(line__invoice=invoice).count()
    if not billed:
        return None
    return {
        "billed_count": billed,
        "reversed_count": sum(_reversed_by_line(invoice.client_id, line__invoice=invoice).values()),
        "credited_minor": given_back(invoice),
        "open_minor": sum(row.amount_minor for row in owed(invoice.client_id, line__invoice=invoice)),
    }
