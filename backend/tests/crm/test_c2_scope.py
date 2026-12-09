"""The 'own' scope and the permission gate on every endpoint PR C2 adds (docs/design/crm.md §4.1, §9.2), table-driven
over ``all``, ``own`` and not held; and what the audit log keeps of activities and follow-ups: ids, kinds and flags,
never their text or a contact."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from crm.models import FollowUp, ProspectActivity

from .conftest import LEAD, SALES, error_of, fresh_followup, make_followup, make_prospect, phone, sign_in, staff

pytestmark = pytest.mark.django_db

PERMS = ["crm.view", "crm.manage", "crm.assign", "crm.erase", "pipeline.configure"]
READERS = {"crm.view", "crm.manage"}


def _tomorrow() -> str:
    return (timezone.localdate() + timedelta(days=1)).isoformat()


# Every C2 endpoint: (name, method, path builder, body builder, the permissions that open its gate). ``p`` is the
# prospect, ``f`` one of its open follow-ups.
ENDPOINTS = [
    ("timeline", "get", lambda p, f: f"/api/crm/prospects/{p.pk}/timeline/", None, READERS),
    (
        "activity",
        "post",
        lambda p, f: f"/api/crm/prospects/{p.pk}/activities/",
        lambda p, f: {"kind": "call", "outcome": "answered"},
        {"crm.manage"},
    ),
    (
        "activity+all",
        "post",
        lambda p, f: f"/api/crm/prospects/{p.pk}/activities/",
        lambda p, f: {
            "kind": "demo",
            "outcome": "held",
            "stage": "demo_done",
            "version": p.version,
            "completes": {"id": str(f.pk), "version": f.version},
            "next_follow_up": {"kind": "call", "title": "After the demo", "due_on": _tomorrow()},
        },
        {"crm.manage"},
    ),
    ("note", "post", lambda p, f: f"/api/crm/prospects/{p.pk}/notes/", lambda p, f: {"body": "A note"}, {"crm.manage"}),
    ("followups", "get", lambda p, f: f"/api/crm/prospects/{p.pk}/follow-ups/", None, READERS),
    (
        "set-followup",
        "post",
        lambda p, f: f"/api/crm/prospects/{p.pk}/follow-ups/",
        lambda p, f: {"kind": "call", "title": "Call", "due_on": _tomorrow()},
        {"crm.manage"},
    ),
    (
        "complete",
        "post",
        lambda p, f: f"/api/crm/follow-ups/{f.pk}/complete/",
        lambda p, f: {"version": f.version},
        {"crm.manage"},
    ),
    (
        "reschedule",
        "post",
        lambda p, f: f"/api/crm/follow-ups/{f.pk}/reschedule/",
        lambda p, f: {"due_on": "2099-01-01", "version": f.version},
        {"crm.manage"},
    ),
    (
        "cancel",
        "post",
        lambda p, f: f"/api/crm/follow-ups/{f.pk}/cancel/",
        lambda p, f: {"version": f.version},
        {"crm.manage"},
    ),
]
IDS = [e[0] for e in ENDPOINTS]


def _call(actor, method, path, body):
    return actor.get(path) if method == "get" else actor.send(method, path, body)


# --- the gate: every endpoint, every single CRM permission, and none --------------------------------------------------


@pytest.mark.parametrize("held", [None, *PERMS])
def test_every_c2_endpoint_answers_403_without_its_permission(clock, held):
    actor = sign_in(clock, f"c2-{held or 'none'}@example.test", {held: "all"} if held else {})
    owner = staff("owner-of-it@example.test", SALES)
    for name, method, path, body, opens in ENDPOINTS:
        prospect = make_prospect(owner)
        followup = make_followup(prospect)
        response = _call(actor, method, path(prospect, followup), body(prospect, followup) if body else None)
        if held in opens:
            assert response.status_code in (200, 201), (held, name, response.status_code, response.content)
        else:
            assert response.status_code == 403, (held, name, response.status_code)
    mine = actor.get("/api/crm/follow-ups/")
    assert mine.status_code == (200 if held in READERS else 403), held


def test_anonymous_requests_are_refused(client):
    for path in ("/api/crm/follow-ups/",):
        assert client.get(path).status_code in (401, 403)


# --- 'own' hides other prospects' activities and follow-ups on every endpoint ----------------------------------------


@pytest.fixture
def scoped(clock):
    actor = sign_in(clock, "own@example.test", {**SALES, "crm.assign": "all"})
    other = staff("other@example.test", SALES)
    return actor, other


def _state():
    # guard: unscoped-ok: test
    return (ProspectActivity.objects.count(), list(FollowUp.objects.order_by("pk").values("pk", "version")))


@pytest.mark.parametrize(("name", "method", "path", "body", "opens"), ENDPOINTS, ids=IDS)
def test_own_answers_404_for_a_prospect_assigned_to_someone_else_or_to_nobody(scoped, name, method, path, body, opens):
    actor, other = scoped
    for assignee in (other, None):
        prospect = make_prospect(other, assignee=assignee)
        followup = make_followup(prospect, assignee=other)
        before = _state()
        response = _call(actor, method, path(prospect, followup), body(prospect, followup) if body else None)
        assert response.status_code == 404, (name, assignee, response.status_code, response.content)
        assert _state() == before


@pytest.mark.parametrize(("name", "method", "path", "body", "opens"), ENDPOINTS, ids=IDS)
def test_own_answers_404_even_for_a_follow_up_assigned_to_the_actor_on_someone_elses_prospect(
    scoped, name, method, path, body, opens
):
    actor, other = scoped
    prospect = make_prospect(other)
    followup = make_followup(prospect, assignee=actor.user)
    response = _call(actor, method, path(prospect, followup), body(prospect, followup) if body else None)
    assert response.status_code == 404, (name, response.status_code)


@pytest.mark.parametrize(("name", "method", "path", "body", "opens"), ENDPOINTS, ids=IDS)
def test_own_reaches_its_own_prospect_on_every_endpoint(scoped, name, method, path, body, opens):
    actor, _ = scoped
    prospect = make_prospect(actor.user)
    followup = make_followup(prospect)
    response = _call(actor, method, path(prospect, followup), body(prospect, followup) if body else None)
    assert response.status_code in (200, 201), (name, response.status_code, response.content)


@pytest.mark.parametrize(("name", "method", "path", "body", "opens"), ENDPOINTS, ids=IDS)
def test_all_reaches_every_prospect(clock, scoped, name, method, path, body, opens):
    _, other = scoped
    lead = sign_in(clock, "lead@example.test", LEAD)
    for assignee in (other, None):
        prospect = make_prospect(other, assignee=assignee)
        followup = make_followup(prospect, assignee=lead.user if assignee is None else other)
        response = _call(lead, method, path(prospect, followup), body(prospect, followup) if body else None)
        assert response.status_code in (200, 201), (name, assignee, response.status_code, response.content)


def test_own_reading_its_prospect_sees_every_follow_up_on_it_but_lists_only_its_own_as_mine(scoped):
    actor, other = scoped
    prospect = make_prospect(actor.user)
    mine = make_followup(prospect)
    lead_user = staff("lead-user@example.test", LEAD)
    theirs = make_followup(prospect, assignee=lead_user)
    on_prospect = actor.get(f"/api/crm/prospects/{prospect.pk}/follow-ups/").json()["results"]
    assert {row["id"] for row in on_prospect} == {str(mine.pk), str(theirs.pk)}
    assert [row["id"] for row in actor.get("/api/crm/follow-ups/").json()["results"]] == [str(mine.pk)]
    lost_view = make_prospect(other)
    make_followup(lost_view)
    assert actor.get(f"/api/crm/prospects/{lost_view.pk}/timeline/").status_code == 404


def test_reassignment_takes_the_old_assignees_access_and_their_follow_ups_with_it(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    seller = sign_in(clock, "seller@example.test", SALES)
    successor = staff("successor@example.test", SALES)
    prospect = make_prospect(seller.user)
    followup = make_followup(prospect)
    assert [r["id"] for r in seller.get("/api/crm/follow-ups/").json()["results"]] == [str(followup.pk)]
    lead.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", {"assignee": str(successor.pk), "version": 1})
    assert seller.get("/api/crm/follow-ups/").json()["results"] == []
    assert seller.get(f"/api/crm/prospects/{prospect.pk}/timeline/").status_code == 404
    response = seller.send("post", f"/api/crm/follow-ups/{followup.pk}/complete/", {"version": 2})
    assert response.status_code == 404
    assert fresh_followup(followup).assignee_id == successor.pk


def test_a_viewer_at_all_who_manages_only_their_own_is_refused_on_others_and_it_is_recorded(clock):
    actor = sign_in(clock, "mixed@example.test", {"crm.view": "all", "crm.manage": "own"})
    other = staff("other@example.test", SALES)
    prospect = make_prospect(other)
    followup = make_followup(prospect)
    assert actor.get(f"/api/crm/prospects/{prospect.pk}/timeline/").status_code == 200
    cases = [
        ("crm.activity_logged", f"/api/crm/prospects/{prospect.pk}/activities/", {"kind": "call", "outcome": "busy"}),
        ("crm.activity_logged", f"/api/crm/prospects/{prospect.pk}/notes/", {"body": "x"}),
        (
            "crm.followup_set",
            f"/api/crm/prospects/{prospect.pk}/follow-ups/",
            {"kind": "call", "title": "x", "due_on": _tomorrow()},
        ),
        ("crm.followup_done", f"/api/crm/follow-ups/{followup.pk}/complete/", {"version": 1}),
        ("crm.followup_cancelled", f"/api/crm/follow-ups/{followup.pk}/cancel/", {"version": 1}),
        (
            "crm.followup_rescheduled",
            f"/api/crm/follow-ups/{followup.pk}/reschedule/",
            {"due_on": "2099-01-01", "version": 1},
        ),
    ]
    for action, path, body in cases:
        response = actor.send("post", path, body)
        assert (response.status_code, error_of(response)) == (403, "permission_denied"), path
        refused = AuditEvent.objects.filter(action=action, outcome="refused").order_by("-seq").first()
        assert (refused.target_id, refused.details) == (str(prospect.pk), {"refusal": "permission_denied"}), action
    assert fresh_followup(followup).is_open


# --- the audit log keeps no text and no contact -----------------------------------------------------------------------

SECRET_WORDS = ("Marker-Body-7731", "Marker-Note-7732", "Marker-Title-7733", "Marker-Next-7734")


def test_no_activity_text_follow_up_title_or_contact_reaches_the_audit_log(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    seller = staff("seller@example.test", SALES)
    viewer = staff("viewer@example.test", {"crm.view": "all"})
    number = phone(77)
    prospect = make_prospect(lead.user, phone=number, email="marker@example.test", name="Prospect Marker")
    base = f"/api/crm/prospects/{prospect.pk}"
    body = {
        "kind": "call",
        "outcome": "answered",
        "body": f"{SECRET_WORDS[0]} called {number}",
        "stage": "contacted",
        "version": 1,
        "next_follow_up": {"kind": "call", "title": SECRET_WORDS[3], "due_on": _tomorrow(), "assignee": str(viewer.pk)},
    }
    assert lead.send("post", f"{base}/activities/", body).status_code == 201
    assert lead.send("post", f"{base}/notes/", {"body": f"{SECRET_WORDS[1]} marker@example.test"}).status_code == 201
    created = lead.send(
        "post", f"{base}/follow-ups/", {"kind": "call", "title": SECRET_WORDS[2], "due_on": _tomorrow()}
    )
    followup = created.json()
    lead.send("post", f"/api/crm/follow-ups/{followup['id']}/reschedule/", {"due_on": "2099-01-01", "version": 1})
    lead.send("post", f"/api/crm/follow-ups/{followup['id']}/complete/", {"version": 2})
    lead.send("post", f"{base}/assign/", {"assignee": str(seller.pk), "version": 2})
    lead.send("post", f"{base}/lost/", {"reason": "price", "version": 3})
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {
        "crm.activity_logged",
        "crm.followup_set",
        "crm.followup_rescheduled",
        "crm.followup_done",
        "crm.followup_cancelled",
        "crm.prospect_assigned",
    } <= actions
    dumped = json.dumps(list(AuditEvent.objects.values("details", "target_id", "actor_label")), default=str)
    for word in (*SECRET_WORDS, number, number[3:], "marker@example.test", "Prospect Marker"):
        assert word not in dumped, word
