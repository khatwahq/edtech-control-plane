"""The company-wide activity view (``GET /api/business/overview/``) and the ``activity`` export: sums that hide no
missing client, and who may read them. Every number is made up."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from django.utils import timezone

from fleet.models import Client
from monitoring.models import BusinessDay
from tests.exports.conftest import events, export, table
from tests.exports.conftest import unthrottled as unthrottled  # the same fixture: several codes in one session
from tests.fleet.conftest import live_at, live_client, uncounted_clients
from tests.rbac.conftest import sign_in

from .conftest import make_client, make_server

pytestmark = pytest.mark.django_db
URL = "/api/business/overview/"
READ = {"clients.business_metrics": "all"}


@pytest.fixture
def reader(db, clock):
    return sign_in(clock, "numbers@example.test", READ)


def ago(days: int):
    return timezone.localdate() - timedelta(days=days)


def add(client, back: int, **values) -> BusinessDay:
    server = client.servers.first() or make_server(client=client, status="ready")
    sampled = timezone.make_aware(datetime.combine(ago(back), time(12)))
    return BusinessDay.objects.create(  # guard: unscoped-ok: test
        client=client, day=ago(back), server=server, sampled_at=sampled, **values
    )


def egp(count, amount):
    return {"currency": "EGP", "count": count, "amount": amount}


@pytest.fixture
def two(db):
    blue, red = live_client(name="Bluebird"), live_client(name="Redbird")
    usd = {"currency": "USD", "count": 1, "amount": 20.0}
    add(blue, 1, students_total=100, active_1d=10, registrations=2, watch_hours=1.5, orders=[egp(3, 90.5)])
    add(blue, 0, students_total=104, active_1d=12, registrations=4, watch_hours=2.25, orders=[egp(1, 10.0), usd])
    add(red, 0, students_total=50, active_1d=5, registrations=None, speaking_attempts=7, orders=[egp(2, 9.5)])
    return blue, red


def test_every_client_and_the_whole_company(two, reader):
    body = reader.get(URL).json()
    assert (body["period"]["name"], len(body["days"])) == ("30d", 30)
    blue, red = body["clients"]
    assert (blue["name"], blue["days"], blue["last_day"]) == ("Bluebird", 2, ago(0).isoformat())
    assert (blue["students_total"], blue["registrations"], blue["watch_hours"]) == (104, 6, 3.75)
    assert blue["orders"] == [egp(4, 100.5), {"currency": "USD", "count": 1, "amount": 20.0}]
    assert (red["registrations"], red["speaking_attempts"]) == (None, 7)
    totals, measured = body["totals"], body["measured"]
    assert (totals["students_total"], measured["students_total"]) == (154, 2)
    assert (totals["registrations"], measured["registrations"]) == (6, 1)  # one client did not measure it
    assert (totals["enrollments"], measured["enrollments"]) == (None, 0)  # nobody did: unknown, not 0
    assert totals["orders"] == [egp(6, 110.0), {"currency": "USD", "count": 1, "amount": 20.0}]
    yesterday, now = body["days"][-2:]
    assert (yesterday["clients"], yesterday["students_total"]) == (1, 100)
    assert (now["clients"], now["active_1d"], now["orders"][0]) == (2, 17, egp(3, 19.5))
    assert (body["days"][0]["clients"], body["days"][0]["students_total"], body["days"][0]["orders"]) == (0, None, [])
    assert "speaking_score_avg" not in now and "active_1d" not in totals and "active_1d" not in body["months"][-1]
    assert sum(month["registrations"] or 0 for month in body["months"]) == 6


def test_days_whose_orders_could_not_be_read_are_counted(two, reader):
    red = two[1]
    add(red, 1, orders=None)
    body = reader.get(URL).json()
    assert [row["orders_unknown_days"] for row in (*body["clients"], body["totals"])] == [0, 1, 1]
    assert [day["orders_unknown_days"] for day in body["days"][-3:]] == [0, 1, 0]
    assert sum(month["orders_unknown_days"] for month in body["months"]) == 1
    for query in ("", "?period=7d"):
        page = reader.get(f"/api/clients/{red.pk}/business/{query}").json()
        assert sum(month["orders_unknown_days"] for month in page["months"]) == 1


def test_the_period_and_a_long_one_without_days(two, reader):
    day = ago(1).isoformat()
    body = reader.get(f"{URL}?period=custom&from={day}&to={day}").json()
    assert body["totals"]["students_total"] == 100 and body["clients"][1]["students_total"] is None
    add(two[1], 200, registrations=1)
    body = reader.get(f"{URL}?period=lifetime").json()
    assert (body["days"], body["totals"]["registrations"]) == ([], 7)
    assert body["period"]["from"] == ago(200).isoformat() and len(body["months"]) >= 6
    assert reader.get(f"{URL}?period=ever").status_code == 400


def test_a_silent_clients_old_totals_are_not_added(two, reader):
    add(live_client(name="Silent"), 3, students_total=1_000, registrations=5)
    add(live_client(name="Late"), 2, students_total=10, registrations=1)
    body = reader.get(URL).json()
    rows = {row["name"]: row for row in body["clients"]}
    assert (rows["Silent"]["stale"], rows["Silent"]["students_total"], rows["Late"]["stale"]) == (True, 1_000, False)
    assert (body["totals"]["students_total"], body["measured"]["students_total"], body["stale_clients"]) == (164, 3, 1)
    assert body["totals"]["registrations"] == 12  # what happened in the period still counts
    day = ago(3).isoformat()  # at that time it was not silent
    then = reader.get(f"{URL}?period=custom&from={day}&to={day}").json()
    assert (then["totals"]["students_total"], then["stale_clients"]) == (1_000, 0)


def test_an_internal_and_an_archived_client_are_in_no_total(two, reader):
    add(make_client(name="Our staging", kind="internal"), 0, students_total=1_000)
    gone = live_client(name="Gone")
    add(gone, 0, students_total=1_000)
    assert reader.get(URL).json()["totals"]["students_total"] == 1_154
    Client.objects.filter(pk=gone.pk).update(status="archived")  # guard: unscoped-ok: test
    for query in ("", "?internal=true"):  # nobody can ask for them any more
        body = reader.get(f"{URL}{query}").json()
        assert body["totals"]["students_total"] == 154
        assert {row["name"] for row in body["clients"]}.isdisjoint({"Our staging", "Gone"})


def test_a_client_that_is_not_counted_changes_no_number(two, reader):
    before = reader.get(URL).json()
    for client in uncounted_clients():
        add(client, 0, students_total=1_000, registrations=50, orders=[egp(9, 900.0)])
    assert reader.get(URL).json() == before


def test_the_days_before_a_client_went_live_count_nowhere(two, reader):
    client = make_client(name="Newer", **live_at(ago(1)))
    add(client, 2, students_total=900, registrations=70, orders=[egp(9, 900.0)])
    before = reader.get(URL).json()
    row = next(row for row in before["clients"] if row["name"] == "Newer")
    assert (row["days"], row["students_total"], before["totals"]["students_total"]) == (0, None, 154)
    assert before["days"][-3]["clients"] == 0 and sum(m["registrations"] or 0 for m in before["months"]) == 6
    add(client, 1, students_total=10, registrations=1)
    data = reader.get(URL).json()
    assert (data["totals"]["students_total"], data["totals"]["registrations"]) == (164, 7)


def test_no_client_is_an_empty_answer(reader):
    body = reader.get(URL).json()
    assert body["clients"] == [] and body["totals"]["students_total"] is None and body["totals"]["orders"] == []


def test_only_the_business_permission_reads_it(two, clock):
    other = sign_in(clock, "fleet@example.test", {"clients.view": "all", "servers.view": "all", "finance.view": "all"})
    assert other.get(URL).status_code == 403


def test_the_queries_do_not_grow_with_the_clients(two, reader, django_assert_max_num_queries):
    for number in range(6):
        add(live_client(name=f"More {number}"), 0, orders=[egp(1, 1.0)])
    with django_assert_max_num_queries(30):
        assert len(reader.get(URL).json()["clients"]) == 8


# --- the file --------------------------------------------------------------------------------------------------------


def test_the_file_has_one_row_for_each_client_and_day(two, clock):
    actor = sign_in(clock, "export@example.test", {**READ, "activity.export": "all"})
    rows = table(export(actor, clock, "activity"))
    assert [(row["day"], row["client_name"]) for row in rows] == [
        (ago(1).isoformat(), "Bluebird"),
        (ago(0).isoformat(), "Bluebird"),
        (ago(0).isoformat(), "Redbird"),
    ]
    assert (rows[1]["students_total"], rows[1]["watch_hours"], rows[1]["orders"]) == (
        "104", "2.25", "EGP 1 10.00; USD 1 20.00",
    )  # fmt: skip
    assert (rows[2]["registrations"], rows[2]["speaking_attempts"]) == ("", "7")  # not measured is empty, never 0
    assert events()[-1].details["filter_period"] == "30d"  # the default is named in the audit log
    add(two[1], 5, orders=[egp(None, 7.0)])
    add(two[1], 6, orders=None)
    one = table(export(actor, clock, "activity", {"client": str(two[1].pk), "period": "7d"}))
    assert [(row["client_name"], row["orders"]) for row in one] == [
        ("Redbird", "?"),  # the orders could not be read that day
        ("Redbird", "EGP ? 7.00"),
        ("Redbird", "EGP 2 9.50"),
    ]
    assert export(actor, clock, "activity", {"period": "custom"}).status_code == 400
