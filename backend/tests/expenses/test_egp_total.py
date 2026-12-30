"""The report's EGP total: only from the rate stored on each expense, beside the totals per currency. Amounts and
rates are made up."""

from __future__ import annotations

import pytest

from tests.currencies import offer

from .conftest import add_vendor, category
from .test_ledger import REPORT, day, reverse, spend

pytestmark = pytest.mark.django_db


@pytest.fixture
def vendor(manager, clock):
    return add_vendor(manager, clock, category=str(category("tools").pk))


def rated(rate: str, to: str = "EGP") -> dict:
    return {"fx_rate": rate, "fx_currency": to}


def read(actor, period: str = "lifetime") -> dict:
    return actor.send("get", f"{REPORT}?period={period}").json()


def money(rows) -> dict:
    return {row["currency"]: row["amount_minor"] for row in rows}


def test_the_total_stands_beside_the_currencies_and_leaves_out_what_has_no_rate(clock, manager, viewer, vendor):
    spend(manager, clock, vendor, amount_minor=10_000, currency="EGP")
    spend(manager, clock, vendor, amount_minor=1_000, currency="EGP", **rated("0.5", "XTS"))  # EGP counts as it is
    spend(manager, clock, vendor, amount_minor=200, currency="XXX", **rated("12.5"))
    spend(manager, clock, vendor, amount_minor=300, currency="XXX", **rated("20"))  # each row has its own rate
    spend(manager, clock, vendor, amount_minor=700, currency="XXX")
    spend(manager, clock, vendor, amount_minor=900, currency="XTS", **rated("3", "XXX"))  # a rate, not to EGP
    report = read(viewer)
    assert money(report["totals"]) == {"EGP": 11_000, "XTS": 900, "XXX": 1_200}
    assert report["converted"] == {
        "currency": "EGP",
        "amount_minor": 11_000 + 2_500 + 6_000,
        "exponent": 2,
        "basis": "stored_rate_on_payment_day",
        "rows_converted": 4,
        "rows_without_rate": 2,
        "totals_without_rate": [
            {"currency": "XTS", "amount_minor": 900, "exponent": 2},
            {"currency": "XXX", "amount_minor": 700, "exponent": 2},
        ],
    }


def test_each_row_is_rounded_once_half_up(clock, manager, vendor):
    for _ in range(3):
        spend(manager, clock, vendor, amount_minor=1, **rated("0.5"))  # 0.5 each: 3, not round(1.5) = 2
    spend(manager, clock, vendor, amount_minor=1, **rated("0.4999999999"))  # 0
    assert read(manager)["converted"]["amount_minor"] == 3


@pytest.mark.parametrize(
    ("currency", "amount", "rate", "expected"),
    [
        ("JPY", 1_000, "0.3215", 32_150),  # no decimals: 1,000 units
        ("KWD", 1_000, "160.255", 16_026),  # three decimals: 1 unit, 160.255 rounds up
        ("XXX", 10**13, "9999999999.9999999999", 99_999_999_999_999_999_999_000),
    ],
)
def test_currency_decimals_and_large_values_are_exact(clock, manager, vendor, currency, amount, rate, expected):
    offer("JPY", "KWD")  # the panel's own list never takes it: an amount an older row may hold
    spend(manager, clock, vendor, amount_minor=amount, currency=currency, **rated(rate))
    assert read(manager)["converted"]["amount_minor"] == expected


def test_a_reversal_nets_to_zero_with_or_without_a_rate(clock, manager, vendor):
    for extra in (rated("0.5"), {}):
        made = spend(manager, clock, vendor, amount_minor=3, spent_on=day(-3), **extra)
        assert reverse(manager, clock, made["id"]).status_code == 201
    converted = read(manager)["converted"]
    assert (converted["amount_minor"], converted["rows_converted"], converted["rows_without_rate"]) == (0, 2, 2)
    assert converted["totals_without_rate"] == []


def test_only_the_period_counts(clock, manager, vendor):
    empty = read(manager, "7d")["converted"]
    assert (empty["amount_minor"], empty["rows_converted"], empty["rows_without_rate"]) == (0, 0, 0)
    spend(manager, clock, vendor, amount_minor=100, spent_on=day(-60), **rated("2"))
    spend(manager, clock, vendor, amount_minor=100, **rated("3"))
    assert read(manager, "7d")["converted"]["amount_minor"] == 300
    assert read(manager)["converted"]["amount_minor"] == 500
