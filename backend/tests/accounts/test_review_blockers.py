"""Reproductions of the five blockers of the independent review of PR #9 (head 796b1ee), kept as regression tests.

Races use real threads, each with its own database connection; nothing here mocks the database."""

from __future__ import annotations

import ast
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.hashers import MD5PasswordHasher, PBKDF2PasswordHasher
from django.db import DatabaseError, connection, transaction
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
    hashing, reset_done = threading.Event(), threading.Event()
    original = MD5PasswordHasher.verify

    def verify_then_let_the_reset_run(self, password, encoded):
        ok = original(self, password, encoded)  # the old password has just been verified
        if threading.current_thread().name == "sign-in":
            hashing.set()
            reset_done.wait(timeout=3)
        return ok

    monkeypatch.setattr(MD5PasswordHasher, "verify", verify_then_let_the_reset_run)
    results = {}

    def sign_in():
        try:
            results["session"] = services.password_login(staff.email, PASSWORD, _request("198.51.100.1"))
        finally:
            connection.close()

    def reset():
        try:
            hashing.wait(timeout=5)
            services.reset_password(token, "a-brand-new-passphrase-race", "", _request("198.51.100.2"))
            results["reset"] = True
        finally:
            reset_done.set()
            connection.close()

    threads = [threading.Thread(target=sign_in, name="sign-in"), threading.Thread(target=reset)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert results.get("reset") is True
    assert not UserSession.objects.filter(user=staff, revoked_at__isnull=True).exists(), "a live session"


def _gate(monkeypatch, method: str, thread_name: str, user_id):
    """In the named thread, EVERY call of the password hasher's ``method`` first checks from another connection that
    the account row can be locked at once (NOWAIT), then pauses until released (the first call; later calls pass)."""
    entered, release, free, original = threading.Event(), threading.Event(), [], getattr(MD5PasswordHasher, method)

    def gated(self, *args, **kwargs):
        if threading.current_thread().name == thread_name:
            free.append(_row_lock_free(user_id))
            entered.set()
            release.wait(timeout=10)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(MD5PasswordHasher, method, gated)
    return entered, release, free


def _row_lock_free(user_id) -> bool:
    """From another connection: can the account row be locked at once (NOWAIT)?"""
    outcome = {}

    def probe():
        try:
            with transaction.atomic():
                StaffUser.objects.select_for_update(nowait=True).filter(pk=user_id).exists()
            outcome["free"] = True
        except DatabaseError:
            outcome["free"] = False
        finally:
            connection.close()

    _in_another_connection(probe)
    return outcome["free"]


def _run_named(name: str, work, results: dict) -> threading.Thread:
    def run():
        try:
            results[name] = work()
        except Exception as exc:  # recorded for the assertion
            results[name] = exc
        finally:
            connection.close()

    thread = threading.Thread(target=run, name=name)
    thread.start()
    return thread


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_sign_in_holds_no_row_lock_while_hashing_and_a_reset_can_complete(monkeypatch):
    staff, _ = make_user("hashing@example.test")
    token = _token(services.create_link(staff, AccountLink.Purpose.HOST_PASSWORD))
    entered, release, free = _gate(monkeypatch, "verify", "sign-in", staff.pk)
    results = {}
    thread = _run_named("sign-in", lambda: services.password_login(staff.email, PASSWORD, _request()), results)
    assert entered.wait(timeout=10)
    reset = {}
    _in_another_connection(
        lambda: reset.update(
            ok=services.reset_password(token, "a-brand-new-passphrase-nowait", "", _request("198.51.100.3"))
        )
    )
    release.set()
    thread.join(timeout=30)
    assert free and all(free), "the account row was locked during the password hash"
    assert "ok" in reset, "the reset could not complete during the hash"
    assert results["sign-in"] is None  # the password changed meanwhile: the sign-in fails
    assert not UserSession.objects.filter(user=staff, revoked_at__isnull=True).exists()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_reset_holds_no_row_lock_while_hashing_the_new_password(monkeypatch):
    staff, _ = make_user("resethash@example.test")
    token = _token(services.create_link(staff, AccountLink.Purpose.HOST_PASSWORD))
    entered, release, free = _gate(monkeypatch, "encode", "reset", staff.pk)
    results = {}
    new = "a-brand-new-passphrase-encode"
    thread = _run_named("reset", lambda: services.reset_password(token, new, "", _request()), results)
    assert entered.wait(timeout=10)
    release.set()
    thread.join(timeout=30)
    assert free and all(free), "the account row was locked while the new password was hashed"
    assert isinstance(results["reset"], StaffUser)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_an_enrolment_link_redemption_holds_no_row_lock_while_hashing(monkeypatch):
    staff, _ = make_user("enrolhash@example.test")
    token = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    entered, release, free = _gate(monkeypatch, "verify", "redeem", staff.pk)
    results = {}
    redeem = lambda: services.redeem_enrolment_link(token, staff.email, PASSWORD, _request())  # noqa: E731
    thread = _run_named("redeem", redeem, results)
    assert entered.wait(timeout=10)
    release.set()
    thread.join(timeout=30)
    assert free and all(free), "the account row was locked during the password hash"
    assert isinstance(results["redeem"], UserSession)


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


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_locked_path_request_cannot_take_a_sixth_check_after_another_request_took_the_fifth(monkeypatch):
    staff, _ = make_user("interleave@example.test")
    token = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    checks, verify = [], MD5PasswordHasher.verify
    monkeypatch.setattr(MD5PasswordHasher, "verify", lambda self, *a: checks.append(1) or verify(self, *a))
    for i in range(4):  # four wrong guesses, one per address: no lock yet
        with pytest.raises(services.LinkError):
            services.redeem_enrolment_link(token, staff.email, "wrong-guess", _request(f"10.{i}.4.1"))
    assert len(checks) == 4
    validated, go, valid_link = threading.Event(), threading.Event(), services._valid_link

    def validate_then_wait(*args, **kwargs):
        link = valid_link(*args, **kwargs)
        if threading.current_thread().name == "locked-path":
            validated.set()  # this request has validated the link at attempts == 4
            go.wait(timeout=10)
        return link

    monkeypatch.setattr(services, "_valid_link", validate_then_wait)
    results = {}
    first = lambda: services.redeem_enrolment_link(token, staff.email, PASSWORD, _request("10.8.4.1"))  # noqa: E731
    thread = _run_named("locked-path", first, results)
    assert validated.wait(timeout=10)
    with pytest.raises(services.LinkError):  # another request takes the fifth attempt (ordinary path)
        services.redeem_enrolment_link(token, staff.email, "wrong-guess", _request("10.9.4.1"))
    LoginLock.objects.create(user=staff, network="192.0.2.1/32", locked_until=timezone.now() + timedelta(minutes=5))
    go.set()  # the first request now goes down the locked path
    thread.join(timeout=30)
    assert len(checks) == 5, f"{len(checks)} credential checks on one link"
    assert isinstance(results["locked-path"], services.LinkError), "the sixth attempt was not refused"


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


# --- no password-hash write while verifying -------------------------------------------------------------------------

OUTDATED_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]


