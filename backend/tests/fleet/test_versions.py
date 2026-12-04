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

from .conftest import make_client, make_release, make_server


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


@RACE
def test_archiving_a_server_whose_client_changed_after_the_first_read_is_refused(monkeypatch):
    """The archive path reads the server's client, locks that client, then the server: a server moved to a live
    client in between is refused as stale, never archived away from the live client."""
    from django.db.models import QuerySet

    actor = _manager("archiver-f3@example.test")
    live = make_client(name="Client L", slug="client-l", stage="live")
    server = make_server(status="ready")
    original = QuerySet.first
    moved = []

    def first_then_move(self):
        result = original(self)
        if self.model is Server and not moved:
            moved.append(True)
            Server.objects.filter(pk=server.pk).update(client=live)  # what a concurrent assignment commits
        return result

    monkeypatch.setattr(QuerySet, "first", first_then_move)
    try:
        fleet.archive_server(actor, server, version=1, request=_request(actor))
    except StaleVersion:
        pass
    else:
        raise AssertionError("archived a live client's server")
    assert Server.objects.get(pk=server.pk).archived_at is None


@RACE
def test_two_pins_on_one_client_version_the_second_is_refused_and_the_first_survives(monkeypatch):
    first, second = _manager("first-f4@example.test"), _manager("second-f4@example.test")
    from tests.rbac.conftest import give

    for user in (first, second):
        give(user, make_role({"releases.view": "all"}, name=f"{user.email} releases"))
    client = make_client(name="Client A", slug="client-a4")
    one_release, other_release = make_release("v2.0.0"), make_release("v2.1.0")
    entered, release = _pause_after(monkeypatch, rbac, "require_session", "first")
    results: dict = {}
    one = _run_named(
        "first",
        lambda: fleet.set_pin(first, client, release_id=one_release.pk, version=1, request=_request(first)),
        results,
    )
    assert entered.wait(timeout=10)  # the first pin passed its version check and holds the client's row
    two = _run_named(
        "second",
        lambda: fleet.set_pin(second, client, release_id=other_release.pk, version=1, request=_request(second)),
        results,
    )
    _wait_until(lambda: _lock_waiters() >= 1, "the second pin to wait on the client row")
    release.set()
    _join(one, two)
    assert isinstance(results["first"], Client), results["first"]
    assert isinstance(results["second"], StaleVersion), results["second"]
    stored = Client.objects.get(pk=client.pk)
    assert (stored.pinned_release_id, stored.version) == (one_release.pk, 2)
