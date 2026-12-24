"""The client hub's two money cards (owner, 24 Dec). Read only: nothing here writes.

**Balance** (المتبقي), per currency: the contracts' upfront value minus what the client has paid, net.

- A contract's upfront value is ``upfront_minor`` of its newest version that states one (a version that states none
  keeps the earlier value; its start date does not matter: the value is agreed when it is recorded). The client's
  contracts, ended ones too, are summed per currency.
- **Unknown is not zero.** A contract none of whose versions states a value makes the balance of its currency (its
  newest version's) unknown: no upfront total and no balance there. Nothing is derived from the monthly base fee.
- Paid is every payment minus every refund, leaving out reversed rows and the reversals themselves, as the duplicate
  check does (``finance.payments``). Payments carry no purpose or invoice link, so **every** payment of the currency
  counts, whatever it paid for.
- ``balance_minor`` = upfront - paid; below zero the client paid more than the value. Currencies are never added or
  converted.

**Revenue share** of the current Cairo month, never part of the balance: the platform's newest signed totals of the
month (``finance.sales_totals``), their reconciliation (``finance.sales_reconciliation``) and the amount the invoice's
own commission rules give on them (``finance.commission``: rate or band, minimum, cap). The base is the **paid** sales,
as the invoice's is; reversed sales are shown beside it. When one contract version is in force for the whole month, the
base is the signed total. Otherwise sales must be split by day, which only the events held can do: they are used only
while they match the signed totals, else there is no amount (``not_reconciled``).
"""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Sum
from django.db.models.functions import TruncDate

from fleet.models import Client

from . import commission, finance_settings, invoices, sales_reconciliation
from .models import SALES_VIEW, VIEW, Contract, ContractVersion, Payment, SalesEvent, SalesTotalsReport
from .server_costs import cairo_today, exponent

NOT_RECONCILED = "not_reconciled"
NO_CONTRACT = "no_contract"
UNKNOWN = "upfront_unknown"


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

    paid: dict[str, int] = defaultdict(int)
    rows = (
        Payment.objects.for_user(user, VIEW)
        .filter(client_id=client_id, kind__in=(Payment.Kind.PAYMENT, Payment.Kind.REFUND), reversed_by__isnull=True)
        .values("currency", "kind")
        .annotate(total=Sum("amount_minor"))
        .order_by()
    )
    for row in rows:
        sign = -1 if row["kind"] == Payment.Kind.REFUND else 1
        paid[row["currency"]] += sign * int(row["total"])

    currencies = []
    for currency in sorted(set(upfront) | unknown | set(paid)):
        value = None if currency in unknown else upfront.get(currency)
        currencies.append(
            {
                "currency": currency,
                "exponent": exponent(currency),
                "upfront_minor": value,
                "paid_minor": paid.get(currency, 0),
                "balance_minor": None if value is None else value - paid.get(currency, 0),
            }
        )
    if not contracts:
        state = NO_CONTRACT
    elif unknown:
        state = UNKNOWN
    else:
        state = "ok"
    return {"state": state, "currencies": currencies}


def _event_days(report: SalesTotalsReport) -> list[dict]:
    """The paid events the reconciliation compared, by Cairo day."""
    start, end = sales_reconciliation.month_bounds(report.period)
    # guard: unscoped-ok: only the events of the client of a report the caller may see
    rows = SalesEvent.objects.filter(
        client_id=report.client_id,
        seq__lte=report.through_seq,
        occurred_at__gte=start,
        occurred_at__lt=end,
        kind="paid",
    )
    rows = rows.annotate(day=TruncDate("occurred_at", tzinfo=sales_reconciliation.CAIRO))
    rows = rows.values("day", "currency").annotate(total=Sum("amount_minor")).order_by("day", "currency")
    return [{"day": row["day"], "currency": row["currency"], "paid_minor": int(row["total"])} for row in rows]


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
        "model": None,
        "rate_bp": None,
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
            days = [{"day": period, "currency": row["currency"], "paid_minor": row["paid_minor"]} for row in sales]
        elif reconciliation == "matched":
            days = _event_days(report)
        else:
            split_unknown = True
    source = finance_settings.current().student_count_source
    count = invoices.student_count(client, period, source)

    reasons: list[str] = []
    due, rate_bp, model = None, None, None
    for span in spans:
        if span.version.currency != currency:  # as the invoice: two currencies are never added
            reasons.append(commission.CURRENCY_DIFFERS)
            continue
        terms = invoices.terms_of(span.version)
        month = commission.Month(
            first=span.first,
            last=span.last,
            month_days=last.day,
            contract_currency=currency,
            days=days,
            student_count=count,
            count_source=source,
        )
        result = commission.compute(terms, month)
        if terms is not None:
            model, rate_bp = terms.model, result.basis.get("rate_bp", terms.rate_bp)
        if result.amount_minor is None:
            missing = result.reason == commission.REPORT_MISSING and split_unknown
            reasons.append(NOT_RECONCILED if missing else result.reason)
            continue
        due = (due or 0) + result.amount_minor
    return {
        **answer,
        "model": model,
        "rate_bp": rate_bp,
        "currency": currency,
        "exponent": exponent(currency),
        "due_minor": due,
        "reasons": list(dict.fromkeys(reasons)),
    }
