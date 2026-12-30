"""The Finance page's figures (design/finance.md §6.5). Read only: nothing here writes.

**Collected** this month: every payment minus every refund by ``received_on`` (a Cairo day), whatever it was for. A
reversed row and its reversal are both left out (``hub_money.counting``), so a mistake leaves the month it was made
in. It is compared with **the same days of the previous month** (the 1st to today's day, or to that month's last day
when it is shorter): a part of a month against a whole one would always look like a fall. ``change_bp`` is null when the
previous figure is zero or below.

**Owed** (``owed``): what is open on issued invoices (``finance.settlement``), per currency. ``due`` is all of it,
whenever it is payable; ``overdue`` is the part of it whose due date has passed, never to be added to ``due``. An
invoice is late by its date, as ``days_overdue`` is, not by the daily sweep having run.

**Our share**, per client and month, comes from one of two sources and always says which:

- ``billed``: the month's contract invoice is issued (or overdue; not void): its commission lines, as issued. They are
  a fact: nothing is computed again. A later order credit or a credit note does not change them; ``corrected`` says
  that one exists. An issued invoice without a commission line has no amount, and its notes are the reasons.
- ``estimated``: no such invoice (none, a draft or a void one): ``hub_money.share_of``, the client hub's own
  computation, on the platform's newest signed totals of the month. The invoice will be worked out from the signed
  monthly report instead, so it can differ.

A total is ``billed`` only when every amount in it is; else it is ``estimated``, with the two parts beside it. A client
that owes a share nobody can work out (no signed totals, no rate, ...) is never a zero: it is left out and counted in
``incomplete_clients``, as is an estimate for a closed month on totals made before the month ended.

``base_minor`` is the sales the share was taken from, as the source says it (``basis`` of the invoice line, or of
``finance.commission``); a flat fee or an amount per order has none. ``rate_bp`` is given only when it explains the
whole amount: one rate everywhere, no minimum and no cap applied. So the base follows whatever rule ``share_of`` has.

**Reconciliation** is ``finance.sales_reconciliation``'s: the sales events held here against the platform's signed
totals. It says nothing of the money received: a payment names no month it pays for.

Currencies are never added or converted. A client whose platform counts a currency in another unit than ours is left
out of the sales totals and counted (``sales_left_out``).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.db.models import Count, Min, Q, Sum

from fleet.models import Client

from . import commission, finance_settings, hub_money, invoices, revenue, sales_reconciliation, settlement
from .models import MAX_BASIS_POINTS, SALES_VIEW, VIEW, CreditNote, Invoice, InvoiceLine, Payment, SalesTotalsReport
from .server_costs import cairo_today, exponent

BILLED, ESTIMATED = "billed", "estimated"
SAME_DAYS = "same_days"
MONTHS = revenue.MONTHS  # the series: the current month and the 11 before it


# --- collected -------------------------------------------------------------------------------------------------------


def collected(user, key: str) -> dict:
    """The caller holds ``key`` (one of ``PAYMENT_READERS``) at scope all."""
    today = cairo_today()
    first = today.replace(day=1)
    before = revenue.shift(first, -1)
    before_last = invoices.month_last(before)
    until = min(before_last, before + timedelta(days=today.day - 1))

    def total(start: date, end: date) -> dict[str, int]:
        rows = Payment.objects.for_user(user, key).filter(received_on__range=(start, end))
        return {code: net for code, (net, _) in hub_money.net_by_currency(hub_money.counting(rows)).items()}

    now, then = total(first, today), total(before, until)
    return {
        "month": f"{first:%Y-%m}",
        "from": first,
        "to": today,
        "compared_with": {
            "basis": SAME_DAYS,
            "month": f"{before:%Y-%m}",
            "from": before,
            "to": until,
            "whole_month": until == before_last,
        },
        "currencies": [
            {
                "currency": code,
                "exponent": exponent(code),
                "amount_minor": now.get(code, 0),
                "previous_minor": then.get(code, 0),
                "change_bp": change_bp(now.get(code, 0), then.get(code, 0)),
            }
            for code in sorted(set(now) | set(then))
        ],
    }


def change_bp(now: int, then: int) -> int | None:
    """The change from ``then`` in basis points, rounded half away from zero; None with nothing to compare to."""
    if then <= 0:
        return None
    size = commission.round_half_up(abs(now - then) * MAX_BASIS_POINTS, then)
    return size if now >= then else -size


# --- owed -------------------------------------------------------------------------------------------------------------


def owed(user, *, sales: bool) -> dict:
    """The caller holds ``finance.view`` at scope all. Without ``sales`` (``clients.business_metrics``) the amounts are
    hidden, as an invoice's total is: only the numbers of invoices and the days are given."""
    today = cairo_today()
    rows = settlement.owing(Invoice.objects.for_user(user, VIEW))
    late = Q(due_on__lt=today)
    found = rows.order_by().values("currency").annotate(
        due=Sum("open_sum"), due_count=Count("pk"),
        late=Sum("open_sum", filter=late), late_count=Count("pk", filter=late), oldest=Min("due_on", filter=late),
    )  # fmt: skip
    return {
        "amounts": "shown" if sales else "hidden",
        "currencies": [
            {
                "currency": row["currency"],
                "exponent": exponent(row["currency"]),
                "due": {"amount_minor": int(row["due"]) if sales else None, "invoices": row["due_count"]},
                "overdue": {
                    "amount_minor": int(row["late"] or 0) if sales else None,
                    "invoices": row["late_count"],
                    "oldest_days": (today - row["oldest"]).days if row["oldest"] else 0,
                },
            }
            for row in sorted(found, key=lambda row: row["currency"])
        ],
    }


