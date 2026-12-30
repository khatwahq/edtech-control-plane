"""When a vendor is due, its newest expense, and the two cards over the vendor list. Everything here is computed from
the register and the ledger at each read and stored nowhere. Days are Cairo days.

**The due date.** ``subscription`` and ``postpaid`` fall due every month on ``due_day``, ``yearly`` every year on
``due_day`` of ``due_month``; a month without the day uses its last day. ``prepaid`` has none (it is topped up when it
runs low), and neither has a vendor that is switched off or whose due day was not said.

**Which cycle an expense pays.** The cycle of a due date starts ``EARLY_DAYS`` before it and ends the day before the
next one starts, so every day belongs to exactly one due date: a payment up to that many days early pays the coming
date, and any other one the date already past. Any expense of the vendor counts, unless reversed: the ledger does not
say what a charge was for. ``next_due`` is the first due date on or after today, or the one after it once this cycle
is paid. ``cycle_starts`` is the first day whose payment counts for ``next_due``, and ``following_due`` the due date
after it. So the due date once an expense of a chosen day is recorded is ``following_due`` when that day is on or
after ``cycle_starts``, else ``next_due``. This is exact for every day an expense can be recorded on (up to today, on
the day of the read), as ``tests/expenses/test_billing.py`` compares.

**The expected amount is an estimate**: the newest expense's own amount and currency, for ``subscription`` and
``yearly`` only. The other two vary with use. The cards also give it in EGP, by the rate stored on that same expense
(``reports.in_egp``); an estimate without a rate to EGP is left out of the sum and counted."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta

from core.periods import next_month
from finance.services import cairo_today, exponent

from .models import Billing, Expense, Vendor
from .reports import CONVERTED, in_egp

# half a month, so a late payment of the last date and an early one of the next are told apart; a year's renewal is
# paid within the two months before it
EARLY_DAYS = {Billing.SUBSCRIPTION: 14, Billing.POSTPAID: 14, Billing.YEARLY: 60}
ESTIMATED = (Billing.SUBSCRIPTION, Billing.YEARLY)


def in_month(month: date, day: int) -> date:
    """``day`` of ``month``, or the month's last day when it has no such day."""
    return month.replace(day=min(day, monthrange(month.year, month.month)[1]))


def has_due_date(vendor: Vendor) -> bool:
    return vendor.active and vendor.due_day is not None


def _due_in(vendor: Vendor, month: date) -> date:
    if vendor.billing == Billing.YEARLY:
        month = date(month.year, vendor.due_month, 1)
    return in_month(month, vendor.due_day)


def following(vendor: Vendor, due: date) -> date:
    """The due date after ``due``."""
    first = due.replace(day=1)
    return _due_in(vendor, date(due.year + 1, 1, 1) if vendor.billing == Billing.YEARLY else next_month(first))


def previous(vendor: Vendor, due: date) -> date:
    """The due date before ``due``."""
    first = due.replace(day=1)
    yearly = vendor.billing == Billing.YEARLY
    return _due_in(vendor, date(due.year - 1, 1, 1) if yearly else (first - timedelta(days=1)).replace(day=1))


def coming(vendor: Vendor, today: date) -> date:
    """The first due date on or after ``today``, paid or not."""
    due = _due_in(vendor, today.replace(day=1))
    return due if due >= today else following(vendor, due)


def cycle_start(vendor: Vendor, due: date) -> date:
    return due - timedelta(days=EARLY_DAYS[vendor.billing])


def next_due(vendor: Vendor, last_paid: date | None, today: date) -> date | None:
    """``last_paid``: the day of the vendor's newest expense that was not reversed."""
    if not has_due_date(vendor):
        return None
    due = coming(vendor, today)
    paid = last_paid is not None and last_paid >= cycle_start(vendor, due)
    return following(vendor, due) if paid else due


