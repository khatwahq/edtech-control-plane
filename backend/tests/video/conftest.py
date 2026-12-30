"""Fixtures of the video billing tests. Every name and number is invented."""

from __future__ import annotations

import uuid

import pytest
from django.core.cache import cache

from tests.fleet.conftest import make_client  # noqa: F401
from tests.rbac.conftest import Actor, owner, sign_in  # noqa: F401

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture

API = "/api/video/"
CLIENT, RATES = "video.client", "video.rates"
PASS = {"mode": "pass_through", "drm_tier": "basic", "gpu_allowed": False, "starts_on": "2026-01-01"}
MARKUP = {**PASS, "mode": "markup", "markup_bp": 1_250}
PACKAGE = {
    **PASS,
    "mode": "package",
    "package_price_micro": 7_000_000,
    "storage_limit_bytes": 11_000_000_000,
    "delivery_limit_bytes": 13_000_000_000,
}
RATE = {
    "storage_gb_month_micro": 1_111,
    "delivery_gb_basic_micro": 2_222,
    "delivery_gb_enterprise_micro": 3_333,
    "gpu_hour_micro": 4_444,
    "account_minimum_month_micro": 5_555,
    "free_gpu_minutes_month": 66,
    "starts_on": "2026-01-01",
}


@pytest.fixture(autouse=True)
def switched_on(settings):
    settings.VIDEO_BILLING_ENABLED = True


@pytest.fixture(autouse=True)
def unthrottled_step_ups(monkeypatch):
    original = Actor.step_up

    def step_up(self, clock, purpose):
        cache.clear()
        original(self, clock, purpose)

    monkeypatch.setattr(Actor, "step_up", step_up)


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "video.manager@example.test", {"video.view": "all", "video.manage": "all"})


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "video.viewer@example.test", {"video.view": "all"})


def path(client, tail: str = "") -> str:
    return f"{API}clients/{client.pk}/{tail}"


def link(actor, clock, client, library=None, version: int = 0):
    actor.step_up(clock, CLIENT)
    return actor.send("put", path(client, "library/"), {"library_id": str(library or uuid.uuid4()), "version": version})


def unlink(actor, clock, client, version: int):
    actor.step_up(clock, CLIENT)
    return actor.send("delete", path(client, f"library/?version={version}"))


def plan(actor, clock, client, version: int = 0, **values):
    actor.step_up(clock, CLIENT)
    return actor.send("post", path(client, "plan/"), {**PASS, **values, "version": version})


def answer(response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]
