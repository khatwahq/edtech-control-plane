"""Optimistic concurrency for whole-list writes (phase 1 PR 3g): a role edit names ``Role.version`` and a role
assignment names the user's ``roles_version``; a stale one is refused with 409 and changes nothing. The races run on
real database connections (threads, each with its own connection); the hooks only pause one thread at a chosen point,
after its version check and with its locks held, so the other writer reads the same version and then waits."""

from __future__ import annotations

import json

import pytest

from accounts.models import StaffUser
from rbac import services as rbac
from rbac.exceptions import StaleVersion
from rbac.models import Role
from tests.accounts.conftest import make_user
from tests.accounts.test_review_blockers import _run_named

from .conftest import give, make_role, role_version, roles_version, sign_in
from .test_staff_races import RACE, _join, _lock_waiters, _pause_after, _request, _wait_until

# --- (a) two writers on the same version: the second is refused, the first one's change survives ----------------------


@RACE
def test_a_role_edit_made_on_a_version_another_edit_replaced_is_refused_and_the_first_edit_survives(monkeypatch):
    first, _ = make_user("first-v1@example.test", owner=True)
    second, _ = make_user("second-v1@example.test", owner=True)
    role = make_role({"users.view": "all"}, name="Shared v1")
    seen = role_version(role)  # both administrators opened the role at this version
    entered, release = _pause_after(monkeypatch, rbac, "require_session", "first")
    results: dict = {}
    editing = _run_named(
        "first",
        lambda: rbac.update_role(
            first, role, permissions={"users.view": "all", "audit.view": "all"}, version=seen, request=_request(first)
        ),
        results,
    )
    assert entered.wait(timeout=10)  # the first edit passed its version check and holds the role-edit locks
    replacing = _run_named(
        "second",
        lambda: rbac.update_role(second, role, permissions={}, version=seen, request=_request(second)),
        results,
    )
    _wait_until(lambda: _lock_waiters() >= 1, "the second edit to wait on the role-edit lock")
    release.set()
    _join(editing, replacing)
    assert isinstance(results["first"], Role), results["first"]
    assert isinstance(results["second"], StaleVersion), results["second"]
    assert rbac.role_permissions(Role.objects.get(pk=role.pk)) == {"users.view": "all", "audit.view": "all"}
    assert role_version(role) == seen + 1


@RACE
def test_a_role_assignment_made_on_a_version_another_one_replaced_is_refused_and_the_first_survives(monkeypatch):
    first, _ = make_user("first-v2@example.test", owner=True)
    second, _ = make_user("second-v2@example.test", owner=True)
    target, _ = make_user("target-v2@example.test")
    kept, replacement = make_role({}, name="Kept v2"), make_role({}, name="Replacement v2")
    seen = roles_version(target)
    entered, release = _pause_after(monkeypatch, rbac, "require_session", "first")
    results: dict = {}
    assigning = _run_named(
        "first", lambda: rbac.set_roles(first, target, [kept], version=seen, request=_request(first)), results
    )
    assert entered.wait(timeout=10)  # the first assignment passed its version check and holds the target's row
    replacing = _run_named(
        "second",
        lambda: rbac.set_roles(second, target, [replacement], version=seen, request=_request(second)),
        results,
    )
    _wait_until(lambda: _lock_waiters() >= 1, "the second assignment to wait on the target's account row")
    release.set()
    _join(assigning, replacing)
    assert results["first"] is not None and not isinstance(results["first"], Exception), results["first"]
    assert isinstance(results["second"], StaleVersion), results["second"]
    assert rbac.roles_of(target) == [kept]
    assert roles_version(target) == seen + 1


# --- (b) a step-up retry replays the original version: a change made meanwhile wins -----------------------------------


@pytest.fixture
def manager(db, clock):
    """Holds users.manage and roles.manage (both dangerous), so the escalation rule lets them grant them."""
    return sign_in(clock, "manager-v@example.test", {"users.manage": "all", "roles.manage": "all", "users.view": "all"})


