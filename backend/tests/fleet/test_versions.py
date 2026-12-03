"""Two writers on the same version (real connections, threads): the second waits on the row lock, then is refused
with 409 and changes nothing; the first one's change survives (as rbac's role edits since PR 3g)."""

from __future__ import annotations

from fleet import services as fleet
from fleet.exceptions import StaleVersion
from fleet.models import Client, Server
from rbac import services as rbac
from tests.accounts.conftest import make_user
from tests.accounts.test_review_blockers import _run_named
from tests.rbac.conftest import make_role
from tests.rbac.test_staff_races import RACE, _join, _lock_waiters, _pause_after, _request, _wait_until

from .conftest import make_client, make_server


def _manager(email: str):
    user, _ = make_user(email)
    from tests.rbac.conftest import give

    give(user, make_role({"clients.manage": "all", "servers.manage": "all"}, name=f"{email} role"))
    return user


@RACE
def test_two_client_edits_on_one_version_the_second_is_refused_and_the_first_survives(monkeypatch):
    first, second = _manager("first-f1@example.test"), _manager("second-f1@example.test")
    client = make_client(name="Client A", slug="client-a")
    entered, release = _pause_after(monkeypatch, rbac, "require_session", "first")
    results: dict = {}
    one = _run_named(
        "first",
        lambda: fleet.update_client(first, client, changes={"notes": "first"}, version=1, request=_request(first)),
        results,
    )
    assert entered.wait(timeout=10)  # the first edit passed its version check and holds the client's row
    two = _run_named(
        "second",
        lambda: fleet.update_client(second, client, changes={"notes": "second"}, version=1, request=_request(second)),
        results,
    )
    _wait_until(lambda: _lock_waiters() >= 1, "the second edit to wait on the client row")
    release.set()
    _join(one, two)
    assert isinstance(results["first"], Client), results["first"]
    assert isinstance(results["second"], StaleVersion), results["second"]
    stored = Client.objects.get(pk=client.pk)
    assert (stored.notes, stored.version) == ("first", 2)


@RACE
def test_two_server_assignments_on_one_version_the_second_is_refused(monkeypatch):
    first, second = _manager("first-f2@example.test"), _manager("second-f2@example.test")
    a, b = make_client(name="Client A", slug="client-a2"), make_client(name="Client B", slug="client-b2")
    server = make_server()
    entered, release = _pause_after(monkeypatch, rbac, "require_session", "first")
    results: dict = {}
    one = _run_named(
        "first",
        lambda: fleet.update_server(first, server, changes={"client": a.pk}, version=1, request=_request(first)),
        results,
    )
    assert entered.wait(timeout=10)
    two = _run_named(
        "second",
        lambda: fleet.update_server(second, server, changes={"client": b.pk}, version=1, request=_request(second)),
        results,
    )
    _wait_until(lambda: _lock_waiters() >= 1, "the second assignment to wait")
    release.set()
    _join(one, two)
    assert isinstance(results["first"], Server), results["first"]
    assert isinstance(results["second"], StaleVersion), results["second"]
    assert Server.objects.get(pk=server.pk).client_id == a.pk
