"""Follow-ups (phase 4 PR C2; docs/design/crm.md §2.4, §4.1, §5.1): the derived status at its edges in Cairo time,
the assignee checks, open follow-ups moving with a reassigned prospect and ending with a lost one, complete,
reschedule and cancel with their version checks, and "My follow-ups"."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from crm.models import FollowUp, followup_status, status_filter

from .conftest import (
    LEAD,
    SALES,
    error_of,
    fresh,
    fresh_followup,
    make_followup,
    make_prospect,
    sign_in,
    staff,
)

pytestmark = pytest.mark.django_db


def _events(action: str, **filters):
    return list(AuditEvent.objects.filter(action=action, **filters).order_by("seq"))


def _tomorrow() -> str:
    return (timezone.localdate() + timedelta(days=1)).isoformat()


def _set(actor, prospect, **body):
    payload = {"kind": "call", "title": "Call back", "due_on": _tomorrow(), **body}
    return actor.send("post", f"/api/crm/prospects/{prospect.pk}/follow-ups/", payload)


# --- the derived status at its edges (Cairo time) ---------------------------------------------------------------------


def _utc(*parts) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def _open(due_on: date, due_time: time | None = None) -> FollowUp:
    return FollowUp(due_on=due_on, due_time=due_time)


DEC_8 = date(2026, 12, 8)  # Cairo is UTC+2 in December


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (_utc(2026, 12, 6, 21, 59, 59), "upcoming"),  # 23:59:59 on 6 Dec in Cairo
        (_utc(2026, 12, 7, 21, 59, 59), "upcoming"),  # 23:59:59 on 7 Dec
        (_utc(2026, 12, 7, 22, 0, 0), "due"),  # 00:00 on 8 Dec in Cairo, still 7 Dec in UTC
        (_utc(2026, 12, 8, 12, 0, 0), "due"),
        (_utc(2026, 12, 8, 21, 59, 59), "due"),  # the last second of its Cairo day
        (_utc(2026, 12, 8, 22, 0, 0), "overdue"),  # 00:00 on 9 Dec in Cairo, still 8 Dec in UTC
        (_utc(2026, 12, 10, 9, 0, 0), "overdue"),
    ],
)
def test_a_dated_follow_up_is_due_on_its_cairo_day_and_overdue_after_it(now, expected):
    assert followup_status(_open(DEC_8), now) == expected


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (_utc(2026, 12, 8, 8, 0, 0), "upcoming"),  # 10:00 Cairo: its day, but not yet 30 minutes before 15:00
        (_utc(2026, 12, 8, 12, 29, 59), "upcoming"),  # 14:29:59 Cairo
        (_utc(2026, 12, 8, 12, 30, 0), "due"),  # 14:30 Cairo: 30 minutes before
        (_utc(2026, 12, 8, 13, 0, 0), "due"),  # 15:00 Cairo: its time
        (_utc(2026, 12, 8, 13, 29, 59), "due"),  # 15:29:59 Cairo
        (_utc(2026, 12, 8, 13, 30, 0), "overdue"),  # 15:30 Cairo: 30 minutes after
    ],
)
def test_a_timed_follow_up_is_due_from_30_minutes_before_and_overdue_from_30_minutes_after(now, expected):
    assert followup_status(_open(DEC_8, time(15, 0)), now) == expected


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (_utc(2026, 12, 8, 21, 19, 59), "upcoming"),  # 23:19:59 Cairo
        (_utc(2026, 12, 8, 21, 20, 0), "due"),  # 23:20 Cairo
        (_utc(2026, 12, 8, 22, 10, 0), "due"),  # 00:10 on 9 Dec in Cairo: within the grace, across midnight
        (_utc(2026, 12, 8, 22, 20, 0), "overdue"),  # 00:20 on 9 Dec in Cairo
    ],
)
def test_the_grace_crosses_cairo_midnight(now, expected):
    assert followup_status(_open(DEC_8, time(23, 50)), now) == expected


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (_utc(2026, 7, 1, 11, 29, 59), "upcoming"),  # Cairo is UTC+3 in summer: 14:29:59
        (_utc(2026, 7, 1, 11, 30, 0), "due"),  # 14:30
        (_utc(2026, 7, 1, 12, 29, 59), "due"),
        (_utc(2026, 7, 1, 12, 30, 0), "overdue"),  # 15:30
    ],
)
def test_the_status_follows_cairo_summer_time(now, expected):
    assert followup_status(_open(date(2026, 7, 1), time(15, 0)), now) == expected


def test_done_and_cancelled_end_the_status_whatever_the_date():
    now = _utc(2026, 12, 8, 12, 0, 0)
    assert followup_status(FollowUp(due_on=date(2026, 1, 1), done_at=now), now) == "done"
    assert followup_status(FollowUp(due_on=date(2026, 1, 1), cancelled_at=now), now) == "cancelled"


def test_the_list_filter_and_the_rows_status_agree_at_every_edge(clock):
    owner = staff("filter-owner@example.test", SALES)
    prospect = make_prospect(owner)
    now = _utc(2026, 12, 8, 13, 0, 0)  # 15:00 in Cairo
    dues = [
        (date(2026, 12, 7), None),
        (date(2026, 12, 8), None),
        (date(2026, 12, 9), None),
        (date(2026, 12, 7), time(23, 59)),
        (date(2026, 12, 8), time(14, 29)),
        (date(2026, 12, 8), time(14, 30)),
        (date(2026, 12, 8), time(14, 31)),
        (date(2026, 12, 8), time(15, 0)),
        (date(2026, 12, 8), time(15, 29)),
        (date(2026, 12, 8), time(15, 30)),
        (date(2026, 12, 8), time(15, 31)),
        (date(2026, 12, 9), time(0, 0)),
    ]
    rows = [make_followup(prospect, due_on=d, due_time=t) for d, t in dues]
    make_followup(prospect, due_on=date(2026, 12, 1), done_at=now, done_by=owner)
    make_followup(prospect, due_on=date(2026, 12, 1), cancelled_at=now, cancelled_by=owner)
    everything = FollowUp.objects.all()  # guard: unscoped-ok: test
    for status in ("upcoming", "due", "overdue", "done", "cancelled"):
        filtered = set(everything.filter(status_filter(status, now)).values_list("pk", flat=True))
        computed = {row.pk for row in everything if followup_status(row, now) == status}
        assert filtered == computed, status
    # 15:00 in Cairo: dated ones by day; timed ones overdue up to 14:30, due up to 15:30, upcoming after
    expected = ["overdue", "due", "upcoming", "overdue", "overdue", "overdue", "due", "due", "due", "due", "upcoming"]
    assert [followup_status(row, now) for row in rows] == [*expected, "upcoming"]


# --- setting a follow-up ----------------------------------------------------------------------------------------------


@pytest.fixture
def sales(clock):
    return sign_in(clock, "sales@example.test", SALES)


def test_a_follow_up_goes_to_the_prospects_assignee_by_default_and_is_recorded_by_id(sales):
    prospect = make_prospect(sales.user)
    response = _set(sales, prospect, kind="whatsapp", title="Send the price list", due_time="10:30")
    assert response.status_code == 201, response.content
    data = response.json()
    assert (data["assignee"], data["status"], data["due_time"]) == (str(sales.user.pk), "upcoming", "10:30:00")
    assert data["prospect_name"] == prospect.name
    assert not {"phone", "whatsapp", "email", "contacts"} & set(data) - {"kind"}
    (event,) = _events("crm.followup_set")
    assert event.target_id == str(prospect.pk)
    assert event.details == {"followup_id": data["id"], "assignee_id": str(sales.user.pk), "kind": "whatsapp"}
    assert fresh(prospect).version == 1  # an append: the prospect is not edited


def test_setting_validates_its_input(sales):
    prospect = make_prospect(sales.user)
    yesterday = (timezone.localdate() - timedelta(days=1)).isoformat()
    now = timezone.localtime()
    cases = [
        ({"title": ""}, "title"),
        ({"title": "   "}, "title"),
        ({"title": "x" * 201}, "title"),
        ({"kind": "email"}, "kind"),
        ({"due_on": yesterday}, "due_on"),
        ({"due_on": "not a date"}, "due_on"),
        ({"due_time": "25:00"}, "due_time"),
        ({"status": "done"}, "status"),
        ({"done_at": now.isoformat()}, "done_at"),
    ]
    if now.hour >= 1:  # a time already past today (not testable in the first minutes of a Cairo day)
        cases.append(({"due_on": now.date().isoformat(), "due_time": "00:00"}, "due_time"))
    for body, field in cases:
        response = _set(sales, prospect, **body)
        assert response.status_code == 400, (body, response.content)
        assert field in response.json()["fields"], (body, response.json())
    assert FollowUp.objects.count() == 0  # guard: unscoped-ok: test
    assert _set(sales, prospect, due_on=timezone.localdate().isoformat()).status_code == 201  # today, any time


def test_a_lost_prospect_takes_no_new_follow_up(sales):
    prospect = make_prospect(sales.user)
    sales.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"reason": "price", "version": 1})
    response = _set(sales, prospect)
    assert (response.status_code, error_of(response)) == (409, "prospect_lost")


# --- the assignee must be able to see the prospect (§2.4, §4.1) -------------------------------------------------------

DIRECT, WITH_ACTIVITY = "direct", "with-activity"


def _set_for(actor, prospect, assignee, path=DIRECT):
    target = str(assignee.pk) if assignee is not None else None
    if path == DIRECT:
        return _set(actor, prospect, assignee=target)
    body = {
        "kind": "call",
        "outcome": "answered",
        "next_follow_up": {"kind": "call", "title": "Again", "due_on": _tomorrow(), "assignee": target},
    }
    return actor.send("post", f"/api/crm/prospects/{prospect.pk}/activities/", body)


@pytest.mark.parametrize("path", [DIRECT, WITH_ACTIVITY])
def test_check_1_someone_else_than_the_prospects_assignee_needs_crm_assign(clock, path):
    actor = sign_in(clock, "manager@example.test", {"crm.view": "all", "crm.manage": "all"})
    seller = staff("seller@example.test", SALES)
    colleague = staff("colleague@example.test", {"crm.view": "all"})
    prospect = make_prospect(seller)
    response = _set_for(actor, prospect, colleague, path)
    assert (response.status_code, error_of(response)) == (403, "permission_denied")
    assert _set_for(actor, prospect, seller, path).status_code == 201  # the prospect's assignee: no check
    assert FollowUp.objects.filter(assignee=colleague).count() == 0  # guard: unscoped-ok: test
    assert _events("crm.followup_set" if path == DIRECT else "crm.activity_logged", outcome="refused")[0].details == {
        "refusal": "permission_denied"
    }


def test_check_1_an_unassigned_prospects_follow_up_defaults_to_the_actor_and_needs_crm_assign(clock):
    actor = sign_in(clock, "manager@example.test", {"crm.view": "all", "crm.manage": "all"})
    prospect = make_prospect(actor.user, assignee=None)
    response = _set(actor, prospect)
    assert (response.status_code, error_of(response)) == (403, "permission_denied")
    lead = sign_in(clock, "lead@example.test", LEAD)
    data = _set(lead, prospect).json()
    assert data["assignee"] == str(lead.user.pk)


@pytest.mark.parametrize("path", [DIRECT, WITH_ACTIVITY])
def test_check_2_the_assignee_must_hold_crm_view_at_all_to_see_someone_elses_prospect(clock, path):
    lead = sign_in(clock, "lead@example.test", LEAD)
    seller = staff("seller@example.test", SALES)
    prospect = make_prospect(seller)
    blind = [
        staff("own-only@example.test", SALES),  # sees only their own prospects: not this one
        staff("manage-only@example.test", {"crm.manage": "all"}),
        staff("no-crm@example.test", {"clients.view": "all"}),
        staff("gone@example.test", {"crm.view": "all"}, is_active=False),
    ]
    for assignee in blind:
        response = _set_for(lead, prospect, assignee, path)
        assert (response.status_code, error_of(response)) == (400, "assignee_cannot_see"), assignee.email
    unknown = _set(lead, prospect, assignee="00000000-0000-4000-8000-000000000001")
    assert (unknown.status_code, error_of(unknown)) == (400, "assignee_cannot_see")
    assert FollowUp.objects.count() == 0  # guard: unscoped-ok: test
    viewer = staff("viewer@example.test", {"crm.view": "all"})
    response = _set_for(lead, prospect, viewer, path)
    assert response.status_code == 201, response.content


def test_check_3_an_own_actor_may_name_a_colleague_who_sees_everything(clock):
    """Rule 3 compares the 'own'-scoped CRM permissions of the assignee with the actor's on this prospect. Check 2
    already requires crm.view at 'all', so only crm.manage can be 'own' on the assignee, and the actor holds
    crm.manage covering the prospect to set a follow-up at all: the rule is applied and holds."""
    actor = sign_in(clock, "own-assigner@example.test", {**SALES, "crm.assign": "all"})
    colleague = staff("colleague@example.test", {"crm.view": "all", "crm.manage": "own"})
    prospect = make_prospect(actor.user)
    response = _set(actor, prospect, assignee=str(colleague.pk))
    assert response.status_code == 201, response.content
    others = make_prospect(colleague)
    assert _set(actor, others, assignee=str(colleague.pk)).status_code == 404  # not the actor's to see


# --- reassignment moves open follow-ups; lost cancels them ------------------------------------------------------------


@pytest.fixture
def board(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    a = staff("seller-a@example.test", SALES)
    b = staff("seller-b@example.test", SALES)
    watcher = staff("watcher@example.test", {"crm.view": "all", "crm.manage": "all"})
    prospect = make_prospect(a)
    open_1 = make_followup(prospect)
    open_2 = make_followup(prospect, due_time=time(9, 0))
    done = make_followup(prospect, done_at=timezone.now(), done_by=a)
    third = make_followup(prospect, assignee=watcher)  # someone else's: stays theirs
    return lead, a, b, prospect, (open_1, open_2, done, third)


@pytest.mark.parametrize("bulk", [False, True])
def test_reassigning_moves_the_open_follow_ups_of_the_previous_assignee(board, bulk):
    lead, a, b, prospect, (open_1, open_2, done, third) = board
    if bulk:
        body = {"assignee": str(b.pk), "items": [{"id": str(prospect.pk), "version": 1}]}
        response = lead.send("post", "/api/crm/prospects/assign/", body)
    else:
        body = {"assignee": str(b.pk), "version": 1}
        response = lead.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", body)
    assert response.status_code == 200, response.content
    assert [fresh_followup(f).assignee_id for f in (open_1, open_2, done, third)] == [
        b.pk,
        b.pk,
        a.pk,
        third.assignee_id,
    ]
    assert [fresh_followup(f).version for f in (open_1, open_2, done, third)] == [2, 2, 1, 1]
    (event,) = _events("crm.prospect_assigned")
    assert event.details["followups_moved"] == 2
    assert event.details["bulk"] is bulk


def test_unassigning_moves_nothing(board):
    lead, a, _b, prospect, (open_1, *_rest) = board
    lead.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", {"assignee": None, "version": 1})
    assert fresh_followup(open_1).assignee_id == a.pk
    assert _events("crm.prospect_assigned")[0].details["followups_moved"] == 0


def test_a_refused_reassignment_moves_nothing(board):
    lead, a, _b, prospect, (open_1, *_rest) = board
    blind = staff("blind@example.test", {"clients.view": "all"})
    response = lead.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", {"assignee": str(blind.pk), "version": 1})
    assert response.status_code == 400
    stale = lead.send(
        "post", f"/api/crm/prospects/{prospect.pk}/assign/", {"assignee": str(lead.user.pk), "version": 5}
    )
    assert stale.status_code == 409
    assert fresh_followup(open_1).assignee_id == a.pk
    assert fresh_followup(open_1).version == 1


def test_marking_lost_cancels_the_open_follow_ups_and_reopening_does_not_bring_them_back(board):
    lead, _a, _b, prospect, (open_1, open_2, done, third) = board
    lead.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"reason": "price", "version": 1})
    for followup in (open_1, open_2, third):
        row = fresh_followup(followup)
        assert (row.cancelled_by_id, row.version) == (lead.user.pk, 2)
        assert row.cancelled_at is not None
    assert fresh_followup(done).cancelled_at is None
    events = _events("crm.followup_cancelled")
    assert sorted(e.details["followup_id"] for e in events) == sorted(str(f.pk) for f in (open_1, open_2, third))
    assert {e.details["automatic"] for e in events} == {True}
    lead.send("post", f"/api/crm/prospects/{prospect.pk}/reopen/", {"version": 2})
    assert fresh_followup(open_1).cancelled_at is not None


# --- complete, reschedule, cancel -------------------------------------------------------------------------------------


def _act(actor, followup, action: str, **body):
    return actor.send("post", f"/api/crm/follow-ups/{followup.pk}/{action}/", body)


def test_complete_records_who_and_when(sales):
    followup = make_followup(make_prospect(sales.user))
    response = _act(sales, followup, "complete", version=1)
    assert response.status_code == 200, response.content
    data = response.json()
    assert (data["status"], data["done_by"], data["version"]) == ("done", str(sales.user.pk), 2)
    assert data["done_at"]
    (event,) = _events("crm.followup_done")
    assert event.details == {"followup_id": str(followup.pk), "activity_id": None}


def test_cancel_records_who_and_when(sales):
    followup = make_followup(make_prospect(sales.user))
    data = _act(sales, followup, "cancel", version=1).json()
    assert (data["status"], data["cancelled_by"], data["version"]) == ("cancelled", str(sales.user.pk), 2)
    (event,) = _events("crm.followup_cancelled")
    assert event.details == {"followup_id": str(followup.pk), "automatic": False}


def test_reschedule_changes_the_due_date_and_time(sales):
    followup = make_followup(make_prospect(sales.user), due_time=time(9, 0))
    later = (timezone.localdate() + timedelta(days=3)).isoformat()
    data = _act(sales, followup, "reschedule", due_on=later, due_time=None, version=1).json()
    assert (data["due_on"], data["due_time"], data["version"]) == (later, None, 2)
    (event,) = _events("crm.followup_rescheduled")
    assert event.details == {"followup_id": str(followup.pk), "timed": False}
    same = _act(sales, followup, "reschedule", due_on=later, version=2).json()
    assert same["version"] == 2  # nothing changed: no new version, no event
    assert len(_events("crm.followup_rescheduled")) == 1
    past = (timezone.localdate() - timedelta(days=1)).isoformat()
    assert _act(sales, followup, "reschedule", due_on=past, version=2).status_code == 400
    assert _act(sales, followup, "reschedule", version=2).status_code == 400  # due_on required


@pytest.mark.parametrize(
    ("action", "body"),
    [("complete", {}), ("cancel", {}), ("reschedule", {"due_on": "2099-01-01"})],
)
def test_every_follow_up_write_needs_the_follow_ups_current_version(sales, action, body):
    followup = make_followup(make_prospect(sales.user))
    missing = _act(sales, followup, action, **body)
    assert (missing.status_code, error_of(missing)) == (428, "version_required")
    stale = _act(sales, followup, action, **body, version=3)
    assert (stale.status_code, error_of(stale)) == (409, "stale_version")
    assert stale.json()["version"] == 1
    assert stale.json()["current"]["status"] == "upcoming"
    row = fresh_followup(followup)
    assert (row.version, row.done_at, row.cancelled_at, row.due_on) == (1, None, None, followup.due_on)
    refused = {
        "complete": "crm.followup_done",
        "cancel": "crm.followup_cancelled",
        "reschedule": "crm.followup_rescheduled",
    }[action]
    assert _events(refused, outcome="refused")[0].details == {"refusal": "stale_version"}


@pytest.mark.parametrize(
    ("action", "body"),
    [("complete", {}), ("cancel", {}), ("reschedule", {"due_on": "2099-01-01"})],
)
def test_a_done_or_cancelled_follow_up_is_closed(sales, action, body):
    prospect = make_prospect(sales.user)
    for closed in (
        make_followup(prospect, done_at=timezone.now(), done_by=sales.user),
        make_followup(prospect, cancelled_at=timezone.now(), cancelled_by=sales.user),
    ):
        response = _act(sales, closed, action, **body, version=1)
        assert (response.status_code, error_of(response)) == (409, "followup_closed")


def test_a_viewer_reads_follow_ups_but_writes_none(clock):
    owner = staff("owner-of-it@example.test", SALES)
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "all"})
    prospect = make_prospect(owner)
    followup = make_followup(prospect)
    assert viewer.get(f"/api/crm/prospects/{prospect.pk}/follow-ups/").status_code == 200
    assert _set(viewer, prospect).status_code == 403
    for action in ("complete", "cancel"):
        assert _act(viewer, followup, action, version=1).status_code == 403
    assert fresh_followup(followup).is_open


def test_an_own_actor_cannot_see_a_follow_up_assigned_to_it_on_someone_elses_prospect(clock):
    """A follow-up assigned to me on a colleague's prospect, while I see only my own: I cannot see it at all."""
    me = sign_in(clock, "me@example.test", SALES)
    colleague = staff("colleague@example.test", SALES)
    prospect = make_prospect(colleague)
    followup = make_followup(prospect, assignee=me.user)  # as a role change could leave it
    assert me.get("/api/crm/follow-ups/").json()["results"] == []
    assert _act(me, followup, "complete", version=1).status_code == 404


