"""The commission calculators (design/finance.md §3, §11.1; finance.commission): every model, every reason that gives
no line, the band edges, pro rata, the minimum, the cap and the half-up rounding. Pure functions: no database. Every
rate and amount is made up, in ``XXX``."""

from __future__ import annotations

from datetime import date

import pytest

from finance import commission as c

NOVEMBER = (date(2026, 11, 1), date(2026, 11, 30), 30)
BANDS = [
    {"from_students": 1, "rate_bp": 777},
    {"from_students": 10_000, "rate_bp": 555},
    {"from_students": 50_000, "rate_bp": 333},
    {"from_students": 100_000, "rate_bp": None},  # negotiated per contract
]


def day(n: int, minor: int, currency: str = "XXX") -> dict:
    return {"day": date(2026, 11, n), "currency": currency, "method": "INSTAPAY", "paid_count": 1, "paid_minor": minor}


def month(days=None, *, first=1, last=30, count=None, source="students_total", currency="XXX", **more) -> c.Month:
    return c.Month(
        first=date(2026, 11, first),
        last=date(2026, 11, last),
        month_days=30,
        contract_currency=currency,
        days=days,
        student_count=count,
        count_source=source,
        **more,
    )


def terms(model: str, **numbers) -> c.Terms:
    return c.Terms(model=model, currency=numbers.pop("currency", "XXX"), **numbers)


ORDERS = c.Orders(count=7, reversed_count=2, zero_count=3)
SALES = [day(3, 600_000), day(17, 400_000)]  # 1,000,000 minor units in the month


# --- rounding: integers only, once, half up ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("numerator", "denominator", "rounded"),
    [(0, 7, 0), (5, 10, 1), (4, 10, 0), (15, 10, 2), (14_999, 10_000, 1), (15_000, 10_000, 2), (25_000, 10_000, 3)],
)
def test_round_half_up_takes_an_exact_half_up(numerator, denominator, rounded):
    assert c.round_half_up(numerator, denominator) == rounded


@pytest.mark.parametrize("bad", [(-1, 2), (1, 0), (1.5, 2), (1, 2.0), (True, 2)])
def test_round_half_up_takes_whole_non_negative_numbers_only(bad):
    with pytest.raises(ValueError):
        c.round_half_up(*bad)


@pytest.mark.parametrize(
    ("base", "rate_bp", "amount"),
    [
        (50, 1, 0),  # 0.005 -> 0 ... 50 x 1 / 10 000 = 0.005: below a half
        (5_000, 1, 1),  # 0.5 exactly: up
        (4_999, 1, 0),  # 0.4999: down
        (15_000, 1, 2),  # 1.5: up
        (1_000_000, 777, 77_700),
        (123_457, 777, 9_593),  # 9 592.6089: up
        (12_345, 4_000, 4_938),  # 4 938.0: exact
        (12_345, 5_000, 6_173),  # 6 172.5: up
    ],
)
def test_share_is_base_times_rate_rounded_once(base, rate_bp, amount):
    assert c.share(base, rate_bp) == amount


def test_pro_rata_by_days_rounds_once_half_up():
    assert c.pro_rata(30_000, 30, 30) == 30_000  # a whole month: the whole amount
    assert c.pro_rata(30_000, 31, 30) == 30_000  # never more
    assert c.pro_rata(30_000, 15, 30) == 15_000
    assert c.pro_rata(1, 15, 30) == 1  # 0.5: up
    assert c.pro_rata(1, 14, 30) == 0  # 0.4667: down
    assert c.pro_rata(100, 1, 31) == 3  # 3.2258


# --- the models -------------------------------------------------------------------------------------------------------


def test_percent_is_the_base_times_the_rate():
    result = c.compute(terms(c.PERCENT, rate_bp=777), month(SALES))
    assert result.amount_minor == 77_700 and result.reason == ""
    assert result.basis == {"model": "percent", "base_minor": 1_000_000, "days": 30, "month_days": 30, "rate_bp": 777}


def test_minimum_or_percent_takes_the_larger():
    above = c.compute(terms(c.HYBRID, rate_bp=777, minimum_minor=50_000), month(SALES))
    assert above.amount_minor == 77_700 and above.basis["minimum_applied"] is False
    below = c.compute(terms(c.HYBRID, rate_bp=777, minimum_minor=90_000), month(SALES))
    assert below.amount_minor == 90_000 and below.basis["minimum_applied"] is True
    no_sales = c.compute(terms(c.HYBRID, rate_bp=777, minimum_minor=90_000), month([]))
    assert no_sales.amount_minor == 90_000


