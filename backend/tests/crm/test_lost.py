"""A lost prospect allows only Reopen (docs/design/crm.md §2.2; the Supervisor's 01:35 fix to PR C3).

Edit, log an activity, add a note, set a follow-up, assign (one, or in a bulk assignment, refused as a whole) and
reveal a contact answer 409 ``prospect_lost`` on a lost prospect: nothing is written and the refusal is recorded. A 404
or a 403 still comes first. Reopen still works; a converted prospect is not affected.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from crm.models import FollowUp, Prospect, ProspectActivity
from tests.fleet.conftest import make_client

from .conftest import LEAD, error_of, fresh, make_followup, make_prospect, phone, sign_in, staff

pytestmark = pytest.mark.django_db


def _lost(created_by, **fields) -> Prospect:
    return make_prospect(
        created_by, stage_id="lost", lost_reason_id="price", lost_at=timezone.now(), phone=phone(40), **fields
    )


def _tomorrow() -> str:
    return (timezone.localdate() + timedelta(days=1)).isoformat()


def _refused(action: str) -> list:
    return list(AuditEvent.objects.filter(action=action, outcome="refused").order_by("seq"))


def _written(prospect) -> tuple:
    """What a refused write must leave as it was: the row, its timeline, its follow-ups and the success events."""
    row = fresh(prospect)
    return (
        row.version,
        row.assignee_id,
        row.notes,
        row.stage_id,
        ProspectActivity.objects.filter(prospect=prospect).count(),  # guard: unscoped-ok: test
        FollowUp.objects.filter(prospect=prospect).count(),  # guard: unscoped-ok: test
        AuditEvent.objects.filter(outcome="success").count(),
    )


@pytest.fixture
def lead(clock):
    return sign_in(clock, "lead@example.test", LEAD)


def _paths(prospect, seller) -> dict:
    """Each refused path: (method, path, body, the action its refusal is recorded under)."""
    p = f"/api/crm/prospects/{prospect.pk}"
    version = prospect.version
    return {
        "edit": ("patch", f"{p}/", {"notes": "x", "version": version}, "crm.prospect_updated"),
        "log activity": ("post", f"{p}/activities/", {"kind": "call", "outcome": "busy"}, "crm.activity_logged"),
        "note": ("post", f"{p}/notes/", {"body": "Called back."}, "crm.activity_logged"),
        "follow-up": (
            "post",
            f"{p}/follow-ups/",
            {"kind": "call", "title": "Call back", "due_on": _tomorrow()},
            "crm.followup_set",
        ),
        "assign": ("post", f"{p}/assign/", {"assignee": str(seller.pk), "version": version}, "crm.prospect_assigned"),
        "unassign": ("post", f"{p}/assign/", {"assignee": None, "version": version}, "crm.prospect_assigned"),
        "reveal": ("post", f"{p}/reveal/", {"field": "phone"}, "crm.contact_revealed"),
    }


PATHS = ["edit", "log activity", "note", "follow-up", "assign", "unassign", "reveal"]


@pytest.mark.parametrize("name", PATHS)
def test_every_write_and_the_reveal_on_a_lost_prospect_is_refused_recorded_and_writes_nothing(clock, lead, name):
    seller = staff("seller@example.test", {"crm.view": "all"})
    prospect = _lost(lead.user)
    before = _written(prospect)
    method, path, body, action = _paths(prospect, seller)[name]
    response = lead.send(method, path, body)
    assert (response.status_code, error_of(response)) == (409, "prospect_lost"), response.content
    assert "value" not in response.json()  # the reveal gives no contact
    assert _written(prospect) == before
    (event,) = _refused(action)
    # an assignment names its prospects as a list, so its refusal names none (as every refused assignment)
    target = "" if action == "crm.prospect_assigned" else str(prospect.pk)
    assert (event.target_id, event.details) == (target, {"refusal": "prospect_lost"})


def test_an_activity_that_also_moves_the_stage_or_sets_a_follow_up_is_refused_the_same_way(lead):
    prospect = _lost(lead.user)
    before = _written(prospect)
    path = f"/api/crm/prospects/{prospect.pk}/activities/"
    nxt = {"kind": "call", "title": "Call back", "due_on": _tomorrow()}
    for extra in ({"stage": "contacted", "version": prospect.version}, {"next_follow_up": nxt}):
        response = lead.send("post", path, {"kind": "call", "outcome": "busy", **extra})
        assert (response.status_code, error_of(response)) == (409, "prospect_lost")
    assert _written(prospect) == before
    assert [e.details for e in _refused("crm.activity_logged")] == [{"refusal": "prospect_lost"}] * 2


def test_a_bulk_assignment_with_one_lost_prospect_is_refused_as_a_whole(clock, lead):
    seller = staff("seller@example.test", {"crm.view": "all"})
    open_one = make_prospect(lead.user)
    lost = _lost(lead.user)
    before = (_written(open_one), _written(lost))
    items = [{"id": str(row.pk), "version": row.version} for row in (open_one, lost)]
    response = lead.send("post", "/api/crm/prospects/assign/", {"assignee": str(seller.pk), "items": items})
    assert (response.status_code, error_of(response)) == (409, "prospect_lost")
    assert (_written(open_one), _written(lost)) == before
    assert fresh(open_one).assignee_id == lead.user.pk
    assert [e.details for e in _refused("crm.prospect_assigned")] == [{"refusal": "prospect_lost"}]


def test_a_404_and_a_403_still_come_first(clock):
    owner = staff("owner-of-it@example.test", {"crm.view": "own", "crm.manage": "own"})
    lost = _lost(owner)
    stranger = sign_in(clock, "stranger@example.test", {"crm.view": "own", "crm.manage": "own"})
    response = stranger.send("patch", f"/api/crm/prospects/{lost.pk}/", {"notes": "x", "version": 1})
    assert response.status_code == 404  # not theirs to see: as if it did not exist
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "all", "crm.manage": "own"})
    for method, path, body in (
        ("patch", f"/api/crm/prospects/{lost.pk}/", {"notes": "x", "version": 1}),
        ("post", f"/api/crm/prospects/{lost.pk}/notes/", {"body": "x"}),
        ("post", f"/api/crm/prospects/{lost.pk}/reveal/", {"field": "phone"}),
    ):
        response = viewer.send(method, path, body)
        assert (response.status_code, error_of(response)) == (403, "permission_denied"), path
    assigner = sign_in(clock, "assigner@example.test", {"crm.view": "all"})
    body = {"assignee": None, "version": 1}
    response = assigner.send("post", f"/api/crm/prospects/{lost.pk}/assign/", body)
    assert response.status_code == 403  # no crm.assign
    assert _refused("crm.prospect_updated")[0].details == {"refusal": "permission_denied"}


def test_a_stale_version_on_a_lost_prospect_is_still_a_version_conflict(lead):
    prospect = _lost(lead.user)
    response = lead.send("patch", f"/api/crm/prospects/{prospect.pk}/", {"notes": "x", "version": 99})
    assert (response.status_code, error_of(response)) == (409, "stale_version")


def test_reopen_still_works_and_then_every_action_is_allowed_again(lead):
    prospect = _lost(lead.user)
    reopened = lead.send("post", f"/api/crm/prospects/{prospect.pk}/reopen/", {"version": 1})
    assert reopened.status_code == 200, reopened.content
    assert fresh(prospect).stage_id == "new"
    response = lead.send("patch", f"/api/crm/prospects/{prospect.pk}/", {"notes": "Back in.", "version": 2})
    assert response.status_code == 200
    assert lead.send("post", f"/api/crm/prospects/{prospect.pk}/notes/", {"body": "Called."}).status_code == 201
    assert lead.send("post", f"/api/crm/prospects/{prospect.pk}/reveal/", {"field": "phone"}).status_code == 200
    assert _refused("crm.prospect_reopened") == []


def test_marking_a_lost_prospect_lost_again_keeps_its_old_answer(lead):
    prospect = _lost(lead.user)
    response = lead.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"reason": "price", "version": 1})
    assert (response.status_code, error_of(response)) == (409, "prospect_lost")
    assert _refused("crm.prospect_lost") == []  # as before: not recorded
    assert fresh(prospect).version == 1


def test_a_converted_prospect_is_not_affected(clock, lead):
    seller = staff("seller@example.test", {"crm.view": "all"})
    prospect = make_prospect(
        lead.user,
        stage_id="converted",
        converted_client=make_client(),
        converted_at=timezone.now(),
        converted_by=lead.user,
        phone=phone(41),
    )
    followup = make_followup(prospect)  # an open one stays workable
    p = f"/api/crm/prospects/{prospect.pk}"
    assert lead.send("patch", f"{p}/", {"notes": "x", "version": 1}).status_code == 200
    assert lead.send("post", f"{p}/activities/", {"kind": "call", "outcome": "busy"}).status_code == 201
    assert lead.send("post", f"{p}/notes/", {"body": "Onboarded."}).status_code == 201
    body = {"kind": "call", "title": "Check in", "due_on": _tomorrow()}
    assert lead.send("post", f"{p}/follow-ups/", body).status_code == 201
    assert lead.send("post", f"{p}/assign/", {"assignee": str(seller.pk), "version": 2}).status_code == 200
    assert lead.send("post", f"{p}/reveal/", {"field": "phone"}).status_code == 200
    complete = lead.send("post", f"/api/crm/follow-ups/{followup.pk}/complete/", {"version": 2})
    assert complete.status_code == 200, complete.content  # moved with the assignment: version 2
    assert AuditEvent.objects.filter(outcome="refused").count() == 0
