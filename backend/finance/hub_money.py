"""The client hub's two money cards (owner, 24 Dec). Read only: nothing here writes.

**Balance** (المتبقي), per currency: the contracts' upfront value minus what the client has paid towards it, net.

- A contract's upfront value is ``upfront_minor`` of its newest version that states one (a version that states none
  keeps the earlier value; its start date does not matter: the value is agreed when it is recorded). The client's
  contracts, ended ones too, are summed per currency.
- **Unknown is not zero.** A contract none of whose versions states a value makes the balance of its currency (its
  newest version's) unknown: no upfront total and no balance there. Nothing is derived from the monthly base fee.
- Paid is every ``upfront`` payment minus every ``upfront`` refund (as each counts now, a later classification
  included: ``finance.payment_purpose``), leaving out reversed rows
  and the reversals themselves, as the duplicate check does (``finance.payments``). ``revenue_share`` and ``other``
  rows never touch it. Rows with no purpose ("not classified") are **never subtracted**: they are given beside it as a
  count and their net amount.
- ``balance_notes`` says why a balance may surprise: ``unclassified_payments`` (rows with no purpose are left out) and
  ``refund_without_payment`` (in some currency more was refunded than paid towards the upfront value, so the balance
  is above it).
- ``balance_minor`` = upfront - paid; below zero the client paid more than the value. Currencies are never added or
  converted.

**Revenue share** of the current Cairo month, never part of the balance: the platform's newest signed totals of the
month (``finance.sales_totals``), their reconciliation (``finance.sales_reconciliation``) and the amount the invoice's
own commission rules give on them (``finance.commission``: rate or band, minimum, cap).

The base is the paid sales **minus the sales reversed or refunded in the month** (FQ3, design/finance.md §3.4: the
month the reversal was made in, whenever the sale was), never below zero; what exceeds the month's sales is not carried
to a later month. **The invoice's base does not subtract them yet** (``finance.invoices`` reads the monthly report's
paid orders only), so this amount can be lower than the invoice's commission.

When one contract version is in force for the whole month, the base comes from the signed totals. Otherwise sales must
be split by day, which only the events held can do: they are used only while they match the signed totals, else there is
no amount (``not_reconciled``).

A **fixed amount per order** (``per_order``) reads no base: ``order_count`` is the orders paid so far this month on the
version's days, above zero and not reversed (``finance.orders``, as on the invoice). It always needs matched events.

``received`` beside it is what the client paid towards revenue share in the month: ``revenue_share`` payments minus
refunds **received** (``received_on``, a Cairo day) in the current Cairo month, per currency. A payment names no month
it pays for, so this is money in during the month (often settling an earlier month), never subtracted from the amount.
"""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Count, Sum
from django.db.models.functions import TruncDate

from fleet.models import Client

from . import commission, finance_settings, invoices, orders, sales_reconciliation
from .models import SALES_VIEW, VIEW, Contract, ContractVersion, Payment, SalesEvent, SalesTotalsReport
from .payment_purpose import with_purpose
from .server_costs import cairo_today, exponent

NOT_RECONCILED = commission.NOT_RECONCILED
NO_CONTRACT = "no_contract"
UNKNOWN = "upfront_unknown"
UNCLASSIFIED = "unclassified_payments"
REFUND_WITHOUT_PAYMENT = "refund_without_payment"


def _standing(user, client_id):
    """The client's payments and refunds that count, with their ``purpose_now``: not reversed (a reversal row itself
    never counts)."""
    rows = Payment.objects.for_user(user, VIEW).filter(
        client_id=client_id, kind__in=(Payment.Kind.PAYMENT, Payment.Kind.REFUND), reversed_by__isnull=True
    )
    return with_purpose(rows)


def _net(rows) -> dict[str, tuple[int, int]]:
    """Per currency: (payments minus refunds, the number of rows)."""
    found: dict[str, tuple[int, int]] = {}
    for row in rows.values("currency", "kind").annotate(total=Sum("amount_minor"), n=Count("pk")).order_by():
        sign = -1 if row["kind"] == Payment.Kind.REFUND else 1
        net, count = found.get(row["currency"], (0, 0))
        found[row["currency"]] = (net + sign * int(row["total"]), count + row["n"])
    return found


