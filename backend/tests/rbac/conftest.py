"""Helpers for the rbac tests: roles built straight in the database (the API under test is not used to set up), and
signed-in actors holding them. Every password, code and key here is generated for the test run."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import timedelta

import pytest
from django.utils import timezone

from rbac import catalog
from rbac.models import Role, RolePermission, UserRole
from tests.accounts import conftest as accounts_conftest
from tests.accounts.conftest import Clock, code, login, make_user, new_client, post

clock = accounts_conftest.clock  # the fixture, shared with the accounts tests

DANGEROUS = "rbac.dangerous_grant"
_names = itertools.count(1)


def make_role(perms: dict[str, str] | None = None, *, name: str | None = None, effective_at=None) -> Role:
    role = Role.objects.create(name=name or f"Role {next(_names)}")
    for key, scope in (perms or {}).items():
        RolePermission.objects.create(
            role=role,
            permission=key,
            dangerous=catalog.get(key).dangerous,
            scope=scope,
            effective_at=effective_at or timezone.now(),
        )
    return role


def role_version(role) -> int:
    """The role's version as stored now (a role or its id): what a client that just read it would send."""
    return Role.objects.get(pk=getattr(role, "pk", role)).version


def roles_version(user) -> int:
    """The user's role-set version as stored now (a user or their id)."""
    from accounts.models import StaffUser

    return StaffUser.objects.get(pk=getattr(user, "pk", user)).roles_version


def give(user, role: Role, *, effective_at=None) -> UserRole:
    assignment, _ = UserRole.objects.get_or_create(
        user=user, role=role, defaults={"effective_at": effective_at or timezone.now()}
    )
    return assignment


@dataclass
class Actor:
    client: object
    user: object
    secret: bytes
    role: Role | None

    def get(self, path):
        return self.client.get(path)

    def send(self, method: str, path: str, data=None):
        return getattr(self.client, method)(path, data or {}, content_type="application/json")

    def step_up(self, clock: Clock, purpose: str = DANGEROUS):
        response = post(self.client, "/api/auth/step-up/", {"purpose": purpose, "code": code(self.secret, clock)})
        assert response.status_code == 204, response.content
        clock.tick()


def sign_in(clock: Clock, email: str, perms: dict[str, str] | None = None, *, owner: bool = False) -> Actor:
    user, secret = make_user(email, owner=owner)
    role = None
    if perms is not None and not owner:
        role = make_role(perms, name=f"{email.split('@')[0]} role")
        give(user, role)
    client = new_client()
    login(client, user, secret, clock)
    return Actor(client, user, secret, role)


def as_request(user):
    """A request carrying a live full session of ``user``, as the middleware attaches it: a service called directly
    confirms that session under its locks (``rbac.services.require_session``)."""
    from django.test import RequestFactory

    from accounts.models import UserSession
    from tests.accounts.conftest import UA

    request = RequestFactory().post("/", REMOTE_ADDR="198.51.100.7", HTTP_USER_AGENT=UA)
    request.staff_session = UserSession.objects.create(
        user=user,
        stage=UserSession.Stage.FULL,
        session_key_hash="test-only",
        ua_hash="test-only",
        mfa_at=timezone.now(),
    )
    return request


def past(hours: int = 25):
    return timezone.now() - timedelta(hours=hours)


@pytest.fixture
def owner(db, clock):
    return sign_in(clock, "owner@example.test", owner=True)


@pytest.fixture
def commit_per_request(monkeypatch, django_capture_on_commit_callbacks):
    """In production each request commits at its end, and the callbacks it registered with ``on_commit`` (emails,
    notices) run then. Inside a test's transaction they never would: this runs them at the end of each test-client
    request. Callbacks of a block that rolled back are discarded by Django, as in production."""
    from django.test import Client

    original = Client.request

    def request(self, **kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            return original(self, **kwargs)

    monkeypatch.setattr(Client, "request", request)
