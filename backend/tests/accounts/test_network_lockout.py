"""Address locks and the identity recorded for failed attempts."""

import json
import logging

import pytest

from accounts import services
from accounts.models import LoginLock
from audit.models import AuditEvent
from core.net import lockout_network

from .conftest import PASSWORD, login, make_user, new_client, post
from .test_login import LOGIN, _login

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


# --- shared server: host nginx, then the Caddy edge (deploy/compose.proxy.yml, DJANGO_NUM_PROXIES=2) ----------------

EDGE_PEER = "172.30.247.1"  # what gunicorn sees: the edge on the panel's own network


def _through_nginx(user, client_ip: str, forged: str | None):
    """A login as it arrives behind host nginx and the edge: nginx wrote the client's TCP address, the edge appended
    its peer (the host side of the published port), and a client-sent header, if nginx had kept it, comes first."""
    forwarded = ", ".join([*([forged] if forged else []), client_ip, EDGE_PEER])
    return post(
        new_client(),
        LOGIN,
        {"email": user.email, "password": "wrong"},
        REMOTE_ADDR="172.30.247.2",
        HTTP_X_FORWARDED_FOR=forwarded,
    )


def test_behind_host_nginx_the_lock_keys_on_the_client_and_ignores_a_forged_header(user, settings):
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 2}
    staff, _ = user
    for i in range(5):  # one client, a different forged address on every attempt
        assert _through_nginx(staff, "198.51.100.7", forged=f"10.9.{i}.1").status_code == 400
    # Another client through the same chain, forging the first client's address: counted on its own network.
    assert _through_nginx(staff, "198.51.100.8", forged="198.51.100.7").status_code == 400
    counted = {lock.network: lock.failures for lock in LoginLock.objects.filter(user=staff)}
    assert counted == {"198.51.100.7/32": 5, "198.51.100.8/32": 1}  # never a forged address, never the edge
    assert LoginLock.objects.get(user=staff, network="198.51.100.7/32").locked_until is not None
    assert LoginLock.objects.get(user=staff, network="198.51.100.8/32").locked_until is None
