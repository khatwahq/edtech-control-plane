"""A trusted device used at the moment it is revoked: the revocation wins, in both orders (two connections, real
commits). The re-creation holds the account row; every revocation takes that row first."""

from __future__ import annotations

import threading
import time

import pytest
from django.db import connection

from accounts import services
from accounts.models import TrustedDevice, UserSession

from .conftest import make_user
from .test_review_blockers import _in_another_connection
from .test_trusted_devices import _closed, _trusted

RACE = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _revoke(by, staff):
    if by == "person":
        services.revoke_device(TrustedDevice.objects.get(user=staff), "revoked_by_user", None)
    else:
        services.revoke_devices(staff, "revoked_by_admin", None)


@RACE
@pytest.mark.parametrize("by", ["person", "admin_or_system"])
def test_a_revocation_that_commits_just_before_the_re_creation_refuses_it(clock, monkeypatch, by):
    staff, secret = make_user("race@example.test")
    browser = _closed(_trusted(staff, secret, clock))
    real = services.locked_account
    fired = []

    def revoke_first(user_id, *allowed, **kwargs):
        if not fired and str(user_id) == str(staff.pk) and not allowed:  # the re-creation, about to lock the account
            fired.append(True)
            _in_another_connection(lambda: _revoke(by, staff))  # ... and the revocation commits first
        return real(user_id, *allowed, **kwargs)

    monkeypatch.setattr(services, "locked_account", revoke_first)
    response = browser.get("/api/me/")
    assert fired and response.status_code == 401  # fail closed: no session
    assert TrustedDevice.objects.get(user=staff).revoked_at is not None
    assert not UserSession.objects.filter(user=staff, revoked_at__isnull=True).exists()


@RACE
@pytest.mark.parametrize("by", ["person", "admin_or_system"])
def test_a_revocation_that_arrives_during_the_re_creation_waits_and_ends_the_new_session(clock, monkeypatch, by):
    staff, secret = make_user("race2@example.test")
    browser = _closed(_trusted(staff, secret, clock))
    real = services.create_session
    workers = []

    def revoke_meanwhile(*args, **kwargs):
        session = real(*args, **kwargs)  # inside the re-creation's transaction, the account row held

        def run():
            try:
                _revoke(by, staff)
            finally:
                connection.close()

        worker = threading.Thread(target=run)
        worker.start()
        time.sleep(0.5)
        assert worker.is_alive(), "the revocation must wait for the account row the re-creation holds"
        workers.append(worker)
        return session

    monkeypatch.setattr(services, "create_session", revoke_meanwhile)
    assert browser.get("/api/me/").status_code == 200  # the re-creation committed first ...
    workers[0].join(timeout=30)
    assert not workers[0].is_alive()
    # ... and the revocation that waited for it ended the session it made, and the device
    assert TrustedDevice.objects.get(user=staff).revoked_at is not None
    assert not UserSession.objects.filter(user=staff, revoked_at__isnull=True).exists()
    monkeypatch.setattr(services, "create_session", real)
    assert browser.get("/api/me/").status_code == 401


@RACE
def test_a_role_edit_that_removes_a_dangerous_permission_and_a_re_creation_never_deadlock(clock, monkeypatch):
    """update_role locks the holders' account rows before the Role rows (step 1), as the re-creation and the device
    revocation take the account row first: a re-creation during the edit waits, then is refused."""
    from rbac import services as rbac
    from tests.rbac.conftest import as_request, give, make_role, role_version
    from tests.rbac.test_staff_races import _lock_waiters, _pause_after, _wait_until

    from .test_review_blockers import _run_named

    holder, holder_secret = make_user("race3@example.test")
    role = make_role({"users.view": "all", "users.manage": "all"})
    give(holder, role)
    browser = _closed(_trusted(holder, holder_secret, clock))
    owner, _ = make_user("owner-race3@example.test", owner=True)
    entered, release = _pause_after(monkeypatch, rbac, "_revoke_if_lost", "remove")
    results: dict = {}
    removing = _run_named(
        "remove",
        lambda: rbac.update_role(
            owner, role, permissions={"users.view": "all"}, version=role_version(role), request=as_request(owner)
        ),
        results,
    )
    assert entered.wait(timeout=10)  # the edit holds the holder's account row and the Role rows, uncommitted
    resuming = _run_named("resume", lambda: browser.get("/api/me/").status_code, results)
    _wait_until(lambda: _lock_waiters() >= 1, "the re-creation to wait on the holder's account row")
    release.set()
    for thread in (removing, resuming):
        thread.join(timeout=30)
        assert not thread.is_alive(), f"{thread.name} is stuck"
    assert results["remove"] == role, results["remove"]
    assert results["resume"] == 401
    assert TrustedDevice.objects.get(user=holder).revoked_reason == "dangerous_permission_removed"
    assert not UserSession.objects.filter(user=holder, revoked_at__isnull=True).exists()
