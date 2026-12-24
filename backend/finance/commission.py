"""The month's commission (design/finance.md §3, §11.1), PR F5a: pure functions, no database.

**Integer arithmetic only.** Amounts are integers of minor units, rates integer basis points (1 bp = 0.01 %). A share
``base x rate_bp / 10 000`` and a pro rata ``amount x days / month_days`` are each rounded **once, half up, to the
minor unit** (``round_half_up``: an exact half goes up; amounts are never negative here). No float and no Decimal.

The models (``CommissionTerms.Model``):

- ``student_band``: the base times the rate of the band the client's student count falls in: the band is the last
  one whose ``from_students`` is at most the count, and the **whole** base is taken at its rate (a band is not
  marginal). A band without a rate is "negotiated per contract": the terms' own ``rate_bp`` is the contract's rate for
  it; without one there is no line.
- ``percent``: base x rate.
- ``hybrid`` (minimum-or-percent): ``max(minimum, base x rate)``; no minimum is a minimum of zero (it is then a
  percent).
- ``flat``: the minimum is the month's fee; it needs no report.
- ``per_order`` (§3.5): the contract's fixed amount times the month's paid orders (``Orders``: above zero and not
  reversed), then the minimum as for ``hybrid``. It replaces the percentage: no rate and no base are read.
- ``tiered``: retired (§11.1); a stored tiered row gives no line (``model_retired``).

Then the cap, if any: the amount never exceeds it.

**Base** (§3.2): the gross paid orders of the newest accepted report version, in the report's currency, counting
only the report's days on which the contract version was in force (exact, as the report is per day). **The minimum is
pro rata** by those days over the month's days (§3.2, FQ10); the flat fee is the minimum, so it is pro rata too. The
cap is not (the design pro-rates only the minimum).

**No line** (§3.3): each reason in ``REASONS`` gives no commission line, and the draft says why.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .models import MAX_BASIS_POINTS  # basis points in one (100 %): a unit, never a rate

PERCENT, FLAT, TIERED, HYBRID, STUDENT_BAND = "percent", "flat", "tiered", "hybrid", "student_band"
PER_ORDER = "per_order"

NO_TERMS = "no_terms"
RATE_NOT_SET = "rate_not_set"
MODEL_RETIRED = "model_retired"
SOURCE_NOT_CHOSEN = "student_count_source_not_chosen"
COUNT_MISSING = "student_count_missing"
NEGOTIATED = "negotiated_band_without_rate"
CURRENCY_DIFFERS = "currency_differs"
REPORT_MISSING = "report_missing"
ORDERS_NOT_REPORTED = "orders_not_reported"
NOT_RECONCILED = "not_reconciled"

REASONS = {
    NO_TERMS: "no commission terms on this contract",
    RATE_NOT_SET: "rate not set",
    MODEL_RETIRED: "the tiered model is retired: record new terms",
    SOURCE_NOT_CHOSEN: "student count source not chosen",
    COUNT_MISSING: "student count missing",
    NEGOTIATED: "negotiated band without a contract rate",
    CURRENCY_DIFFERS: "currency differs from the contract",
    REPORT_MISSING: "report missing",
    ORDERS_NOT_REPORTED: "the platform's signed sales totals of the month are missing",
    NOT_RECONCILED: "the sales events do not match the platform's signed totals",
}
# The reasons a person must name before an invoice goes out without that revenue share (``finance.invoices.issue``): the
# contract has terms, and some of what they are worth is not on the draft. A contract without terms owes none: no
# question. A new reason is asked about unless it is left out here on purpose.
TO_CONFIRM = frozenset(REASONS) - {NO_TERMS}


@dataclass(frozen=True)
class Terms:
    """The numbers of a ``CommissionTerms`` row (or the Settings' default), as plain values."""

    model: str
    currency: str
    rate_bp: int | None = None
    minimum_minor: int | None = None
    cap_minor: int | None = None
    bands: list | None = None
    tiers: list | None = None
    per_order_minor: int | None = None


@dataclass(frozen=True)
class Orders:
    """The orders paid on the version's days, in the contract's currency (``finance.orders``)."""

    count: int  # what is billed: above zero and not reversed
    reversed_count: int  # above zero, paid on those days and reversed since: not billed
    zero_count: int  # of zero amount: not billed
    other_currency: bool = False  # some order above zero is in another currency
    events: tuple = ()  # the ids of the ``count`` sales events: what an issued invoice records as billed


@dataclass(frozen=True)
class Month:
    """What the month gives the calculation: the contract version's days in the month, the report's paid orders per
    day (``None``: no accepted report), the contract's currency and the student count (``None``: not measured)."""

    first: date  # the first day of the month the version was in force
    last: date  # the last such day
    month_days: int  # the days of the calendar month
    contract_currency: str
    days: list | None = None  # [{"day": date, "currency": str, "paid_minor": int}, ...]; None: report missing
    student_count: int | None = None
    count_source: str | None = None  # the Settings' student_count_source; None: not chosen
    orders: Orders | None = None  # only for per_order; None: not known, for the reason ``orders_problem``
    orders_problem: str = ORDERS_NOT_REPORTED


@dataclass(frozen=True)
class Result:
    amount_minor: int | None  # None: no line
    reason: str = ""  # a key of REASONS when there is no line
    basis: dict = field(default_factory=dict)  # flat: what the amount came from (never shown without permission)


def round_half_up(numerator: int, denominator: int) -> int:
    """``numerator / denominator`` rounded half up to an integer, for ``numerator >= 0`` and ``denominator > 0``."""
    if type(numerator) is not int or type(denominator) is not int or numerator < 0 or denominator <= 0:
        raise ValueError("whole, non-negative numbers only")
    return (2 * numerator + denominator) // (2 * denominator)


def share(base_minor: int, rate_bp: int) -> int:
    """``base x rate``: ``base_minor x rate_bp / 10 000``, rounded once, half up."""
    return round_half_up(base_minor * rate_bp, MAX_BASIS_POINTS)


def pro_rata(amount_minor: int, days: int, month_days: int) -> int:
    """``amount`` for ``days`` of a ``month_days`` month, rounded once, half up (the whole amount for a whole month)."""
    if days >= month_days:
        return amount_minor
    return round_half_up(amount_minor * days, month_days)


def base_in(days: list, currency: str, first: date, last: date) -> int:
    """The report's paid orders in ``currency`` on the days from ``first`` to ``last`` (inclusive)."""
    return sum(row["paid_minor"] for row in days if row["currency"] == currency and first <= row["day"] <= last)


def other_currencies(days: list, currency: str, first: date, last: date) -> bool:
    """Whether the report has paid orders in another currency on those days."""
    return any(row["currency"] != currency and row["paid_minor"] > 0 and first <= row["day"] <= last for row in days)


def pick_band(bands: list, count: int) -> dict | None:
    """The last band whose ``from_students`` is at most ``count`` (None below the first band)."""
    found = None
    for band in bands:
        if band["from_students"] <= count:
            found = band
    return found


def compute(terms: Terms | None, month: Month) -> Result:
    """The commission of one contract version's days in one month, or why there is none."""
    if terms is None:
        return Result(None, NO_TERMS)
    if terms.model in (TIERED,):
        return Result(None, MODEL_RETIRED)
    if terms.currency != month.contract_currency:
        return Result(None, CURRENCY_DIFFERS)
    in_month = (month.last - month.first).days + 1
    if terms.model in (FLAT,):
        if terms.minimum_minor is None:
            return Result(None, RATE_NOT_SET)
        amount = pro_rata(terms.minimum_minor, in_month, month.month_days)
        return _capped(terms, amount, {"model": FLAT, "days": in_month, "month_days": month.month_days})
    if terms.model in (PER_ORDER,):
        return _per_order(terms, month, in_month)
    if terms.model in (STUDENT_BAND,):
        if not terms.bands:
            return Result(None, RATE_NOT_SET)
    elif terms.rate_bp is None:
        return Result(None, RATE_NOT_SET)
    if month.days is None:
        return Result(None, REPORT_MISSING)
    if other_currencies(month.days, terms.currency, month.first, month.last):
        return Result(None, CURRENCY_DIFFERS)
    base = base_in(month.days, terms.currency, month.first, month.last)
    basis = {"model": terms.model, "base_minor": base, "days": in_month, "month_days": month.month_days}
    if terms.model in (STUDENT_BAND,):
        return _band(terms, month, base, basis)
    amount = share(base, terms.rate_bp)
    basis["rate_bp"] = terms.rate_bp
    if terms.model in (HYBRID,) and terms.minimum_minor is not None:
        floor = pro_rata(terms.minimum_minor, in_month, month.month_days)
        basis["minimum_applied"] = floor > amount
        amount = max(floor, amount)
    return _capped(terms, amount, basis)


def _per_order(terms: Terms, month: Month, in_month: int) -> Result:
    if terms.per_order_minor is None:
        return Result(None, RATE_NOT_SET)
    if month.orders is None:
        return Result(None, month.orders_problem)
    if month.orders.other_currency:
        return Result(None, CURRENCY_DIFFERS)
    amount, limits = per_order_amount(
        count=month.orders.count,
        per_order_minor=terms.per_order_minor,
        minimum_minor=terms.minimum_minor,
        cap_minor=terms.cap_minor,
        days=in_month,
        month_days=month.month_days,
    )
    basis = {
        "model": PER_ORDER,
        "order_count": month.orders.count,
        "per_order_minor": terms.per_order_minor,
        "reversed_count": month.orders.reversed_count,
        "zero_count": month.orders.zero_count,
        "days": in_month,
        "month_days": month.month_days,
        **limits,
    }
    return Result(amount, "", basis)


def per_order_amount(
    *, count: int, per_order_minor: int, minimum_minor: int | None, cap_minor: int | None, days: int, month_days: int
) -> tuple[int, dict]:
    """What ``count`` orders cost for ``days`` of the month, after the minimum (pro rata) and the cap; and which of
    the two applied, for the basis. Also what a month would have cost with fewer orders (``finance.order_credits``)."""
    amount, limits = per_order_minor * count, {}
    if minimum_minor is not None:
        floor = pro_rata(minimum_minor, days, month_days)
        limits["minimum_applied"] = floor > amount
        amount = max(floor, amount)
    if cap_minor is not None and amount > cap_minor:
        limits["cap_applied"] = True
        amount = cap_minor
    return amount, limits


def _band(terms: Terms, month: Month, base: int, basis: dict) -> Result:
    if month.count_source is None:
        return Result(None, SOURCE_NOT_CHOSEN)
    if month.student_count is None:
        return Result(None, COUNT_MISSING)
    band = pick_band(terms.bands, month.student_count)
    if band is None:  # below the first band (bands start at 1: a count of 0)
        return Result(None, RATE_NOT_SET)
    rate = band["rate_bp"]
    negotiated = rate is None
    if negotiated:
        rate = terms.rate_bp
        if rate is None:
            return Result(None, NEGOTIATED)
    basis.update(
        {
            "rate_bp": rate,
            "band_from_students": band["from_students"],
            "negotiated": negotiated,
            "student_count": month.student_count,
            "count_source": month.count_source,
        }
    )
    return _capped(terms, share(base, rate), basis)


def _capped(terms: Terms, amount: int, basis: dict) -> Result:
    if terms.cap_minor is not None and amount > terms.cap_minor:
        basis["cap_applied"] = True
        amount = terms.cap_minor
    return Result(amount, "", basis)
