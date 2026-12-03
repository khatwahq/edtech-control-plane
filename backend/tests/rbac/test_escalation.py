"""No escalation (rules 3, 4, 9), the Owner role (rule 5) and mass assignment, through the API."""

from __future__ import annotations

import pytest

from rbac import services
from rbac.models import Role, RolePermission, UserRole
from tests.accounts.conftest import make_user

from .conftest import give, make_role, sign_in

pytestmark = pytest.mark.django_db


def _error_of(response) -> str:
    return response.json().get("code")


# --- rule 3: you grant only what you hold, at that scope or narrower ------------------------------------------------

ESCALATIONS = [
    # (actor's permissions, what they try to put into a new role)
    ({"roles.manage": "all"}, {"users.view": "all"}),
    ({"roles.manage": "all"}, {"users.manage": "all"}),
    ({"roles.manage": "all"}, {"sessions.revoke_any": "all"}),
    ({"roles.manage": "all", "users.view": "all"}, {"users.view": "all", "audit.view": "all"}),
    ({"roles.manage": "all", "users.view": "all"}, {"users.view": "all", "users.manage": "all"}),
]


@pytest.mark.parametrize(("held", "wanted"), ESCALATIONS)
def test_cannot_create_a_role_with_a_permission_you_lack(clock, held, wanted):
    actor = sign_in(clock, "admin@example.test", held)
    response = actor.send("post", "/api/roles/", {"name": "Sneaky", "permissions": wanted})
    assert response.status_code == 403 and _error_of(response) == "escalation", response.content
    assert not Role.objects.filter(name="Sneaky").exists()


@pytest.mark.parametrize(("held", "wanted"), ESCALATIONS)
def test_cannot_add_a_permission_you_lack_to_an_existing_role(clock, held, wanted):
    actor = sign_in(clock, "admin@example.test", held)
    target = make_role({})
    response = actor.send("patch", f"/api/roles/{target.pk}/", {"permissions": wanted})
    assert response.status_code == 403 and _error_of(response) == "escalation", response.content
    assert not RolePermission.objects.filter(role=target).exists()


@pytest.mark.parametrize(("held", "wanted"), ESCALATIONS)
def test_cannot_assign_a_role_holding_a_permission_you_lack(clock, held, wanted):
    actor = sign_in(
        clock, "admin@example.test", {**held, "users.manage": "all"} if "users.manage" not in wanted else held
    )
    target, _ = make_user("target@example.test")
    role = make_role(wanted)
    response = actor.send("put", f"/api/users/{target.pk}/roles/", {"roles": [str(role.pk)]})
    assert response.status_code == 403, response.content
    assert _error_of(response) in {"escalation", "permission_denied"}, response.content
    assert not UserRole.objects.filter(user=target).exists()


def test_scope_counts_own_does_not_grant_all(clock):
    actor = sign_in(clock, "admin@example.test", {"roles.manage": "all", "scopedapp.notes_view": "own"})
    wider = actor.send("post", "/api/roles/", {"name": "Wider", "permissions": {"scopedapp.notes_view": "all"}})
    assert wider.status_code == 403 and _error_of(wider) == "escalation"
    same = actor.send("post", "/api/roles/", {"name": "Same", "permissions": {"scopedapp.notes_view": "own"}})
    assert same.status_code == 201, same.content


def test_cannot_edit_or_delete_a_role_that_holds_more_than_you(clock):
    actor = sign_in(clock, "admin@example.test", {"roles.manage": "all"})
    stronger = make_role({"users.view": "all"})
    for method, body in (("patch", {"description": "x"}), ("patch", {"permissions": {}}), ("delete", None)):
        response = actor.send(method, f"/api/roles/{stronger.pk}/", body)
        assert response.status_code == 403 and _error_of(response) == "escalation", (method, response.content)
    assert RolePermission.objects.filter(role=stronger, permission="users.view").exists()


