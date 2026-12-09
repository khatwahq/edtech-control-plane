"""Assignment is a grant (docs/design/crm.md §4.1, §9.5): the three checks on every path that sets an assignee.

Paths: assign one (``/prospects/<id>/assign/``), bulk (``/prospects/assign/``, at most 50, all or nothing),
self-assignment (either route, naming oneself), and the assignee chosen at creation (``POST /prospects/``).

1. the actor holds ``crm.assign`` (403 ``permission_denied``);
2. the assignee holds ``crm.view`` (400 ``assignee_cannot_see``);
3. the actor holds, at a scope covering the prospect, every 'own'-scoped CRM permission of the assignee
   (403 ``assign_exceeds_actor``).
"""

from __future__ import annotations

import pytest

from audit.models import AuditEvent
from crm.models import Prospect

from .conftest import LEAD, SALES, error_of, fresh, make_prospect, sign_in, staff

pytestmark = pytest.mark.django_db

ONE, BULK, SELF_ONE, SELF_BULK, CREATE = "one", "bulk", "self-one", "self-bulk", "create"


def _assign(actor, path: str, prospect, assignee):
    """Sends one assignment of ``prospect`` (None: at creation) to ``assignee`` (a user or None) on ``path``."""
    target = str(assignee.pk) if assignee is not None else None
    if path == CREATE:
        return actor.send("post", "/api/crm/prospects/", {"name": "Prospect New", "assignee": target})
    if path in (ONE, SELF_ONE):
        body = {"assignee": target, "version": prospect.version}
        return actor.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", body)
    body = {"assignee": target, "items": [{"id": str(prospect.pk), "version": prospect.version}]}
    return actor.send("post", "/api/crm/prospects/assign/", body)


def _assigned_events(outcome: str = "success"):
    return list(AuditEvent.objects.filter(action="crm.prospect_assigned", outcome=outcome).order_by("seq"))


@pytest.fixture
def team(clock):
    seller = staff("seller@example.test", SALES)
    other = staff("other@example.test", SALES)
    return seller, other


# --- check 1: crm.assign ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [ONE, BULK, CREATE])
def test_check_1_without_crm_assign_nobody_else_can_be_assigned(clock, team, path):
    seller, other = team
    actor = sign_in(clock, "manager@example.test", {"crm.view": "all", "crm.manage": "all"})
    prospect = make_prospect(seller)
    response = _assign(actor, path, prospect, other)
    assert response.status_code == 403, response.content
    assert error_of(response) == "permission_denied"
    assert fresh(prospect).assignee_id == seller.pk
    assert Prospect.objects.count() == 1  # guard: unscoped-ok: test (nothing created either)


@pytest.mark.parametrize("path", [SELF_ONE, SELF_BULK])
def test_check_1_self_assignment_needs_crm_assign_too(clock, path):
    actor = sign_in(clock, "manager@example.test", {"crm.view": "all", "crm.manage": "all"})
    prospect = make_prospect(actor.user, assignee=None)
    response = _assign(actor, path, prospect, actor.user)
    assert (response.status_code, error_of(response)) == (403, "permission_denied")
    assert fresh(prospect).assignee_id is None


def test_check_1_creating_without_crm_assign_assigns_the_creator_only(clock, team):
    actor = sign_in(clock, "manager@example.test", {"crm.view": "all", "crm.manage": "all"})
    unassigned = actor.send("post", "/api/crm/prospects/", {"name": "Prospect New", "assignee": None})
    assert (unassigned.status_code, error_of(unassigned)) == (403, "permission_denied")
    mine = actor.send("post", "/api/crm/prospects/", {"name": "Prospect New", "assignee": str(actor.user.pk)})
    assert mine.status_code == 201
    assert mine.json()["assignee"] == str(actor.user.pk)
    default = actor.send("post", "/api/crm/prospects/", {"name": "Prospect Other"})
    assert default.json()["assignee"] == str(actor.user.pk)