# --- our share, for every client and several months at once ----------------------------------------------------------


@dataclass
class Share:
    source: str
    currency: str | None = None
    amount_minor: int | None = None
    parts: list[dict] = field(default_factory=list)  # the ``basis`` of each amount in it
    reasons: list[str] = field(default_factory=list)
    invoice: dict | None = None
    corrected: bool = False

    @property
    def missing(self) -> bool:
        """Some of what the contract's terms are worth is not in the amount."""
        return any(reason in commission.TO_CONFIRM for reason in self.reasons)


@dataclass
class Row:
    client: dict
    report: SalesTotalsReport | None
    compared: dict | None
    gap: list | None
    share: Share
    final: bool | None  # the signed totals were made after the month ended; None: there are none

    def incomplete(self, closed: bool) -> bool:
        partial = closed and self.share.source == ESTIMATED and self.final is False
        return self.share.missing or (partial and self.share.amount_minor is not None)


def _reports(user, months: list[date]) -> dict[tuple, SalesTotalsReport]:
    """The newest signed totals of each client and month."""
    rows = SalesTotalsReport.objects.for_user(user, SALES_VIEW).filter(period__in=months)
    rows = rows.order_by("client_id", "period", "-received_at", "-generated_at").distinct("client_id", "period")
    return {(row.client_id, row.period): row for row in rows.defer("payload", "signature")}


def _billed(user, months: list[date]) -> dict[tuple, Share]:
    """The commission of each client and month whose contract invoice is issued and not void."""
    held = Invoice.objects.for_user(user, VIEW).filter(period__in=months, status__in=invoices.LIVE, charges_only=False)
    found, by_invoice = {}, {}
    for pk, client_id, period, number, currency, notes in held.values_list(
        "pk", "client_id", "period", "number", "currency", "commission_notes"
    ):
        reasons = [note for note in notes if note in commission.REASONS]
        share = Share(BILLED, currency, reasons=reasons, invoice={"id": str(pk), "number": number})
        found[(client_id, period)] = by_invoice[pk] = share
    lines = InvoiceLine.objects.for_user(user, VIEW)
    billed = lines.filter(invoice__in=by_invoice, kind=InvoiceLine.Kind.COMMISSION).order_by("invoice_id", "position")
    for pk, amount, basis in billed.values_list("invoice_id", "amount_minor", "basis"):
        by_invoice[pk].amount_minor = (by_invoice[pk].amount_minor or 0) + amount
        by_invoice[pk].parts.append(basis)
    credited = lines.filter(corrects__invoice__in=by_invoice, invoice__status__in=invoices.LIVE)
    noted = CreditNote.objects.for_user(user, VIEW).filter(invoice__in=by_invoice)
    for pk in {*credited.values_list("corrects__invoice_id", flat=True), *noted.values_list("invoice_id", flat=True)}:
        by_invoice[pk].corrected = True
    return found


