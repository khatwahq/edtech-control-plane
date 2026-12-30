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
- a reversal carries the rate of the row it cancels, so the two net to exactly zero. Both are rows, and both count.

Every ``by_category`` and ``by_vendor`` row has its own ``converted``: that group's part **in the row's currency**, so
the parts add up exactly to the total. A category paid in two currencies has two rows; ``by_category_converted`` and
``by_vendor_converted`` have one row per group over all its currencies, the largest first, and add up to it too.

**Filters** are the list's own (``services.filter_expenses``). A client or a service chooses **whole expenses**, as in
the list: one split over two clients counts in full under either, so the totals are those of the rows listed. What was
allocated to each is ``by_client`` and ``by_service``, over every line of the chosen expenses.

**``recurring``**: what the recurring expenses of the period cost a month, in EGP. A charge paid again is one cost, not
two, so for each vendor only its newest cycle in the period counts:

- monthly: the vendor's monthly expenses of the newest calendar month that has one, all of them (two servers are two
  costs);
- yearly: its yearly expenses of the twelve calendar months ending with the newest one's, each over twelve;
- a row that was reversed, and the reversal, never count; a row without a rate to EGP is left out and counted.

The ledger does not say which charge a payment repeats, so a renewal paid early, inside the same cycle, counts beside
the one before it, and in a month under way a vendor with several charges counts those recorded so far."""

from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.db.models import BigIntegerField, Case, F, Min, Q, Sum, When
from django.db.models.functions import TruncMonth

from core.periods import MAX_MONTHS, Period, month_of
from finance.services import exponent, to_egp
from fleet.models import Client

from .models import Expense, ExpenseAllocation, ExpenseCategory, Vendor
from .services import filter_expenses

CONVERTED = "EGP"
BASIS = "stored_rate_on_payment_day"
CYCLE_MONTHS = {Expense.Cycle.MONTHLY: 1, Expense.Cycle.YEARLY: 12}


def _signed(amount: str, kind: str):
    cancels = When(**{kind: Expense.Kind.REVERSAL}, then=-F(amount))
    return Sum(Case(cancels, default=F(amount), output_field=BigIntegerField()))


def _grouped(rows, *keys: str) -> dict[tuple, int]:
    """(``keys``..., currency) -> net minor units."""
    found = rows.order_by().values(*keys, "currency").annotate(total=_signed("amount_minor", "kind"))
    return {(*(row[key] for key in keys), row["currency"]): int(row["total"]) for row in found}


def _money(currency: str, amount: int) -> dict:
    return {"currency": currency, "amount_minor": amount, "exponent": exponent(currency)}


def _rows(totals: dict[tuple, int], label, more=lambda key: {}) -> list[dict]:
    """One row per group and currency, the largest first within a currency."""
    kept = [(key, amount) for key, amount in totals.items() if amount]
    kept.sort(key=lambda item: (item[0][-1], -item[1], str(item[0][0])))
    return [{**label(key[0]), **_money(key[-1], amount), **more(key)} for key, amount in kept]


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


def in_egp(row: Expense, months: int = 1) -> int | None:
    """The row's amount in EGP minor units, before the sign, by the rule above: rounded once, and None when it has no
    rate to EGP. ``months``: its share of one month of that many, divided before the one rounding. Every conversion of
    an expense goes through here."""
    if row.currency == CONVERTED:
        rate = Decimal(1)
    elif row.fx_rate is None or row.fx_currency != CONVERTED:
        return None
    else:
        rate = row.fx_rate
    with localcontext() as context:
        context.prec = 60  # exact for any amount times any stored rate, and far beyond a half for its twelfth
        exact = Decimal(row.amount_minor) * rate * Decimal(10) ** (exponent(CONVERTED) - exponent(row.currency))
        return int((exact / months).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def egp_data(row: Expense) -> dict | None:
    """``converted`` of one expense or reversal: above zero like its own amount, None without a rate to EGP."""
    value = in_egp(row)
    return None if value is None else _money(CONVERTED, value)


def _egp_groups(rows, field: str) -> dict[tuple, list[int]]:
    """(``field`` value, currency) -> [net EGP minor units, rows without a rate], by the rule of ``_converted``."""
    groups: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows.order_by().only("kind", "currency", "amount_minor", "fx_rate", "fx_currency", field).iterator():
        group = groups[(getattr(row, field), row.currency)]
        value = in_egp(row)
        if value is None:
            group[1] += 1
        else:
            group[0] += -value if row.kind == Expense.Kind.REVERSAL else value
    return groups


def _egp_group_rows(groups: dict[tuple, list[int]], label) -> list[dict]:
    """One row per group over all its currencies, the largest first."""
    merged: dict = defaultdict(lambda: [0, 0])
    for (pk, _), (amount, unrated) in groups.items():
        merged[pk][0] += amount
        merged[pk][1] += unrated
    ordered = sorted(merged.items(), key=lambda item: (-item[1][0], str(item[0])))
    return [
        {**label(pk), **_money(CONVERTED, amount), "rows_without_rate": unrated} for pk, (amount, unrated) in ordered
    ]


def _recurring(rows) -> dict:
    """What the recurring expenses in ``rows`` cost a month (the rule is above)."""
    kept: dict[tuple, list[Expense]] = defaultdict(list)
    for row in rows.filter(kind=Expense.Kind.EXPENSE, reversed_by__isnull=True).exclude(cycle="").order_by():
        kept[(row.vendor_id, row.cycle)].append(row)
    total = without = 0
    for (_, cycle), charges in kept.items():
        months = CYCLE_MONTHS[cycle]
        newest = month_of(max(row.spent_on for row in charges))
        for row in charges:
            if (newest.year - row.spent_on.year) * 12 + newest.month - row.spent_on.month >= months:
                continue  # an earlier cycle: the newest one repeats it
            value = in_egp(row, months)
            if value is None:
                without += 1
            else:
                total += value
    return {**_money(CONVERTED, total), "rows_without_rate": without}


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


def report(user, permission: str, period: Period, **filters) -> dict:
    """``filters``: those of ``services.filter_expenses`` beside the period."""
    ledger = Expense.objects.for_user(user, permission)
    # by id: the filter's join on the allocation lines would repeat a row in the sums
    ledger = ledger.filter(pk__in=filter_expenses(ledger, period=period, **filters).order_by().values("pk"))
    # guard: unscoped-ok: the earliest day of the rows this reader may list
    earliest = ledger.aggregate(day=Min("spent_on"))["day"] if period.first is None else None
    first = period.since(earliest)
    rows = ledger.filter(spent_on__range=(first, period.last))
    lines = ExpenseAllocation.objects.for_user(user, permission).filter(expense__in=rows.order_by().values("pk"))

    totals = {key[0]: amount for key, amount in _grouped(rows).items()}
    months = _grouped(rows.annotate(month=TruncMonth("spent_on")), "month")
    newest = sorted({month for month, _ in months})[-MAX_MONTHS:]
    by_category = _grouped(rows, "category_id")
    by_vendor = _grouped(rows, "vendor_id")
    category_egp = _egp_groups(rows, "category_id")
    vendor_egp = _egp_groups(rows, "vendor_id")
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

    def part(groups):
        def converted(key) -> dict:
            amount, unrated = groups[key]
            return {"converted": {**_money(CONVERTED, amount), "rows_without_rate": unrated}}

        return converted

    def category(pk) -> dict:
        return {"category": categories[pk]}

    def vendor(pk) -> dict:
        return {"vendor": vendors[pk]}

    # a group that is all reversed has no row, in either list
    category_kept = {key: value for key, value in category_egp.items() if by_category[key]}
    vendor_kept = {key: value for key, value in vendor_egp.items() if by_vendor[key]}

    return {
        "period": period.data(first),
        "totals": [_money(currency, amount) for currency, amount in sorted(totals.items()) if amount],
        "converted": _converted(rows),
        "recurring": _recurring(rows),
        "by_month": [
            {"month": f"{month:%Y-%m}", **_money(currency, amount)}
            for (month, currency), amount in sorted(months.items())
            if amount and month in newest
        ],
        "by_category": _rows(by_category, category, part(category_egp)),
        "by_vendor": _rows(by_vendor, vendor, part(vendor_egp)),
        "by_category_converted": _egp_group_rows(category_kept, category),
        "by_vendor_converted": _egp_group_rows(vendor_kept, vendor),
        "by_client": _rows(by_client, lambda pk: {"client": clients[pk] if pk else None}),
        "by_service": _rows(by_service, lambda name: {"service": name}),
    }


def client_costs(user, permission: str, first, last) -> dict:
    """``{client id: {"amount_minor", "rates_missing"}}`` in EGP: the lines of the period's expenses that name a client,
    each by its expense's stored rate. A reversed expense and its reversal are left out. A line whose expense has no
    rate to EGP is not in the amount, and ``rates_missing`` says so."""
    lines = ExpenseAllocation.objects.for_user(user, permission).filter(
        client__isnull=False,
        expense__spent_on__range=(first, last),
        expense__kind=Expense.Kind.EXPENSE,
        expense__reversed_by__isnull=True,
    )
    fields = ("client_id", "amount_minor", "expense__currency", "expense__fx_currency", "expense__fx_rate")
    found: dict = defaultdict(lambda: {"amount_minor": 0, "rates_missing": False})
    for client, amount, currency, target, rate in lines.order_by().values_list(*fields):
        if currency == CONVERTED:
            found[client]["amount_minor"] += amount
        elif rate is None or target != CONVERTED:
            found[client]["rates_missing"] = True
        else:
            found[client]["amount_minor"] += to_egp(amount, currency, rate)
    return dict(found)
