"""``GET /api/reports/crm-activity/`` (docs/design/reports.md §8). Now is Tuesday 15 December 2026, 12:00 in Cairo."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crm.models import FollowUp, ProspectActivity
from reports import crm_activity, views
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.crm.conftest import make_followup, staff
from tests.rbac.conftest import sign_in

from .test_sales import at, by, lead

pytestmark = pytest.mark.django_db
PATH = "/api/reports/crm-activity/"
NOW = timezone.make_aware(datetime(2026, 12, 15, 12))


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    monkeypatch.setattr(crm_activity, "_now", lambda: NOW)
    real = views.parse_period
    monkeypatch.setattr(views, "parse_period", lambda params: real(params, date(2026, 12, 15)))


@pytest.fixture
def reader(db, clock):  # noqa: F811
    return sign_in(clock, "activity.reader@example.test", {"crm.view": "all"})


def act(row, moment: datetime, kind="call", outcome="answered", author=None) -> None:
    # guard: unscoped-ok: test
    ProspectActivity.objects.create(
        prospect=row, kind=kind, outcome=outcome, occurred_at=moment, author=author or row.created_by
    )


def plan(row, day: date, done: datetime | None = None, **fields) -> None:
    held = make_followup(row, due_on=day, **fields)
    if done:
        # guard: unscoped-ok: test
        FollowUp.objects.filter(pk=held.pk).update(done_at=done, done_by=row.created_by)


def read(reader, query: str = "") -> dict:
    answer = reader.get(PATH + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


def test_who_may_read_it_and_whose_leads(clock):  # noqa: F811
    assert sign_in(clock, "none@example.test", {"clients.view": "all"}).get(PATH).status_code == 403
    seller = sign_in(clock, "seller@example.test", {"crm.view": "own"})
    act(lead(seller.user, at(2)), at(3))
    act(lead(staff("other@example.test"), at(2)), at(3))
    data = read(seller)
    assert (data["scope"], data["calls"]["count"], len(data["sellers"])) == ("own", 1, 1)


def test_the_calls_and_those_that_reached_the_lead(reader):
    row = lead(reader.user, at(1, 11))
    for outcome in ("answered", "answered", "no_answer", "busy", "wrong_number"):
        act(row, at(3), outcome=outcome)
    act(row, at(3), "whatsapp", "replied")
    act(row, at(3), "note", "")
    act(row, at(3, 11))
    act(row, at(4, 11), outcome="busy")
    act(row, at(20, 11))  # after the 15th: not compared
    data = read(reader)
    assert data["calls"] == {"count": 5, "previous": 2, "change_bp": 15_000}
    assert data["answered"] == {"count": 2, "bp": 4_000, "previous_bp": 5_000}
    assert data["outcomes"][0] == {"outcome": "answered", "count": 2, "share_bp": 4_000}
    assert sum(row["count"] for row in data["outcomes"]) == 5


def test_the_first_contact_and_whether_speed_wins(reader):
    user = reader.user
    for minutes, path in ((30, [(at(5), "converted")]), (59, []), (60, []), (1_440, []), (1_441, [])):
        row = lead(user, at(2), *path)
        act(row, at(2) + timedelta(minutes=minutes), "whatsapp", "sent")
        act(row, at(9))
    act(lead(user, at(2)), at(3), "note", "")  # a note is no contact
    act(lead(user, at(2, 11)), at(3))  # came in November
    data = read(reader)
    assert data["first_response"] == {"median_minutes": 60, "leads": 5, "not_contacted": 1}
    assert [(row["speed"], row["leads"], row["won_bp"]) for row in data["by_speed"]] == [
        ("under_1h", 2, 5_000), ("1h_to_24h", 2, 0), ("over_24h", 1, 0),
    ]  # fmt: skip


def test_the_weeks_begin_on_saturday(reader):
    row = lead(reader.user, at(1, 10))
    for day, kind, outcome in (
        (12, "call", "busy"),
        (15, "demo", "held"),
        (14, "meeting", "held"),
        (11, "whatsapp", "sent"),
    ):
        act(row, at(day), kind, outcome)
    weeks = read(reader, "?period=7d")["by_week"]
    assert len(weeks) == 8
    assert weeks[-1] == {"from": "2026-12-12", "calls": 1, "whatsapp": 0, "meetings": 2}
    assert weeks[-2] == {"from": "2026-12-05", "calls": 0, "whatsapp": 1, "meetings": 0}


def test_the_best_time_needs_enough_calls(reader):
    row = lead(reader.user, at(1, 11))
    for n in range(5):
        act(row, at(6) + timedelta(hours=6, minutes=59), outcome="busy" if n == 0 else "answered")  # Sunday, 18:59
        act(row, at(7), outcome="no_answer")  # Monday noon
    act(row, at(8))  # one call that was answered
    found = read(reader)["call_times"]
    assert found["best"] == {"weekday": 6, "hour": 18, "calls": 5, "answered_bp": 8_000}
    assert [row["answered_bp"] for row in found["rows"]] == [0, None, 8_000]


def test_how_many_contacts_a_win_took(reader):
    for n in (0, 1, 2, 3, 6, 7, 12):
        row = lead(reader.user, at(1), (at(5), "converted"))
        for _ in range(n):
            act(row, at(3))
        act(row, at(6))  # after it was won
    found = by(read(reader)["contacts_to_win"], "contacts")
    assert {name: row["won"] for name, row in found.items()} == {"0": 1, "1_2": 2, "3_4": 1, "5_6": 1, "7_plus": 2}


def test_each_seller(reader):
    user, other = reader.user, staff("second@example.test")
    won = lead(user, at(1), (at(5), "converted"))
    act(won, at(1) + timedelta(hours=2))
    act(won, at(3), "demo", "held")
    act(won, at(4), "demo", "held")
    missed = lead(user, at(1), assignee=other)
    act(missed, at(1) + timedelta(hours=4), "demo", "no_show", author=user)
    act(missed, at(2), outcome="busy", author=other)
    plan(missed, date(2026, 12, 10), assignee=other)
    rows = {row["seller"]["id"]: row for row in read(reader)["sellers"]}
    mine, theirs = rows[str(user.pk)], rows[str(other.pk)]
    assert (mine["calls"], mine["demos"], mine["won"], mine["won_of_demos_bp"]) == (1, 1, 1, 10_000)
    assert (mine["first_response_minutes"], mine["overdue"]) == (120, 0)
    assert (theirs["answered_bp"], theirs["demos"], theirs["won_of_demos_bp"]) == (0, 0, None)
    assert (theirs["first_response_minutes"], theirs["overdue"]) == (240, 1)


def test_follow_ups_done_before_they_were_late(reader):
    row = lead(reader.user, at(1, 10))
    day = date(2026, 12, 3)
    plan(row, day, timezone.make_aware(datetime(2026, 12, 3, 23, 59)))
    plan(row, day, at(4))
    plan(row, day, at(3) + timedelta(minutes=29), due_time=time(12))
    plan(row, day, at(3) + timedelta(minutes=30), due_time=time(12))
    plan(row, day)  # never done
    plan(row, date(2026, 12, 15))  # today: not late yet
    plan(row, date(2026, 12, 20), at(14))  # done ahead of its day
    data = read(reader)
    assert data["on_time"][-1] == {"month": "2026-12", "due": 6, "on_time": 3, "bp": 5_000}
    assert data["on_time"][-2]["bp"] is None and data["overdue"]["count"] == 1


def test_booked_demos_and_those_that_happened(reader):
    one, two, three = (lead(reader.user, at(1, 10)) for _ in range(3))
    plan(one, date(2026, 12, 3), at(3), kind="demo")
    act(one, at(3), "demo", "held")
    plan(two, date(2026, 12, 20), kind="demo")
    act(three, at(4), "demo", "no_show")
    act(three, at(4, 11), "demo", "held")
    assert read(reader)["demos"][-2:] == [
        {"month": "2026-11", "booked": 1, "held": 1}, {"month": "2026-12", "booked": 3, "held": 1},
    ]  # fmt: skip


def test_nothing_at_all(reader):
    for query in ("", "?period=lifetime"):
        data = read(reader, query)
        assert data["answered"]["bp"] is None and data["first_response"]["median_minutes"] is None
        assert data["call_times"]["best"] is None and data["sellers"] == []


def test_the_queries_do_not_grow(reader):
    def cost() -> int:
        with CaptureQueriesContext(connection) as seen:
            read(reader)
        return len(seen)

    def add(name: str) -> None:
        row = lead(staff(f"{name}@example.test"), at(1), (at(5), "converted"))
        act(row, at(2))
        plan(row, date(2026, 12, 3))

    add("one")
    before = cost()
    for name in ("two", "three", "four"):
        add(name)
    assert cost() == before