def balance(user, client_id) -> dict:
    """The caller holds ``finance.view`` (scope all); every row is read through ``for_user``."""
    contracts = list(Contract.objects.for_user(user, VIEW).filter(client_id=client_id).values_list("pk", flat=True))
    versions = ContractVersion.objects.for_user(user, VIEW).filter(contract_id__in=contracts)
    newest: dict = {}
    stated: dict = {}
    for row in versions.order_by("version"):
        newest[row.contract_id] = row
        if row.upfront_minor is not None:
            stated[row.contract_id] = row
    upfront: dict[str, int] = defaultdict(int)
    unknown: set[str] = set()
    for pk, latest in newest.items():
        value = stated.get(pk)
        if value is None:
            unknown.add(latest.currency)  # no version ever stated a value
        elif value.currency != latest.currency:
            # a newer version moved the contract to another currency without stating a value: the old value in the old
            # currency no longer describes it, so the newest currency is unknown (never a carried-over amount)
            unknown.add(latest.currency)
        else:
            upfront[value.currency] += value.upfront_minor

    standing = _standing(user, client_id)
    paid = _net(standing.filter(purpose_now=Payment.Purpose.UPFRONT))
    unclassified = _net(standing.filter(purpose_now=""))

    currencies = []
    for currency in sorted(set(upfront) | unknown | set(paid) | set(unclassified)):
        value = None if currency in unknown else upfront.get(currency)
        net = paid.get(currency, (0, 0))[0]
        other_net, other_count = unclassified.get(currency, (0, 0))
        currencies.append(
            {
                "currency": currency,
                "exponent": exponent(currency),
                "upfront_minor": value,
                "paid_minor": net,
                "balance_minor": None if value is None else value - net,
                "unclassified_count": other_count,
                "unclassified_net_minor": other_net,
            }
        )
    if not contracts:
        state = NO_CONTRACT
    elif unknown:
        state = UNKNOWN
    else:
        state = "ok"
    return {"state": state, "currencies": currencies}


def balance_notes(found: dict) -> list[str]:
    """Codes for a ``balance`` answer (module docstring), none when it needs no explaining."""
    notes = []
    if any(row["unclassified_count"] for row in found["currencies"]):
        notes.append(UNCLASSIFIED)
    if any(row["paid_minor"] < 0 for row in found["currencies"]):
        notes.append(REFUND_WITHOUT_PAYMENT)
    return notes


def _event_days(report: SalesTotalsReport) -> list[dict]:
    """The paid and reversed events the reconciliation compared, by Cairo day."""
    start, end = sales_reconciliation.month_bounds(report.period)
    # guard: unscoped-ok: only the events of the client of a report the caller may see
    rows = SalesEvent.objects.filter(
        client_id=report.client_id,
        seq__lte=report.through_seq,
        occurred_at__gte=start,
        occurred_at__lt=end,
        kind__in=sales_reconciliation.KINDS,
    )
    rows = rows.annotate(day=TruncDate("occurred_at", tzinfo=sales_reconciliation.CAIRO))
    days: dict[tuple, dict] = {}
    for row in rows.values("day", "currency", "kind").annotate(total=Sum("amount_minor")).order_by("day", "currency"):
        key = (row["day"], row["currency"])
        entry = days.setdefault(key, {"day": key[0], "currency": key[1], "paid_minor": 0, "reversed_minor": 0})
        entry[f"{row['kind']}_minor"] += int(row["total"])
    return list(days.values())


def _net_bases(spans: list, days: list, currency: str) -> list[int]:
    """Each span's paid minus reversed sales. A span that reversed more than it sold takes the rest from the month's
    other spans, oldest first; no base goes below zero."""
    nets = [
        sum(
            row["paid_minor"] - row["reversed_minor"]
            for row in days
            if row["currency"] == currency and span.first <= row["day"] <= span.last
        )
        for span in spans
    ]
    short = -sum(net for net in nets if net < 0)
    bases = []
    for net in nets:
        taken = min(max(net, 0), short)
        short -= taken
        bases.append(max(net, 0) - taken)
    return bases


def _received(user, client_id, period) -> list[dict]:
    """``revenue_share`` payments net of refunds received in the month, per currency."""
    rows = _standing(user, client_id).filter(
        purpose_now=Payment.Purpose.REVENUE_SHARE, received_on__range=(period, invoices.month_last(period))
    )
    return [
        {"currency": currency, "exponent": exponent(currency), "paid_minor": net}
        for currency, (net, _) in sorted(_net(rows).items())
    ]