def test_cannot_change_the_roles_of_a_user_who_holds_more_than_you(clock):
    """Rule 9, pending grants included: a user about to receive more than you cannot be acted on."""
    actor = sign_in(clock, "manager@example.test", {"users.manage": "all"})
    target, _ = make_user("stronger@example.test")
    give(target, make_role({"roles.manage": "all"}, effective_at=services.timezone.now() + services.grant_delay()))
    response = actor.send("put", f"/api/users/{target.pk}/roles/", {"roles": []})
    assert response.status_code == 403 and _error_of(response) == "not_a_subset", response.content
    assert UserRole.objects.filter(user=target).exists()


def test_invalid_permission_keys_and_scopes_are_refused(clock):
    actor = sign_in(clock, "admin@example.test", {"roles.manage": "all"})
    unknown = actor.send("post", "/api/roles/", {"name": "X", "permissions": {"nothing.registered": "all"}})
    assert unknown.status_code == 400 and _error_of(unknown) == "unknown_permission"
    scope = actor.send("post", "/api/roles/", {"name": "Y", "permissions": {"roles.manage": "own"}})
    assert scope.status_code == 400 and _error_of(scope) == "invalid_scope"
    bad = actor.send("post", "/api/roles/", {"name": "Z", "permissions": {"roles.manage": "none"}})
    assert bad.status_code == 400


# --- rule 4: not your own role ----------------------------------------------------------------------------------------


def test_cannot_edit_or_delete_your_own_role(clock):
    actor = sign_in(clock, "admin@example.test", {"roles.manage": "all", "users.view": "all"})
    for method, body in (("patch", {"description": "mine"}), ("patch", {"permissions": {}}), ("delete", None)):
        response = actor.send(method, f"/api/roles/{actor.role.pk}/", body)
        assert response.status_code == 403 and _error_of(response) == "own_role", (method, response.content)


def test_cannot_change_your_own_role_or_raise_your_own_permissions(clock):
    actor = sign_in(clock, "admin@example.test", {"users.manage": "all", "roles.manage": "all"})
    bigger = make_role({"users.manage": "all", "roles.manage": "all"})
    for body in ({"roles": [str(bigger.pk)]}, {"roles": []}):
        response = actor.send("put", f"/api/users/{actor.user.pk}/roles/", body)
        assert response.status_code == 403 and _error_of(response) == "own_role", response.content
    assert UserRole.objects.get(user=actor.user).role == actor.role


def test_owner_cannot_change_their_own_role_either(owner):
    response = owner.send("put", f"/api/users/{owner.user.pk}/roles/", {"roles": []})
    assert response.status_code == 403
    assert services.holds_owner_role(owner.user)


# --- rule 5: the Owner role -------------------------------------------------------------------------------------------


def test_owner_role_cannot_be_edited_renamed_reduced_or_deleted(owner):
    owner_role = Role.objects.get(is_system=True)
    path = f"/api/roles/{owner_role.pk}/"
    for body in ({"name": "Boss"}, {"description": "x"}, {"permissions": {}}, {"permissions": {"users.view": "all"}}):
        response = owner.send("patch", path, body)
        assert response.status_code == 403 and _error_of(response) == "owner_role_locked", (body, response.content)
    response = owner.send("delete", path)
    assert response.status_code == 403 and _error_of(response) == "owner_role_locked"
    owner_role.refresh_from_db()
    assert owner_role.name == "Owner" and owner_role.is_system


def test_owner_role_holds_every_permission(owner):
    from rbac import catalog

    me = owner.get("/api/me/").json()
    assert me["permissions"] == {p.key: p.widest for p in catalog.permissions()}
    detail = owner.get(f"/api/roles/{Role.objects.get(is_system=True).pk}/").json()
    assert {p["key"] for p in detail["permissions"]} == catalog.keys() and detail["is_system"] is True


