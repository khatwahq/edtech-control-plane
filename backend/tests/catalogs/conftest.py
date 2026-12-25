"""Helpers for the catalogs tests. Made-up providers and plans only."""

from __future__ import annotations

import pytest

from tests.fleet.conftest import make_server  # noqa: F401  (re-exported)
from tests.rbac.conftest import owner, sign_in  # noqa: F401  (owner: a fixture, re-exported)

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture

URL = "/api/catalogs/"
SPECS = {"vcpu": 4, "ram_mb": 8192, "disk_gb": 75}


def add(actor, list_name: str, **body) -> dict:
    response = actor.send("post", f"{URL}{list_name}/", body)
    assert response.status_code == 201, response.content
    return response.json()


def edit(actor, list_name: str, row: dict, **changes):
    return actor.send("patch", f"{URL}{list_name}/{row['id']}/", {"version": row["version"], **changes})


def listed(actor, name: str) -> list[dict]:
    response = actor.get(URL)
    assert response.status_code == 200, response.content
    return response.json()[name]


def refused(response, status: int, code: str) -> dict:
    # guard: not-a-secret: the API error code of a refusal, a fixed public word
    assert (response.status_code, response.json().get("code")) == (status, code), response.content
    return response.json()


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "manager@example.test", {"servers.manage": "all"})


@pytest.fixture
def buyer(db, clock):
    return sign_in(clock, "buyer@example.test", {"servers.manage": "all", "servers.costs": "all"})