@pytest.mark.parametrize("path", [ONE, BULK])
def test_check_1_unassigning_needs_crm_assign(clock, path):
    actor = sign_in(clock, "manager@example.test", {"crm.view": "all", "crm.manage": "all"})
    prospect = make_prospect(actor.user)
    response = _assign(actor, path, prospect, None)
    assert (response.status_code, error_of(response)) == (403, "permission_denied")
    assert fresh(prospect).assignee_id == actor.user.pk


# --- check 2: the assignee holds crm.view -----------------------------------------------------------------------------


@pytest.mark.parametrize("path", [ONE, BULK, CREATE])
def test_check_2_the_assignee_must_hold_crm_view(clock, path):
    lead = sign_in(clock, "lead@example.test", LEAD)
    blind = [
        staff("manage-only@example.test", {"crm.manage": "all"}),  # manages, but does not hold crm.view
        staff("no-crm@example.test", {"clients.view": "all"}),
        staff("gone@example.test", {"crm.view": "all"}, is_active=False),
    ]
    prospect = make_prospect(lead.user)
    for assignee in blind:
        response = _assign(lead, path, prospect, assignee)
        assert response.status_code == 400, (assignee.email, response.content)
        assert error_of(response) == "assignee_cannot_see"
    assert fresh(prospect).assignee_id == lead.user.pk
    assert Prospect.objects.count() == 1  # guard: unscoped-ok: test


