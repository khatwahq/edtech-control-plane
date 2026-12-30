"""Fixtures of the content tests."""

from __future__ import annotations

import pytest

from content import catalog
from tests.content.kit import CATALOG
from tests.fleet.conftest import make_client
from tests.rbac.conftest import owner, sign_in  # noqa: F401

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture


@pytest.fixture(autouse=True)
def switched_on(settings, monkeypatch):
    """The switch on, and a client whose release has the invented catalog: no real release has one yet."""
    settings.CLIENT_CONTENT_ENABLED = True
    monkeypatch.setattr(catalog, "of_client", lambda client: CATALOG)


@pytest.fixture
def client_row(db):
    return make_client()


@pytest.fixture
def editor(db, clock):
    return sign_in(clock, "content.editor@example.test", {"content.view": "all", "content.edit": "all"})


@pytest.fixture
def publisher(db, clock):
    keys = ("content.view", "content.edit", "content.publish")
    return sign_in(clock, "content.publisher@example.test", dict.fromkeys(keys, "all"))


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "content.viewer@example.test", {"content.view": "all"})
