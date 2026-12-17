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