def load(user, months: list[date]) -> dict[date, list[Row]]:
    """Each month's rows, by client name: a client with signed totals or an issued commission in the month, or (unless
    archived) with commission terms in force in it. The caller holds ``finance.view``, ``sales.view`` and
    ``clients.business_metrics`` at scope all.

    The number of queries does not grow with the clients or the months, except for an **estimated** month that must be
    read by day or by order: a contract version that starts or ends inside it, or an amount per order."""
    current = cairo_today().replace(day=1)
    reports = _reports(user, months)
    compared = sales_reconciliation.compare_all(list(reports.values()))
    billed = _billed(user, months)
    # guard: unscoped-ok: the names of clients whose contracts and sales the caller may read (scope all)
    clients = list(Client.objects.order_by("name", "pk").values("pk", "name", "slug", "status"))
    ids = [client["pk"] for client in clients]
    spans = invoices.all_segments(ids, months)
    source = finance_settings.current().student_count_source
    counts = invoices.student_counts(ids, months, source)
    found: dict[date, list[Row]] = {month: [] for month in months}
    for month in months:
        closed, end = month < current, sales_reconciliation.month_bounds(month)[1]
        for client in clients:
            key = (client["pk"], month)
            report, share = reports.get(key), billed.get(key)
            if share is None and report is None and client["status"] == Client.Status.ARCHIVED:
                continue
            result, gap = compared[report.pk] if report is not None else (None, None)
            if share is None:
                facts = hub_money.ShareFacts(
                    period=month,
                    report=report,
                    compared=result,
                    spans=spans.get(key, []),
                    count_source=source,
                    student_count=counts.get(key),
                    closed=closed,
                )
                answer, parts = hub_money.share_of(facts)
                share = Share(ESTIMATED, answer["currency"], answer["due_minor"], parts, answer["reasons"])
            if report is None and share.amount_minor is None and not share.missing:
                continue  # nothing reported, nothing owed: not a revenue-share client this month
            final = report.generated_at >= end if report is not None else None
            named = {"id": str(client["pk"]), "name": client["name"], "slug": client["slug"]}
            found[month].append(Row(named, report, result, gap, share, final))
    return found


def explained(parts: list[dict]) -> tuple[int | None, int | None]:
    """``(base, rate)`` of the amounts with these bases: the base is the sum of those that have one; the rate only when
    it alone explains every amount."""
    bases = [part["base_minor"] for part in parts if "base_minor" in part]
    rates = {part.get("rate_bp") for part in parts}
    limited = any(part.get("minimum_applied") or part.get("cap_applied") for part in parts)
    one = len(bases) == len(parts) and len(rates) == 1 and not limited
    return (sum(bases) if bases else None), (rates.pop() if one else None)


def _sales(row: Row) -> list[dict]:
    return [
        {
            "currency": item["currency"],
            "exponent": item["exponent"],
            "paid_minor": item["reported_events"]["paid_minor"],
            "reversed_minor": item["reported_events"]["reversed_minor"],
        }
        for item in (row.compared["currencies"] if row.compared else [])
    ]


