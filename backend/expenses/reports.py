"""Totals of the ledger over a period, by month, category, vendor, client and service. Every one is **per
currency**: two currencies are never added. A reversal subtracts what it cancels. Sums run in the
database on integer minor units. A row that nets to zero is left out.

``by_client`` and ``by_service`` cover the whole total: what no allocation line gives to a client (or a service) is
the row with ``null``.

``converted`` stands beside those totals, never instead of them: one EGP total made only of the rate stored on each
expense (the rate on the payment day), so it never moves when a rate is entered later.

- a row in EGP counts as it is; a row whose stored rate is to EGP is multiplied by it and rounded once, to the minor
  unit, ``ROUND_HALF_UP`` (on the amount, before the sign);
- any other row (no rate, or a rate to another currency) is **left out**: counted, and totalled per currency;
- a reversal carries the rate of the row it cancels, so the two net to exactly zero. Both are rows, and both count."""

from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.db.models import BigIntegerField, Case, F, Min, Q, Sum, When
from django.db.models.functions import TruncMonth

from core.periods import MAX_MONTHS, Period
from finance.services import exponent
from fleet.models import Client

from .models import Expense, ExpenseAllocation, ExpenseCategory, Vendor

CONVERTED = "EGP"
BASIS = "stored_rate_on_payment_day"


def _signed(amount: str, kind: str):
    cancels = When(**{kind: Expense.Kind.REVERSAL}, then=-F(amount))
    return Sum(Case(cancels, default=F(amount), output_field=BigIntegerField()))


def _grouped(rows, *keys: str) -> dict[tuple, int]:
    """(``keys``..., currency) -> net minor units."""
    found = rows.order_by().values(*keys, "currency").annotate(total=_signed("amount_minor", "kind"))
    return {(*(row[key] for key in keys), row["currency"]): int(row["total"]) for row in found}


def _money(currency: str, amount: int) -> dict:
    return {"currency": currency, "amount_minor": amount, "exponent": exponent(currency)}


def _rows(totals: dict[tuple, int], label) -> list[dict]:
    """One row per group and currency, the largest first within a currency."""
    kept = [(key, amount) for key, amount in totals.items() if amount]
    kept.sort(key=lambda item: (item[0][-1], -item[1], str(item[0][0])))
    return [{**label(key[0]), **_money(key[-1], amount)} for key, amount in kept]


def _allocated(lines, field: str, totals: dict[str, int]) -> dict[tuple, int]:
    """(``field`` value, currency) -> net minor units, with the unallocated remainder under ``None``."""
    found = (
        lines.order_by()
        .values(field, money=F("expense__currency"))
        .annotate(total=_signed("amount_minor", "expense__kind"))
    )
    grouped: dict[tuple, int] = defaultdict(int)
    given: dict[str, int] = defaultdict(int)
    for row in found:
        if row[field] in (None, ""):
            continue
        grouped[(row[field], row["money"])] += int(row["total"])
        given[row["money"]] += int(row["total"])
    for currency, total in totals.items():
        grouped[(None, currency)] = total - given[currency]
    return grouped


def in_egp(row: Expense) -> int | None:
    """The row's amount in EGP minor units, before the sign, by the rule above: rounded once, and None when it has no
    rate to EGP. Every conversion of an expense goes through here."""
    if row.currency == CONVERTED:
        return row.amount_minor
    if row.fx_rate is None or row.fx_currency != CONVERTED:
        return None
    with localcontext() as context:
        context.prec = 60  # exact for any amount times any stored rate
        exact = Decimal(row.amount_minor) * row.fx_rate * Decimal(10) ** (exponent(CONVERTED) - exponent(row.currency))
        return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _converted(rows) -> dict:
    rated = Q(fx_currency=CONVERTED, fx_rate__isnull=False)
    own = rows.filter(currency=CONVERTED)
    with_rate = rows.exclude(currency=CONVERTED).filter(rated)
    without = rows.exclude(currency=CONVERTED).exclude(rated)
    total, count = sum(_grouped(own).values()), own.count()
    found = with_rate.order_by().only("kind", "currency", "amount_minor", "fx_rate", "fx_currency")
    for row in found.iterator():
        value = in_egp(row)
        total += -value if row.kind == Expense.Kind.REVERSAL else value
        count += 1
    left_out = sorted((key[0], amount) for key, amount in _grouped(without).items())
    return {
        **_money(CONVERTED, total),
        "basis": BASIS,
        "rows_converted": count,
        "rows_without_rate": without.count(),
        "totals_without_rate": [_money(currency, amount) for currency, amount in left_out if amount],
    }


def report(user, permission: str, period: Period) -> dict:
    ledger = Expense.objects.for_user(user, permission)
    # guard: unscoped-ok: the earliest day of the rows this reader may list
    earliest = ledger.aggregate(day=Min("spent_on"))["day"] if period.first is None else None
    first = period.since(earliest)
    rows = ledger.filter(spent_on__range=(first, period.last))
    lines = ExpenseAllocation.objects.for_user(user, permission).filter(expense__spent_on__range=(first, period.last))

    totals = {key[0]: amount for key, amount in _grouped(rows).items()}
    months = _grouped(rows.annotate(month=TruncMonth("spent_on")), "month")
    newest = sorted({month for month, _ in months})[-MAX_MONTHS:]
    by_category = _grouped(rows, "category_id")
    by_vendor = _grouped(rows, "vendor_id")
    by_client = _allocated(lines, "client_id", totals)
    by_service = _allocated(lines, "service", totals)

    categories = {
        row.pk: {"id": str(row.pk), "slug": row.slug, "name": row.name, "name_ar": row.name_ar}
        for row in ExpenseCategory.objects.for_user(user, permission)
    }
    vendors = {
        row.pk: {"id": str(row.pk), "name": row.name}
        for row in Vendor.objects.for_user(user, permission).filter(pk__in=[key[0] for key in by_vendor])
    }
    # guard: unscoped-ok: the names of the clients the ledger's own lines name
    named = Client.objects.filter(pk__in=[key[0] for key in by_client if key[0]])
    clients = {row.pk: {"id": str(row.pk), "name": row.name, "slug": row.slug} for row in named}

    return {
        "period": period.data(first),
        "totals": [_money(currency, amount) for currency, amount in sorted(totals.items()) if amount],
        "converted": _converted(rows),
        "by_month": [
            {"month": f"{month:%Y-%m}", **_money(currency, amount)}
            for (month, currency), amount in sorted(months.items())
            if amount and month in newest
        ],
        "by_category": _rows(by_category, lambda pk: {"category": categories[pk]}),
        "by_vendor": _rows(by_vendor, lambda pk: {"vendor": vendors[pk]}),
        "by_client": _rows(by_client, lambda pk: {"client": clients[pk] if pk else None}),
        "by_service": _rows(by_service, lambda name: {"service": name}),
    }
