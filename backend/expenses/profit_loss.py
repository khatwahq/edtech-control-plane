"""Profit and loss (docs/design/profit-and-loss.md): money received from clients against the company's expenses, per
month and per service. Read-only, and on a **cash basis**.

**Who.** ``finance.revenue`` and ``clients.business_metrics`` (as the revenue dashboard), and an expense reader
(``finance.expenses.view`` or ``manage``). Without any of them: 403, nothing partial, because profit with either side
gives the other.

**Revenue**: payments minus refunds, by ``received_on``. A reversed row and its reversal are both left out, so a mistake
leaves the month it was made in (as the client hub and the expense report count). A payment's service is
``finance.payment_service``'s; one that names none is ``untagged_revenue_minor``, never put into a service. Invoices,
charges and Khatwa AI plan fees not paid yet are not revenue here.

**Expenses**: the ledger by ``spent_on``, reversed rows left out the same way, and the only source of cost (server cost
months are the same money and are not added). What no allocation line gives to a service is ``shared_expenses_minor``: a
company-wide expense, and a line that names only a client (a client can use several services, so choosing one would be
a guess). Partner contributions and loans are neither revenue nor an expense and are never read.

**Always**: revenue = the services' + untagged; expenses = the services' + shared; the totals = the sum of the months.

**Currencies** are never added. ``converted`` stands beside them in EGP, from stored rates only: an expense by the rate
stored on it, a payment or refund by its own stored rate (``finance.payment_fx``), and only when it has none by the
newest ``FxRate`` to EGP of the month it was received in, never an inverted one. ``basis`` says so, and
``revenue_rows.rows_with_own_rate`` how many of ``rows_converted`` used their own. Each row is rounded once,
``ROUND_HALF_UP``; an expense's services share its rounded amount, so they add up to it exactly. A row without a rate is
left out, counted and listed, and its month says ``rates_missing``.

**Reading it right.** ``figures_from`` names what the figures are (the revenue dashboard counts invoices issued, another
number). ``notes``, for the period and each month: ``no_expenses_recorded`` for a service with revenue and no expense
in any currency (its profit looks higher than it is until its costs are entered), ``untagged_revenue`` when some is not
zero. Both look at every currency, so a cost that only lacks a rate still counts as recorded."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, Min, Sum
from django.db.models.functions import TruncMonth

from core.periods import MAX_MONTHS, Period, month_of, months_between, next_month
from finance import services as finance
from finance.models import Payment
from finance.services import cairo_today, exponent, to_egp
from rbac import services as rbac

from .exceptions import Forbidden
from .models import READERS, Expense, ExpenseAllocation, Service

CONVERTED = "EGP"
FIGURES_FROM = {"revenue": "money_received", "expenses": "recorded_expenses"}
NO_EXPENSES, UNTAGGED = "no_expenses_recorded", "untagged_revenue"
BASIS = {"revenue": "own_rate_else_newest_of_the_month", "expenses": "stored_rate_on_payment_day"}
DEFAULT_MONTHS = 6  # the board's "last 6 months", the current one included
NONE = ""  # the service of untagged revenue and of shared expenses


def may_read(user) -> str:
    """The key the reader reads expenses with, or ``Forbidden``."""
    finance.may_read_revenue(user)
    held = rbac.effective_permissions(user)
    key = next((key for key in READERS if key in held), None)
    if key is None:
        raise Forbidden(f"Profit and loss also needs the {READERS[0]} permission.", "permission_denied")
    return key


def default_period() -> Period:
    today = cairo_today()
    first = month_of(today)
    for _ in range(DEFAULT_MONTHS - 1):
        first = month_of(first - timedelta(days=1))
    return Period("custom", first, today)


class _Book:
    """One currency's amounts, ``{(month, service): minor}``."""

    def __init__(self):
        self.revenue: dict[tuple[date, str], int] = defaultdict(int)
        self.expenses: dict[tuple[date, str], int] = defaultdict(int)

    def used(self, month: date | None = None) -> bool:
        return any(
            amount and month in (None, key[0]) for side in (self.revenue, self.expenses) for key, amount in side.items()
        )

    def data(self, month: date | None = None) -> dict:
        """The figures of a month, or of every month."""

        def total(side, service: str) -> int:
            return sum(amount for key, amount in side.items() if key[1] == service and month in (None, key[0]))

        services = {}
        for name in Service.values:
            income, spent = total(self.revenue, name), total(self.expenses, name)
            services[name] = {"revenue_minor": income, "expenses_minor": spent, "profit_minor": income - spent}
        untagged, shared = total(self.revenue, NONE), total(self.expenses, NONE)
        income = untagged + sum(row["revenue_minor"] for row in services.values())
        spent = shared + sum(row["expenses_minor"] for row in services.values())
        return {
            "revenue_minor": income,
            "expenses_minor": spent,
            "profit_minor": income - spent,
            "margin_bps": _margin(income - spent, income),
            "services": services,
            "untagged_revenue_minor": untagged,
            "shared_expenses_minor": shared,
        }


