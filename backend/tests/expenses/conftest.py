"""Helpers for the expenses tests. Neutral names and made-up amounts only."""

from __future__ import annotations

import pytest
from django.core.cache import cache

from audit.models import AuditEvent
from expenses.models import ExpenseCategory
from tests.currencies import placeholder_currencies  # noqa: F401  (autouse)
from tests.fleet.conftest import make_client  # noqa: F401
from tests.rbac.conftest import Actor, sign_in

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture

PURPOSE = "finance.expenses"
CATEGORIES = "/api/finance/expense-categories/"
VENDORS = "/api/finance/vendors/"


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def category(slug: str = "tools") -> ExpenseCategory:
    # a transactional test elsewhere flushes the seeded rows: create the one asked for if it is gone
    # guard: unscoped-ok: test
    return ExpenseCategory.objects.get_or_create(slug=slug, defaults={"name": slug.title()})[0]


def write(actor: Actor, clock, method: str, path: str, body: dict):
    cache.clear()  # many step-ups in one session; the step-up throttle is tested in tests/accounts
    actor.step_up(clock, PURPOSE)
    return actor.send(method, path, body)


def add_vendor(actor, clock, name: str = "Vendor A", **fields) -> dict:
    response = write(actor, clock, "post", VENDORS, {"name": name, **fields})
    assert response.status_code == 201, response.content
    return response.json()


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "expenses.manager@example.test", {"finance.expenses.manage": "all"})


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "expenses.viewer@example.test", {"finance.expenses.view": "all"})