def test_a_role_assignment_replayed_after_the_step_up_is_refused_when_the_roles_changed_meanwhile(
    manager, owner, clock
):
    target, _ = make_user("target-v3@example.test")
    dangerous, plain = make_role({"roles.manage": "all"}), make_role({})
    path = f"/api/users/{target.pk}/roles/"
    original = {"version": roles_version(target), "roles": [str(dangerous.pk)]}
    asked = manager.send("put", path, original)
    assert asked.status_code == 403 and asked.json()["code"] == "step_up_required"
    # while the manager types their code, an Owner changes the same user's roles
    assert owner.send("put", path, {"version": original["version"], "roles": [str(plain.pk)]}).status_code == 200
    manager.step_up(clock)
    replay = manager.send("put", path, original)  # the data layer retries the request exactly as it was
    assert replay.status_code == 409, replay.content
    body = replay.json()
    assert body["code"] == "stale_version" and body["version"] == original["version"] + 1
    assert body["current"]["roles_version"] == body["version"]
    assert [role["id"] for role in body["current"]["roles"]] == [str(plain.pk)]
    assert rbac.roles_of(target) == [plain]
    # the refusal did not spend the proof: saving again on the current version needs no second code
    again = manager.send("put", path, {"version": body["version"], "roles": [str(plain.pk), str(dangerous.pk)]})
    assert again.status_code == 200, again.content
    assert {role.pk for role in rbac.roles_of(target)} == {plain.pk, dangerous.pk}


def test_a_role_edit_replayed_after_the_step_up_is_refused_when_the_role_changed_meanwhile(manager, owner, clock):
    role = make_role({"users.view": "all"})
    path = f"/api/roles/{role.pk}/"
    original = {"version": role_version(role), "permissions": {"users.view": "all", "users.manage": "all"}}
    asked = manager.send("patch", path, original)
    assert asked.status_code == 403 and asked.json()["code"] == "step_up_required"
    meanwhile = owner.send("patch", path, {"version": original["version"], "permissions": {}})
    assert meanwhile.status_code == 200
    manager.step_up(clock)
    replay = manager.send("patch", path, original)
    assert replay.status_code == 409, replay.content
    body = replay.json()
    assert body["code"] == "stale_version" and body["version"] == original["version"] + 1
    assert body["current"]["permissions"] == [] and body["current"]["version"] == body["version"]
    assert rbac.role_permissions(Role.objects.get(pk=role.pk)) == {}


# --- (c) a write that names no version is refused ---------------------------------------------------------------------


def test_a_role_edit_or_assignment_without_a_version_is_refused_and_changes_nothing(owner):
    role = make_role({"users.view": "all"})
    target, _ = make_user("target-v4@example.test")
    edit = owner.send("patch", f"/api/roles/{role.pk}/", {"permissions": {}})
    assign = owner.send("put", f"/api/users/{target.pk}/roles/", {"roles": [str(role.pk)]})
    for response in (edit, assign):
        assert response.status_code == 428, response.content
        assert response.json()["code"] == "version_required"
    assert rbac.role_permissions(Role.objects.get(pk=role.pk)) == {"users.view": "all"}
    assert rbac.roles_of(target) == []
    assert (role_version(role), roles_version(target)) == (1, 1)


# --- (d) a refused, failed or no-op write keeps the version -----------------------------------------------------------


def test_refused_and_no_op_writes_keep_the_version_and_a_change_raises_it_by_one(manager, owner):
    role = make_role({"users.view": "all"})
    target, _ = make_user("target-v5@example.test")
    role_path, user_path = f"/api/roles/{role.pk}/", f"/api/users/{target.pk}/roles/"
    unchanged = owner.send("patch", role_path, {"version": 1, "permissions": {"users.view": "all"}, "name": role.name})
    assert unchanged.status_code == 200 and unchanged.json()["version"] == 1
    refused = manager.send("patch", role_path, {"version": 1, "permissions": {"audit.view": "all"}})  # not held
    assert refused.status_code == 403 and refused.json()["code"] == "escalation"
    stepped = manager.send("patch", role_path, {"version": 1, "permissions": {"users.manage": "all"}})
    assert stepped.status_code == 403 and stepped.json()["code"] == "step_up_required"
    taken = owner.send("patch", role_path, {"version": 1, "name": "  "})
    assert taken.status_code == 400
    assert role_version(role) == 1 and rbac.role_permissions(Role.objects.get(pk=role.pk)) == {"users.view": "all"}
    assert owner.send("put", user_path, {"version": 1, "roles": []}).status_code == 200  # no-op
    dangerous = manager.send("put", user_path, {"version": 1, "roles": [str(make_role({"roles.manage": "all"}).pk)]})
    assert dangerous.status_code == 403 and dangerous.json()["code"] == "step_up_required"
    assert roles_version(target) == 1 and rbac.roles_of(target) == []
    renamed = owner.send("patch", role_path, {"version": 1, "description": "now described"})
    assert renamed.status_code == 200 and renamed.json()["version"] == 2
    assigned = owner.send("put", user_path, {"version": 1, "roles": [str(role.pk)]})
    assert assigned.status_code == 200 and assigned.json()["roles_version"] == 2


