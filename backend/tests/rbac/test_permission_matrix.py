"""The permission matrix of every new route and method: anonymous, no role, each phase-1 permission, and the Owner."""

from __future__ import annotations

import pytest

from rbac.models import Role
from tests.guards.runtime_checks import METHODS

from .conftest import make_role, role_version, roles_version, sign_in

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
        "user_role": f"/api/users/{target_user.pk}/roles/",
        "cancel_wait": f"/api/users/{target_user.pk}/cancel-wait/",
        "resend": f"/api/users/{target_user.pk}/resend-invitation/",
        "cancel": f"/api/users/{target_user.pk}/cancel-invitation/",
        "deactivate": f"/api/users/{target_user.pk}/deactivate/",
        "reinvite": f"/api/users/{target_user.pk}/reinvite/",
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
]


# Stable ids (route-method): a set's text changes with PYTHONHASHSEED, so it must not name a test.
@pytest.mark.parametrize(("route", "method", "allowed", "ok", "body"), MATRIX, ids=[f"{r}-{m}" for r, m, *_ in MATRIX])
def test_permission_matrix(actors, route, method, allowed, ok, body):
    from tests.accounts.conftest import make_user

    for kind, actor in actors.items():
        target_user, _ = make_user(f"target-{kind.replace('.', '-')}-{route}-{method}@example.test")
        target_role = make_role({})
        if body == "new_role":
            data = {"name": f"New {kind} {route}", "permissions": {}}
        elif body == "assign":
            data = {"roles": [str(target_role.pk)], "version": roles_version(target_user)}
        elif route == "role" and method == "patch":
            data = {**body, "version": role_version(target_role)}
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
    served |= {("users", "post"), ("resend", "post"), ("cancel", "post"), ("deactivate", "post"), ("reinvite", "post")}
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
    assert owner.send("put", f"/api/users/{missing}/roles/", {"roles": []}).status_code == 404
    real_user = actors["none"].user
    assert owner.send("put", f"/api/users/{real_user.pk}/roles/", {"roles": [missing]}).status_code == 404


# --- phase 1 PR 3d: invitations and deactivation ------------------------------------------------------------------


def _lifecycle_target(route: str, tag: str):
    """A target in the state the route acts on, holding nothing (so rule 9 never decides the answer here)."""
    from tests.accounts.conftest import make_user

    email = f"{route}-{tag}@example.test"
    if route in {"resend", "cancel"}:
        return make_user(email, with_totp=False, activated_at=None)[0]
    if route == "reinvite":
        return make_user(email, is_active=False)[0]
    return make_user(email)[0]


# (route, kinds allowed, the status they get, the code when it is a 403 for them)
LIFECYCLE = [
    ("users", MANAGE_USERS, 201, None),
    ("resend", MANAGE_USERS, 200, None),
    ("cancel", MANAGE_USERS, 200, None),
    ("deactivate", MANAGE_USERS, 403, "step_up_required"),  # always a step-up: the matrix stops before it
    ("reinvite", MANAGE_USERS, 200, None),
]


@pytest.mark.parametrize(("route", "allowed", "ok", "ok_code"), LIFECYCLE, ids=[row[0] for row in LIFECYCLE])
def test_lifecycle_permission_matrix(actors, route, allowed, ok, ok_code):
    for kind, actor in actors.items():
        tag = kind.replace(".", "-")
        target = _lifecycle_target(route, tag)
        if route == "users":
            data = {"email": f"invitee-{tag}@example.test", "roles": []}
        elif route == "reinvite":
            data = {"roles": []}
        else:
            data = {}
        before = target.status
        response = actor.send("post", _routes(target, make_role({}))[route], data)
        if kind in allowed:
            assert response.status_code == ok, (kind, route, response.content)
            if ok_code:
                # guard: not-a-secret: an API error code, not a secret
                assert response.json()["code"] == ok_code, (kind, route)
        else:
            assert response.status_code == 403, (kind, route, response.content)
            assert response.json()["code"] == "permission_denied", (kind, route, response.json())
        target.refresh_from_db()
        if kind not in allowed or ok == 403:  # a refused request changed nothing
            assert target.status == before, (kind, route)


def test_lifecycle_routes_refuse_the_anonymous_and_the_wrong_permission(actors):
    from tests.accounts.conftest import new_client

    anonymous = new_client()
    for route in ("users", "resend", "cancel", "deactivate", "reinvite"):
        target = _lifecycle_target(route, "anon")
        path = _routes(target, make_role({}))[route]
        before = (target.is_active, target.activated_at)
        for method in METHODS:
            response = getattr(anonymous, method)(path)
            assert response.status_code in {401, 403}, (route, method, response.status_code)
        for kind in ("none", "users.view", "roles.manage"):
            response = actors[kind].send("post", path, {"email": "x@example.test", "roles": []})
            assert response.status_code == 403, (kind, route)
        target.refresh_from_db()
        assert (target.is_active, target.activated_at) == before, route
