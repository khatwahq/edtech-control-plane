"""Helpers for the export tests. Made-up names and amounts only, in ``XXX`` (ISO 4217 "no currency")."""

from __future__ import annotations

import csv
import io

import pytest
from django.core.cache import cache

from audit.models import AuditEvent
from tests.currencies import placeholder_currencies  # noqa: F401  (autouse)
from tests.fleet.conftest import make_client
from tests.rbac.conftest import Actor, clock, sign_in

PURPOSE = "exports.create"
URL = "/api/exports/"

__all__ = ["clock", "make_client", "sign_in"]


@pytest.fixture(autouse=True)
def unthrottled(monkeypatch):
    """Many step-ups and exports in one session: both throttles are cleared before each step-up (the export throttle
    has its own test)."""
    original = Actor.step_up

    def step_up(self, clock, purpose=PURPOSE):
        cache.clear()
        original(self, clock, purpose)

    monkeypatch.setattr(Actor, "step_up", step_up)


def export(actor, clock, dataset: str, filters: dict | None = None, *, step_up: bool = True, fmt: str = "csv"):
    if step_up:
        actor.step_up(clock)
    body = {"dataset": dataset, "format": fmt}
    if filters is not None:
        body["filters"] = filters
    return actor.send("post", URL, body)


def table(response) -> list[dict]:
    assert response.status_code == 200, response.content
    text = response.content.decode("utf-8")
    assert text.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(text[1:])))


def events() -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action="exports.created").order_by("seq"))  # guard: unscoped-ok: test
