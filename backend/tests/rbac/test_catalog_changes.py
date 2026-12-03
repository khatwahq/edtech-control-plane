from dataclasses import replace

import pytest
from django.core.checks import Tags, run_checks

from rbac import catalog, services
from rbac.models import RolePermission
from tests.accounts.conftest import make_user

from .conftest import as_request, give, make_role, role_version

pytestmark = pytest.mark.django_db


def change(monkeypatch, key, **attrs):
    monkeypatch.setitem(catalog._registry, key, replace(catalog.get(key), **attrs))


def check_errors():
    return [e for e in run_checks(tags=[Tags.database], databases=["default"]) if e.id.startswith("rbac.")]


@pytest.mark.parametrize(
    ("stored", "allowed", "expected"), [("all", "own", {"users.manage": "own"}), ("own", "all", {})]
)
def test_catalog_bounds_every_grant_reader(owner, monkeypatch, stored, allowed, expected):
    key = "users.manage"
    role = make_role({key: stored})
    user, _ = make_user()
    give(user, role)
    change(monkeypatch, key, scopes=(allowed,))
    assert services.effective_permissions(user) == services.role_permissions(role) == expected
    assert {g["key"]: g["scope"] for g in services.role_grants(role)} == expected
    assert services._gained_dangerous({key: "own"}, [role]) == {}
    services.update_role(
        owner.user, role, description="metadata only", version=role_version(role), request=as_request(owner.user)
    )
    assert RolePermission.objects.get(role=role).scope == stored
    if expected:
        services.update_role(
            owner.user, role, permissions=expected, version=role_version(role), request=as_request(owner.user)
        )
        assert RolePermission.objects.get(role=role).scope == allowed


def test_unknown_stored_key_names_roles_and_grants_nothing(monkeypatch):
    key = "users.view"
    user, _ = make_user()
    roles = [make_role({key: "all"}, name=name) for name in ("Readers", "Viewers")]
    for role in roles:
        give(user, role)
    monkeypatch.delitem(catalog._registry, key)
    errors = check_errors()
    assert [(e.id, e.msg) for e in errors] == [
        ("rbac.E002", f"default: role {role.name!r}, permission {key!r} is unknown.") for role in roles
    ]
    assert all("data migration" in e.hint and "restore" in e.hint for e in errors)
    assert services.effective_permissions(user) == {}


def test_reclassified_key_requires_migration_before_grant(monkeypatch):
    key = "users.view"
    user, _ = make_user()
    role = make_role({key: "all"}, name="Readers")
    give(user, role)
    change(monkeypatch, key, dangerous=True)
    (error,) = check_errors()
    assert error.id == "rbac.E003" and role.name in error.msg and key in error.msg
    assert all(term in error.hint for term in ("data migration", "dangerous=True", "GRANT_DELAY_HOURS", "grant events"))
    assert (
        services.effective_permissions(user) == services.held_permissions(user) == services.role_permissions(role) == {}
    )
    assert services.role_grants(role) == []


def test_role_create_and_update_snapshot_catalog_risk(owner, clock):
    owner.step_up(clock)
    created = owner.send("post", "/api/roles/", {"name": "Operators", "permissions": {"roles.manage": "all"}})
    assert created.status_code == 201
    role_id = created.json()["id"]
    owner.step_up(clock)
    updated = owner.send(
        "patch",
        f"/api/roles/{role_id}/",
        {"version": 1, "permissions": {"roles.manage": "all", "users.manage": "all", "users.view": "all"}},
    )
    assert updated.status_code == 200
    assert dict(RolePermission.objects.filter(role_id=role_id).values_list("permission", "dangerous")) == {
        "roles.manage": True,
        "users.manage": True,
        "users.view": False,
    }
