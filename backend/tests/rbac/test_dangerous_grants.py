"""Dangerous grants (rule 6): fresh step-up, 24 h delay by either path, Owner notices, the Owner's immediate option;
removal revokes sessions (SECURITY §5.1); /api/me/ reports effective and pending permissions; every change is audited
(rule 7)."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from audit.models import AuditEvent
from rbac import services
from rbac.models import RolePermission, UserRole
from tests.accounts.conftest import make_user

from .conftest import DANGEROUS, give, make_role, past, role_version, roles_version, sign_in

pytestmark = pytest.mark.django_db


def _events(caplog, action: str) -> list[dict]:
    out = []
    for record in caplog.records:
        message = record.getMessage()
        if message.startswith("audit "):
            event = json.loads(message[len("audit ") :])
            if event["action"] == action:
                out.append(event)
    return out


@pytest.fixture
def manager(clock):
    """Holds users.manage and roles.manage (both dangerous), so the escalation rule lets them grant them."""
    return sign_in(clock, "manager@example.test", {"users.manage": "all", "roles.manage": "all", "users.view": "all"})


# --- step-up ----------------------------------------------------------------------------------------------------------


def test_assigning_a_dangerous_role_needs_a_fresh_step_up(manager, clock, owner):
    target, _ = make_user("target@example.test")
    role = make_role({"roles.manage": "all"})
    path = f"/api/users/{target.pk}/roles/"
    response = manager.send("put", path, {"version": roles_version(target), "roles": [str(role.pk)]})
    assert response.status_code == 403 and response.json() == {
        "status": 403,
        "code": "step_up_required",
        "message": "Confirm with a code from your authenticator.",
        "fields": {},
        "purpose": DANGEROUS,
    }
    assert not UserRole.objects.filter(user=target).exists()
    manager.step_up(clock, purpose="step_up.test")  # a proof for another purpose does not count
    assert manager.send("put", path, {"version": roles_version(target), "roles": [str(role.pk)]}).status_code == 403
    manager.step_up(clock)
    assert manager.send("put", path, {"version": roles_version(target), "roles": [str(role.pk)]}).status_code == 200
    assert (
        manager.send("put", path, {"version": roles_version(target), "roles": []}).status_code == 200
    )  # removal: no step-up
    manager_role_change = manager.send("put", path, {"version": roles_version(target), "roles": [str(role.pk)]})
    assert manager_role_change.status_code == 403  # the proof was used once


def test_non_dangerous_grants_need_no_step_up(manager):
    target, _ = make_user("target@example.test")
    role = make_role({"users.view": "all"})
    assert (
        manager.send(
            "put", f"/api/users/{target.pk}/roles/", {"version": roles_version(target), "roles": [str(role.pk)]}
        ).status_code
        == 200
    )
    created = manager.send("post", "/api/roles/", {"name": "Readers", "permissions": {"users.view": "all"}})
    assert created.status_code == 201


def test_putting_a_dangerous_permission_into_a_role_needs_a_step_up(manager, clock):
    body = {"name": "Admins", "permissions": {"roles.manage": "all"}}
    assert manager.send("post", "/api/roles/", body).json()["purpose"] == DANGEROUS
    target = make_role({})
    edit = manager.send(
        "patch", f"/api/roles/{target.pk}/", {"version": role_version(target), "permissions": {"users.manage": "all"}}
    )
    assert edit.json()["purpose"] == DANGEROUS
    manager.step_up(clock)
    assert manager.send("post", "/api/roles/", body).status_code == 201


def test_a_refused_request_does_not_spend_the_step_up_proof(manager, clock):
    manager.step_up(clock)
    target, _ = make_user("stronger@example.test")
    give(target, make_role({"sessions.revoke_any": "all"}))
    refused = manager.send(
        "put",
        f"/api/users/{target.pk}/roles/",
        {"version": roles_version(target), "roles": [str(make_role({"roles.manage": "all"}).pk)]},
    )
    assert refused.status_code == 403 and refused.json()["code"] == "not_a_subset"
    other, _ = make_user("other@example.test")
    ok = manager.send(
        "put",
        f"/api/users/{other.pk}/roles/",
        {"version": roles_version(other), "roles": [str(make_role({"roles.manage": "all"}).pk)]},
    )
    assert ok.status_code == 200, ok.content


# --- the 24 h delay, both paths ---------------------------------------------------------------------------------------


def test_a_dangerous_role_reaches_the_user_after_24_hours_and_owners_are_told(
    manager, clock, owner, django_capture_on_commit_callbacks
):
    target_actor = sign_in(clock, "target@example.test", {"users.view": "all"})
    role = make_role({"users.view": "all", "roles.manage": "all"})
    manager.step_up(clock)
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        response = manager.send(
            "put",
            f"/api/users/{target_actor.user.pk}/roles/",
            {"version": roles_version(target_actor.user), "roles": [str(role.pk)]},
        )
    assert response.status_code == 200
    assignment = UserRole.objects.get(user=target_actor.user)
    assert timedelta(hours=23, minutes=59) < assignment.effective_at - timezone.now() <= timedelta(hours=24)
    assert owner.user.email in {m.to[0] for m in mail.outbox}  # all Owners notified
    me = target_actor.get("/api/me/").json()  # nothing dangerous was lost: the session stays
    assert me["permissions"] == {"users.view": "all"}  # the non-dangerous one at once
    assert [p["key"] for p in me["pending_permissions"]] == ["roles.manage"]
    UserRole.objects.filter(pk=assignment.pk).update(effective_at=past())
    assert target_actor.get("/api/me/").json()["permissions"] == {"users.view": "all", "roles.manage": "all"}


def test_a_dangerous_permission_added_to_an_existing_role_waits_24_hours_for_every_holder(
    manager, clock, owner, django_capture_on_commit_callbacks
):
    role = make_role({"users.view": "all"})
    holder, _ = make_user("holder@example.test")
    give(holder, role)
    manager.step_up(clock)
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        response = manager.send(
            "patch",
            f"/api/roles/{role.pk}/",
            {"version": role_version(role), "permissions": {"users.view": "all", "users.manage": "all"}},
        )
    assert response.status_code == 200, response.content
    row = RolePermission.objects.get(role=role, permission="users.manage")
    assert row.effective_at - timezone.now() > timedelta(hours=23, minutes=59)
    assert row.added_by == manager.user  # counts as a grant by its adder (rule 11)
    assert services.effective_permissions(holder) == {"users.view": "all"}
    assert [p["key"] for p in services.pending_permissions(holder)] == ["users.manage"]
    assert owner.user.email in {m.to[0] for m in mail.outbox}
    RolePermission.objects.filter(pk=row.pk).update(effective_at=past())
    assert services.effective_permissions(holder) == {"users.view": "all", "users.manage": "all"}


def test_widening_a_dangerous_permission_is_remove_then_add(owner, clock):
    from rbac import catalog

    catalog._registry["users.manage"] = catalog.Permission(
        "users.manage", "x", ("all", "own"), True, "rbac"
    )  # a dangerous permission with both scopes, for this test only
    try:
        role = make_role({"users.manage": "own"})
        owner.step_up(clock)
        response = owner.send(
            "patch", f"/api/roles/{role.pk}/", {"version": role_version(role), "permissions": {"users.manage": "all"}}
        )
        assert response.status_code == 400 and response.json()["code"] == "remove_then_add"
    finally:
        catalog._registry["users.manage"] = catalog.Permission(
            "users.manage", "Manage staff users: assign roles (later: invite, deactivate)", ("all",), True, "rbac"
        )


def test_an_owner_can_make_a_grant_immediate_with_a_reason(
    owner, clock, caplog, manager, django_capture_on_commit_callbacks
):
    target, _ = make_user("target@example.test")
    role = make_role({"roles.manage": "all"})
    path = f"/api/users/{target.pk}/roles/"
    owner.step_up(clock)
    short = owner.send(
        "put", path, {"version": roles_version(target), "roles": [str(role.pk)], "immediate": True, "reason": "now"}
    )
    assert short.status_code == 400 and short.json()["code"] == "reason_required"
    manager.step_up(clock)
    not_owner = manager.send(
        "put",
        path,
        {
            "version": roles_version(target),
            "roles": [str(role.pk)],
            "immediate": True,
            "reason": "an urgent need today",
        },
    )
    assert not_owner.status_code == 403 and not_owner.json()["code"] == "owner_only"
    with caplog.at_level("INFO"), django_capture_on_commit_callbacks(execute=True):
        ok = owner.send(
            "put",
            path,
            {
                "version": roles_version(target),
                "roles": [str(role.pk)],
                "immediate": True,
                "reason": "an urgent need today",
            },
        )
    assert ok.status_code == 200, ok.content
    assert services.effective_permissions(target) == {"roles.manage": "all"}
    [immediate] = AuditEvent.objects.filter(action="grants.dangerous_wait_started", target_id=str(target.pk))
    assert immediate.details["immediate"] is True and immediate.details["reason_given"] is True
    assert "an urgent need today" not in str(AuditEvent.objects.values_list("details", flat=True))  # free text: never
    assert immediate.details["permissions"] == ["roles.manage"] and immediate.actor_id == owner.user.pk
    assert any("telegram critical" in r.getMessage() and "made immediate" in r.getMessage() for r in caplog.records)


def test_suspended_dangerous_permissions_are_not_effective(clock):
    user, _ = make_user("suspended@example.test", dangerous_suspended_until=timezone.now() + timedelta(hours=5))
    give(user, make_role({"users.view": "all", "roles.manage": "all"}))
    assert services.effective_permissions(user) == {"users.view": "all"}
    assert services.held_permissions(user) == {"users.view": "all", "roles.manage": "all"}


# --- removal: immediate, and it revokes sessions --------------------------------------------------------------------


def test_removing_a_dangerous_permission_from_a_role_revokes_its_holders_sessions(owner, clock):
    holder = sign_in(clock, "holder@example.test", {"users.view": "all", "users.manage": "all"})
    bystander = sign_in(clock, "bystander@example.test", {"users.view": "all"})
    response = owner.send(
        "patch",
        f"/api/roles/{holder.role.pk}/",
        {"version": role_version(holder.role), "permissions": {"users.view": "all"}},
    )
    assert response.status_code == 200
    assert holder.get("/api/me/").status_code == 401  # signed out at once
    assert bystander.get("/api/me/").status_code == 200
    assert services.effective_permissions(holder.user) == {"users.view": "all"}


def test_removing_a_non_dangerous_permission_keeps_sessions(owner, clock):
    holder = sign_in(clock, "holder@example.test", {"users.view": "all"})
    assert (
        owner.send(
            "patch", f"/api/roles/{holder.role.pk}/", {"version": role_version(holder.role), "permissions": {}}
        ).status_code
        == 200
    )
    assert holder.get("/api/me/").status_code == 200
    assert holder.get("/api/me/").json()["permissions"] == {}


def test_moving_a_user_off_a_dangerous_role_revokes_their_sessions(owner, clock):
    holder = sign_in(clock, "holder@example.test", {"users.manage": "all"})
    response = owner.send(
        "put",
        f"/api/users/{holder.user.pk}/roles/",
        {"version": roles_version(holder.user), "roles": [str(make_role({}).pk)]},
    )
    assert response.status_code == 200
    assert holder.get("/api/me/").status_code == 401


def test_deleting_a_role_in_use_is_refused(owner, clock):
    holder = sign_in(clock, "holder@example.test", {"users.view": "all"})
    response = owner.send("delete", f"/api/roles/{holder.role.pk}/")
    assert response.status_code == 409 and response.json()["code"] == "role_in_use"


# --- audit (rule 7) ---------------------------------------------------------------------------------------------------


def test_every_role_permission_and_assignment_change_is_audited(owner, clock, caplog):
    target, _ = make_user("target@example.test")
    with caplog.at_level("INFO"):
        created = owner.send("post", "/api/roles/", {"name": "Readers", "permissions": {"users.view": "all"}}).json()
        path = f"/api/roles/{created['id']}/"
        owner.send(
            "patch",
            path,
            {
                "version": role_version(created["id"]),
                "name": "Viewers",
                "permissions": {"users.view": "all", "audit.view": "all"},
            },
        )
        owner.send("patch", path, {"version": role_version(created["id"]), "permissions": {"audit.view": "all"}})
        owner.send(
            "put", f"/api/users/{target.pk}/roles/", {"version": roles_version(target), "roles": [created["id"]]}
        )
        owner.send("put", f"/api/users/{target.pk}/roles/", {"version": roles_version(target), "roles": []})
        owner.send("delete", path)
    events = list(AuditEvent.objects.order_by("seq"))
    assert [e.action for e in events if e.outcome == "success" and e.action.startswith(("roles.", "users.roles"))] == [
        "roles.created",
        "roles.updated",
        "roles.updated",
        "users.roles_set",
        "users.roles_set",
        "roles.deleted",
    ]
    assert all(e.actor_id == owner.user.pk for e in events if e.action.startswith(("roles.", "users.roles")))
    created, renamed, narrowed, given, taken, deleted = (
        e for e in events if e.action.startswith(("roles.", "users.roles"))
    )
    assert created.details == {"permissions_after": ["users.view:all"]}
    assert renamed.details["renamed"] is True and narrowed.details["renamed"] is False
    assert renamed.details["permissions_before"] == ["users.view:all"]
    assert renamed.details["permissions_after"] == ["audit.view:all", "users.view:all"]
    assert narrowed.details["permissions_after"] == ["audit.view:all"]
    assert given.details["roles_before"] == [] and given.details["roles_after"] == [created.target_id]
    assert given.details["permissions_after"] == ["audit.view:all"]
    assert taken.details["roles_before"] == [created.target_id] and taken.details["roles_after"] == []
    assert deleted.details == {"permissions_before": ["audit.view:all"]}
    stored = str(list(AuditEvent.objects.values_list("details", flat=True)))
    assert "Readers" not in stored and "Viewers" not in stored  # role names are free text: never stored


def test_beat_records_grant_became_effective_once(caplog):
    user, _ = make_user("late@example.test")
    role = make_role({})
    RolePermission.objects.create(
        role=role, permission="roles.manage", dangerous=True, scope="all", effective_at=past(1)
    )
    UserRole.objects.create(user=user, role=role, effective_at=past(1))
    with caplog.at_level("INFO"):
        assert services.record_effective_grants() == 2
        assert services.record_effective_grants() == 0
    assert AuditEvent.objects.filter(action="grants.became_effective").count() == 2


# --- /api/me/ ---------------------------------------------------------------------------------------------------------


def test_me_reports_role_and_effective_permissions(clock):
    actor = sign_in(clock, "viewer@example.test", {"users.view": "all"})
    body = actor.get("/api/me/").json()
    assert body["roles"] == [{"id": str(actor.role.pk), "name": actor.role.name, "is_system": False}]
    assert body["permissions"] == {"users.view": "all"} and body["pending_permissions"] == []
    assert set(body) == {
        "id",
        "email",
        "name",
        "roles",
        "permissions",
        "pending_permissions",
        "dangerous_suspended_until",
        "step_up",  # the grace window and the always-ask list (session UX)
    }
