"""Helpers for the feature-package tests. Neutral names only ("Client A"); never a real client's name."""

from __future__ import annotations

import pytest
from django.core.cache import cache

from audit.models import AuditEvent
from tests.fleet.conftest import make_client  # noqa: F401
from tests.rbac.conftest import owner, sign_in  # noqa: F401

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture

PURPOSE = "features.manage"
PACKAGES = "/api/features/packages/"


def package_path(package_id, action: str = "") -> str:
    return f"{PACKAGES}{package_id}/" + (f"{action}/" if action else "")


def client_path(client, action: str = "") -> str:
    return f"/api/clients/{client.pk}/package/" + (f"{action}/" if action else "")


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


@pytest.fixture(autouse=True)
def unthrottled_step_ups(monkeypatch):
    """These tests take many step-ups in one session; the 5/min step-up throttle is tested in tests/accounts."""
    from tests.rbac.conftest import Actor

    original = Actor.step_up

    def step_up(self, clock, purpose=PURPOSE):
        cache.clear()
        original(self, clock, purpose)

    monkeypatch.setattr(Actor, "step_up", step_up)


@pytest.fixture
def manager(db, clock):
    """features.manage and a client reader: everything this app offers."""
    return sign_in(clock, "features.manager@example.test", {"features.manage": "all", "clients.view": "all"})


def create(actor, clock, name="Courses only", features=("interactive_questions", "lecture_chapters"), **extra):
    actor.step_up(clock, PURPOSE)
    response = actor.send("post", PACKAGES, {"name": name, "features": list(features), **extra})
    assert response.status_code == 201, response.content
    return response.json()
