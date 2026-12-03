"""Reproductions of the five blockers of the independent review of PR #9 (head 796b1ee), kept as regression tests.

Races use real threads, each with its own database connection; nothing here mocks the database."""

from __future__ import annotations

import ast
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import connection
from django.test import RequestFactory
from django.utils import timezone

from accounts import services
from accounts.models import AccountLink, LoginLock, StaffUser, UserSession

from .conftest import PASSWORD, UA, code, make_user, new_client, post
from .test_recovery import _token

pytestmark = pytest.mark.django_db
BACKEND = Path(__file__).resolve().parents[2]


def _request(ip: str = "198.51.100.10"):
    return RequestFactory().post("/", REMOTE_ADDR=ip, HTTP_USER_AGENT=UA)


def _login(email: str, password: str, ip: str):
    return post(new_client(), "/api/auth/login/", {"email": email, "password": password}, REMOTE_ADDR=ip)


# --- blocker 1: no request sleeps; exact-address lock capped at 15 min; links are not throttled per account -----


def test_no_login_request_sleeps_after_failures_from_many_networks(user, monkeypatch):
    staff, _ = user
    slept = []
    monkeypatch.setattr("time.sleep", slept.append)
    monkeypatch.setattr(services, "_sleep", slept.append, raising=False)  # the delay hook of the reviewed head
    for i in range(6):
        _login(staff.email, "wrong-guess", ip=f"10.{i}.0.1")
        _login("nobody@example.test", "wrong-guess", ip=f"10.{i}.0.1")
    assert _login(staff.email, PASSWORD, ip="10.99.0.1").status_code == 200
    assert slept == []


def test_a_neighbour_on_the_same_ipv4_24_cannot_lock_the_user_out(user):
    staff, _ = user
    for _ in range(5):
        _login(staff.email, "wrong-guess", ip="203.0.113.5")
    assert services._is_locked(staff, _request("203.0.113.5"))  # that exact address is locked
    assert _login(staff.email, PASSWORD, ip="203.0.113.6").status_code == 200  # its neighbour is not


def test_a_network_lock_never_lasts_more_than_15_minutes(user):
    staff, _ = user
    LoginLock.objects.create(user=staff, network=services._network(_request("192.0.2.7")), failures=30)
    services.register_failure(staff, _request("192.0.2.7"))
    lock = LoginLock.objects.get(user=staff)
    assert lock.locked_until - timezone.now() <= timedelta(minutes=15)


def test_the_account_login_throttle_does_not_apply_to_a_valid_enrolment_link(user):
    staff, _ = user
    token = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    for _ in range(10):
        _login(staff.email, "wrong-guess", ip="192.0.2.50")
    assert _login(staff.email, "wrong-guess", ip="192.0.2.50").status_code == 429  # the login limit is reached
    body = {"token": token, "email": staff.email, "password": PASSWORD}
    response = post(new_client(), "/api/auth/enrolment-link/", body, REMOTE_ADDR="192.0.2.50")
    assert response.status_code == 200, response.content


