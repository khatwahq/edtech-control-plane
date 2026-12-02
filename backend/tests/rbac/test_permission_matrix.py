"""The permission matrix of every new route and method: anonymous, no role, each phase-1 permission, and the Owner."""

from __future__ import annotations

import pytest

from rbac.models import Role
from tests.guards.runtime_checks import METHODS

from .conftest import make_role, sign_in

pytestmark = pytest.mark.django_db

KINDS = ("none", "users.view", "users.manage", "roles.manage", "owner")
READ_ROLES = {"users.view", "users.manage", "roles.manage", "owner"}
READ_USERS = {"users.view", "users.manage", "owner"}
MANAGE_ROLES = {"roles.manage", "owner"}
MANAGE_USERS = {"users.manage", "owner"}


@pytest.fixture
def actors(clock):
    out = {}
    for kind in KINDS:
        email = f"{kind.replace('.', '-')}@example.test"
        if kind == "owner":
            out[kind] = sign_in(clock, email, owner=True)
        else:
            out[kind] = sign_in(clock, email, {} if kind == "none" else {kind: "all"})
    return out


def _routes(target_user, target_role):
    return {
        "permissions": "/api/permissions/",
        "roles": "/api/roles/",
        "role": f"/api/roles/{target_role.pk}/",
        "users": "/api/users/",
        "user": f"/api/users/{target_user.pk}/",
        "user_role": f"/api/users/{target_user.pk}/role/",
        "cancel_wait": f"/api/users/{target_user.pk}/cancel-wait/",
    }


# (route, method, the kinds allowed, the status they get, a body)
MATRIX = [
    ("permissions", "get", READ_ROLES, 200, None),
    ("roles", "get", READ_ROLES, 200, None),
    ("roles", "post", MANAGE_ROLES, 201, "new_role"),
    ("role", "get", READ_ROLES, 200, None),
    ("role", "patch", MANAGE_ROLES, 200, {"description": "edited"}),
    ("role", "delete", MANAGE_ROLES, 204, None),
    ("users", "get", READ_USERS, 200, None),
    ("user", "get", READ_USERS, 200, None),
    ("user_role", "put", MANAGE_USERS, 200, "assign"),
    ("user_role", "delete", MANAGE_USERS, 204, None),
]


@pytest.mark.parametrize(("route", "method", "allowed", "ok", "body"), MATRIX, ids=lambda v: str(v)[:24])
def test_permission_matrix(actors, route, method, allowed, ok, body):
    from tests.accounts.conftest import make_user

    for kind, actor in actors.items():
        target_user, _ = make_user(f"target-{kind.replace('.', '-')}-{route}-{method}@example.test")
        target_role = make_role({})
        if body == "new_role":
            data = {"name": f"New {kind} {route}", "permissions": {}}
        elif body == "assign":
            data = {"role": str(target_role.pk)}
        else:
            data = body
        response = actor.send(method, _routes(target_user, target_role)[route], data)
        expected = ok if kind in allowed else 403
        assert response.status_code == expected, (kind, route, method, response.content)


def test_anonymous_gets_401_on_every_new_route_and_method(db):
    from tests.accounts.conftest import make_user, new_client

    target_user, _ = make_user("target@example.test")
    client = new_client()
    for path in _routes(target_user, Role.objects.get(is_system=True)).values():
        for method in METHODS:
            response = getattr(client, method)(path)
            assert response.status_code in {401, 403}, (method, path, response.status_code)
            if method in {"get", "head"}:
                assert response.status_code == 401, (method, path)


def test_no_role_gets_403_on_every_new_route_and_method(actors):
    from tests.accounts.conftest import make_user

    target_user, _ = make_user("target@example.test")
    nobody = actors["none"]
    for path in _routes(target_user, make_role({})).values():
        for method in METHODS:
            status = getattr(nobody.client, method)(path).status_code
            assert status == 403, (method, path, status)


def test_methods_a_route_does_not_serve_never_succeed(actors):
    from tests.accounts.conftest import make_user

    target_user, _ = make_user("target@example.test")
    owner = actors["owner"]
    served = {(route, method) for route, method, *_ in MATRIX} | {("cancel_wait", "post")}
    for route, path in _routes(target_user, make_role({})).items():
        for method in ("get", "post", "put", "patch", "delete"):
            if (route, method) in served:
                continue
            assert owner.send(method, path).status_code in {403, 405}, (route, method)


def test_cancel_wait_is_owner_only(actors):
    from tests.accounts.conftest import make_user

    target_user, _ = make_user("waiting@example.test")
    path = f"/api/users/{target_user.pk}/cancel-wait/"
    for kind, actor in actors.items():
        response = actor.send("post", path, {"reason": "verified in person today"})
        assert response.status_code == 403, kind
        expected = "step_up_required" if kind == "owner" else "permission_denied"
        assert response.json()["code"] == expected, (kind, response.json())


def test_unknown_role_or_user_is_404_for_those_allowed(actors):
    owner = actors["owner"]
    missing = "00000000-0000-0000-0000-00000000abcd"
    assert owner.get(f"/api/roles/{missing}/").status_code == 404
    assert owner.get(f"/api/users/{missing}/").status_code == 404
    assert owner.send("put", f"/api/users/{missing}/role/", {"role": None}).status_code == 404
    real_user = actors["none"].user
    assert owner.send("put", f"/api/users/{real_user.pk}/role/", {"role": missing}).status_code == 404
