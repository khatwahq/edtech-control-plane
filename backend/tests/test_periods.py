"""The shared reporting period (``core.periods``)."""

from __future__ import annotations

from datetime import date

import pytest
from rest_framework.exceptions import ValidationError

from core.periods import Period, compared_with, last_months, months_between, parse_period

TODAY = date(2027, 3, 10)


@pytest.mark.parametrize(
    "params,first,last",
    [
        ({"period": "7d"}, date(2027, 3, 4), TODAY),
        ({"period": "30d"}, date(2027, 2, 9), TODAY),
        ({"period": "this_month"}, date(2027, 3, 1), TODAY),
        ({"period": "last_month"}, date(2027, 2, 1), date(2027, 2, 28)),
        ({"period": "this_year"}, date(2027, 1, 1), TODAY),
        ({"period": "custom", "from": "2026-12-31", "to": "2027-01-02"}, date(2026, 12, 31), date(2027, 1, 2)),
        ({"period": "custom", "from": "2027-03-01", "to": "2029-01-01"}, date(2027, 3, 1), TODAY),
        ({"period": "lifetime"}, None, TODAY),
    ],
)
def test_each_period_has_its_days(params, first, last):
    period = parse_period(params, TODAY)
    assert (period.name, period.first, period.last) == (params["period"], first, last)


def test_no_period_is_the_endpoints_own_default():
    assert parse_period({}, TODAY) is None


def test_lifetime_starts_at_the_earliest_data_or_today():
    period = parse_period({"period": "lifetime"}, TODAY)
    assert period.since(date(2020, 5, 5)) == date(2020, 5, 5) and period.since(None) == TODAY
    assert months_between(date(2026, 11, 30), date(2027, 1, 1)) == [date(2026, m, 1) for m in (11, 12)] + [
        date(2027, 1, 1)
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"period": "365d"},
        {"period": ""},
        {"period": "custom"},
        {"period": "custom", "from": "2027-02-30", "to": "2027-03-01"},
        {"period": "custom", "from": "2027-03-02", "to": "2027-03-01"},
        {"period": "custom", "from": "2027-03-11", "to": "2027-03-12"},
        {"period": "custom", "from": "1999-12-31", "to": "2027-03-01"},
        {"period": "7d", "from": "2027-03-01"},
        {"from": "2027-03-01"},
    ],
)
def test_a_bad_period_is_refused(params):
    with pytest.raises(ValidationError):
        parse_period(params, TODAY)


@pytest.mark.parametrize(
    "name,first,last,before",
    [
        ("this_month", date(2027, 3, 1), date(2027, 3, 10), (date(2027, 2, 1), date(2027, 2, 10))),
        ("this_month", date(2027, 3, 1), date(2027, 3, 31), (date(2027, 2, 1), date(2027, 2, 28))),
        ("this_month", date(2027, 1, 1), date(2027, 1, 5), (date(2026, 12, 1), date(2026, 12, 5))),
        ("last_month", date(2027, 2, 1), date(2027, 2, 28), (date(2027, 1, 1), date(2027, 1, 31))),
        ("this_year", date(2027, 1, 1), date(2027, 3, 10), (date(2026, 1, 1), date(2026, 3, 10))),
        ("this_year", date(2028, 1, 1), date(2028, 2, 29), (date(2027, 1, 1), date(2027, 2, 28))),
        ("7d", date(2027, 3, 4), date(2027, 3, 10), (date(2027, 2, 25), date(2027, 3, 3))),
        ("custom", date(2027, 3, 4), date(2027, 3, 4), (date(2027, 3, 3), date(2027, 3, 3))),
    ],
)
def test_what_a_period_is_compared_with(name, first, last, before):
    found = compared_with(Period(name, first, last))
    assert (found.first, found.last) == before


def test_lifetime_has_nothing_before_it():
    assert compared_with(Period("lifetime", None, TODAY)) is None


def test_a_series_has_at_least_so_many_months():
    assert last_months(date(2027, 1, 5), TODAY, 4) == [date(2026, 12, 1), *months_between(date(2027, 1, 1), TODAY)]
    assert last_months(date(2026, 1, 5), TODAY, 4) == months_between(date(2026, 1, 1), TODAY)