def totals(rows: list[Row], *, closed: bool) -> list[dict]:
    """Per currency, the sales reported and our share, over the month's clients."""
    sales: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # paid, reversed, clients left out
    amounts: dict[tuple[str, str], int] = {}
    parts: dict[str, list[dict]] = defaultdict(list)
    incomplete: dict[str, int] = defaultdict(int)
    for row in rows:
        for item in _sales(row):
            entry = sales[item["currency"]]
            if item["exponent"] != exponent(item["currency"]):
                entry[2] += 1
                continue
            entry[0] += item["paid_minor"]
            entry[1] += item["reversed_minor"]
        share = row.share
        if share.amount_minor is not None:
            key = (share.currency, share.source)
            amounts[key] = amounts.get(key, 0) + share.amount_minor
            parts[share.currency] += share.parts
        if row.incomplete(closed):
            incomplete[share.currency] += 1
    found = []
    for code in sorted(set(sales) | {code for code, _ in amounts} | set(incomplete)):
        paid, undone, left_out = sales.get(code, (0, 0, 0))
        billed, estimated = amounts.get((code, BILLED)), amounts.get((code, ESTIMATED))
        known = billed is not None or estimated is not None
        base, rate = explained(parts.get(code, []))
        found.append(
            {
                "currency": code,
                "exponent": exponent(code),
                "sales_paid_minor": paid,
                "sales_reversed_minor": undone,
                "sales_left_out": left_out,
                "share_minor": (billed or 0) + (estimated or 0) if known else None,
                "source": None if not known else ESTIMATED if estimated is not None else BILLED,
                "billed_minor": billed,
                "estimated_minor": estimated,
                "base_minor": base,
                "rate_bp": rate,
                "incomplete_clients": incomplete.get(code, 0),
            }
        )
    return found


def _status(row: Row) -> str:
    return row.compared["status"] if row.compared else "no_report"


def counts(rows: list[Row]) -> dict:
    states = [_status(row) for row in rows]
    return {
        "total": len(rows),
        "reconciled": states.count("matched"),
        "needs_review": states.count("mismatch"),
        "pending": states.count("pending"),
        "not_reported": states.count("no_report"),
    }


def _row_data(row: Row, closed: bool) -> dict:
    share = row.share
    base, rate = explained(share.parts)
    return {
        "client": row.client,
        "sales": _sales(row),
        "totals_received_at": row.report.received_at if row.report else None,
        "totals_final": row.final,
        "reconciliation": _status(row),
        "gap": row.gap,
        "share": {
            "source": share.source,
            "currency": share.currency,
            "exponent": exponent(share.currency) if share.currency else None,
            "amount_minor": share.amount_minor,
            "base_minor": base,
            "rate_bp": rate,
            "reasons": share.reasons,
            "incomplete": row.incomplete(closed),
            "invoice": share.invoice,
            "corrected": share.corrected,
        },
    }


def _series(by_month: dict[date, list[dict]]) -> list[dict]:
    """Per currency, one point for each month; a month with no figure is null, never zero."""
    fields = ("share_minor", "source", "billed_minor", "estimated_minor")
    codes = {
        row["currency"]
        for found in by_month.values()
        for row in found
        if row["share_minor"] is not None or row["incomplete_clients"]
    }
    series = []
    for code in sorted(codes):
        points = []
        for month, found in by_month.items():
            # guard: not-a-secret: an ISO 4217 currency code
            row = next((row for row in found if row["currency"] == code), None)
            point = {name: row[name] if row else None for name in fields}
            missing = row["incomplete_clients"] if row else 0
            points.append({"month": f"{month:%Y-%m}", **point, "incomplete_clients": missing})
        series.append({"currency": code, "exponent": exponent(code), "points": points})
    return series


def share_this_month(user) -> dict:
    """The card: the clients' shares of the current month, the sales they come from, and the rate if one fits all."""
    month = cairo_today().replace(day=1)
    rows = load(user, [month])[month]
    return {"month": f"{month:%Y-%m}", "currencies": totals(rows, closed=False), "clients": counts(rows)}


def month_view(user, month: date) -> dict:
    """The Revenue tab: ``month`` (not after the current one) per client, its totals, and the last 12 months."""
    current = cairo_today().replace(day=1)
    window = [revenue.shift(current, offset) for offset in range(-(MONTHS - 1), 1)]
    held = load(user, sorted({*window, month}))
    rows, closed = held[month], month < current
    return {
        "month": f"{month:%Y-%m}",
        "closed": closed,
        "clients": counts(rows),
        "totals": totals(rows, closed=closed),
        "results": [_row_data(row, closed) for row in rows],
        "series": _series({at: totals(held[at], closed=at < current) for at in window}),
    }