def _notes(blocks: list[dict]) -> list[dict]:
    """What to know before reading the figures of a period or a month (module docstring), from its blocks, one per
    currency."""
    notes = []
    for name in Service.values:
        rows = [block["services"][name] for block in blocks]
        if any(row["revenue_minor"] > 0 for row in rows) and not any(row["expenses_minor"] for row in rows):
            notes.append({"code": NO_EXPENSES, "service": name})
    if any(block["untagged_revenue_minor"] for block in blocks):
        notes.append({"code": UNTAGGED})
    return notes


def _margin(profit: int, income: int) -> int | None:
    if income <= 0:
        return None
    return int((Decimal(profit) * 10_000 / income).quantize(Decimal(1), rounding=ROUND_HALF_UP))


class _Rows:
    """How many rows the converted figures hold, and the ones they leave out."""

    def __init__(self):
        self.converted = 0
        self.left_out: dict[tuple[date, str], list[int]] = defaultdict(lambda: [0, 0])  # rows, net amount

    def leave_out(self, month: date, currency: str, amount: int) -> None:
        entry = self.left_out[(month, currency)]
        entry[0] += 1
        entry[1] += amount

    def data(self) -> dict:
        return {
            "rows_converted": self.converted,
            "rows_without_rate": sum(rows for rows, _ in self.left_out.values()),
            "totals_without_rate": [
                {
                    "month": f"{month:%Y-%m}",
                    "rows": rows,
                    "currency": currency,
                    "amount_minor": amount,
                    "exponent": exponent(currency),
                }
                for (month, currency), (rows, amount) in sorted(self.left_out.items())
            ],
        }


def _expenses(user, key: str):
    return Expense.objects.for_user(user, key).filter(kind=Expense.Kind.EXPENSE, reversed_by__isnull=True)


def _read_revenue(rows, user, months: list[date], books, egp: _Book) -> tuple[_Rows, int]:
    """The rows, and how many of them were converted by the rate stored on the payment itself."""
    rows = rows.annotate(month=TruncMonth("received_on")).order_by()
    seen = _Rows()
    grouped = rows.values("month", "currency", "service", "kind").annotate(total=Sum("amount_minor"), n=Count("pk"))
    for row in grouped:
        amount = -int(row["total"]) if row["kind"] == Payment.Kind.REFUND else int(row["total"])
        books[row["currency"]].revenue[(row["month"], row["service"])] += amount
        if row["currency"] == CONVERTED:
            egp.revenue[(row["month"], row["service"])] += amount
            seen.converted += row["n"]
    known = finance.month_rates(user, months)
    own_rates = 0
    foreign = rows.exclude(currency=CONVERTED)
    foreign = foreign.values_list("month", "currency", "service", "kind", "amount_minor", "fx_rate")
    for month, currency, service, kind, amount, own in foreign.iterator():
        sign = -1 if kind == Payment.Kind.REFUND else 1
        rate = known.get((month, currency, CONVERTED)) if own is None else own
        if rate is None:
            seen.leave_out(month, currency, sign * amount)
            continue
        egp.revenue[(month, service)] += sign * to_egp(amount, currency, rate)
        seen.converted += 1
        own_rates += own is not None
    return seen, own_rates


