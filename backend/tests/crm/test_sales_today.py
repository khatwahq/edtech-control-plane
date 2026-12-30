"""``GET /api/crm/today/`` (docs/design/crm.md §12, Screen 74): who to call now, each lead once, and what is done."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crm import sales_today
from crm.models import FollowUp, LostReason, Prospect, ProspectActivity

from .conftest import LEAD, SALES, make_followup, make_prospect, phone, sign_in, staff

pytestmark = pytest.mark.django_db
URL = "/api/crm/today/"
NAMES = ("overdue", "today", "never_contacted")


@pytest.fixture
def me(db, clock):
    return sign_in(clock, "sales@example.test", SALES)


def day(offset: int = 0):
    return timezone.localdate() + timedelta(days=offset)


def contacted(prospect, ago=timedelta(0), kind="call", outcome="answered"):
    ProspectActivity.objects.create(
        prospect=prospect, kind=kind, outcome=outcome, occurred_at=timezone.now() - ago, author=prospect.created_by
    )
    return prospect


def read(actor, query="") -> dict:
    answer = actor.get(URL + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


def names(data) -> dict:
    return {group: [row["name"] for row in data["groups"][group]["results"]] for group in NAMES}


def test_the_three_groups_hold_each_lead_once(me):
    week = timedelta(days=7)
    for name, offsets in (("Old", [-3]), ("Yesterday", [-1]), ("Both", [-2, 0]), ("Now", [0]), ("Later", [2])):
        lead = contacted(make_prospect(me.user, name=name), week)
        for offset in offsets:
            make_followup(lead, due_on=day(offset), title=f"{name} {offset}")
    first = make_prospect(me.user, name="First", phone=phone(7))
    make_prospect(me.user, name="Second")
    contacted(make_prospect(me.user, name="Noted"), kind="note", outcome="")
    make_followup(make_prospect(me.user, name="Planned"), due_on=day(3))
    reason = LostReason.objects.first()  # guard: unscoped-ok: test
    make_prospect(me.user, name="Gone", stage_id="lost", lost_at=timezone.now(), lost_reason=reason)
    data = read(me)
    assert names(data) == {
        "overdue": ["Yesterday", "Both", "Old"],
        "today": ["Now"],
        "never_contacted": ["First", "Second", "Noted"],
    }
    assert (data["done"], data["to_go"], data["date"]) == (0, 7, day().isoformat())
    assert data["groups"]["overdue"]["results"][1]["next_follow_up"]["title"] == "Both -2"
    row = data["groups"]["never_contacted"]["results"][0]
    assert (row["id"], row["next_follow_up"], row["never_contacted"]) == (str(first.pk), None, True)
    assert "•" in row["phone_masked"] and phone(7) not in str(data)


def test_today_goes_by_time():
    now = timezone.make_aware(datetime(2027, 1, 6, 12))
    author = staff("one@example.test", SALES)
    for name, at in (("Six", time(18)), ("Any", None), ("Four", time(16)), ("Ten", time(10))):
        make_followup(make_prospect(author, name=name), due_on=now.date(), due_time=at)
    # guard: unscoped-ok: test
    found = sales_today.groups(FollowUp.objects.all(), Prospect.objects.all(), now)
    title = dict(Prospect.objects.values_list("pk", "name"))  # guard: unscoped-ok: test
    assert [title[lead] for lead, _ in found["today"]] == ["Any", "Four", "Six"]
    assert [title[lead] for lead, _ in found["overdue"]] == ["Ten"]  # its hour has passed


def test_done_is_a_completed_follow_up_or_a_first_contact_of_today(me):
    now, week = timezone.now(), timedelta(days=7)
    done = {"done_at": now, "done_by": me.user}
    make_followup(contacted(make_prospect(me.user, name="Completed"), week), due_on=day(), **done)
    twice = contacted(make_prospect(me.user, name="One more to do"), week)
    make_followup(twice, due_on=day(-1), **done)
    make_followup(twice, due_on=day())
    contacted(make_prospect(me.user, name="First call"))
    contacted(contacted(make_prospect(me.user, name="An old contact")), week)
    make_followup(contacted(make_prospect(me.user, name="Last week"), week), done_at=now - week, done_by=me.user)
    data = read(me)
    assert (data["done"], data["to_go"]) == (2, 1)
    assert names(data)["today"] == ["One more to do"]


def test_whose_day_it_is(clock, me):
    lead, other = sign_in(clock, "lead@example.test", LEAD), staff("other@example.test", SALES)
    make_followup(make_prospect(me.user, name="Mine"), due_on=day())
    make_followup(make_prospect(other, name="Theirs"), due_on=day())
    make_prospect(other, name="New")
    assert names(read(me))["today"] == ["Mine"]
    assert me.get(f"{URL}?assignee=anyone").status_code == me.get(f"{URL}?assignee={other.pk}").status_code == 400
    assert read(lead)["to_go"] == 0 and read(lead, "?assignee=anyone")["to_go"] == 3
    assert names(read(lead, f"?assignee={other.pk}")) == {
        "overdue": [],
        "today": ["Theirs"],
        "never_contacted": ["New"],
    }
    assert lead.get(f"{URL}?assignee=nobody").status_code == 400
    assert sign_in(clock, "none@example.test", {"clients.view": "all"}).get(URL).status_code == 403


def test_a_long_group_is_cut_and_counted_whole_and_tomorrow_is_beside_it(me, monkeypatch):
    monkeypatch.setattr(sales_today, "GROUP_MAX", 2)
    for _ in range(3):
        make_followup(make_prospect(me.user), due_on=day())
    for _ in range(6):
        make_followup(contacted(make_prospect(me.user), timedelta(days=1)))
    data = read(me)
    assert data["groups"]["today"]["count"] == data["to_go"] == 3
    assert len(data["groups"]["today"]["results"]) == 2
    assert data["tomorrow"]["count"] == 6 and len(data["tomorrow"]["results"]) == 5


def test_of_the_never_contacted_only_the_first_are_read(me, monkeypatch):
    monkeypatch.setattr(sales_today, "GROUP_MAX", 2)
    leads = [make_prospect(me.user, name=f"New {n}") for n in range(5)]
    for lead in (leads[1], leads[4]):  # a follow-up done today without a contact: still never contacted, so not done
        make_followup(lead, due_on=day(), done_at=timezone.now(), done_by=me.user)
    make_followup(contacted(make_prospect(me.user), timedelta(days=7)), done_at=timezone.now(), done_by=me.user)
    # guard: unscoped-ok: test
    found = sales_today.groups(FollowUp.objects.all(), Prospect.objects.all(), timezone.now())
    assert found["never_contacted"] == [(leads[0].pk, None), (leads[1].pk, None)]
    assert (found["counts"]["never_contacted"], found["done"]) == (5, 1)
    data = read(me)
    group = data["groups"]["never_contacted"]
    assert (group["count"], len(group["results"]), data["to_go"], data["done"]) == (5, 2, 5, 1)


def test_the_queries_do_not_grow(me):
    def cost() -> int:
        with CaptureQueriesContext(connection) as seen:
            read(me)
        return len(seen)

    def add() -> None:
        make_followup(make_prospect(me.user), due_on=day())
        make_followup(make_prospect(me.user), due_on=day(-1))
        make_followup(contacted(make_prospect(me.user)))
        make_prospect(me.user)

    add()
    before = cost()
    for _ in range(4):
        add()
    assert cost() == before