def test_check_2_an_unknown_assignee_is_refused_the_same_way(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(lead.user)
    body = {"assignee": "00000000-0000-4000-8000-000000000001", "version": 1}
    response = lead.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", body)
    assert (response.status_code, error_of(response)) == (400, "assignee_cannot_see")


# --- check 3: rule 3, the actor covers every own-scoped CRM permission of the assignee --------------------------------


@pytest.fixture
def mixed(clock):
    """Sees everything, assigns, but manages only its own prospects."""
    return sign_in(clock, "mixed@example.test", {"crm.view": "all", "crm.manage": "own", "crm.assign": "all"})


@pytest.mark.parametrize("path", [SELF_ONE, SELF_BULK])
def test_check_3_own_manager_cannot_self_assign_an_unassigned_prospect(mixed, path):
    prospect = make_prospect(mixed.user, assignee=None)
    response = _assign(mixed, path, prospect, mixed.user)
    assert (response.status_code, error_of(response)) == (403, "assign_exceeds_actor")
    assert fresh(prospect).assignee_id is None
    assert [e.details for e in _assigned_events("refused")] == [{"refusal": "assign_exceeds_actor"}]


@pytest.mark.parametrize("path", [SELF_ONE, SELF_BULK])
def test_check_3_own_manager_cannot_take_someone_elses_prospect(mixed, team, path):
    seller, _ = team
    prospect = make_prospect(seller)
    response = _assign(mixed, path, prospect, mixed.user)
    assert (response.status_code, error_of(response)) == (403, "assign_exceeds_actor")
    assert fresh(prospect).assignee_id == seller.pk


@pytest.mark.parametrize("path", [ONE, BULK])
def test_check_3_own_manager_cannot_move_someone_elses_prospect_to_an_own_holder(mixed, team, path):
    seller, other = team
    prospect = make_prospect(seller)
    response = _assign(mixed, path, prospect, other)
    assert (response.status_code, error_of(response)) == (403, "assign_exceeds_actor")
    assert fresh(prospect).assignee_id == seller.pk


@pytest.mark.parametrize("path", [ONE, BULK])
def test_check_3_own_manager_may_hand_its_own_prospect_to_an_own_holder(mixed, team, path):
    seller, _ = team
    prospect = make_prospect(mixed.user)
    response = _assign(mixed, path, prospect, seller)
    assert response.status_code in (200, 204), response.content
    assert fresh(prospect).assignee_id == seller.pk


@pytest.mark.parametrize("path", [ONE, BULK])
def test_check_3_does_not_apply_to_an_assignee_who_holds_everything_at_all(mixed, team, path):
    seller, _ = team
    lead_user = staff("lead2@example.test", LEAD)
    prospect = make_prospect(seller)
    response = _assign(mixed, path, prospect, lead_user)  # the assignee gains nothing from the assignment
    assert response.status_code == 200, response.content
    assert fresh(prospect).assignee_id == lead_user.pk


def test_check_3_at_creation_the_actor_must_hold_the_assignees_own_permissions(clock, team):
    seller, _ = team
    actor = sign_in(clock, "blind-lead@example.test", {"crm.manage": "all", "crm.assign": "all"})  # no crm.view
    response = _assign(actor, CREATE, None, seller)
    assert (response.status_code, error_of(response)) == (403, "assign_exceeds_actor")
    assert Prospect.objects.count() == 0  # guard: unscoped-ok: test


def test_check_3_at_creation_a_new_prospect_is_covered_by_the_creators_own_scope(mixed, team):
    seller, _ = team
    response = _assign(mixed, CREATE, None, seller)
    assert response.status_code == 201, response.content
    assert response.json()["assignee"] == str(seller.pk)


def test_check_3_counts_a_pending_grant_of_the_assignee(clock, mixed, team):
    """Rule 3 looks at what the assignee WILL hold: a grant still in its delay counts."""
    from datetime import timedelta

    from django.utils import timezone

    from tests.rbac.conftest import give, make_role

    _, other = team
    viewer = staff("viewer@example.test", {"crm.view": "all"})
    give(viewer, make_role({"crm.manage": "own"}, effective_at=timezone.now() + timedelta(hours=24)))
    seller_prospect = make_prospect(other)
    response = _assign(mixed, ONE, seller_prospect, viewer)
    assert (response.status_code, error_of(response)) == (403, "assign_exceeds_actor")


# --- bulk: all or nothing, at most 50 ---------------------------------------------------------------------------------


def test_bulk_with_one_prospect_outside_the_actors_scope_is_refused_as_a_whole(mixed, team):
    seller, other = team
    mine = [make_prospect(mixed.user) for _ in range(3)]
    theirs = make_prospect(seller)
    items = [{"id": str(p.pk), "version": p.version} for p in [*mine, theirs]]
    response = mixed.send("post", "/api/crm/prospects/assign/", {"assignee": str(other.pk), "items": items})
    assert (response.status_code, error_of(response)) == (403, "assign_exceeds_actor")
    assert {fresh(p).assignee_id for p in mine} == {mixed.user.pk}
    assert fresh(theirs).assignee_id == seller.pk
    assert _assigned_events() == []


def test_bulk_with_one_stale_version_changes_nothing(clock, team):
    seller, _ = team
    lead = sign_in(clock, "lead@example.test", LEAD)
    rows = [make_prospect(lead.user) for _ in range(2)]
    items = [{"id": str(rows[0].pk), "version": 1}, {"id": str(rows[1].pk), "version": 9}]
    response = lead.send("post", "/api/crm/prospects/assign/", {"assignee": str(seller.pk), "items": items})
    assert (response.status_code, error_of(response)) == (409, "stale_version")
    assert {fresh(p).assignee_id for p in rows} == {lead.user.pk}


def test_bulk_takes_at_most_50_distinct_prospects(clock, team):
    seller, _ = team
    lead = sign_in(clock, "lead@example.test", LEAD)
    rows = [make_prospect(lead.user) for _ in range(51)]
    items = [{"id": str(p.pk), "version": 1} for p in rows]
    too_many = lead.send("post", "/api/crm/prospects/assign/", {"assignee": str(seller.pk), "items": items})
    assert too_many.status_code == 400
    twice = lead.send("post", "/api/crm/prospects/assign/", {"assignee": str(seller.pk), "items": items[:1] * 2})
    assert twice.status_code == 400
    empty = lead.send("post", "/api/crm/prospects/assign/", {"assignee": str(seller.pk), "items": []})
    assert empty.status_code == 400
    ok = lead.send("post", "/api/crm/prospects/assign/", {"assignee": str(seller.pk), "items": items[:50]})
    assert ok.json() == {"assigned": 50}
    assert Prospect.objects.filter(assignee=seller).count() == 50  # guard: unscoped-ok: test


def test_bulk_naming_a_prospect_the_actor_cannot_see_answers_404_for_all(clock, team):
    seller, other = team
    actor = sign_in(clock, "own-lead@example.test", {**SALES, "crm.assign": "all"})
    mine = make_prospect(actor.user)
    hidden = make_prospect(seller)
    items = [{"id": str(mine.pk), "version": 1}, {"id": str(hidden.pk), "version": 1}]
    response = actor.send("post", "/api/crm/prospects/assign/", {"assignee": str(other.pk), "items": items})
    assert response.status_code == 404
    assert str(hidden.pk) not in response.content.decode()
    assert fresh(mine).assignee_id == actor.user.pk


# --- what a successful assignment does and records -------------------------------------------------------------------


def test_a_lead_assigns_reassigns_and_unassigns_and_each_is_recorded(clock, team):
    seller, other = team
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(lead.user)
    assert _assign(lead, ONE, prospect, seller).json()["assignee"] == str(seller.pk)
    prospect = fresh(prospect)
    body = {"assignee": str(other.pk), "items": [{"id": str(prospect.pk), "version": prospect.version}]}
    assert lead.send("post", "/api/crm/prospects/assign/", body).json() == {"assigned": 1}
    prospect = fresh(prospect)
    assert _assign(lead, ONE, prospect, None).json()["assignee"] is None
    assert [e.details for e in _assigned_events()] == [
        {"assignee_id": str(seller.pk), "previous_assignee_id": str(lead.user.pk), "bulk": False, "followups_moved": 0},
        {"assignee_id": str(other.pk), "previous_assignee_id": str(seller.pk), "bulk": True, "followups_moved": 0},
        {"assignee_id": None, "previous_assignee_id": str(other.pk), "bulk": False, "followups_moved": 0},
    ]
    assert fresh(prospect).version == 4


def test_assigning_to_the_current_assignee_changes_nothing(clock, team):
    seller, _ = team
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(seller)
    assert _assign(lead, ONE, prospect, seller).json()["version"] == 1
    assert _assigned_events() == []


def test_reassigning_away_ends_the_old_assignees_access(clock, team):
    seller, _ = team
    lead = sign_in(clock, "lead@example.test", LEAD)
    own = sign_in(clock, "own@example.test", SALES)
    prospect = make_prospect(own.user)
    assert own.get(f"/api/crm/prospects/{prospect.pk}/").status_code == 200
    _assign(lead, ONE, prospect, seller)
    assert own.get(f"/api/crm/prospects/{prospect.pk}/").status_code == 404
    assert own.get("/api/crm/prospects/").json()["count"] == 0


def test_an_own_actor_who_hands_its_prospect_away_gets_an_empty_answer(clock, team):
    seller, _ = team
    actor = sign_in(clock, "own-lead@example.test", {**SALES, "crm.assign": "all"})
    prospect = make_prospect(actor.user)
    response = _assign(actor, ONE, prospect, seller)
    assert response.status_code == 204  # done, and no longer theirs to see
    assert fresh(prospect).assignee_id == seller.pk


def test_the_assignment_needs_the_version(clock, team):
    seller, _ = team
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(lead.user)
    missing = lead.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", {"assignee": str(seller.pk)})
    assert (missing.status_code, error_of(missing)) == (428, "version_required")
    stale = lead.send("post", f"/api/crm/prospects/{prospect.pk}/assign/", {"assignee": str(seller.pk), "version": 3})
    assert (stale.status_code, error_of(stale)) == (409, "stale_version")
    assert stale.json()["current"]["assignee"] == str(lead.user.pk)


def test_check_1_holds_in_the_service_too_and_the_refusal_is_recorded(clock):
    """The view's gate refuses first; the service checks again under the actor's row lock (a role lost meanwhile)."""
    from crm import services
    from crm.exceptions import Forbidden
    from tests.rbac.conftest import as_request

    actor = staff("manager@example.test", {"crm.view": "all", "crm.manage": "all"})
    prospect = make_prospect(actor, assignee=None)
    with pytest.raises(Forbidden) as refused:
        services.assign(actor, [(prospect.pk, 1)], assignee_id=actor.pk, request=as_request(actor))
    assert refused.value.get_codes() in ("permission_denied",)
    assert [e.details for e in _assigned_events("refused")] == [{"refusal": "permission_denied"}]
    assert fresh(prospect).assignee_id is None
