"""Address locks and the identity recorded for failed attempts."""

import json
import logging

import pytest

from accounts import services
from accounts.models import LoginLock
from audit.models import AuditEvent
from core.net import lockout_network

from .conftest import PASSWORD, login, make_user, new_client
from .test_login import _login

pytestmark = pytest.mark.django_db


def test_locked_network_cannot_keep_another_network_from_signing_in(user, clock):
    staff, secret = user
    for _ in range(5):
        assert _login(new_client(), staff.email, "wrong", ip="10.8.0.7").status_code == 400
    assert LoginLock.objects.get(user=staff).network == "10.8.0.7/32"
    login(new_client(REMOTE_ADDR="10.8.0.8"), staff, secret, clock)  # the neighbouring address signs in
    assert not LoginLock.objects.filter(user=staff, network="10.8.0.8/32").exists()


def test_failures_spread_over_many_addresses_never_deny_the_right_password(user):
    for i in range(12):
        assert _login(new_client(), user[0].email, "wrong", ip=f"10.7.{i}.1").status_code == 400
    assert _login(new_client(), user[0].email.upper(), PASSWORD, ip="10.8.0.1").status_code == 200


def test_ipv6_lock_groups_one_64_bit_network(user):
    for i in range(5):
        _login(new_client(), user[0].email, "wrong", ip=f"2001:db8:1:2::{i}")
    assert _login(new_client(), user[0].email, ip="2001:db8:1:2::ff").status_code == 400
    assert _login(new_client(), user[0].email, ip="2001:db8:1:3::ff").status_code == 200
    assert lockout_network("::ffff:192.0.2.9") == "192.0.2.9/32"
    assert lockout_network(None) == lockout_network("invalid") == "unknown"


def test_failed_login_audit_identifies_attempted_account(user, caplog):
    inactive, _ = make_user("inactive@example.test", is_active=False)
    caplog.set_level(logging.INFO, logger="audit")
    for staff in (None, user[0], inactive):
        caplog.clear()
        _login(new_client(), staff.email if staff else "unknown@example.test", "wrong")
        messages = [r.getMessage() for r in caplog.records if r.name == "audit"]
        attempts = [json.loads(m.removeprefix("attempt ")) for m in messages if m.startswith("attempt ")]
        [event] = [e for e in attempts if e["action"] == "auth.login.failed"]
        assert event["user_id"] == (str(staff.pk) if staff else None)
    # A failed unauthenticated password is logged only: the throttle and lockout counters hold it, and an attacker
    # cannot flood the audit table (SECURITY §7).
    assert not AuditEvent.objects.filter(action__startswith="auth.").exists()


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