def test_nobody_assigns_the_owner_role_through_the_api(owner, clock):
    manager = sign_in(clock, "manager@example.test", {"users.manage": "all"})
    target, _ = make_user("target@example.test")
    owner_role = Role.objects.get(is_system=True)
    for actor in (owner, manager):
        owner.step_up(clock)  # a proof is there: the refusal is not about step-up
        response = actor.send("put", f"/api/users/{target.pk}/roles/", {"roles": [str(owner_role.pk)]})
        assert response.status_code in {403, 404}, response.content
        assert not services.holds_owner_role(target)
    mixed = {"roles": [str(make_role({}).pk), str(owner_role.pk)]}
    assert owner.send("put", f"/api/users/{target.pk}/roles/", mixed).status_code == 403
    assert services.roles_of(target) == []
    response = owner.send("put", f"/api/users/{target.pk}/roles/", {"roles": [str(owner_role.pk)]})
    assert response.status_code == 403 and _error_of(response) == "owner_role_locked"


def test_nobody_removes_or_changes_an_owner_through_the_api(owner, clock):
    other, _ = make_user("owner2@example.test", owner=True)
    plain = make_role({})
    for body in ({"roles": [str(plain.pk)]}, {"roles": []}):
        response = owner.send("put", f"/api/users/{other.pk}/roles/", body)
        assert response.status_code == 403 and _error_of(response) == "owner_role_locked", response.content
    assert services.holds_owner_role(other)


def test_owner_role_name_is_reserved(owner, clock):
    admin = sign_in(clock, "admin@example.test", {"roles.manage": "all"})
    response = admin.send("post", "/api/roles/", {"name": " owner ", "permissions": {}})
    assert response.status_code == 409 and _error_of(response) == "name_taken"


# --- mass assignment --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {"is_system": True},
        {"id": "00000000-0000-0000-0000-000000000001"},
        {"holders": 3},
        {"created_at": "2020-01-01T00:00:00Z"},
        {"is_owner": True},
    ],
)
def test_role_serializers_refuse_unknown_fields(owner, extra):
    created = owner.send("post", "/api/roles/", {"name": "Plain", "permissions": {}, **extra})
    assert created.status_code == 400 and set(extra) <= set(created.json()["fields"]), created.content
    role = make_role({})
    edited = owner.send("patch", f"/api/roles/{role.pk}/", {"description": "x", **extra})
    assert edited.status_code == 400, edited.content
    assert not Role.objects.filter(is_system=True).exclude(name="Owner").exists()
    assert Role.objects.filter(is_system=True).count() == 1


@pytest.mark.parametrize(
    "extra",
    [
        {"assigned_by": "00000000-0000-0000-0000-000000000001"},
        {"effective_at": "2020-01-01T00:00:00Z"},
        {"is_system": True},
        {"user": "00000000-0000-0000-0000-000000000001"},
        {"email": "x@example.test"},
    ],
)
def test_assignment_serializer_refuses_unknown_fields(owner, extra):
    target, _ = make_user("target@example.test")
    response = owner.send("put", f"/api/users/{target.pk}/roles/", {"roles": [str(make_role({}).pk)], **extra})
    assert response.status_code == 400, response.content
    assert not UserRole.objects.filter(user=target).exists()


def test_user_endpoints_are_read_only(owner):
    target, _ = make_user("target@example.test")
    for method in ("post", "put", "patch", "delete"):
        response = owner.send(method, f"/api/users/{target.pk}/", {"email": "evil@example.test", "is_active": False})
        assert response.status_code == 405
    target.refresh_from_db()
    assert target.email == "target@example.test" and target.is_active


@pytest.mark.parametrize(
    ("serializer_name", "data"),
    [
        ("RoleCreateSerializer", {"name": "Readers", "permissions": {}}),
        ("RoleUpdateSerializer", {"name": "Readers"}),
        ("RolesSetSerializer", {"roles": []}),
    ],
)
def test_closed_input_schema_rejects_extra_fields(serializer_name, data):
    from rbac import serializers

    serializer = getattr(serializers, serializer_name)(data={**data, "unexpected": True})
    assert not serializer.is_valid()
    assert serializer.errors == {"unexpected": ["Unknown field."]}