def newest_expenses(ledger, vendors) -> dict:
    """vendor id -> its newest expense in ``ledger`` that was not reversed, in one query. ``vendors``: a queryset or a
    list of rows."""
    rows = (
        ledger.filter(vendor__in=vendors, kind=Expense.Kind.EXPENSE, reversed_by__isnull=True)
        .order_by("vendor_id", "-spent_on", "-recorded_at", "id")
        .distinct("vendor_id")
    )
    return {row.vendor_id: row for row in rows}


def currencies(ledger, vendors) -> dict:
    """vendor id -> the currencies of its bills in ``ledger``, by code, in one query: those they were paid in, and
    those they were billed in when paid in another."""
    found: dict = {}
    rows = ledger.filter(vendor__in=vendors).order_by().values_list("vendor_id", "currency", "fx_currency")
    for vendor_id, *codes in rows.distinct():
        found.setdefault(vendor_id, set()).update(code for code in codes if code)
    return {vendor_id: sorted(codes) for vendor_id, codes in found.items()}


def _money(row: Expense) -> dict:
    return {"amount_minor": row.amount_minor, "currency": row.currency, "exponent": exponent(row.currency)}


def _egp(amount: int) -> dict:
    return {"amount_minor": amount, "currency": CONVERTED, "exponent": exponent(CONVERTED)}


def due_data(vendor: Vendor, last: Expense | None, today: date) -> dict:
    """The computed fields of a vendor's read."""
    due = next_due(vendor, last.spent_on if last else None, today)
    return {
        "next_due": due,
        "cycle_starts": cycle_start(vendor, due) if due else None,
        "following_due": following(vendor, due) if due else None,
        "last_expense": {"id": str(last.pk), "spent_on": last.spent_on, **_money(last)} if last else None,
        "expected_amount": (
            {**_money(last), "estimated_from": "last_expense"} if last and vendor.billing in ESTIMATED else None
        ),
    }


def summary(user, permission: str) -> dict:
    """The cards "Subscriptions due by <date>" (from today to the same day next month) and "Next one due" (any vendor
    with a due date). Expected amounts are added per currency, never across two; ``converted`` is the EGP sum beside
    them."""
    today = cairo_today()
    until = in_month(next_month(today.replace(day=1)), today.day)
    vendors = list(Vendor.objects.for_user(user, permission).filter(active=True, due_day__isnull=False))
    last = newest_expenses(Expense.objects.for_user(user, permission), vendors)
    due = [(row, due_data(row, last.get(row.pk), today)) for row in vendors]
    due.sort(key=lambda item: (item[1]["next_due"], item[0].name, str(item[0].pk)))
    soon = [(row, data) for row, data in due if row.billing == Billing.SUBSCRIPTION and data["next_due"] <= until]
    totals: dict[str, int] = {}
    in_pounds: list[int | None] = []
    for row, data in soon:
        if expected := data["expected_amount"]:
            totals[expected["currency"]] = totals.get(expected["currency"], 0) + expected["amount_minor"]
            in_pounds.append(in_egp(last[row.pk]))
    first, first_data = due[0] if due else (None, None)
    first_in_pounds = in_egp(last[first.pk]) if first and first_data["expected_amount"] else None
    return {
        "today": today,
        "subscriptions_due": {
            "until": until,
            "count": len(soon),
            "vendors": [{"id": str(row.pk), "name": row.name, "next_due": data["next_due"]} for row, data in soon],
            "expected": [
                {"amount_minor": amount, "currency": currency, "exponent": exponent(currency)}
                for currency, amount in sorted(totals.items())
            ],
            "converted": {
                **_egp(sum(amount for amount in in_pounds if amount is not None)),
                "without_rate": in_pounds.count(None),
            },
            "without_estimate": sum(data["expected_amount"] is None for _, data in soon),
        },
        "next_one": (
            {
                "vendor": {"id": str(first.pk), "name": first.name},
                "billing": first.billing,
                "next_due": first_data["next_due"],
                "expected_amount": first_data["expected_amount"],
                "converted": _egp(first_in_pounds) if first_in_pounds is not None else None,
            }
            if first
            else None
        ),
    }
