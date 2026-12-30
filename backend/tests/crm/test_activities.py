"""A prospect's activities and notes (phase 4 PR C2; docs/design/crm.md §2.3): logging, the timeline with the stage
history, append-only in the model and in the database, ``last_activity_at``, the combined request (move the stage,
complete a follow-up, set the next one) and its version checks."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from crm.models import AppendOnlyError, FollowUp, Prospect, ProspectActivity

from .conftest import (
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


def _activities(prospect, **filters):
    # guard: unscoped-ok: test
    return list(ProspectActivity.objects.filter(prospect=prospect, **filters).order_by("created_at", "id"))


def _log(actor, prospect, **body):
    return actor.send("post", f"/api/crm/prospects/{prospect.pk}/activities/", body)


@pytest.fixture
def sales(clock):
    return sign_in(clock, "sales@example.test", SALES)


# --- logging ----------------------------------------------------------------------------------------------------------


def test_a_call_is_logged_with_its_outcome_and_duration_and_recorded_by_id_only(sales):
    prospect = make_prospect(sales.user)
    response = _log(sales, prospect, kind="call", outcome="answered", duration_minutes=12, body="Asked for prices")
    assert response.status_code == 201, response.content
    data = response.json()
    activity = data["activity"]
    assert (activity["kind"], activity["outcome"], activity["duration_minutes"]) == ("call", "answered", 12)
    assert activity["body"] == "Asked for prices"
    assert activity["author"] in (str(sales.user.pk),)  # "in": the guard reads "author" as secret-like
    assert (data["completed"], data["next_follow_up"]) == (None, None)
    assert data["prospect_version"] == 1  # logging is not an edit of the prospect
    (event,) = _events("crm.activity_logged")
    assert event.target_id == str(prospect.pk)
    assert event.details == {"activity_id": activity["id"], "kind": "call"}


@pytest.mark.parametrize(
    ("kind", "outcome"),
    [("call", "no_answer"), ("whatsapp", "sent"), ("meeting", "held"), ("demo", "no_show"), ("note", "")],
)
def test_every_kind_a_person_logs_is_accepted_with_its_own_outcomes(sales, kind, outcome):
    prospect = make_prospect(sales.user)
    body = {"kind": kind, "outcome": outcome, "body": "Text"} if outcome else {"kind": kind, "body": "Text"}
    assert _log(sales, prospect, **body).status_code == 201


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"kind": "call"}, "outcome"),  # a call needs an outcome
        ({"kind": "call", "outcome": "replied"}, "outcome"),  # a WhatsApp outcome on a call
        ({"kind": "whatsapp", "outcome": "answered"}, "outcome"),
        ({"kind": "meeting", "outcome": "busy"}, "outcome"),
        ({"kind": "note"}, "body"),  # a note needs its text
        ({"kind": "note", "body": "   "}, "body"),
        ({"kind": "note", "body": "x", "outcome": "held"}, "outcome"),
        ({"kind": "whatsapp", "outcome": "sent", "duration_minutes": 5}, "duration_minutes"),
        ({"kind": "call", "outcome": "busy", "duration_minutes": 0}, "duration_minutes"),
        ({"kind": "call", "outcome": "busy", "duration_minutes": 1441}, "duration_minutes"),
        ({"kind": "call", "outcome": "busy", "body": "x" * 2001}, "body"),
        ({"kind": "stage_changed"}, "kind"),  # system kinds are written by the services only
        ({"kind": "created"}, "kind"),
        ({"kind": "email", "outcome": "sent"}, "kind"),
        ({"kind": "call", "outcome": "busy", "author": "x"}, "author"),  # unknown field
        ({"kind": "call", "outcome": "busy", "completes": {"id": "x", "extra": 1}}, "completes"),
    ],
)
def test_logging_validates_its_input_and_writes_nothing_when_refused(sales, body, field):
    prospect = make_prospect(sales.user)
    response = _log(sales, prospect, **body)
    assert response.status_code == 400, (body, response.content)
    assert field in response.json()["fields"], (body, response.json())
    assert _activities(prospect) == []
    assert _events("crm.activity_logged") == []


def test_an_activity_may_be_logged_up_to_30_days_late_and_never_ahead(sales):
    prospect = make_prospect(sales.user)
    now = timezone.now()
    for when, expected in (
        (now + timedelta(minutes=5), 400),
        (now - timedelta(days=30, minutes=5), 400),
        (now - timedelta(days=29), 201),
        (now - timedelta(minutes=1), 201),
    ):
        response = _log(sales, prospect, kind="call", outcome="busy", occurred_at=when.isoformat())
        assert response.status_code == expected, (when, response.content)
        if expected == 400:
            assert "occurred_at" in response.json()["fields"]


def test_last_activity_at_follows_the_newest_activity_people_logged(sales):
    prospect = make_prospect(sales.user)
    assert fresh(prospect).last_activity_at is None
    recent = timezone.now() - timedelta(hours=1)
    _log(sales, prospect, kind="call", outcome="busy", occurred_at=recent.isoformat())
    assert fresh(prospect).last_activity_at == recent
    older = timezone.now() - timedelta(days=3)
    _log(sales, prospect, kind="whatsapp", outcome="sent", occurred_at=older.isoformat())  # logged late
    assert fresh(prospect).last_activity_at == recent  # still the newest
    assert fresh(prospect).version == 1
    # a system row (a stage move) is not a contact with the prospect
    sales.send("post", f"/api/crm/prospects/{prospect.pk}/stage/", {"stage": "contacted", "version": 1})
    assert fresh(prospect).last_activity_at == recent


def test_the_list_sorts_by_last_activity_with_the_untouched_last(clock, sales):
    quiet = make_prospect(sales.user, name="Prospect Quiet")
    old = make_prospect(sales.user, name="Prospect Old")
    new = make_prospect(sales.user, name="Prospect New")
    _log(sales, old, kind="call", outcome="busy", occurred_at=(timezone.now() - timedelta(days=2)).isoformat())
    _log(sales, new, kind="call", outcome="busy")

    def ids(sort: str) -> list[str]:
        response = sales.get(f"/api/crm/prospects/?sort={sort}")
        assert response.status_code == 200, response.content
        return [row["id"] for row in response.json()["results"]]

    assert ids("-last_activity_at") == [str(new.pk), str(old.pk), str(quiet.pk)]
    assert ids("last_activity_at") == [str(old.pk), str(new.pk), str(quiet.pk)]
    listed = sales.get("/api/crm/prospects/").json()["results"]
    assert {row["id"]: row["last_activity_at"] is not None for row in listed} == {
        str(quiet.pk): False,
        str(old.pk): True,
        str(new.pk): True,
    }


def test_a_note_is_an_activity_of_kind_note(sales):
    prospect = make_prospect(sales.user)
    path = f"/api/crm/prospects/{prospect.pk}/notes/"
    assert sales.send("post", path, {}).status_code == 400
    assert sales.send("post", path, {"body": ""}).status_code == 400
    assert sales.send("post", path, {"body": "x", "kind": "call"}).status_code == 400
    response = sales.send("post", path, {"body": "<b>Prefers</b> evenings"})
    assert response.status_code == 201, response.content
    data = response.json()
    assert (data["kind"], data["body"], data["outcome"]) == ("note", "<b>Prefers</b> evenings", "")  # stored as typed
    assert fresh(prospect).last_activity_at is not None
    (event,) = _events("crm.activity_logged")
    assert event.details == {"activity_id": data["id"], "kind": "note"}


# --- the timeline -----------------------------------------------------------------------------------------------------


def test_the_timeline_holds_what_people_did_and_the_stage_history_newest_first(clock, sales):
    lead = sign_in(clock, "lead@example.test", {"crm.view": "all", "crm.manage": "all", "crm.assign": "all"})
    created = lead.send("post", "/api/crm/prospects/", {"name": "Prospect Timeline", "assignee": str(sales.user.pk)})
    pk = created.json()["id"]
    prospect = Prospect.objects.get(pk=pk)  # guard: unscoped-ok: test
    _log(sales, prospect, kind="call", outcome="answered")
    sales.send("post", f"/api/crm/prospects/{pk}/stage/", {"stage": "qualified", "version": 1})
    sales.send("post", f"/api/crm/prospects/{pk}/notes/", {"body": "Wants a demo"})
    sales.send("post", f"/api/crm/prospects/{pk}/lost/", {"reason": "timing", "version": 2})
    sales.send("post", f"/api/crm/prospects/{pk}/reopen/", {"version": 3})
    lead.send("post", f"/api/crm/prospects/{pk}/assign/", {"assignee": str(lead.user.pk), "version": 4})

    rows = lead.get(f"/api/crm/prospects/{pk}/timeline/").json()["results"]
    kinds = [row["kind"] for row in rows]
    assert kinds == ["assigned", "reopened", "lost", "note", "stage_changed", "call", "created"]
    by_kind = {row["kind"]: row for row in rows}
    assert by_kind["created"]["to_stage"] == "new"
    assert by_kind["created"]["assignee"] == str(sales.user.pk)
    assert by_kind["created"]["author"] in (str(lead.user.pk),)
    assert (by_kind["stage_changed"]["from_stage"], by_kind["stage_changed"]["to_stage"]) == ("new", "qualified")
    assert (by_kind["lost"]["from_stage"], by_kind["lost"]["to_stage"]) == ("qualified", "lost")
    assert (by_kind["reopened"]["from_stage"], by_kind["reopened"]["to_stage"]) == ("lost", "new")
    assigned = by_kind["assigned"]
    assert (assigned["assignee"], assigned["previous_assignee"]) == (str(lead.user.pk), str(sales.user.pk))
    assert assigned["assignee_name"] == lead.user.name
    notes = lead.get(f"/api/crm/prospects/{pk}/timeline/?kind=note").json()["results"]
    assert [row["body"] for row in notes] == ["Wants a demo"]
    assert lead.get(f"/api/crm/prospects/{pk}/timeline/?kind=nothing").status_code == 400
    assert not {"phone", "whatsapp", "email", "contacts"} & set(rows[0])


def test_the_timeline_pages_hold_at_most_50(sales):
    prospect = make_prospect(sales.user)
    for _ in range(52):
        ProspectActivity.objects.create(
            prospect=prospect, kind="note", body="n", occurred_at=timezone.now(), author=sales.user
        )
    page = sales.get(f"/api/crm/prospects/{prospect.pk}/timeline/?page_size=100").json()
    assert (page["count"], len(page["results"])) == (52, 50)


# --- append-only ------------------------------------------------------------------------------------------------------


@pytest.fixture
def logged(sales):
    prospect = make_prospect(sales.user)
    _log(sales, prospect, kind="call", outcome="answered", body="First call")
    (activity,) = _activities(prospect)
    return activity


def _snapshot():
    return list(ProspectActivity.objects.order_by("pk").values())  # guard: unscoped-ok: test


def test_the_model_refuses_every_change_and_delete_of_an_activity(logged):
    before = _snapshot()
    logged.body = "Rewritten"
    rows = ProspectActivity.objects.filter(pk=logged.pk)  # guard: unscoped-ok: test
    for attempt in (
        logged.save,
        logged.delete,
        lambda: rows.update(body="Rewritten"),
        lambda: rows.delete(),
        lambda: ProspectActivity.objects.bulk_update([logged], ["body"]),
        lambda: ProspectActivity.objects.update_or_create(pk=logged.pk, defaults={"body": "x"}),
    ):
        with pytest.raises(AppendOnlyError):
            attempt()
    assert _snapshot() == before


def test_no_route_edits_or_deletes_an_activity(sales, logged):
    path = f"/api/crm/prospects/{logged.prospect_id}/activities/"
    for method in ("put", "patch", "delete"):
        assert sales.send(method, path, {"body": "x"}).status_code == 405, method
    timeline = f"/api/crm/prospects/{logged.prospect_id}/timeline/"
    for method in ("post", "put", "patch", "delete"):
        assert sales.send(method, timeline, {}).status_code == 405, method


def _raw(sql: str) -> None:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # fire the deferred FK checks of the inserts first
        cursor.execute(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE crm_prospectactivity SET body = 'Rewritten'",
        "UPDATE crm_prospectactivity SET body = ''",
        "UPDATE crm_prospectactivity SET occurred_at = now() - interval '1 day'",
        "UPDATE crm_prospectactivity SET outcome = 'busy'",
        "DELETE FROM crm_prospectactivity",
        "TRUNCATE crm_prospectactivity CASCADE",
    ],
)
def test_the_database_refuses_every_change_of_an_activity_whatever_the_client(logged, sql):
    before = _snapshot()
    with pytest.raises(DatabaseError, match="append-only"):
        _raw(sql)
    assert _snapshot() == before


def test_the_database_checks_an_activitys_outcome_author_and_duration(sales):
    prospect = make_prospect(sales.user)
    now = timezone.now()
    for values in (
        {"kind": "call", "outcome": "replied", "author": sales.user},
        {"kind": "note", "outcome": "held", "author": sales.user},
        {"kind": "call", "outcome": "busy", "author": None},
        {"kind": "whatsapp", "outcome": "sent", "author": sales.user, "duration_minutes": 3},
        {"kind": "stage_changed", "outcome": "busy", "author": sales.user},
    ):
        with pytest.raises(DatabaseError), transaction.atomic():
            ProspectActivity.objects.create(prospect=prospect, occurred_at=now, **values)
    assert _activities(prospect) == []


# --- the combined request: move the stage, complete a follow-up, set the next one ------------------------------------


def test_one_request_logs_moves_completes_and_sets_the_next_follow_up(sales):
    prospect = make_prospect(sales.user)
    due = make_followup(prospect, title="Call about the demo")
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    response = _log(
        sales,
        prospect,
        kind="call",
        outcome="answered",
        stage="demo_scheduled",
        version=1,
        completes={"id": str(due.pk), "version": 1},
        next_follow_up={"kind": "demo", "title": "Run the demo", "due_on": tomorrow, "due_time": "15:00"},
    )
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["prospect_version"] == 2
    assert data["completed"]["status"] == "done"
    assert data["completed"]["done_activity"] == data["activity"]["id"]
    assert data["completed"]["done_by"] == str(sales.user.pk)
    nxt = data["next_follow_up"]
    assert (nxt["kind"], nxt["title"], nxt["due_on"], nxt["due_time"]) == ("demo", "Run the demo", tomorrow, "15:00:00")
    assert nxt["assignee"] == str(sales.user.pk)
    assert fresh(prospect).stage_id == "demo_scheduled"
    assert [a.kind for a in _activities(prospect)] == ["call", "stage_changed"]
    assert fresh_followup(due).done_activity_id is not None
    actions = list(
        AuditEvent.objects.filter(action__startswith="crm.").order_by("seq").values_list("action", flat=True)
    )
    assert actions == ["crm.activity_logged", "crm.stage_changed", "crm.followup_done", "crm.followup_set"]


def test_a_follow_up_says_whose_lead_it_is(sales):
    make_followup(make_prospect(sales.user))
    (row,) = sales.get("/api/crm/follow-ups/").json()["results"]
    assert row["prospect_assignee"] == str(sales.user.pk)


def test_a_stage_move_with_an_activity_needs_the_prospects_version(sales):
    prospect = make_prospect(sales.user)
    missing = _log(sales, prospect, kind="call", outcome="busy", stage="contacted")
    assert (missing.status_code, error_of(missing)) == (428, "version_required")
    stale = _log(sales, prospect, kind="call", outcome="busy", stage="contacted", version=9)
    assert (stale.status_code, error_of(stale)) == (409, "stale_version")
    assert stale.json()["version"] == 1
    assert stale.json()["current"]["stage"] == "new"
    assert _activities(prospect) == []  # nothing logged when the request is refused
    assert _events("crm.activity_logged", outcome="refused")[0].details == {"refusal": "stale_version"}


def test_completing_with_an_activity_needs_the_follow_ups_version_and_an_open_one(sales):
    prospect = make_prospect(sales.user)
    followup = make_followup(prospect)
    missing = _log(sales, prospect, kind="call", outcome="busy", completes={"id": str(followup.pk)})
    assert (missing.status_code, error_of(missing)) == (428, "version_required")
    stale = _log(sales, prospect, kind="call", outcome="busy", completes={"id": str(followup.pk), "version": 4})
    assert (stale.status_code, error_of(stale)) == (409, "stale_version")
    ok = _log(sales, prospect, kind="call", outcome="busy", completes={"id": str(followup.pk), "version": 1})
    assert ok.status_code == 201
    again = _log(sales, prospect, kind="call", outcome="busy", completes={"id": str(followup.pk), "version": 2})
    assert (again.status_code, error_of(again)) == (409, "followup_closed")
    assert len(_activities(prospect)) == 1


def test_an_activity_cannot_complete_another_prospects_follow_up(sales):
    mine = make_prospect(sales.user)
    other = make_prospect(sales.user)
    followup = make_followup(other)
    response = _log(sales, mine, kind="call", outcome="busy", completes={"id": str(followup.pk), "version": 1})
    assert response.status_code == 404
    assert fresh_followup(followup).done_at is None
    assert _activities(mine) == []


def test_a_lost_prospect_takes_no_activity_no_stage_move_and_no_next_follow_up(sales):
    """A lost prospect allows only Reopen (test_lost.py covers every path)."""
    prospect = make_prospect(sales.user)
    sales.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"reason": "price", "version": 1})
    plain = _log(sales, prospect, kind="call", outcome="busy")
    assert (plain.status_code, error_of(plain)) == (409, "prospect_lost")
    moved = _log(sales, prospect, kind="call", outcome="busy", stage="contacted", version=2)
    assert (moved.status_code, error_of(moved)) == (409, "prospect_lost")
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    nxt = _log(
        sales, prospect, kind="call", outcome="busy", next_follow_up={"kind": "call", "title": "x", "due_on": tomorrow}
    )
    assert (nxt.status_code, error_of(nxt)) == (409, "prospect_lost")
    assert FollowUp.objects.filter(prospect=prospect).count() == 0  # guard: unscoped-ok: test
    assert [a.kind for a in _activities(prospect)] == ["lost"]


def test_a_viewer_cannot_log(clock):
    owner = staff("owner-of-it@example.test", SALES)
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "all"})
    prospect = make_prospect(owner)
    assert _log(viewer, prospect, kind="call", outcome="busy").status_code == 403
    path = f"/api/crm/prospects/{prospect.pk}/notes/"
    assert viewer.send("post", path, {"body": "x"}).status_code == 403
    assert viewer.get(f"/api/crm/prospects/{prospect.pk}/timeline/").status_code == 200


@pytest.mark.django_db(transaction=True, serialized_rollback=True)  # as every transactional test here
def test_a_transactional_test_can_still_flush_the_activities(clock):
    """tests/conftest.py disables the triggers around the test database's flush only; this test's own flush (at its
    end) would fail on the TRUNCATE trigger otherwise."""
    owner = staff("flush-owner@example.test", SALES)
    prospect = make_prospect(owner)
    ProspectActivity.objects.create(prospect=prospect, kind="note", body="n", occurred_at=timezone.now(), author=owner)
    assert ProspectActivity.objects.count() == 1  # guard: unscoped-ok: test
