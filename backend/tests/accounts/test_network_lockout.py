"""Network locks, the cross-network password delay and the identity recorded for failed attempts."""

import json
import logging

import pytest
from django.core.cache import cache

from accounts import services
from accounts.models import LoginLock
from core.net import lockout_network

from .conftest import PASSWORD, login, make_user, new_client
from .test_login import _login

pytestmark = pytest.mark.django_db


def test_locked_network_cannot_keep_another_network_from_signing_in(user, clock):
    staff, secret = user
    for i in range(5):
        assert _login(new_client(), staff.email, "wrong", ip=f"10.8.0.{i}").status_code == 400
    assert _login(new_client(), staff.email, ip="10.8.0.99").status_code == 400
    login(new_client(REMOTE_ADDR="10.8.1.1"), staff, secret, clock)
    assert LoginLock.objects.get(user=staff).network == "10.8.0.0/24"
    assert cache.get(services._delay_key(staff.email)) is None


def test_global_delay_is_identical_for_unknown_and_known_and_never_denies(user, monkeypatch):
    delays = []
    monkeypatch.setattr(services, "_sleep", delays.append)
    for email in (user[0].email, "unknown@example.test"):
        delays.clear()
        for i in range(12):
            assert _login(new_client(), email, "wrong", ip=f"10.7.{i}.1").status_code == 400
        assert delays == [1, 2, 4, 8, 16, 30, 30, 30]
    delays.clear()
    assert _login(new_client(), user[0].email.upper(), PASSWORD, ip="10.8.0.1").status_code == 200
    assert delays == [30]


def test_ipv6_lock_groups_one_64_bit_network(user):
    for i in range(5):
        _login(new_client(), user[0].email, "wrong", ip=f"2001:db8:1:2::{i}")
    assert _login(new_client(), user[0].email, ip="2001:db8:1:2::ff").status_code == 400
    assert _login(new_client(), user[0].email, ip="2001:db8:1:3::ff").status_code == 200
    assert lockout_network("::ffff:192.0.2.9") == "192.0.2.0/24"
    assert lockout_network(None) == lockout_network("invalid") == "unknown"


def test_failed_login_audit_identifies_attempted_account(user, caplog):
    inactive, _ = make_user("inactive@example.test", is_active=False)
    caplog.set_level(logging.INFO, logger="audit")
    for staff in (None, user[0], inactive):
        caplog.clear()
        _login(new_client(), staff.email if staff else "unknown@example.test", "wrong")
        events = [json.loads(r.getMessage().removeprefix("audit ")) for r in caplog.records if r.name == "audit"]
        [event] = [e for e in events if e["action"] == "auth.login.failed"]
        assert event["actor_id"] == event["target_id"] == (str(staff.pk) if staff else None)
        assert event["target_type"] == ("staff_user" if staff else None)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_concurrent_failures_lock_once_at_threshold():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connection
    from django.test import RequestFactory

    staff, _ = make_user()
    start = Barrier(8, timeout=10)

    def fail():
        try:
            start.wait()
            services.register_failure(staff, RequestFactory().post("/", REMOTE_ADDR="192.0.2.1"))
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(fail) for _ in range(8)]
        for future in futures:
            future.result(timeout=20)
    lock = LoginLock.objects.get(user=staff)
    assert lock.failures == 5 and lock.locked_until is not None