def revenue_share(user, client_id) -> dict:
    """The caller holds ``finance.view``, ``sales.view`` and ``clients.business_metrics``."""
    period = cairo_today().replace(day=1)
    reports = SalesTotalsReport.objects.for_user(user, SALES_VIEW).filter(client_id=client_id, period=period)
    report = reports.order_by("-received_at", "-generated_at").first()
    compared = sales_reconciliation.compare(report) if report is not None else None
    reconciliation = compared["status"] if compared else "no_report"
    sales = [
        {
            "currency": row["currency"],
            "exponent": row["exponent"],
            "paid_minor": row["reported_events"]["paid_minor"],
            "reversed_minor": row["reported_events"]["reversed_minor"],
        }
        for row in (compared["currencies"] if compared else [])
    ]
    answer = {
        "period": f"{period:%Y-%m}",
        "reconciliation": reconciliation,
        "received_at": report.received_at if report else None,
        "sales": sales,
        "received": _received(user, client_id, period),
        "model": None,
        "rate_bp": None,
        "per_order_minor": None,
        "order_count": None,
        "reversed_order_count": None,
        "currency": None,
        "exponent": None,
        "due_minor": None,
        "reasons": [NO_CONTRACT],
    }
    # guard: unscoped-ok: the client named; the caller reads every client's contracts (finance.view, scope all)
    client = Client.objects.get(pk=client_id)
    spans = invoices.segments(client, period)
    if not spans:
        return answer

    currency = spans[-1].version.currency
    last = invoices.month_last(period)
    whole = len(spans) == 1 and spans[0].first == period and spans[0].last == last
    days, split_unknown = None, False
    if report is not None:
        if whole:
            days = [
                {key: row[key] for key in ("currency", "paid_minor", "reversed_minor")} | {"day": period}
                for row in sales
            ]
        elif reconciliation == "matched":
            days = _event_days(report)
        else:
            split_unknown = True
    source = finance_settings.current().student_count_source
    count = invoices.student_count(client, period, source)

    billed = [span for span in spans if span.version.currency == currency]
    bases = dict(zip(billed, _net_bases(billed, days, currency), strict=True)) if days is not None else {}
    reasons: list[str] = []
    due, rate_bp, model, per_order = None, None, None, None
    order_count, reversed_count = None, None
    for span in spans:
        if span.version.currency != currency:  # as the invoice: two currencies are never added
            reasons.append(commission.CURRENCY_DIFFERS)
            continue
        terms = invoices.terms_of(span.version)
        # the commission rules take paid rows: the span's net base, and other currencies' sales as they are (a sale in
        # another currency gives no amount, as on the invoice)
        span_days = None
        if days is not None:
            span_days = [{"day": span.first, "currency": currency, "paid_minor": bases[span]}]
            span_days += [row for row in days if row["currency"] != currency]
        counted, uncounted = None, ""
        if terms is not None and terms.model in (commission.PER_ORDER,):
            uncounted = orders.problem_of(report, closed=False, status=reconciliation)
            if not uncounted:
                counted = orders.count(report, span.first, span.last, terms.currency)
        month = commission.Month(
            first=span.first,
            last=span.last,
            month_days=last.day,
            contract_currency=currency,
            days=span_days,
            student_count=count,
            count_source=source,
            orders=counted,
            orders_problem=uncounted,
        )
        result = commission.compute(terms, month)
        if terms is not None:
            model, rate_bp = terms.model, result.basis.get("rate_bp", terms.rate_bp)
            per_order = terms.per_order_minor
        if result.amount_minor is None:
            missing = result.reason == commission.REPORT_MISSING and split_unknown
            reasons.append(NOT_RECONCILED if missing else result.reason)
            continue
        due = (due or 0) + result.amount_minor
        if counted is not None:
            order_count = (order_count or 0) + counted.count
            reversed_count = (reversed_count or 0) + counted.reversed_count
    return {
        **answer,
        "model": model,
        "rate_bp": rate_bp,
        "per_order_minor": per_order,
        "order_count": order_count,
        "reversed_order_count": reversed_count,
        "currency": currency,
        "exponent": exponent(currency),
        "due_minor": due,
        "reasons": list(dict.fromkeys(reasons)),
    }