# --- blocker 2: a password reset that commits during a sign-in leaves no session made from the old password --------


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_reset_committed_during_a_sign_in_leaves_no_session_from_the_old_password(monkeypatch):
    staff, _ = make_user("race@example.test")
    token = _token(services.create_link(staff, AccountLink.Purpose.HOST_PASSWORD))
    checked, reset_done = threading.Event(), threading.Event()
    original = services.create_session

    def create_after_the_password_check(*args, **kwargs):
        checked.set()  # the old password has been verified; let the reset run now
        reset_done.wait(timeout=3)  # with the fix the reset is blocked on the user row, so this times out
        return original(*args, **kwargs)

    monkeypatch.setattr(services, "create_session", create_after_the_password_check)
    results = {}

    def sign_in():
        try:
            results["session"] = services.password_login(staff.email, PASSWORD, _request("198.51.100.1"))
        finally:
            connection.close()

    def reset():
        try:
            checked.wait(timeout=5)
            services.reset_password(token, "a-brand-new-passphrase-race", "", _request("198.51.100.2"))
            results["reset"] = True
        finally:
            reset_done.set()
            connection.close()

    threads = [threading.Thread(target=sign_in), threading.Thread(target=reset)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert results.get("reset") is True
    session = results.get("session")
    if session is not None:
        assert UserSession.objects.get(pk=session.pk).revoked_at is not None, "a live session from the old password"


# --- blocker 3: a link has its own guess budget; the final claim is one conditional update ------------------------


def test_a_link_is_burnt_after_5_failed_attempts_whatever_the_networks(user):
    staff, _ = user
    token = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    wrong = {"token": token, "email": staff.email, "password": "wrong-guess"}
    for i in range(5):  # one guess per address: no network ever reaches its own lock
        assert post(new_client(), "/api/auth/enrolment-link/", wrong, REMOTE_ADDR=f"10.{i}.1.1").status_code == 400
    right = post(new_client(), "/api/auth/enrolment-link/", {**wrong, "password": PASSWORD}, REMOTE_ADDR="10.9.1.1")
    assert right.status_code == 400, right.content  # the right password no longer helps: the link is burnt


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_concurrent_wrong_guesses_cannot_exceed_the_link_budget(monkeypatch):
    staff, _ = make_user("budget@example.test")
    token = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    start = threading.Barrier(8, timeout=10)
    checks, original = [], StaffUser.check_password

    def counted(self, raw):
        checks.append(1)  # one credential check made with the link
        time.sleep(0.2)  # every request is inside its check at the same time
        return original(self, raw)

    monkeypatch.setattr(StaffUser, "check_password", counted)

    def guess(i):
        try:
            start.wait()
            services.redeem_enrolment_link(token, staff.email, "wrong-guess", _request(f"10.{i}.2.1"))
        except services.LinkError:
            pass
        finally:
            connection.close()

    threads = [threading.Thread(target=guess, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(checks) <= 5, f"{len(checks)} credential checks on one link"
    with pytest.raises(services.LinkError):
        services.redeem_enrolment_link(token, staff.email, PASSWORD, _request("10.20.2.1"))


def test_a_reset_link_is_burnt_after_5_wrong_codes(user, clock):
    staff, secret = user
    token = _token(services.create_link(staff, AccountLink.Purpose.PASSWORD_RESET))
    body = {"token": token, "new_password": "a-brand-new-passphrase-budget", "code": "000000"}
    for i in range(5):  # one wrong code per address: no address ever reaches its own lock
        response = post(new_client(), "/api/auth/password-reset/confirm/", body, REMOTE_ADDR=f"10.{i}.3.1")
        assert response.status_code == 400
    right = {**body, "code": code(secret, clock)}
    response = post(new_client(), "/api/auth/password-reset/confirm/", right, REMOTE_ADDR="10.9.3.1")
    assert response.status_code == 400, response.content  # the right code no longer helps: the link is burnt


def test_a_link_that_expired_after_validation_cannot_be_claimed(user):
    staff, _ = user
    token = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    link = services._valid_link(token, {AccountLink.Purpose.ENROLMENT})
    assert link is not None
    AccountLink.objects.filter(pk=link.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert not services._claim_link(link)


# --- blocker 4: no whole-session save from a stale copy ------------------------------------------------------------


def _in_another_connection(work) -> None:
    def run():
        try:
            work()
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=30)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_stale_rotation_cannot_undo_a_revocation():
    staff, _ = make_user("stale@example.test")
    request = _request()
    session = services.create_session(staff, request, UserSession.Stage.FULL)
    stale = UserSession.objects.get(pk=session.pk)
    _in_another_connection(lambda: services.revoke(UserSession.objects.get(pk=session.pk), "test"))
    services.rotate(stale, _request(), ip_change_pending=False)
    assert UserSession.objects.get(pk=session.pk).revoked_at is not None


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_stale_rotation_cannot_write_a_spent_step_up_proof_back():
    staff, _ = make_user("proof@example.test")
    session = services.create_session(staff, _request(), UserSession.Stage.FULL)
    UserSession.objects.filter(pk=session.pk).update(step_up_at=timezone.now(), step_up_purpose="step_up.test")
    stale = UserSession.objects.get(pk=session.pk)  # loaded with the proof
    spent = {}
    _in_another_connection(lambda: spent.update(ok=services.consume_step_up(stale, "step_up.test")))
    assert spent["ok"]
    services.rotate(stale, _request(), ip_change_pending=False)  # an IP-change step-up on the stale copy
    assert not services.consume_step_up(stale, "step_up.test"), "the spent proof came back"


# --- blocker 5: migrations never import the running catalog ---------------------------------------------------------


def _imports_rbac_catalog(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name.startswith("rbac.catalog") for a in node.names):
            return True
        absolute = isinstance(node, ast.ImportFrom) and node.level == 0 and node.module
        if absolute and (
            node.module.startswith("rbac.catalog")
            or (node.module == "rbac" and any(a.name == "catalog" for a in node.names))
        ):
            return True
        if isinstance(node, ast.ImportFrom) and node.level and any(a.name == "catalog" for a in node.names):
            return True
    return False


def test_no_migration_imports_the_running_permission_catalog():
    offenders = [
        str(path.relative_to(BACKEND))
        for path in sorted(BACKEND.glob("*/migrations/*.py"))
        if _imports_rbac_catalog(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert offenders == []


def test_proof_the_migration_import_check_catches_every_form():
    for source in (
        "from rbac import catalog",
        "import rbac.catalog",
        "from rbac.catalog import get",
        "from .. import catalog",
    ):
        assert _imports_rbac_catalog(ast.parse(source)), source
    assert not _imports_rbac_catalog(ast.parse("from django.db import migrations"))
