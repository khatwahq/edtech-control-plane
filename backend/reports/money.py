"""Reports, Money (docs/design/reports.md §2, Screen 76). Every amount is in EGP, by the rules of the profit and loss:
an amount in another currency counts by its stored rate, and one without a rate is left out and listed beside the
figure (``without_rate``), never guessed.

``null`` means that a figure cannot be known, and ``why`` in the same block says the reason. It is never a zero."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from core.periods import Period, compared_with, last_months
from expenses import services as expenses
from finance import services as finance
from fleet.models import Client, counted_from
from monitoring import services as monitoring

CURRENCY = "EGP"
SERIES = 6  # months, or the whole period when it is longer
SERIES_MAX = 24
LATE_NAMED = 5  # the latest invoices named beside the ageing
COMPANY_WIDE = "company_wide"  # expenses belong to the company: one client has no profit of its own here


class Amount:
    """EGP minor units, and what could not be counted in them."""

    def __init__(self, rows=()):
        self.egp = 0
        self.left: dict[str, int] = defaultdict(int)
        for row in rows:
            self.add(row)

    def add(self, row) -> None:
        if row.egp is None:
            self.left[row.currency] += row.amount
        else:
            self.egp += row.egp

    def data(self) -> dict:
        left = [
            {"currency": code, "amount_minor": amount, "exponent": finance.exponent(code)}
            for code, amount in sorted(self.left.items())
        ]
        return {"amount_minor": self.egp, "without_rate": left}


def change_bp(now: int | None, then: int | None) -> int | None:
    """The change in basis points, half away from zero; ``None`` with nothing above zero to compare with."""
    if now is None or then is None or then <= 0:
        return None
    size = (abs(now - then) * 20_000 + then) // (2 * then)
    return size if now >= then else -size


def _card(now: Amount, then: Amount | None) -> dict:
    before = then.egp if then is not None else None
    return {**now.data(), "previous_minor": before, "change_bp": change_bp(now.egp, before)}


def asked_client(client: Client | None) -> dict | None:
    """The one client a report is asked for. ``counted`` false: it is in no total of the whole company (a trial, one of
    our own, an archived one), and the report is of its own numbers. ``counted_from``: the day it went live; a day
    before it is in none of the numbers of a counted client."""
    if client is None:
        return None
    since = None if client.status == Client.Status.ARCHIVED else counted_from(client)
    return {
        "id": str(client.pk),
        "name": client.name,
        "counted": since is not None,
        "counted_from": since.isoformat() if since else None,
    }


def report(user, key: str, period: Period, client: Client | None = None) -> dict:
    """``key``: what ``expenses.services.may_read_profit_and_loss`` gave."""
    first = period.since(finance.first_money_day(user) if period.first is None else None)
    whole = Period(period.name, first, period.last)
    before = compared_with(period)
    months = last_months(first, period.last, SERIES)[-SERIES_MAX:]
    start = min(first, months[0], before.first if before else first)
    only = client.pk if client else None
    paid = finance.money_in_egp(user, start, period.last, only)
    billed = finance.billed_in_egp(user, start, period.last, only)

    def within(rows, span: Period | None) -> Amount | None:
        return Amount(row for row in rows if span.first <= row.day <= span.last) if span else None

    collected, invoiced = within(paid, whole), within(billed, whole)
    shown = [row for row in paid if row.day >= months[0]]
    result = {
        "currency": CURRENCY,
        "exponent": finance.exponent(CURRENCY),
        "period": period.data(first),
        "compared_with": before.data(before.first) if before else None,
        "client": asked_client(client),
        "months": [f"{month:%Y-%m}" for month in months],
        "collected": _card(collected, within(paid, before)),
        "invoiced": _card(invoiced, within(billed, before)),
        "owed": _owed(user, only),
        "per_student": _per_student(user, paid, whole, client),
        "by_month": _by_month(months, shown, billed),
        "by_kind": _by_kind(months, shown),
        "days_to_pay": finance.days_to_pay(user, months[0], period.last, only),
        "profit": {"why": COMPANY_WIDE, "cards": None, "by_month": None, "expenses_by_category": None},
        # the panel holds no instalment plan, so the board's forecast has nothing to stand on
        "forecast": {"why": "no_instalments_recorded", "months": None},
    }
    if client is None:
        result["profit"] = _profit(user, key, whole, before, months, period.last)
    result["by_client"] = _by_client(user, key, months, period.last, shown, client)
    return result


def _owed(user, only) -> dict:
    """What is open on invoices **today**, whatever the period, and how late it is."""
    rows, today = finance.open_in_egp(user, only), finance.cairo_today()
    late = sorted((row for row in rows if row.due_on < today), key=lambda row: (row.due_on, row.number))
    ages = {"0_30": [], "31_60": [], "over_60": []}
    for row in late:
        days = (today - row.due_on).days
        ages["0_30" if days <= 30 else "31_60" if days <= 60 else "over_60"].append(row)
    return {
        "as_of": today.isoformat(),
        **Amount(rows).data(),
        "overdue": {**Amount(late).data(), "invoices": len(late)},
        "ages": [{"age": age, "invoices": len(held), **Amount(held).data()} for age, held in ages.items()],
        "latest": [
            {
                "invoice": row.number,
                "client": {"id": str(row.client_id), "name": row.client_name},
                "days": (today - row.due_on).days,
                **Amount([row]).data(),
            }
            for row in late[:LATE_NAMED]
        ],
    }


def _per_student(user, paid, whole: Period, client: Client | None) -> dict:
    """What the clients whose students are known paid, over those students, near the period's last day: the same clients
    above and below the line. ``measured`` of ``clients`` says how many they are."""
    students, measured, total = monitoring.students_near(user, whole.last, client)
    rows = (row for row in paid if row.client_id in students and whole.first <= row.day <= whole.last)
    collected, count = Amount(rows).egp, sum(students.values())
    return {
        "amount_minor": round(collected / count) if count else None,
        "collected_minor": collected if measured else None,
        "students": count if measured else None,
        "measured": measured,
        "clients": total,
    }


def _by_month(months: list[date], paid, billed) -> list[dict]:
    return [
        {
            "month": f"{month:%Y-%m}",
            "invoiced": Amount(row for row in billed if row.month == month).data(),
            "collected": Amount(row for row in paid if row.month == month).data(),
        }
        for month in months
    ]


def _by_kind(months: list[date], paid) -> list[dict]:
    """What came in each month, by what it was for. ``untagged``: nobody said."""
    kinds = finance.INCOME_KINDS
    return [
        {
            "month": f"{month:%Y-%m}",
            **{kind: Amount(row for row in paid if row.month == month and row.kind == kind).data() for kind in kinds},
        }
        for month in months
    ]


def _profit(user, key: str, whole: Period, before: Period | None, months: list[date], last: date) -> dict:
    def read(span: Period) -> dict:
        return expenses.profit_in_egp(user, key, span)["converted"]

    now, then = read(whole)["total"], read(before)["total"] if before else {}
    series, running = [], 0
    for row in read(Period("custom", months[0], last))["by_month"]:
        running += row["profit_minor"]
        kept = ("month", "complete", "rates_missing", "revenue_minor", "expenses_minor", "profit_minor")
        series.append({**{name: row[name] for name in kept}, "running_minor": running})
    return {
        "why": None,
        "cards": {
            name: {
                "amount_minor": now[f"{name}_minor"],
                "previous_minor": then.get(f"{name}_minor"),
                "change_bp": change_bp(now[f"{name}_minor"], then.get(f"{name}_minor")),
            }
            for name in ("expenses", "profit")
        },
        "rates_missing": now["rates_missing"],
        "by_month": series,
        "expenses_by_category": expenses.categories_in_egp(user, key, whole),
    }


def _by_client(user, key: str, months: list[date], last: date, paid, asked: Client | None) -> list[dict]:
    """Each client that paid or cost anything in the months shown: what it paid month by month, what the ledger
    allocates to it, and its margin (``null``: no cost is recorded for it, or it paid nothing). The money is real
    whoever the client is, so one that is not counted has its row, with no money per student."""
    costs = expenses.client_costs_in_egp(user, key, months[0], last)
    if asked is not None:
        costs = {pk: cost for pk, cost in costs.items() if pk == asked.pk}
    rows: dict = defaultdict(list)
    for row in paid:
        rows[row.client_id].append(row)
    # guard: unscoped-ok: the names of clients whose money the reader reads
    clients = {row.pk: row for row in Client.objects.filter(pk__in={*rows, *costs})}
    students, _, _ = monitoring.students_near(user, last, asked)
    found = []
    for pk, client in clients.items():
        total, cost = Amount(rows[pk]), costs.get(pk)
        known = cost is not None and not cost["rates_missing"] and not total.left and total.egp > 0
        found.append(
            {
                "client": {"id": str(pk), "name": client.name},
                "by_month": [Amount(row for row in rows[pk] if row.month == month).egp for month in months],
                **total.data(),
                "cost_minor": cost["amount_minor"] if cost else None,
                "margin_bp": round((total.egp - cost["amount_minor"]) * 10_000 / total.egp) if known else None,
                "per_student_minor": round(total.egp / students[pk]) if students.get(pk) else None,
            }
        )
    return sorted(found, key=lambda row: (-row["amount_minor"], row["client"]["name"].casefold()))