def test_minimum_or_percent_without_a_minimum_is_a_percent():
    assert c.compute(terms(c.HYBRID, rate_bp=777), month(SALES)).amount_minor == 77_700


def test_flat_is_the_minimum_and_needs_no_report():
    result = c.compute(terms(c.FLAT, minimum_minor=42_000), month(None))
    assert result.amount_minor == 42_000 and result.basis["model"] == "flat"


@pytest.mark.parametrize(
    ("count", "rate_bp", "band"),
    [
        (1, 777, 1),
        (9_999, 777, 1),  # the edge: still the first band
        (10_000, 555, 10_000),  # the edge: the next band from exactly its number
        (10_001, 555, 10_000),
        (49_999, 555, 10_000),
        (50_000, 333, 50_000),
    ],
)
def test_student_band_takes_the_whole_base_at_the_band_rate(count, rate_bp, band):
    result = c.compute(terms(c.STUDENT_BAND, bands=BANDS), month(SALES, count=count))
    assert result.amount_minor == c.share(1_000_000, rate_bp)
    assert result.basis["band_from_students"] == band and result.basis["rate_bp"] == rate_bp
    assert result.basis["student_count"] == count and result.basis["negotiated"] is False


def test_a_negotiated_band_uses_the_contract_rate():
    result = c.compute(terms(c.STUDENT_BAND, bands=BANDS, rate_bp=222), month(SALES, count=100_000))
    assert result.amount_minor == 22_200
    assert result.basis["negotiated"] is True and result.basis["band_from_students"] == 100_000


def test_the_cap_limits_every_model():
    capped = terms(c.PERCENT, rate_bp=777, cap_minor=50_000)
    result = c.compute(capped, month(SALES))
    assert result.amount_minor == 50_000 and result.basis["cap_applied"] is True
    under = c.compute(terms(c.PERCENT, rate_bp=777, cap_minor=80_000), month(SALES))
    assert under.amount_minor == 77_700 and "cap_applied" not in under.basis
    band = c.compute(terms(c.STUDENT_BAND, bands=BANDS, cap_minor=1_000), month(SALES, count=5))
    assert band.amount_minor == 1_000


def test_per_order_is_the_amount_times_the_orders_and_needs_no_monthly_report():
    result = c.compute(terms(c.PER_ORDER, per_order_minor=1_111), month(None, orders=ORDERS))
    assert (result.amount_minor, result.reason) == (7_777, "")
    assert result.basis == {
        "model": "per_order",
        "order_count": 7,
        "per_order_minor": 1_111,
        "reversed_count": 2,
        "zero_count": 3,
        "days": 30,
        "month_days": 30,
    }
    nothing = c.Orders(count=0, reversed_count=0, zero_count=0)
    assert c.compute(terms(c.PER_ORDER, per_order_minor=1_111), month(None, orders=nothing)).amount_minor == 0


def test_per_order_takes_a_pro_rata_minimum_and_a_cap():
    floor = c.compute(terms(c.PER_ORDER, per_order_minor=1, minimum_minor=30_000), month(first=16, orders=ORDERS))
    assert floor.amount_minor == 15_000 and floor.basis["minimum_applied"] is True
    capped = c.compute(terms(c.PER_ORDER, per_order_minor=1_111, cap_minor=5_000), month(orders=ORDERS))
    assert capped.amount_minor == 5_000 and capped.basis["cap_applied"] is True


# --- pro rata: a version starting or ending inside the month ----------------------------------------------------------


def test_a_partial_version_counts_only_its_days_of_sales_and_a_pro_rata_minimum():
    # the version is in force from the 10th: the sale of the 3rd is not its own
    result = c.compute(terms(c.PERCENT, rate_bp=777), month(SALES, first=10))
    assert result.amount_minor == c.share(400_000, 777) and result.basis["days"] == 21
    floor = c.compute(terms(c.HYBRID, rate_bp=1, minimum_minor=30_000), month(SALES, first=16))
    assert floor.amount_minor == 15_000  # 30 000 for 15 of 30 days
    # a version that ends on the 16th: the sale of the 17th is the next version's
    ending = c.compute(terms(c.PERCENT, rate_bp=777), month(SALES, last=16))
    assert ending.amount_minor == c.share(600_000, 777)