def _store_outdated_hash(user: StaffUser) -> str:
    """A PBKDF2 hash with far fewer iterations than the hasher's default: one Django would want to upgrade."""
    encoded = PBKDF2PasswordHasher().encode(PASSWORD, "outdated-test-salt", iterations=1000)
    StaffUser.objects.filter(pk=user.pk).update(password=encoded)
    return encoded


def test_a_sign_in_with_an_outdated_hash_succeeds_and_leaves_the_hash_unchanged(user, settings):
    settings.PASSWORD_HASHERS = OUTDATED_HASHERS
    staff, _ = user
    encoded = _store_outdated_hash(staff)
    assert _login(staff.email, PASSWORD, ip="198.51.100.20").status_code == 200
    staff.refresh_from_db()
    # guard: not-a-secret: a test compares the stored hash with the one it stored itself
    assert staff.password == encoded, "the sign-in wrote a password hash"


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_locked_redemption_survives_a_concurrent_sign_in_by_the_same_user(settings, monkeypatch):
    settings.PASSWORD_HASHERS = OUTDATED_HASHERS
    staff, _ = make_user("concurrent@example.test")
    _store_outdated_hash(staff)
    token = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    LoginLock.objects.create(user=staff, network="192.0.2.1/32", locked_until=timezone.now() + timedelta(minutes=5))
    verified, go, verify = threading.Event(), threading.Event(), PBKDF2PasswordHasher.verify

    def verify_then_wait(self, password, encoded):
        ok = verify(self, password, encoded)
        if threading.current_thread().name == "redeem":
            verified.set()  # the redemption has checked the password; the sign-in happens now
            go.wait(timeout=10)
        return ok

    monkeypatch.setattr(PBKDF2PasswordHasher, "verify", verify_then_wait)
    results = {}
    redeem = lambda: services.redeem_enrolment_link(token, staff.email, PASSWORD, _request("192.0.2.1"))  # noqa: E731
    thread = _run_named("redeem", redeem, results)
    assert verified.wait(timeout=10)
    assert services.password_login(staff.email, PASSWORD, _request("198.51.100.30")) is not None
    go.set()
    thread.join(timeout=30)
    assert isinstance(results["redeem"], UserSession), results["redeem"]