# --- (e) a role's version and a user's role-set version move independently --------------------------------------------


def test_editing_a_role_keeps_its_holders_assignment_version_and_assigning_it_keeps_the_role_version(owner):
    role = make_role({"users.view": "all"})
    holder, _ = make_user("holder-v6@example.test")
    give(holder, role)
    other, _ = make_user("other-v6@example.test")
    edited = owner.send("patch", f"/api/roles/{role.pk}/", {"version": 1, "permissions": {"audit.view": "all"}})
    assert edited.status_code == 200 and edited.json()["version"] == 2
    assert roles_version(holder) == 1  # a form showing the holder's roles is still current
    assigned = owner.send("put", f"/api/users/{other.pk}/roles/", {"version": 1, "roles": [str(role.pk)]})
    assert assigned.status_code == 200 and assigned.json()["roles_version"] == 2
    assert role_version(role) == 2  # a form editing the role is still current
    assert roles_version(holder) == 1


def test_every_path_that_replaces_a_role_set_raises_its_version(owner):
    """A reinvitation and the host Owner commands also replace a user's roles: an open assignment form is then stale."""
    from rbac import staff

    from .conftest import as_request

    gone, _ = make_user("gone-v7@example.test")
    StaffUser.objects.filter(pk=gone.pk).update(is_active=False)
    staff.reinvite(owner.user, StaffUser.objects.get(pk=gone.pk), roles=[make_role({})], request=as_request(owner.user))
    assert roles_version(gone) == 2
    promoted, _ = make_user("promoted-v7@example.test")
    rbac.promote_owner_on_host(promoted)
    assert roles_version(promoted) == 2
    rbac.remove_owner_on_host(StaffUser.objects.get(pk=promoted.pk), None)
    assert roles_version(promoted) == 3


# --- (f) the version is compared only after the authorization checks --------------------------------------------------


def _refusal(response) -> tuple:
    return response.status_code, json.dumps(response.json(), sort_keys=True)


def test_an_actor_who_may_not_act_gets_the_same_refusal_whatever_version_they_send(db, clock):
    sign_in(clock, "owner-v8@example.test", owner=True)
    manager = sign_in(clock, "manager-v8@example.test", {"users.manage": "all", "users.view": "all"})
    stronger, _ = make_user("stronger-v8@example.test")  # holds roles.manage, which the manager does not
    give(stronger, make_role({"roles.manage": "all"}))
    path = f"/api/users/{stronger.pk}/roles/"
    answers = {
        _refusal(manager.send("put", path, body))
        for body in ({"roles": []}, {"roles": [], "version": 1}, {"roles": [], "version": 7})
    }
    assert len(answers) == 1, answers  # missing, current and stale: one answer, which says nothing about the state
    status, text = answers.pop()
    body = json.loads(text)
    assert status == 403 and body["code"] == "not_a_subset" and set(body) == {"status", "code", "message", "fields"}
    assert roles_version(stronger) == 1

    editor = sign_in(clock, "editor-v8@example.test", {"roles.manage": "all"})
    guarded = make_role({"audit.view": "all"})  # the editor cannot strip what they could not grant
    answers = {
        _refusal(editor.send("patch", f"/api/roles/{guarded.pk}/", body))
        for body in ({"permissions": {}}, {"permissions": {}, "version": 1}, {"permissions": {}, "version": 9})
    }
    assert len(answers) == 1, answers
    status, text = answers.pop()
    body = json.loads(text)
    assert status == 403 and body["code"] == "escalation" and set(body) == {"status", "code", "message", "fields"}
    assert role_version(guarded) == 1
