"""``GET /api/reports/client-health/`` (docs/design/reports.md §3). "Today" is 15 December 2026, Cairo."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from finance import services as finance
from finance.models import Payment, PaymentAllocation
from fleet.models import Client
from monitoring.models import BusinessDay
from reports import health, views
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.finance.test_revenue import invoice as make_invoice
from tests.fleet.conftest import live_client, make_server, uncounted_clients
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db
PATH = "/api/reports/client-health/"
TODAY = date(2026, 12, 15)
SOME = {"courses": True, "exams": True, "video_questions": False, "payments": True, "khatwa_ai": False}


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(finance, "cairo_today", lambda now=None: TODAY)
    real = views.parse_period
    monkeypatch.setattr(views, "parse_period", lambda params: real(params, TODAY))


@pytest.fixture
def reader(db, clock):  # noqa: F811
    return sign_in(clock, "health.reader@example.test", dict.fromkeys(views.HEALTH_NEEDS, "all"))


def client_since(name: str, year: int = 2026, month: int = 1) -> Client:
    row = live_client(date(year, month, 1), name=name)
    row.server = make_server(client=row)
    return row


def say(client, day: date, students=100, week=40, month=60, **fields) -> None:
    # guard: unscoped-ok: test
    BusinessDay.objects.create(
        client=client, day=day, server=client.server, sampled_at=timezone.now(), students_total=students,
        active_7d=week, active_30d=month, **{"orders_by": None, **fields},
    )  # fmt: skip


def read(reader, query: str = "") -> dict:
    answer = reader.get(PATH + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


def facts(share=0.4, growth=0.15, late=0, features=None) -> dict:
    return {"active_share": share, "growth": growth, "late_days": late, "features": features or {"courses": True}}


@pytest.mark.parametrize("missing", views.HEALTH_NEEDS)
def test_it_needs_both_the_numbers_and_the_invoices(clock, missing):  # noqa: F811
    held = {key: "all" for key in views.HEALTH_NEEDS if key != missing}
    assert sign_in(clock, "less@example.test", held).get(PATH).status_code == 403


@pytest.mark.parametrize(
    "given,total,state",
    [
        (facts(), 100, "healthy"),
        (facts(share=0.9, growth=0.9), 100, "healthy"),
        (facts(share=0, growth=-0.5, late=90, features={"courses": False}), 0, "at_risk"),
        (facts(share=0.2, growth=0), 65, "watch"),
        (facts(late=15), 90, "healthy"),
        (facts(growth=None), 100, "healthy"),
        (facts(share=0.2, growth=None), 73, "watch"),
        (facts(share=None), None, "not_measured"),
    ],
)
def test_the_score(given, total, state):
    found, points = health.score(given)
    assert (found, health.state(found)) == (total, state)
    assert (points["growth"] is None) == (given["growth"] is None or total is None)


@pytest.mark.parametrize(
    "share,growth,late,used,state",
    [  # the board's own clients, of its nine features
        (0.08, -0.31, 0, 3, "at_risk"), (0.14, -0.18, 0, 4, "at_risk"), (0.32, 0.06, 13, 7, "watch"),
        (0.39, 0.0, 0, 3, "watch"), (0.58, 0.03, 0, 4, "healthy"), (0.41, 0.04, 0, 6, "healthy"),
        (0.41, 0.09, 0, 6, "healthy"), (0.45, 0.12, 0, 7, "healthy"), (0.44, 0.15, 0, 5, "healthy"),
    ],
)  # fmt: skip
def test_the_boards_examples_fall_in_the_boards_states(share, growth, late, used, state):
    features = {str(n): n < used for n in range(9)}
    assert health.state(health.score(facts(share, growth, late, features))[0]) == state


def test_a_client_its_numbers_and_what_to_say_first(reader):
    one = client_since("One")
    say(one, TODAY - timedelta(days=30), month=100)
    say(one, TODAY, students=200, week=30, month=70, courses_published=3, exam_attempts=5, interactive_answers=0,
        speaking_attempts=None, orders_by=[{"gateway": "x", "status": "paid", "count": 2}])  # fmt: skip
    data = read(reader)
    [row] = data["rows"]
    assert (row["students"], row["active_7d"], row["active_30d"]) == (200, 30, 70)
    assert (row["active_share_bp"], row["growth_bp"], row["days_late"]) == (1_500, -3_000, 0)
    assert row["features"] == {**SOME, "khatwa_ai": None}
    assert (row["reasons"], row["state"]) == (["active_fell", "few_active"], "at_risk")
    assert row["points"] == {"activity": 15, "growth": 0, "payment": 20, "features": 11}
    assert (row["score"], row["ai_minutes_30d"], row["last_report"]) == (46, None, "2026-12-15")
    assert data["features"]["used_by"]["exams"] == {"clients": 1, "of": 1}
    assert data["features"]["used_by"]["khatwa_ai"] == {"clients": 0, "of": 0}


def test_a_silent_client_is_not_measured_and_last_in_the_list(reader):
    silent, good = client_since("A silent one"), client_since("Good")
    never = client_since("Never")
    say(silent, TODAY - timedelta(days=9))
    say(good, TODAY - timedelta(days=6))  # still within the week
    data = read(reader)
    assert [row["client"]["name"] for row in data["rows"]] == ["Good", "A silent one", "Never"]
    row = data["rows"][1]
    assert (row["score"], row["students"], row["reasons"]) == (None, None, ["no_report"])
    assert row["last_report"] == "2026-12-06" and data["rows"][2]["last_report"] is None
    assert (data["measured"], data["clients"], data["counts"]["not_measured"]) == (1, 3, 2)
    assert data["totals"]["students"] == 100
    assert read(reader, f"?client={never.pk}")["totals"]["students"] is None


def test_the_months_know_what_was_unpaid_then(reader):
    one = client_since("One", month=11)
    for day in (date(2026, 11, 30), TODAY):
        say(one, day, week=14, courses_published=1)
    held = make_invoice(one, reader.user, issued_on=date(2026, 10, 1), total=100, currency="EGP")  # due on 15 October
    paid = Payment.objects.create(  # guard: unscoped-ok: test
        client=one, kind="payment", method="cash", amount_minor=100, currency="EGP", received_on=date(2026, 12, 2),
        recorded_by=reader.user, recorded_at=timezone.now(),
    )  # fmt: skip
    # guard: unscoped-ok: test
    PaymentAllocation.objects.create(
        payment=paid, invoice=held, amount_minor=100, recorded_by=reader.user, recorded_at=timezone.now()
    )
    assert finance.days_late(reader.user, date(2026, 11, 30)) == {one.pk: 46}
    assert finance.days_late(reader.user, date(2026, 12, 1)) == {one.pk: 47}
    assert finance.days_late(reader.user, TODAY) == {}
    data = read(reader)
    months = {row.pop("month"): row for row in data["by_month"]}
    assert set(months["2026-10"].values()) == {0}  # not a client yet
    assert months["2026-11"]["at_risk"] == 1 and months["2026-12"]["at_risk"] == 0
    assert data["rows"][0]["days_late"] == 0


def test_an_earlier_period_is_as_of_its_last_day(reader):
    one = client_since("One")
    say(one, date(2026, 11, 29), students=50)
    say(one, TODAY, students=90)
    data = read(reader, "?period=last_month")
    assert (data["as_of"], data["rows"][0]["students"]) == ("2026-11-30", 50)
    assert read(reader, "?period=lifetime")["as_of"] == "2026-12-15"


def test_the_queries_do_not_grow(reader):
    def cost() -> int:
        with CaptureQueriesContext(connection) as seen:
            read(reader)
        return len(seen)

    def add(name: str) -> None:
        row = client_since(name)
        say(row, TODAY)
        make_invoice(row, reader.user, issued_on=date(2026, 11, 1), total=100, currency="EGP")

    add("One")
    before = cost()
    for name in ("Two", "Three", "Four"):
        add(name)
    assert cost() == before


def test_a_new_platform_without_students_did_report(reader):
    say(client_since("New"), TODAY, students=0, week=0, month=0)
    client_since("Silent")
    data = read(reader)
    rows = {row["client"]["name"]: row for row in data["rows"]}
    assert (rows["New"]["score"], rows["New"]["state"], rows["New"]["reasons"]) == (
        None,
        "not_measured",
        ["no_students"],
    )
    assert rows["New"]["students"] == 0 and rows["New"]["last_report"] == "2026-12-15"
    assert rows["Silent"]["reasons"] == ["no_report"]
    assert (data["measured"], data["counts"]["not_measured"]) == (1, 2)


def test_a_client_that_is_not_counted_changes_no_total(reader):
    one = client_since("One")
    say(one, TODAY - timedelta(days=30), month=50)
    say(one, TODAY)
    before = read(reader)
    for row in uncounted_clients():
        row.server = make_server(client=row)
        for back in (30, 0):
            say(row, TODAY - timedelta(days=back), students=1_000, month=900, speaking_minutes=5, exam_attempts=3)
    assert read(reader) == before and before["clients"] == 1


def test_a_client_is_counted_from_the_day_it_went_live(reader):
    one = live_client(date(2026, 12, 10), name="Newer")
    one.server = make_server(client=one)
    say(one, date(2026, 11, 15), students=900, month=600, speaking_minutes=70)  # on trial
    say(one, date(2026, 12, 9), students=900, month=600, speaking_minutes=70, exam_attempts=9)
    data = read(reader)
    row = data["rows"][0]
    assert (row["students"], row["features"]["exams"], row["last_report"]) == (None, None, "2026-12-09")
    say(one, TODAY, students=20, week=10, month=10, exam_attempts=0)
    data = read(reader)
    row = data["rows"][0]
    # neither a fall from 600 nor the trial's exams and minutes
    assert (row["students"], row["growth_bp"], row["features"]["exams"]) == (20, None, False)
    assert row["ai_minutes_30d"] is None and row["points"]["growth"] is None
    assert [sum(month[name] for name in health.STATES) for month in data["by_month"]] == [0, 0, 0, 0, 0, 1]
    then = read(reader, "?period=last_month")
    assert (then["clients"], then["rows"], then["totals"]["students"]) == (0, [], None)


def test_one_client_that_is_not_counted_has_its_own_numbers_and_says_so(reader):
    for row in uncounted_clients():
        row.server = make_server(client=row)
        say(row, TODAY - timedelta(days=30), month=50)
        say(row, TODAY)
        data = read(reader, f"?client={row.pk}")
        assert (data["client"]["counted"], data["client"]["counted_from"]) == (False, None)
        assert (data["clients"], data["measured"], data["totals"]["students"]) == (1, 1, 100)
        assert data["rows"][0]["growth_bp"] == 2_000
    live = read(reader, f"?client={client_since('Live').pk}")["client"]
    assert (live["counted"], live["counted_from"]) == (True, "2026-01-01")