def _read_expenses(rows, lines, books, egp: _Book) -> _Rows:
    seen = _Rows()
    grouped = rows.annotate(month=TruncMonth("spent_on")).order_by().values("month", "currency")
    for row in grouped.annotate(total=Sum("amount_minor"), n=Count("pk")):
        books[row["currency"]].expenses[(row["month"], NONE)] += int(row["total"])
        if row["currency"] == CONVERTED:
            egp.expenses[(row["month"], NONE)] += int(row["total"])
            seen.converted += row["n"]
    # what the lines give to a service moves out of the shared part
    named = lines.exclude(service="").annotate(month=TruncMonth("expense__spent_on")).order_by()
    for row in named.values("month", "service", "expense__currency").annotate(total=Sum("amount_minor")):
        currency = row["expense__currency"]
        for book in (books[currency], egp) if currency == CONVERTED else (books[currency],):
            book.expenses[(row["month"], row["service"])] += int(row["total"])
            book.expenses[(row["month"], NONE)] -= int(row["total"])

    given: dict = defaultdict(lambda: defaultdict(int))  # a foreign expense -> service -> minor units
    foreign_lines = named.exclude(expense__currency=CONVERTED).values_list("expense_id", "service", "amount_minor")
    for expense_id, service, amount in foreign_lines.iterator():
        given[expense_id][service] += amount
    foreign = rows.exclude(currency=CONVERTED).order_by()
    foreign = foreign.values_list("pk", "spent_on", "currency", "amount_minor", "fx_currency", "fx_rate")
    for pk, spent_on, currency, amount, target, rate in foreign.iterator():
        month = month_of(spent_on)
        if rate is None or target != CONVERTED:
            seen.leave_out(month, currency, amount)
            continue
        # the services take their share of the one rounded amount, by running total: no unit is lost or made
        reached = before = 0
        for service in Service.values:
            reached += given[pk][service] if pk in given else 0
            after = to_egp(reached, currency, rate)
            egp.expenses[(month, service)] += after - before
            before = after
        egp.expenses[(month, NONE)] += to_egp(amount, currency, rate) - before
        seen.converted += 1
    return seen


def report(user, key: str, period: Period) -> dict:
    """``key``: what ``may_read`` gave."""
    payments, expenses = finance.money_received(user), _expenses(user, key)
    earliest = None
    if period.first is None:
        # guard: unscoped-ok: the earliest day of the rows this reader reads
        found = (payments.aggregate(day=Min("received_on"))["day"], expenses.aggregate(day=Min("spent_on"))["day"])
        earliest = min((day for day in found if day is not None), default=None)
    first = period.since(earliest)
    days = (first, period.last)
    months = months_between(first, period.last)
    shown = months[-MAX_MONTHS:]
    today = cairo_today()

    def complete(month: date) -> bool:
        """Closed, and wholly inside the period."""
        last = next_month(month) - timedelta(days=1)
        return last < today and last <= period.last and (period.first is None or month >= period.first)

    books: dict[str, _Book] = defaultdict(_Book)
    egp = _Book()
    income, own_rates = _read_revenue(payments.filter(received_on__range=days), user, months, books, egp)
    expenses = expenses.filter(spent_on__range=days)
    lines = ExpenseAllocation.objects.for_user(user, key).filter(expense__in=expenses)
    spent = _read_expenses(expenses, lines, books, egp)
    missing = {month for month, _ in (*income.left_out, *spent.left_out)}

    def per_currency(month: date | None = None) -> list[dict]:
        return [
            {"currency": currency, "exponent": exponent(currency), **book.data(month)}
            for currency, book in sorted(books.items())
            if book.used(month)
        ]

    totals = per_currency()
    monthly = {month: per_currency(month) for month in shown}
    return {
        "period": period.data(first),
        "figures_from": FIGURES_FROM,
        "notes": _notes(totals),
        "months": [f"{month:%Y-%m}" for month in shown],
        "series_truncated": len(shown) < len(months),
        "services": list(Service.values),
        "totals": totals,
        "by_month": [
            {"month": f"{month:%Y-%m}", "complete": complete(month), "currencies": monthly[month]} for month in shown
        ],
        "converted": {
            "currency": CONVERTED,
            "exponent": exponent(CONVERTED),
            "basis": BASIS,
            "total": {"rates_missing": bool(missing), **egp.data()},
            "by_month": [
                {
                    "month": f"{month:%Y-%m}",
                    "complete": complete(month),
                    "rates_missing": month in missing,
                    "notes": _notes(monthly[month]),
                    **egp.data(month),
                }
                for month in shown
            ],
            "revenue_rows": {**income.data(), "rows_with_own_rate": own_rates},
            "expense_rows": spent.data(),
        },
    }
