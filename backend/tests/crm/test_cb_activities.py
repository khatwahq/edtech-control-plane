"""PR C-B: the Activities page and the sound switch (docs/design/crm.md §12; the Deal CRM's Activities page).

The feed reads the lead timelines through ``for_user`` (own or all, as the leads' scope); a deleted lead's rows only
for a holder of ``crm.view_deleted``; the filters; a bounded query count; the reminders poll lists ALL due follow-ups;
the sound preference is one's own and defaults to ON."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.querysets import SELF
from crm.models import CrmPreference, Prospect, ProspectActivity
from rbac import catalog

from .conftest import LEAD, SALES, make_followup, make_prospect, sign_in, staff

pytestmark = pytest.mark.django_db


def log(prospect, author, *, kind="call", outcome="answered", ago=timedelta(minutes=5), **fields):
    if kind in ("note", "created"):
        outcome = ""
    values = {"kind": kind, "outcome": outcome, "occurred_at": timezone.now() - ago, "author": author, **fields}
    return ProspectActivity.objects.create(prospect=prospect, **values)


def feed(actor, query="") -> list[dict]:
    response = actor.get(f"/api/crm/activities/{query}")
    assert response.status_code == 200, response.content
    return response.json()["results"]


def ids(rows) -> set[str]:
    return {row["id"] for row in rows}


def stored(user) -> int:
    return CrmPreference.objects.for_user(user, SELF).count()


# --- scope -------------------------------------------------------------------------------------------------------


def test_own_scope_sees_only_activities_on_my_leads_and_all_sees_every_lead(clock):
    mine = sign_in(clock, "mine@example.test", SALES)
    boss = sign_in(clock, "boss@example.test", LEAD)
    other = staff("other@example.test", SALES)
    on_mine = log(make_prospect(mine.user), mine.user)
    on_theirs = log(make_prospect(other), other)
    assert ids(feed(mine)) == {str(on_mine.pk)}
    assert ids(feed(boss)) == {str(on_mine.pk), str(on_theirs.pk)}


def test_the_feed_needs_a_crm_reader_permission(clock):
    nobody = sign_in(clock, "nobody@example.test", {"crm.assign": "all"})
    assert nobody.get("/api/crm/activities/").status_code == 403


def test_the_feed_carries_the_lead_and_no_contact(clock):
    boss = sign_in(clock, "boss@example.test", LEAD)
    lead = make_prospect(boss.user, phone="+201000000123", name="Sample Lead")
    log(lead, boss.user, duration_minutes=7, body="Asked about the timetable")
    row = feed(boss)[0]
    assert (row["prospect"], row["prospect_name"], row["prospect_stage"], row["prospect_deleted"]) == (
        str(lead.pk),
        "Sample Lead",
        "new",
        False,
    )
    assert (row["kind"], row["outcome"], row["duration_minutes"]) == ("call", "answered", 7)
    assert row["body"] == "Asked about the timetable"
    assert "0000123" not in str(row)


# --- deleted leads -----------------------------------------------------------------------------------------------


def test_a_deleted_leads_activities_are_hidden_unless_the_reader_holds_view_deleted(clock):
    plain = sign_in(clock, "plain@example.test", LEAD)
    auditor = sign_in(clock, "auditor@example.test", {**LEAD, "crm.view_deleted": "all"})
    lead = make_prospect(plain.user)
    kept = log(lead, plain.user)
    Prospect.objects.filter(pk=lead.pk).update(deleted_at=timezone.now(), deleted_by=plain.user)
    assert ids(feed(plain)) == set()
    rows = feed(auditor)
    assert ids(rows) == {str(kept.pk)}
    assert rows[0]["prospect_deleted"] is True


def test_view_deleted_at_own_scope_reaches_only_my_deleted_leads(clock):
    reader = sign_in(clock, "r@example.test", {"crm.view": "all", "crm.manage": "all", "crm.view_deleted": "own"})
    other = staff("o@example.test", SALES)
    mine, theirs = make_prospect(reader.user), make_prospect(other)
    seen = log(mine, reader.user)
    log(theirs, other)
    Prospect.objects.filter(pk__in=[mine.pk, theirs.pk]).update(deleted_at=timezone.now(), deleted_by=reader.user)
    assert ids(feed(reader)) == {str(seen.pk)}


# --- filters -----------------------------------------------------------------------------------------------------


def test_the_default_is_today_and_the_periods_widen_it(clock):
    boss = sign_in(clock, "boss@example.test", LEAD)
    lead = make_prospect(boss.user)
    today = log(lead, boss.user, ago=timedelta(minutes=1))
    three_days = log(lead, boss.user, ago=timedelta(days=2, hours=1))
    last_week = log(lead, boss.user, ago=timedelta(days=5, hours=1))
    last_month = log(lead, boss.user, ago=timedelta(days=20))
    old = log(lead, boss.user, ago=timedelta(days=60))
    assert ids(feed(boss)) == {str(today.pk)}
    assert ids(feed(boss, "?period=3d")) == {str(today.pk), str(three_days.pk)}
    assert ids(feed(boss, "?period=week")) == {str(today.pk), str(three_days.pk), str(last_week.pk)}
    month = {str(today.pk), str(three_days.pk), str(last_week.pk), str(last_month.pk)}
    assert ids(feed(boss, "?period=month")) == month
    assert ids(feed(boss, "?period=any")) == month | {str(old.pk)}
    assert boss.get("/api/crm/activities/?period=forever").status_code == 400


def test_filter_by_person_lead_type_and_kind_and_system_rows_are_left_out(clock):
    boss = sign_in(clock, "boss@example.test", LEAD)
    other = staff("other@example.test", SALES)
    fresh_lead = make_prospect(boss.user, kind="fresh")
    cold_lead = make_prospect(boss.user, kind="cold")
    by_boss = log(fresh_lead, boss.user)
    by_other = log(cold_lead, other, kind="meeting", outcome="held")
    note = log(cold_lead, boss.user, kind="note", body="Plain note")
    log(fresh_lead, None, kind="created")  # written by the system: never in the feed
    assert ids(feed(boss)) == {str(by_boss.pk), str(by_other.pk), str(note.pk)}
    assert ids(feed(boss, f"?user={other.pk}")) == {str(by_other.pk)}
    assert ids(feed(boss, "?lead_type=cold")) == {str(by_other.pk), str(note.pk)}
    assert ids(feed(boss, "?lead_type=fresh")) == {str(by_boss.pk)}
    assert ids(feed(boss, "?kind=meeting")) == {str(by_other.pk)}
    for bad in ("?user=nobody", "?lead_type=warm", "?kind=teleport", "?kind=created"):
        assert boss.get(f"/api/crm/activities/{bad}").status_code == 400


def test_newest_first_and_fifty_to_a_page(clock):
    boss = sign_in(clock, "boss@example.test", LEAD)
    lead = make_prospect(boss.user)
    for minutes in range(55):
        log(lead, boss.user, ago=timedelta(minutes=minutes + 1))
    first = boss.get("/api/crm/activities/").json()
    assert (first["count"], len(first["results"])) == (55, 50)
    times = [row["occurred_at"] for row in first["results"]]
    assert times == sorted(times, reverse=True)
    assert len(boss.get("/api/crm/activities/?page=2").json()["results"]) == 5


def test_the_number_of_queries_does_not_grow_with_the_rows(clock):
    boss = sign_in(clock, "boss@example.test", {**LEAD, "crm.view_deleted": "all"})
    people = [staff(f"p{n}@example.test", SALES) for n in range(3)]
    for n in range(2):
        log(make_prospect(people[n]), people[n])
    feed(boss)  # warm the caches the first call fills
    with CaptureQueriesContext(connection) as small:
        feed(boss)
    for n in range(30):
        log(make_prospect(people[n % 3]), people[n % 3])
    with CaptureQueriesContext(connection) as large:
        rows = feed(boss)
    assert len(rows) == 32
    assert len(large) == len(small)
    assert len(large) <= 15  # sign-in checks, the count and the page: a fixed few, not one per row


# --- the reminders poll: every due follow-up ----------------------------------------------------------------------


def test_the_poll_lists_every_due_follow_up_and_the_bell_list(clock):
    me = sign_in(clock, "me@example.test", SALES)
    prospect = make_prospect(me.user)
    today = timezone.localdate()
    for _ in range(8):
        make_followup(prospect, due_on=today)
    overdue = make_followup(prospect, due_on=today - timedelta(days=1))
    data = me.get("/api/crm/follow-ups/reminders/").json()
    assert (data["attention"], len(data["to_remind"]), len(data["items"])) == (9, 8, 9)
    assert str(overdue.pk) in {row["id"] for row in data["items"]}
    assert data["play_sound"] is True


# --- the sound switch: mine, and ON by default ----------------------------------------------------------------------


def test_the_sound_switch_defaults_to_on_and_is_stored_per_person(clock):
    first = sign_in(clock, "first@example.test", SALES)
    second = sign_in(clock, "second@example.test", SALES)
    assert first.get("/api/crm/preferences/").json() == {"play_sound": True}
    assert first.send("put", "/api/crm/preferences/", {"play_sound": False}).json() == {"play_sound": False}
    assert first.get("/api/crm/preferences/").json() == {"play_sound": False}
    assert first.get("/api/crm/follow-ups/reminders/").json()["play_sound"] is False
    assert second.get("/api/crm/preferences/").json() == {"play_sound": True}  # not mine to read or change
    assert (stored(first.user), stored(second.user)) == (1, 0)
    assert first.send("put", "/api/crm/preferences/", {"play_sound": True}).json() == {"play_sound": True}
    assert stored(first.user) == 1  # the same row again, not a second one


def test_the_preference_takes_only_a_true_or_false_and_nothing_else(clock):
    me = sign_in(clock, "me@example.test", SALES)
    for body in ({"play_sound": "yes"}, {"play_sound": 1}, {}, {"play_sound": True, "user": "x"}):
        assert me.send("put", "/api/crm/preferences/", body).status_code == 400
    assert stored(me.user) == 0


def test_the_preference_needs_a_crm_reader_permission_and_no_new_key_exists(clock):
    nobody = sign_in(clock, "nobody@example.test", {"crm.assign": "all"})
    assert nobody.get("/api/crm/preferences/").status_code == 403
    assert not catalog.exists("crm.sound") and not catalog.exists("crm.activities")
