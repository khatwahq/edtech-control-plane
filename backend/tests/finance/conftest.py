"""Helpers for the finance tests. Neutral names only ("Client A"); every amount is made up, in ``XXX`` (ISO 4217 "no
currency"), and never a real price or rate."""

from __future__ import annotations

import itertools

import pytest
from django.core.cache import cache

from audit.models import AuditEvent
from tests.currencies import placeholder_currencies  # noqa: F401  (autouse)
from tests.fleet.conftest import make_client  # noqa: F401
from tests.rbac.conftest import owner, sign_in  # noqa: F401

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture

PURPOSE = "finance.contract"
CONTRACTS = "/api/finance/contracts/"
_numbers = itertools.count(1)


def contract_path(contract_id, action: str = "") -> str:
    return f"{CONTRACTS}{contract_id}/" + (f"{action}/" if action else "")


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def first_version(**extra) -> dict:
    return {
        "starts_on": "2026-01-01",
        "plan": "Standard",
        "base_fee_minor": 123_456,
        "currency": "XXX",
        "billing_period": "month",
        **extra,
    }


def terms(**extra) -> dict:
    return {
        "model": "hybrid",
        "rate_bp": 777,
        "minimum_minor": 98_765,
        "base": "paid_orders",
        "currency": "XXX",
        **extra,
    }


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
    # with clients.business_metrics: the terms' numbers it writes are read back only with it (Supervisor, 15 Dec 21:55)
    return sign_in(clock, "finance.manager@example.test", {"finance.manage": "all", "clients.business_metrics": "all"})


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "finance.viewer@example.test", {"finance.view": "all"})


def create(actor, clock, client, *, number: str | None = None, version: dict | None = None, commission=None):
    actor.step_up(clock, PURPOSE)
    body = {
        "client": str(client.pk),
        "number": number or f"C-{next(_numbers)}",
        "first_version": version or first_version(),
    }
    if commission is not None:
        body["commission_terms"] = commission
    response = actor.send("post", CONTRACTS, body)
    assert response.status_code == 201, response.content
    return response.json()


def add_version(actor, clock, contract: dict, **fields):
    actor.step_up(clock, PURPOSE)
    body = {**first_version(starts_on="2026-06-01", plan="Larger"), "version": contract["version"], **fields}
    return actor.send("post", contract_path(contract["id"], "versions"), body)