# --- the prospect's follow-ups and "My follow-ups" --------------------------------------------------------------------


def test_the_prospects_follow_ups_list_the_open_ones_first(sales):
    prospect = make_prospect(sales.user)
    later = make_followup(prospect, due_on=timezone.localdate() + timedelta(days=5))
    sooner = make_followup(prospect, due_on=timezone.localdate() + timedelta(days=1))
    done = make_followup(prospect, done_at=timezone.now(), done_by=sales.user)
    rows = sales.get(f"/api/crm/prospects/{prospect.pk}/follow-ups/").json()["results"]
    assert [row["id"] for row in rows] == [str(sooner.pk), str(later.pk), str(done.pk)]


def test_my_follow_ups_lists_mine_on_prospects_i_see_and_filters_by_status(clock, sales):
    colleague = staff("colleague@example.test", SALES)
    mine = make_prospect(sales.user)
    theirs = make_prospect(colleague)
    today = timezone.localdate()
    overdue = make_followup(mine, due_on=today - timedelta(days=2))
    due = make_followup(mine, due_on=today)
    upcoming = make_followup(mine, due_on=today + timedelta(days=2))
    done = make_followup(mine, due_on=today, done_at=timezone.now(), done_by=sales.user)
    cancelled = make_followup(mine, due_on=today, cancelled_at=timezone.now(), cancelled_by=sales.user)
    make_followup(mine, assignee=colleague)  # on my prospect, but not mine to do
    make_followup(theirs)  # neither
    make_followup(theirs, assignee=sales.user)  # mine, on a prospect I do not see: hidden

    def ids(query: str = "") -> list[str]:
        response = sales.get(f"/api/crm/follow-ups/{query}")
        assert response.status_code == 200, response.content
        return [row["id"] for row in response.json()["results"]]

    assert ids() == [str(overdue.pk), str(due.pk), str(upcoming.pk)]
    assert ids("?status=overdue") == [str(overdue.pk)]
    assert ids("?status=due") == [str(due.pk)]
    assert ids("?status=upcoming") == [str(upcoming.pk)]
    assert ids("?status=done") == [str(done.pk)]
    assert ids("?status=cancelled") == [str(cancelled.pk)]
    assert sales.get("/api/crm/follow-ups/?status=late").status_code == 400
    statuses = {row["id"]: row["status"] for row in sales.get("/api/crm/follow-ups/").json()["results"]}
    assert statuses == {str(overdue.pk): "overdue", str(due.pk): "due", str(upcoming.pk): "upcoming"}


def test_my_follow_ups_assignee_filter_is_for_scope_all_only(clock, sales):
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(sales.user)
    theirs = make_followup(prospect)
    own_lead = make_followup(prospect, assignee=lead.user)
    for query in ("?assignee=anyone", f"?assignee={lead.user.pk}"):
        assert sales.get(f"/api/crm/follow-ups/{query}").status_code == 400
    assert [r["id"] for r in lead.get("/api/crm/follow-ups/").json()["results"]] == [str(own_lead.pk)]
    everyone = {r["id"] for r in lead.get("/api/crm/follow-ups/?assignee=anyone").json()["results"]}
    assert everyone == {str(theirs.pk), str(own_lead.pk)}
    person = lead.get(f"/api/crm/follow-ups/?assignee={sales.user.pk}").json()["results"]
    assert [r["id"] for r in person] == [str(theirs.pk)]
    assert lead.get("/api/crm/follow-ups/?assignee=someone").status_code == 400


def test_my_follow_ups_pages_hold_at_most_50(sales):
    prospect = make_prospect(sales.user)
    for _ in range(53):
        make_followup(prospect)
    page = sales.get("/api/crm/follow-ups/?page_size=100").json()
    assert (page["count"], len(page["results"])) == (53, 50)
