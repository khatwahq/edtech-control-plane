"""Which clients count in the company's totals, and from which day (``fleet.models.in_totals``)."""

from __future__ import annotations

from datetime import date, time

import pytest
from django.utils import timezone

from fleet.models import Client, counted_days, counted_from, in_totals
from monitoring.models import BusinessDay

from .conftest import live_at, live_client, make_client, make_server, uncounted_clients

pytestmark = pytest.mark.django_db
DAY = date(2026, 12, 10)


def test_only_a_customer_that_went_live_counts_and_from_its_day():
    others, one = uncounted_clients(), live_client(DAY)
    every = Client.objects.all()  # guard: unscoped-ok: test
    assert list(in_totals(every)) == [one] == list(in_totals(every, DAY))
    assert list(in_totals(every, date(2026, 12, 9))) == []
    assert counted_from(one) == DAY and [counted_from(row) for row in others] == [None] * 3


@pytest.mark.parametrize("at,day", [(time(0, 30), DAY), (time(23, 59), DAY)])
def test_the_day_is_the_cairo_day(at, day):
    """00:30 in Cairo is still the day before in UTC."""
    one = make_client(**live_at(DAY, at))
    server = make_server(client=one)
    for number in (9, 10, 11):
        # guard: unscoped-ok: test
        BusinessDay.objects.create(client=one, day=date(2026, 12, number), server=server, sampled_at=timezone.now())
    rows = counted_days(BusinessDay.objects.order_by("day"))  # guard: unscoped-ok: test
    assert counted_from(one) == day and [row.day.day for row in rows] == [10, 11]
    assert in_totals(Client.objects.all(), DAY).count() == 1  # guard: unscoped-ok: test
    assert in_totals(Client.objects.all(), date(2026, 12, 9)).count() == 0  # guard: unscoped-ok: test


def test_the_days_of_one_that_is_not_counted_are_left_as_they_are():
    for one in uncounted_clients():
        # guard: unscoped-ok: test
        BusinessDay.objects.create(client=one, day=DAY, server=make_server(client=one), sampled_at=timezone.now())
    assert counted_days(BusinessDay.objects.all()).count() == 3  # guard: unscoped-ok: test
