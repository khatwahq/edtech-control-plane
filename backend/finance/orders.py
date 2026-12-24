"""The paid orders a ``per_order`` commission counts (design/finance.md §3.5). Read only.

**The source is the platform's signed sales events** (``SalesEvent``), checked against its signed monthly totals
(``finance.sales_reconciliation``). The platform records one ``paid`` event for each order that becomes PAID, whether a
gateway paid it or its staff approved a manual payment, and one ``reversed`` event when an order leaves PAID, each with
the order's own amount. Access given without an order has no event. The signed monthly report is **not** used: its
``paid_count`` has the orders of zero amount in it, and it says nothing of reversals (``refunds`` is null).

**An order counts** on the Cairo day it was paid, when its amount is above zero and that ``paid`` event is the last one
held of its order: a reversal held when the count is made takes it out, whenever it was made, and an order paid again
after a reversal counts once, on the later day. A draft holds the count of the moment it was built (a rebuild counts
again, and an out-of-date draft is not issued). A reversal that comes after the issue changes no issued invoice: it is
credited on a later one (``finance.order_credits``). ``adjusted`` events (planned, not in the signed totals) are not
read.

**No guess.** There is a count only while the events match the month's newest signed totals and the platform finds no
paid order without its event (else ``not_reconciled``). With ``closed`` (an invoice) those totals must also have been
made after the month ended; without such totals the reason is ``orders_not_reported``.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.db.models import Max

from . import commission, sales_reconciliation
from .models import SalesEvent, SalesTotalsReport


def current_totals(client_id, period: date) -> SalesTotalsReport | None:
    # guard: unscoped-ok: system read by the commission calculation; the callers check who may see its result
    reports = SalesTotalsReport.objects.filter(client_id=client_id, period=period)
    return reports.order_by("-received_at", "-generated_at").first()


def problem_of(report: SalesTotalsReport | None, *, closed: bool, status: str | None = None) -> str:
    """Why the month's orders cannot be counted (a key of ``commission.REASONS``), or ``""``. ``status``: the
    reconciliation's, when the caller already has it."""
    if report is None:
        return commission.ORDERS_NOT_REPORTED
    if closed and report.generated_at < sales_reconciliation.month_bounds(report.period)[1]:
        return commission.ORDERS_NOT_REPORTED
    if (status or sales_reconciliation.compare(report)["status"]) != "matched" or report.checks["paid_without_event"]:
        return commission.NOT_RECONCILED
    return ""


def count(report: SalesTotalsReport, first: date, last: date, currency: str) -> commission.Orders:
    """The orders paid from ``first`` to ``last`` (Cairo days, inclusive, in the report's month)."""
    after = last + timedelta(days=1)
    start = datetime(first.year, first.month, first.day, tzinfo=sales_reconciliation.CAIRO)
    end = datetime(after.year, after.month, after.day, tzinfo=sales_reconciliation.CAIRO)
    # guard: unscoped-ok: system read by the commission calculation; the callers check who may see its result
    held = SalesEvent.objects.filter(client_id=report.client_id, kind__in=sales_reconciliation.KINDS).order_by()
    month = held.filter(kind="paid", seq__lte=report.through_seq, occurred_at__gte=start, occurred_at__lt=end)
    paid = list(month.values_list("order_ref", "seq", "amount_minor", "currency", "pk"))
    # each order's last event, from the first of these on (two flat reads: no join of the events with themselves)
    oldest = min((seq for _ref, seq, *_rest in paid), default=0)
    last_seq = dict(held.filter(seq__gte=oldest).values_list("order_ref").annotate(Max("seq"))) if paid else {}
    undone = zero = 0
    counted = []
    other = False
    for ref, seq, amount, paid_in, event_id in paid:
        if paid_in != currency:
            other = other or amount > 0
        elif amount <= 0:
            zero += 1
        elif last_seq[ref] != seq:
            undone += 1
        else:
            counted.append(event_id)
    return commission.Orders(
        count=len(counted), reversed_count=undone, zero_count=zero, other_currency=other, events=tuple(counted)
    )