def test_a_partial_flat_fee_is_pro_rata_and_rounds_half_up():
    assert c.compute(terms(c.FLAT, minimum_minor=1), month(None, first=16)).amount_minor == 1  # 0.5: up
    assert c.compute(terms(c.FLAT, minimum_minor=1), month(None, first=17)).amount_minor == 0  # 0.4667


# --- no rate, no line (design/finance.md §3.3) ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "month_given", "reason"),
    [
        (None, month(SALES), c.NO_TERMS),
        (terms(c.PERCENT), month(SALES), c.RATE_NOT_SET),
        (terms(c.HYBRID, minimum_minor=5), month(SALES), c.RATE_NOT_SET),
        (terms(c.FLAT), month(SALES), c.RATE_NOT_SET),
        (terms(c.STUDENT_BAND, bands=[]), month(SALES, count=5), c.RATE_NOT_SET),
        (terms(c.STUDENT_BAND), month(SALES, count=5), c.RATE_NOT_SET),
        (terms(c.TIERED, tiers=[{"from_minor": 0, "rate_bp": 1}]), month(SALES), c.MODEL_RETIRED),
        (terms(c.STUDENT_BAND, bands=BANDS), month(SALES, count=5, source=None), c.SOURCE_NOT_CHOSEN),
        (terms(c.STUDENT_BAND, bands=BANDS), month(SALES, count=None), c.COUNT_MISSING),
        (terms(c.STUDENT_BAND, bands=BANDS), month(SALES, count=100_000), c.NEGOTIATED),
        (terms(c.STUDENT_BAND, bands=BANDS), month(SALES, count=0), c.RATE_NOT_SET),  # below the first band
        (terms(c.PERCENT, rate_bp=777, currency="XXY"), month(SALES), c.CURRENCY_DIFFERS),
        (terms(c.PERCENT, rate_bp=777), month([*SALES, day(5, 10, "XXY")]), c.CURRENCY_DIFFERS),
        (terms(c.FLAT, minimum_minor=5, currency="XXY"), month(None), c.CURRENCY_DIFFERS),
        (terms(c.PERCENT, rate_bp=777), month(None), c.REPORT_MISSING),
        (terms(c.HYBRID, rate_bp=777, minimum_minor=5), month(None), c.REPORT_MISSING),
        (terms(c.STUDENT_BAND, bands=BANDS), month(None, count=5), c.REPORT_MISSING),
        (terms(c.PER_ORDER), month(SALES, orders=ORDERS), c.RATE_NOT_SET),
        (terms(c.PER_ORDER, per_order_minor=9), month(SALES), c.ORDERS_NOT_REPORTED),  # never the report's paid_count
        (terms(c.PER_ORDER, per_order_minor=9), month(orders_problem=c.NOT_RECONCILED), c.NOT_RECONCILED),
        (
            terms(c.PER_ORDER, per_order_minor=9),
            month(orders=c.Orders(count=1, reversed_count=0, zero_count=0, other_currency=True)),
            c.CURRENCY_DIFFERS,
        ),
        (terms(c.PER_ORDER, per_order_minor=9, currency="XXY"), month(orders=ORDERS), c.CURRENCY_DIFFERS),
    ],
)
def test_each_reason_gives_no_line(given, month_given, reason):
    result = c.compute(given, month_given)
    assert result.amount_minor is None and result.reason == reason and reason in c.REASONS


def test_every_reason_has_words():
    assert set(c.REASONS) == {
        c.NO_TERMS,
        c.RATE_NOT_SET,
        c.MODEL_RETIRED,
        c.SOURCE_NOT_CHOSEN,
        c.COUNT_MISSING,
        c.NEGOTIATED,
        c.CURRENCY_DIFFERS,
        c.REPORT_MISSING,
        c.ORDERS_NOT_REPORTED,
        c.NOT_RECONCILED,
    }
    assert c.REASONS[c.SOURCE_NOT_CHOSEN] == "student count source not chosen"
    assert c.REASONS[c.NEGOTIATED] == "negotiated band without a contract rate"


def test_sales_in_another_currency_on_days_outside_the_version_do_not_count():
    days = [*SALES, day(2, 10, "XXY")]
    assert c.compute(terms(c.PERCENT, rate_bp=777), month(days, first=10)).amount_minor == c.share(400_000, 777)


def test_pick_band():
    assert c.pick_band(BANDS, 0) is None
    assert c.pick_band(BANDS, 1)["from_students"] == 1
    assert c.pick_band(BANDS, 10**9)["from_students"] == 100_000
