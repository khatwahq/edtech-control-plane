"""Races of phase 1 PR 3d, each on real database connections (threads, each with its own connection). Nothing here
mocks the database: the hooks only pause one thread at a chosen point (a test may wait; a request never does)."""

from __future__ import annotations

import base64
import re
import threading
import time

import pytest
from django.contrib.auth.hashers import MD5PasswordHasher
from django.core import mail
from django.db import connection
from django.test import RequestFactory
from django.utils import timezone

from accounts import services as accounts
from accounts import totp
from accounts.models import AccountLink, StaffUser, UserSession
from rbac import services as rbac
from rbac import staff
from rbac.exceptions import Conflict, Forbidden
from rbac.models import UserRole
from tests.accounts.conftest import PASSWORD, UA, make_user
from tests.accounts.test_recovery import _token
from tests.accounts.test_review_blockers import _in_another_connection, _run_named

from .conftest import give, make_role, roles_version

RACE = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _request(user=None, purpose: str | None = None, ip: str = "198.51.100.7"):
    """A request; with ``user``, carrying a live full session of theirs (as the middleware would attach), and with
    ``purpose`` that session also holds a fresh step-up proof for it."""
    request = RequestFactory().post("/", REMOTE_ADDR=ip, HTTP_USER_AGENT=UA)
    if user is not None:
        proof = {"step_up_at": timezone.now(), "step_up_purpose": purpose} if purpose is not None else {}
        request.staff_session = UserSession.objects.create(
            user=user,
            stage=UserSession.Stage.FULL,
            session_key_hash="test-only",
            ua_hash="test-only",
            mfa_at=timezone.now(),
            **proof,
        )
    return request


