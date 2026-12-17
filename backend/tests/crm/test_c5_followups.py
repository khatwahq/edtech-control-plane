"""My follow-ups and in-app reminders (phase 4 PR C5; docs/design/crm.md §5.1-§5.3, §6): the tabs and the 7-day strip
at Cairo-day edges, their counts on the caller's scope only, the sidebar's reminders poll, and the once-only
``reminded`` mark (one conditional UPDATE: the first caller shows the toast, every later one does not; someone else's
follow-up is 404; never audited). The daily digest email is not built here (CQ7)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from audit.models import AuditEvent
from crm import services
from crm.models import FollowUp, followup_status, status_filter, strip_days, tab_filter
from crm.views import followup_counts
from tests.accounts.conftest import login, new_client

from .conftest import LEAD, SALES, fresh_followup, make_followup, make_prospect, sign_in, staff

pytestmark = pytest.mark.django_db


def _utc(*parts) -> datetime:
    return datetime(*parts, tzinfo=UTC)


@pytest.fixture
def sales(clock):
    return sign_in(clock, "sales@example.test", SALES)


def _all_rows():
    return FollowUp.objects.all()  # guard: unscoped-ok: test


# --- the tabs and the strip at Cairo-day edges ------------------------------------------------------------------------

DEC_8 = date(2026, 12, 8)  # Cairo is UTC+2 in December


def _edge_rows(owner):
    prospect = make_prospect(owner)
    dues = {
        "dated_yesterday": (DEC_8 - timedelta(days=1), None),
        "timed_yesterday_late": (DEC_8 - timedelta(days=1), time(23, 50)),
        "dated_today": (DEC_8, None),
        "timed_today_morning": (DEC_8, time(8, 0)),
        "timed_today_evening": (DEC_8, time(20, 0)),
        "dated_tomorrow": (DEC_8 + timedelta(days=1), None),
        "timed_tomorrow_00_10": (DEC_8 + timedelta(days=1), time(0, 10)),
        "dated_day_6": (DEC_8 + timedelta(days=6), None),
        "dated_day_7": (DEC_8 + timedelta(days=7), None),
    }
    rows = {name: make_followup(prospect, due_on=d, due_time=t) for name, (d, t) in dues.items()}
    rows["done"] = make_followup(prospect, due_on=DEC_8, done_at=_utc(2026, 12, 8, 9), done_by=owner)
    rows["cancelled"] = make_followup(prospect, due_on=DEC_8, cancelled_at=_utc(2026, 12, 8, 9), cancelled_by=owner)
    return rows


def _tab_of(rows, now) -> dict[str, str]:
    found = {}
    for tab in ("overdue", "today", "upcoming", "done"):
        for pk in _all_rows().filter(tab_filter(tab, now)).values_list("pk", flat=True):
            assert pk not in found, "a follow-up is in two tabs"
            found[pk] = tab
    return {name: found.get(row.pk, "-") for name, row in rows.items()}


def test_the_open_tabs_split_the_open_follow_ups_by_the_cairo_day_just_after_midnight():
    owner = staff("edge-owner@example.test", SALES)
    rows = _edge_rows(owner)
    now = _utc(2026, 12, 7, 22, 5)  # 00:05 on 8 Dec in Cairo
    assert _tab_of(rows, now) == {
        "dated_yesterday": "overdue",
        "timed_yesterday_late": "today",  # 23:50 yesterday: still in its 30-minute grace, not overdue yet
        "dated_today": "today",
        "timed_today_morning": "today",
        "timed_today_evening": "today",
        "dated_tomorrow": "upcoming",
        "timed_tomorrow_00_10": "upcoming",
        "dated_day_6": "upcoming",
        "dated_day_7": "upcoming",
        "done": "done",
        "cancelled": "-",
    }
    assert followup_status(rows["timed_yesterday_late"], now) == "due"


def test_the_tabs_just_before_cairo_midnight():
    owner = staff("edge-owner@example.test", SALES)
    rows = _edge_rows(owner)
    now = _utc(2026, 12, 8, 21, 50)  # 23:50 on 8 Dec in Cairo
    tabs = _tab_of(rows, now)
    assert tabs["timed_yesterday_late"] == "overdue"
    assert tabs["timed_today_morning"] == tabs["timed_today_evening"] == "overdue"
    assert tabs["dated_today"] == "today"  # a dated one is overdue only from the next Cairo day
    assert tabs["timed_tomorrow_00_10"] == "upcoming"  # tomorrow's, though already "due" by its status
    assert followup_status(rows["timed_tomorrow_00_10"], now) == "due"
    # ten minutes later it is midnight, 9 Dec in Cairo: the day has moved
    later = _tab_of(rows, _utc(2026, 12, 8, 22, 0))
    assert (later["dated_today"], later["dated_tomorrow"]) == ("overdue", "today")


def test_the_strip_is_seven_cairo_days_from_today_with_open_follow_ups_only():
    owner = staff("edge-owner@example.test", SALES)
    _edge_rows(owner)
    # 23:30 UTC on 7 Dec is already 8 Dec in Cairo: the strip starts on the Cairo day, not the UTC one
    now = _utc(2026, 12, 7, 22, 30)
    assert strip_days(now) == [DEC_8 + timedelta(days=n) for n in range(7)]
    counts = followup_counts(_all_rows(), now)
    days = counts["days"]
    assert [d["date"] for d in days] == [(DEC_8 + timedelta(days=n)).isoformat() for n in range(7)]
    assert [d["today"] for d in days] == [True, False, False, False, False, False, False]
    # 8 Dec: dated, morning and evening (done and cancelled not counted); 9 Dec: two; 14 Dec: one; 15 Dec is day 8
    assert [d["count"] for d in days] == [3, 2, 0, 0, 0, 0, 1]
    # at 00:30 yesterday's 23:50 is past its grace: overdue with yesterday's dated one
    assert counts["tabs"] == {"overdue": 2, "today": 3, "upcoming": 4, "done": 1}
    # 21:59 UTC on 7 Dec is still 7 Dec in Cairo: the strip starts a day earlier
    before = followup_counts(_all_rows(), _utc(2026, 12, 7, 21, 59))["days"]
    assert before[0] == {"date": "2026-12-07", "count": 2, "today": True}
    assert before[1]["count"] == 3


# --- the counts and the list through the API, on the caller's scope ---------------------------------------------------


def test_the_counts_are_mine_on_prospects_i_see_and_the_tabs_list_them(clock, sales):
    colleague = staff("colleague@example.test", SALES)
    mine = make_prospect(sales.user)
    theirs = make_prospect(colleague)
    today = timezone.localdate()
    overdue = make_followup(mine, due_on=today - timedelta(days=2))
    due = make_followup(mine, due_on=today)
    upcoming = make_followup(mine, due_on=today + timedelta(days=2))
    done = make_followup(mine, due_on=today, done_at=timezone.now(), done_by=sales.user)
    make_followup(mine, due_on=today, cancelled_at=timezone.now(), cancelled_by=sales.user)
    make_followup(mine, assignee=colleague, due_on=today)  # on my prospect, not mine to do
    make_followup(theirs, due_on=today - timedelta(days=1))  # neither
    make_followup(theirs, assignee=sales.user, due_on=today)  # mine, on a prospect I do not see: never counted

    response = sales.get("/api/crm/follow-ups/counts/")
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "no-store"
    data = response.json()
    assert data["tabs"] == {"overdue": 1, "today": 1, "upcoming": 1, "done": 1}
    assert [d["count"] for d in data["days"]] == [1, 0, 1, 0, 0, 0, 0]
    assert data["days"][0] == {"date": today.isoformat(), "count": 1, "today": True}

    def ids(query: str) -> list[str]:
        result = sales.get(f"/api/crm/follow-ups/{query}")
        assert result.status_code == 200, result.content
        return [row["id"] for row in result.json()["results"]]

    assert ids("?tab=overdue") == [str(overdue.pk)]
    assert ids("?tab=today") == [str(due.pk)]
    assert ids("?tab=upcoming") == [str(upcoming.pk)]
    assert ids("?tab=done") == [str(done.pk)]
    assert ids(f"?day={(today + timedelta(days=2)).isoformat()}") == [str(upcoming.pk)]
    assert ids(f"?day={today.isoformat()}") == [str(due.pk)]  # open ones only
    assert sales.get("/api/crm/follow-ups/?tab=late").status_code == 400
    assert sales.get("/api/crm/follow-ups/?day=tomorrow").status_code == 400


def test_the_counts_take_the_assignee_filter_at_scope_all_only(clock, sales):
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(sales.user)
    today = timezone.localdate()
    make_followup(prospect, due_on=today - timedelta(days=1))  # the seller's, overdue
    make_followup(prospect, assignee=lead.user, due_on=today)  # the lead's own, today
    for query in ("?assignee=anyone", f"?assignee={lead.user.pk}"):
        refused = sales.get(f"/api/crm/follow-ups/counts/{query}")
        assert refused.status_code == 400
        assert "assignee" in refused.json()["fields"]
    assert lead.get("/api/crm/follow-ups/counts/").json()["tabs"] == {
        "overdue": 0, "today": 1, "upcoming": 0, "done": 0
    }  # fmt: skip
    assert lead.get("/api/crm/follow-ups/counts/?assignee=anyone").json()["tabs"] == {
        "overdue": 1, "today": 1, "upcoming": 0, "done": 0
    }  # fmt: skip
    person = lead.get(f"/api/crm/follow-ups/counts/?assignee={sales.user.pk}").json()["tabs"]
    assert (person["overdue"], person["today"]) == (1, 0)
    assert lead.get("/api/crm/follow-ups/counts/?assignee=someone").status_code == 400


def test_counts_and_reminders_need_a_crm_reader_permission(clock):
    outsider = sign_in(clock, "outsider@example.test", {"clients.view": "all"})
    for path in ("/api/crm/follow-ups/counts/", "/api/crm/follow-ups/reminders/"):
        assert outsider.get(path).status_code == 403


# --- the sidebar's reminders poll -------------------------------------------------------------------------------------


def test_reminders_count_my_due_and_overdue_and_list_my_due_ones_not_yet_reminded(clock, sales):
    colleague = staff("colleague@example.test", SALES)
    mine = make_prospect(sales.user)
    today = timezone.localdate()
    overdue = make_followup(mine, due_on=today - timedelta(days=1))
    due = make_followup(mine, due_on=today, title="Send the timetable")
    make_followup(mine, due_on=today, reminded_at=timezone.now())  # due, already reminded: counted, not listed
    make_followup(mine, due_on=today + timedelta(days=1))  # upcoming: neither
    make_followup(mine, due_on=today, done_at=timezone.now(), done_by=sales.user)  # done: neither
    make_followup(mine, assignee=colleague, due_on=today)  # not mine
    make_followup(make_prospect(colleague), assignee=sales.user, due_on=today)  # a prospect I do not see

    data = sales.get("/api/crm/follow-ups/reminders/").json()
    assert data["attention"] == 3
    assert [(row["id"], row["title"], row["prospect"]) for row in data["to_remind"]] == [
        (str(due.pk), "Send the timetable", str(mine.pk))
    ]
    assert str(overdue.pk) not in {row["id"] for row in data["to_remind"]}  # it became overdue unseen: badge only
    assert set(data["to_remind"][0]) >= {"prospect_name", "due_on", "due_time", "status"}


def test_reminders_list_all_the_due_ones_not_only_the_first_five(sales):
    prospect = make_prospect(sales.user)
    for _ in range(7):
        make_followup(prospect, due_on=timezone.localdate())
    data = sales.get("/api/crm/follow-ups/reminders/").json()
    assert (data["attention"], len(data["to_remind"])) == (7, 7)


# --- the reminded mark: once, across tabs and devices -----------------------------------------------------------------


def _remind(actor, followup):
    return actor.send("post", f"/api/crm/follow-ups/{followup.pk}/reminded/")


def test_only_the_first_of_two_devices_gets_show_and_nothing_is_audited_or_versioned(clock, sales):
    followup = make_followup(make_prospect(sales.user), due_on=timezone.localdate())
    other_device = new_client()
    login(other_device, sales.user, sales.secret, clock)
    first = _remind(sales, followup)
    assert first.status_code == 200, first.content
    assert first.json() == {"show": True}
    assert first["Cache-Control"] == "no-store"
    second = other_device.post(f"/api/crm/follow-ups/{followup.pk}/reminded/", {}, content_type="application/json")
    assert (second.status_code, second.json()) == (200, {"show": False})
    assert _remind(sales, followup).json() == {"show": False}  # a retry in the same tab too
    row = fresh_followup(followup)
    assert row.reminded_at is not None
    assert row.version == 1  # not a person's edit
    assert not AuditEvent.objects.filter(action__startswith="crm.followup").exists()
    assert sales.get("/api/crm/follow-ups/reminders/").json()["to_remind"] == []


def test_two_concurrent_marks_show_once(sales):
    """The check-and-set is the UPDATE itself: whichever of two marks of the same row runs first wins."""
    followup = make_followup(make_prospect(sales.user), due_on=timezone.localdate())
    assert [services.mark_reminded(sales.user, followup) for _ in range(2)] == [True, False]


def test_the_mark_refuses_someone_elses_follow_up_with_404(clock, sales):
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(sales.user)
    today = timezone.localdate()
    theirs = make_followup(prospect, assignee=lead.user, due_on=today)  # on my prospect, the lead's to do
    assert _remind(sales, theirs).status_code == 404
    mine = make_followup(prospect, due_on=today)
    assert _remind(lead, mine).status_code == 404  # the lead sees it (scope all) but it is not theirs
    hidden = make_followup(make_prospect(lead.user), assignee=sales.user, due_on=today)  # mine, prospect unseen
    assert _remind(sales, hidden).status_code == 404
    missing = sales.send("post", "/api/crm/follow-ups/00000000-0000-0000-0000-000000000000/reminded/")
    assert missing.status_code == 404
    for row in (theirs, mine, hidden):
        assert fresh_followup(row).reminded_at is None


def test_the_mark_needs_a_crm_reader_permission(clock):
    outsider = sign_in(clock, "outsider@example.test", {"clients.view": "all"})
    followup = make_followup(make_prospect(outsider.user, assignee=outsider.user), due_on=timezone.localdate())
    assert _remind(outsider, followup).status_code == 403


def test_a_follow_up_not_due_or_closed_is_not_marked(sales):
    prospect = make_prospect(sales.user)
    today = timezone.localdate()
    later = make_followup(prospect, due_on=today + timedelta(days=1))
    done = make_followup(prospect, due_on=today, done_at=timezone.now(), done_by=sales.user)
    cancelled = make_followup(prospect, due_on=today, cancelled_at=timezone.now(), cancelled_by=sales.user)
    for row in (later, done, cancelled):
        assert _remind(sales, row).json() == {"show": False}
        assert fresh_followup(row).reminded_at is None
    overdue = make_followup(prospect, due_on=today - timedelta(days=1))
    assert _remind(sales, overdue).json() == {"show": True}  # due or overdue, never shown: once


def test_a_viewer_is_reminded_of_their_own(clock):
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "own"})
    followup = make_followup(make_prospect(viewer.user), due_on=timezone.localdate())
    assert _remind(viewer, followup).json() == {"show": True}


def test_a_reschedule_or_a_move_to_another_assignee_reminds_again(clock, sales):
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(sales.user)
    followup = make_followup(prospect, due_on=timezone.localdate(), reminded_at=timezone.now())
    later = (timezone.localdate() + timedelta(days=1)).isoformat()
    response = sales.send("post", f"/api/crm/follow-ups/{followup.pk}/reschedule/", {"due_on": later, "version": 1})
    assert response.status_code == 200, response.content
    assert fresh_followup(followup).reminded_at is None
    FollowUp.objects.filter(pk=followup.pk).update(reminded_at=timezone.now())  # guard: unscoped-ok: test
    other = staff("other@example.test", SALES)
    response = lead.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", {"assignee": str(other.pk), "version": 1})
    assert response.status_code == 200, response.content
    row = fresh_followup(followup)
    assert (row.assignee_id, row.reminded_at) == (other.pk, None)


def test_the_status_filter_used_by_the_mark_matches_the_rows_status():
    owner = staff("mark-owner@example.test", SALES)
    prospect = make_prospect(owner)
    now = _utc(2026, 12, 8, 13, 0)  # 15:00 in Cairo
    rows = [
        make_followup(prospect, due_on=DEC_8, due_time=time(15, 29)),  # due
        make_followup(prospect, due_on=DEC_8, due_time=time(15, 31)),  # upcoming
        make_followup(prospect, due_on=DEC_8, due_time=time(14, 30)),  # overdue
    ]
    marked = [services.mark_reminded(owner, row, now) for row in rows]
    assert marked == [True, False, True]
    assert [followup_status(row, now) for row in rows] == ["due", "upcoming", "overdue"]
    assert _all_rows().filter(status_filter("due", now), reminded_at__isnull=False).count() == 1


# --- the migration on existing rows -----------------------------------------------------------------------------------

BEFORE = [("crm", "0004_activity_append_only")]
AFTER = [("crm", "0005_followup_reminded_at")]


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    executor.loader.build_graph()
    return executor.loader.project_state(targets).apps


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_migration_adds_reminded_at_empty_on_existing_follow_ups_and_unapplies():
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    try:
        old = _migrate(BEFORE)
        old_followup = old.get_model("crm", "FollowUp")
        assert "reminded_at" not in {field.name for field in old_followup._meta.get_fields()}
        owner = staff("migration-owner@example.test")
        prospects = old.get_model("crm", "Prospect").objects
        prospect = prospects.create(name="Prospect M", stage_id="new", created_by_id=owner.pk)
        existing = old_followup.objects.create(
            prospect=prospect, assignee_id=owner.pk, created_by_id=owner.pk, kind="call", title="Call back",
            due_on=timezone.localdate(),
        )  # fmt: skip
        new = _migrate(AFTER)
        row = new.get_model("crm", "FollowUp").objects.get(pk=existing.pk)
        assert row.reminded_at is None  # not reminded yet: its toast shows once at the next poll
        assert (row.title, row.version) == ("Call back", 1)
        back = _migrate(BEFORE)
        assert back.get_model("crm", "FollowUp").objects.filter(pk=existing.pk).exists()
    finally:
        _migrate(latest)
