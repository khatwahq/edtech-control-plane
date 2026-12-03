"""Helpers for the fleet tests. Test data uses neutral names only ("Client A"); never a real client's name."""

from __future__ import annotations

import itertools

import pytest

from fleet.models import Client, ClientContact, Server
from tests.rbac.conftest import owner, sign_in  # noqa: F401  (owner: a fixture, re-exported)

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture
_n = itertools.count(1)
FINGERPRINT = "SHA256:" + "A" * 43
OTHER_FINGERPRINT = "SHA256:" + "b" * 43


def make_client(**fields) -> Client:
    n = next(_n)
    defaults = {"name": f"Client {chr(64 + n % 26 or 26)}{n}", "slug": f"client-{n}"}
    return Client.objects.create(**{**defaults, **fields})


def make_contact(client: Client, **fields) -> ClientContact:
    defaults = {"name": "Contact Person", "email": "contact.person@example.test", "phone": "+10000000000"}
    return ClientContact.objects.create(client=client, **{**defaults, **fields})


def make_server(**fields) -> Server:
    n = next(_n)
    return Server.objects.create(**{"label": f"server-{n}", **fields})


def version_of(row) -> int:
    return type(row).objects.filter(pk=row.pk).values_list("version", flat=True).get()  # guard: unscoped-ok: test


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "fleet.manager@example.test", {"clients.manage": "all", "servers.manage": "all"})