def _wait_until(condition, what: str, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


def _lock_waiters() -> int:
    """How many other backends of this database are waiting on a row or transaction lock now."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
        )
        return cursor.fetchone()[0]


def _pause_after(monkeypatch, module, name: str, thread_name: str):
    """In the named thread, ``module.name`` runs, then the thread waits (its transaction still open)."""
    entered, release, original = threading.Event(), threading.Event(), getattr(module, name)

    def paused(*args, **kwargs):
        result = original(*args, **kwargs)
        if threading.current_thread().name == thread_name:
            entered.set()
            release.wait(timeout=15)
        return result

    monkeypatch.setattr(module, name, paused)
    return entered, release


def _join(*threads) -> None:
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive(), f"{thread.name} is stuck"


# --- 1. two invitations of one address --------------------------------------------------------------------------------


@RACE
def test_two_concurrent_invitations_of_one_address_make_one_account(monkeypatch):
    owner, _ = make_user("owner-r1@example.test", owner=True)
    both_checked = threading.Barrier(2, timeout=10)
    original = accounts.email_taken

    def check_then_meet(email):
        taken = original(email)
        both_checked.wait()  # both requests have passed the existence check before either inserts
        return taken

    monkeypatch.setattr(accounts, "email_taken", check_then_meet)
    results: dict = {}
    work = lambda: staff.invite(owner, email="same@example.test", name="", roles=[], request=_request(owner))  # noqa: E731
    threads = [_run_named(f"invite-{i}", work, results) for i in range(2)]
    _join(*threads)
    outcomes = sorted(type(value).__name__ for value in results.values())
    assert outcomes == ["Conflict", "StaffUser"], results
    conflict = next(v for v in results.values() if isinstance(v, Conflict))
    # guard: not-a-secret: an API error code, not a secret
    assert conflict.code == "email_taken"
    assert StaffUser.objects.filter(email="same@example.test").count() == 1
    assert AccountLink.objects.filter(user__email="same@example.test").count() == 1
    assert len([m for m in mail.outbox if m.to == ["same@example.test"]]) == 1


# --- 2. deactivate vs set_roles on the same user ----------------------------------------------------------------------


@RACE
def test_set_roles_waiting_behind_a_deactivation_is_refused(monkeypatch):
    owner, _ = make_user("owner-r2@example.test", owner=True)
    target, _ = make_user("target-r2@example.test")
    role = make_role({"users.view": "all"})
    stale = StaffUser.objects.get(pk=target.pk)  # what the roles view loaded before the deactivation
    entered, release = _pause_after(monkeypatch, accounts, "close_account", "deactivate")
    results: dict = {}
    deactivating = _run_named(
        "deactivate",
        lambda: staff.deactivate(owner, target, request=_request(owner, staff.DEACTIVATE_PURPOSE)),
        results,
    )
    assert entered.wait(timeout=10)  # the account row is locked and marked inactive, not committed yet
    assigning = _run_named(
        "set_roles",
        lambda: rbac.set_roles(owner, stale, [role], version=roles_version(stale), request=_request(owner)),
        results,
    )
    _wait_until(lambda: _lock_waiters() >= 1, "set_roles to wait on the account row")
    release.set()
    _join(deactivating, assigning)
    assert results["deactivate"] is None, results["deactivate"]
    # guard: not-a-secret: an API error code, not a secret
    assert isinstance(results["set_roles"], Conflict) and results["set_roles"].code == "user_inactive", results
    assert not UserRole.objects.filter(user=target).exists()


@RACE
def test_a_role_given_just_before_the_deactivation_lock_counts_in_the_subset_check(monkeypatch):
    owner, _ = make_user("owner-r3@example.test", owner=True)
    manager, _ = make_user("manager-r3@example.test")
    give(manager, make_role({"users.manage": "all"}))
    target, _ = make_user("target-r3@example.test")
    bigger = make_role({"roles.manage": "all"})  # the manager does not hold roles.manage
    original = accounts.locked_account
    granted = {}

    def owner_grants_then_lock(user_id, *args, **kwargs):
        if threading.current_thread().name == "deactivate" and not granted:
            # an Owner's role change commits on another connection after the request started, before the lock
            work = lambda: rbac.set_roles(  # noqa: E731
                owner, target, [bigger], version=1, request=_request(owner, rbac.DANGEROUS_GRANT_PURPOSE)
            )
            _in_another_connection(lambda: granted.update(rows=work()))
        return original(user_id, *args, **kwargs)

    monkeypatch.setattr(accounts, "locked_account", owner_grants_then_lock)
    results: dict = {}
    thread = _run_named(
        "deactivate",
        lambda: staff.deactivate(manager, target, request=_request(manager, staff.DEACTIVATE_PURPOSE)),
        results,
    )
    _join(thread)
    assert granted.get("rows"), "the concurrent grant did not happen"
    # guard: not-a-secret: an API error code, not a secret
    assert isinstance(results["deactivate"], Forbidden) and results["deactivate"].code == "not_a_subset", results
    target.refresh_from_db()
    assert target.is_active


# --- 3. deactivate vs enrolment completion ----------------------------------------------------------------------------


def _enrolment_session(user) -> tuple[UserSession, str]:
    """An enrolment session with a started seed, as after an enrolment link; returns it and a valid code."""
    request = _request()
    session = accounts.create_session(user, request, UserSession.Stage.ENROLMENT, via_enrolment_link=True)
    uri = accounts.start_enrolment(session)["otpauth_uri"]
    encoded = re.search(r"secret=([A-Z2-7]+)", uri).group(1)
    secret = base64.b32decode(encoded + "=" * (-len(encoded) % 8))
    return session, totp.code_at(secret, totp.current_step())


@RACE
@pytest.mark.parametrize("action", ["deactivate", "cancel"])
def test_an_enrolment_cannot_complete_on_an_account_closed_meanwhile(monkeypatch, action):
    owner, _ = make_user(f"owner-r4-{action}@example.test", owner=True)
    if action == "deactivate":  # an active user re-enrolling (after a TOTP reset)
        target, _ = make_user("target-r4@example.test", with_totp=False)
    else:  # an invited user activating
        target, _ = make_user("target-r4@example.test", with_totp=False, activated_at=None)
    give(target, make_role({"users.manage": "all"}))
    session, totp_code = _enrolment_session(target)
    entered, release = _pause_after(monkeypatch, accounts, "close_account", "close")
    results: dict = {}
    run = getattr(staff, action)
    request = _request(owner, staff.DEACTIVATE_PURPOSE) if action == "deactivate" else _request(owner)
    closing = _run_named("close", lambda: run(owner, target, request=request), results)
    assert entered.wait(timeout=10)
    confirming = _run_named(
        "confirm", lambda: accounts.confirm_enrolment(session, totp_code, _request(ip="198.51.100.8")), results
    )
    _wait_until(lambda: _lock_waiters() >= 1, "the enrolment to wait on the account row")
    release.set()
    _join(closing, confirming)
    assert results["close"] is None, results["close"]
    assert results["confirm"] is None, "an enrolment completed on a closed account"
    target.refresh_from_db()
    assert not target.is_active and not target.has_totp
    if action == "cancel":
        assert target.activated_at is None, "an invitation was activated after its cancellation"
    assert not UserSession.objects.filter(user=target, revoked_at__isnull=True).exists()


# --- 4. deactivate vs a login in progress -----------------------------------------------------------------------------


@RACE
def test_a_sign_in_whose_password_check_spans_a_deactivation_gets_no_session(monkeypatch):
    owner, _ = make_user("owner-r5@example.test", owner=True)
    target, _ = make_user("target-r5@example.test")
    verified, go, original = threading.Event(), threading.Event(), MD5PasswordHasher.verify

    def verify_then_wait(self, password, encoded):
        ok = original(self, password, encoded)  # the password has just been verified
        if threading.current_thread().name == "sign-in":
            verified.set()
            go.wait(timeout=10)
        return ok

    monkeypatch.setattr(MD5PasswordHasher, "verify", verify_then_wait)
    results: dict = {}
    signing_in = _run_named("sign-in", lambda: accounts.password_login(target.email, PASSWORD, _request()), results)
    assert verified.wait(timeout=10)
    done = {}
    _in_another_connection(
        lambda: done.update(result=staff.deactivate(owner, target, request=_request(owner, staff.DEACTIVATE_PURPOSE)))
    )
    assert "result" in done, "the deactivation could not run while the password was being checked"
    go.set()
    _join(signing_in)
    assert results["sign-in"] is None, "a session was made for a deactivated account"
    assert not UserSession.objects.filter(user=target, revoked_at__isnull=True).exists()


# --- 5. lock order: a password reset and a deactivation never deadlock ------------------------------------------------


@RACE
def test_a_password_reset_and_a_deactivation_take_locks_in_one_order(monkeypatch):
    owner, _ = make_user("owner-r6@example.test", owner=True)
    target, _ = make_user("target-r6@example.test")
    token = _token(accounts.create_link(target, AccountLink.Purpose.HOST_PASSWORD))
    paused, release, original = threading.Event(), threading.Event(), accounts.locked_account

    def pause_before_the_account_lock(user_id, *args, **kwargs):
        if threading.current_thread().name == "reset":
            paused.set()  # whatever reset_password locked before the account row stays locked meanwhile
            release.wait(timeout=15)
        return original(user_id, *args, **kwargs)

    monkeypatch.setattr(accounts, "locked_account", pause_before_the_account_lock)
    results: dict = {}
    resetting = _run_named(
        "reset", lambda: accounts.reset_password(token, "a-brand-new-passphrase-r6", "", _request()), results
    )
    assert paused.wait(timeout=10)
    deactivating = _run_named(
        "deactivate",
        lambda: staff.deactivate(owner, target, request=_request(owner, staff.DEACTIVATE_PURPOSE)),
        results,
    )
    _wait_until(lambda: "deactivate" in results or _lock_waiters() >= 1, "the deactivation to finish or wait")
    release.set()
    _join(resetting, deactivating)
    assert results["deactivate"] is None, results["deactivate"]
    assert isinstance(results["reset"], accounts.LinkError), results["reset"]
    target.refresh_from_db()
    assert not target.is_active and target.check_password(PASSWORD)
