"""The feed of every action on every lead, and what each seller did (docs/design/crm.md §12, Screen 73)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.periods import parse_period
from crm import feed, views
from crm.models import ProspectActivity

from .conftest import LEAD, SALES, make_followup, make_prospect, phone, sign_in, staff

pytestmark = pytest.mark.django_db
FEED, SUMMARY = "/api/crm/activity/", "/api/crm/activity/summary/"
NOW = timezone.make_aware(datetime(2027, 1, 6, 15))  # a Wednesday; its week began on Saturday 2 January


@pytest.fixture(autouse=True)
def wednesday(monkeypatch):
    """The feed's and the periods' clock only: the sign-in keeps the real one."""
    monkeypatch.setattr(feed, "_now", lambda: NOW)
    monkeypatch.setattr(views, "parse_period", lambda params: parse_period(params, NOW.date()))


@pytest.fixture
def team(db, clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    return lead, staff("one@example.test", SALES), staff("two@example.test", SALES)


def act(prospect, author, kind="call", outcome="answered", ago=timedelta(hours=1), **fields):
    return ProspectActivity.objects.create(
        prospect=prospect, kind=kind, outcome=outcome, occurred_at=NOW - ago, author=author, **fields
    )


def read(actor, query="", url=FEED) -> dict:
    answer = actor.get(url + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


@pytest.mark.parametrize(
    ("day", "start"),
    [(date(2027, 1, 2), date(2027, 1, 2)), (date(2027, 1, 8), date(2027, 1, 2)), (date(2027, 1, 9), date(2027, 1, 9))],
)
def test_the_week_starts_on_saturday(day, start):
    assert feed.week_start(day) == start


def test_the_feed_is_every_action_newest_first_with_its_lead_and_no_contact(team):
    lead, one, two = team
    a = make_prospect(one, name="A", brand_name="Centre", phone=phone(8))
    b = make_prospect(two, name="B")
    act(a, one, body="Wants a demo, on 01005550123", outcome="interested", ago=timedelta(hours=1))
    act(b, two, kind="note", outcome="", body="Exams end soon", ago=timedelta(days=1))
    ProspectActivity.objects.create(prospect=a, kind="assigned", occurred_at=NOW, author=lead.user)
    data = read(lead)
    assert [(row["prospect"]["name"], row["kind"], row["body"]) for row in data["results"]] == [
        ("A", "call", "Wants a demo, on •••"),
        ("B", "note", "Exams end soon"),
    ]
    assert data["results"][0]["prospect"] == {"id": str(a.pk), "name": "A", "brand_name": "Centre", "stage": "new"}
    assert data["days"] == [{"day": "2027-01-06", "count": 1}, {"day": "2027-01-05", "count": 1}]
    assert "+20" not in str(data)


def test_a_seller_sees_the_actions_on_their_own_leads_only(clock, team):
    _, one, two = team
    me = sign_in(clock, "me@example.test", SALES)
    mine, theirs = make_prospect(me.user, name="Mine"), make_prospect(one, name="Theirs")
    act(mine, two)
    act(theirs, me.user)
    assert [row["prospect"]["name"] for row in read(me)["results"]] == ["Mine"]
    assert me.get(f"{FEED}?seller={two.pk}").status_code == 400
    assert read(me, "?seller=me")["results"] == []
    assert read(me, url=SUMMARY)["totals"]["calls_today"] == 1
    outsider = sign_in(clock, "none@example.test", {"clients.view": "all"})
    assert outsider.get(FEED).status_code == outsider.get(SUMMARY).status_code == 403


def test_the_filters(team):
    lead, one, two = team
    a, b = make_prospect(one, name="A"), make_prospect(two, name="B", stage_id="contacted")
    act(a, one, outcome="no_answer")
    act(b, two, kind="whatsapp", outcome="sent", ago=timedelta(days=1))
    act(b, two, ago=timedelta(days=10))

    def names(query) -> list[str]:
        return [row["prospect"]["name"] for row in read(lead, query)["results"]]

    assert names(f"?seller={one.pk}") == ["A"] and names("?kind=whatsapp") == ["B"]
    assert names("?outcome=no_answer") == ["A"] and names("?stage=contacted") == ["B", "B"]
    assert names("?period=7d") == ["A", "B"]
    assert names("?period=custom&from=2027-01-05&to=2027-01-05") == ["B"]
    for bad in ("kind=dance", "outcome=great", "seller=x", "period=x"):
        assert lead.get(f"{FEED}?{bad}").status_code == 400


def test_a_days_count_is_of_the_whole_list_and_not_of_the_page(team):
    lead, one, _ = team
    mine = make_prospect(one)
    for n in range(4):
        act(mine, one, ago=timedelta(minutes=n))
    data = read(lead, "?page_size=1")
    assert len(data["results"]) == 1 and data["days"] == [{"day": "2027-01-06", "count": 4}]


def test_an_action_that_moved_the_lead_says_so_and_a_move_alone_is_asked_for(team):
    lead, _, _ = team
    mine = make_prospect(lead.user)
    url = f"/api/crm/prospects/{mine.pk}/activities/"
    assert (
        lead.send("post", url, {"kind": "call", "outcome": "answered", "stage": "contacted", "version": 1}).status_code
        == 201
    )
    assert (
        lead.send("post", url, {"kind": "call", "outcome": "answered", "stage": "contacted", "version": 2}).status_code
        == 201
    )
    rows = read(lead)["results"]
    assert sorted((row["from_stage"], row["to_stage"]) for row in rows) == [("", ""), ("new", "contacted")]
    assert [row["to_stage"] for row in read(lead, "?kind=stage_changed")["results"]] == ["contacted"]


def test_the_summary_counts_today_and_the_week_from_saturday(team):
    lead, one, two = team
    a, b = make_prospect(one), make_prospect(two)
    act(a, one)
    act(a, one, outcome="no_answer")
    act(a, two, kind="whatsapp", outcome="sent")
    act(b, two, kind="demo", outcome="held")
    act(b, two, kind="note", outcome="")
    act(b, two, ago=timedelta(days=4))  # Saturday
    act(b, two, ago=timedelta(days=5))  # Friday: last week
    make_followup(a, done_at=NOW - timedelta(days=1), done_by=two)
    make_followup(a, done_at=NOW - timedelta(days=9), done_by=two)
    make_followup(b, due_on=date(2027, 1, 3))
    make_followup(b, due_on=date(2027, 1, 3), cancelled_at=NOW, cancelled_by=two)
    data = read(lead, url=SUMMARY)
    assert (data["today"], data["week_from"]) == ("2027-01-06", "2027-01-02")
    assert data["totals"] == {
        "calls_today": 2, "answered_today": 1, "whatsapp_today": 1, "meetings_today": 1, "calls_week": 3,
        "leads_contacted_week": 2, "followups_done_week": 1, "followups_overdue": 1,
    }  # fmt: skip
    sellers = {row["id"]: row for row in data["sellers"]}
    first, second = sellers[str(one.pk)], sellers[str(two.pk)]
    assert (first["calls_today"], first["answered_today"], first["leads_contacted_week"]) == (2, 1, 1)
    assert (second["calls_week"], second["leads_contacted_week"], second["followups_done_week"]) == (1, 2, 1)
    assert second["followups_overdue"] == 1 and first["followups_overdue"] == 0
    assert [row["id"] for row in data["sellers"]] == [str(one.pk), str(two.pk)] and first["name"] == one.name


def test_nobody_did_anything(team):
    data = read(team[0], url=SUMMARY)
    assert data["sellers"] == [] and set(data["totals"].values()) == {0}
    assert read(team[0]) == {"count": 0, "next": None, "previous": None, "results": [], "days": []}


def test_the_queries_do_not_grow(team):
    lead, one, two = team

    def cost() -> int:
        with CaptureQueriesContext(connection) as seen:
            read(lead)
            read(lead, url=SUMMARY)
        return len(seen)

    act(make_prospect(one), one)
    first = cost()
    for person in (one, two, lead.user) * 3:
        act(make_prospect(person), person)
    assert cost() == first
