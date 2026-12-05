"""Review blockers of PR #10 (head d998981): the actor re-read under its row lock, credential writers against a
deactivation, the global lock order, and an invitation link's attempt budget. Every race runs on real database
connections (threads, each with its own connection); the hooks only pause one thread at a chosen point."""

from __future__ import annotations

import threading
from contextlib import suppress
from datetime import timedelta

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.utils import timezone

from accounts import services as accounts
from accounts import totp
from accounts.exceptions import SessionEnded, StepUpRequired
from accounts.models import AccountLink, RecoveryCode, StaffUser, UserSession
from rbac import services as rbac
from rbac import staff
from rbac.exceptions import Forbidden
from rbac.models import Role, UserRole
from tests.accounts.conftest import make_user, new_client, post
from tests.accounts.test_recovery import _token
from tests.accounts.test_review_blockers import _in_another_connection, _run_named

from .conftest import give, make_role, role_version, roles_version
from .test_staff_races import RACE, _join, _lock_waiters, _pause_after, _request, _wait_until


def _pause_before(monkeypatch, module, name: str, thread_name: str):
    """In the named thread, ``module.name`` waits before it runs (whatever the thread locked so far stays locked)."""
    entered, release, original = threading.Event(), threading.Event(), getattr(module, name)

    def paused(*args, **kwargs):
        if threading.current_thread().name == thread_name:
            entered.set()
            release.wait(timeout=15)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, name, paused)
    return entered, release


def _deadlocks(results: dict) -> list:
    return [value for value in results.values() if isinstance(value, Exception) and "deadlock" in str(value).lower()]


def _deactivation(owner, target):
    return lambda: staff.deactivate(owner, target, request=_request(owner, staff.DEACTIVATE_PURPOSE))


# --- 1. an invitation link: the account-dependent password check comes after the address check -----------------------

INVITED_EMAIL = "longinvitee.person@example.test"
SIMILAR = "longinvitee.person@example"  # rejected by the email-similarity validator, accepted by the others


def _invitation():
    invited, _ = make_user(INVITED_EMAIL, with_totp=False, activated_at=None, enrolment_link_required=True)
    token = _token(accounts.create_link(invited, AccountLink.Purpose.ENROLMENT))
    return invited, token, AccountLink.objects.get(user=invited)


@pytest.mark.django_db
def test_a_password_similar_to_the_invited_address_with_a_wrong_address_is_one_generic_failed_attempt():
    invited, token, link = _invitation()
    for attempt in range(1, 6):
        password = SIMILAR if attempt % 2 else f"an-unrelated-passphrase-{attempt}"
        with pytest.raises(accounts.LinkError):  # the same answer for both: nothing about the address leaks
            accounts.accept_invitation(token, "someone-else@example.test", password, _request())
        link.refresh_from_db()
        assert link.attempts == attempt, "the check ran without spending an attempt"
    with pytest.raises(accounts.LinkError):  # the budget is spent: even the right address and a good password fail
        accounts.accept_invitation(token, INVITED_EMAIL, "a-strong-unrelated-passphrase", _request())
    invited.refresh_from_db()
    assert not invited.check_password("a-strong-unrelated-passphrase")
    assert not UserSession.objects.filter(user=invited).exists()


@pytest.mark.django_db
def test_the_api_answers_a_similar_and_an_unrelated_password_alike_for_a_wrong_address():
    _, token, _ = _invitation()
    bodies = []
    for password in (SIMILAR, "an-unrelated-passphrase-x"):
        response = post(
            new_client(),
            "/api/auth/enrolment-link/",
            {"token": token, "email": "someone-else@example.test", "new_password": password},
        )
        bodies.append((response.status_code, response.json()))
    assert bodies[0] == bodies[1] and bodies[0][0] == 400, bodies


@pytest.mark.django_db
def test_the_similarity_rule_is_still_enforced_once_the_address_is_right():
    _, token, link = _invitation()
    with pytest.raises(ValidationError):
        accounts.accept_invitation(token, INVITED_EMAIL, SIMILAR, _request())
    link.refresh_from_db()
    assert link.attempts == 1 and link.used_at is None
    with pytest.raises(ValidationError):  # an account-independent rule is answered before any attempt is spent
        accounts.accept_invitation(token, INVITED_EMAIL, "short", _request())
    link.refresh_from_db()
    assert link.attempts == 1
    session = accounts.accept_invitation(token, INVITED_EMAIL, "a-strong-unrelated-passphrase", _request())
    assert session.stage == UserSession.Stage.ENROLMENT


# --- 2. the actor is re-read under its row lock --------------------------------------------------------------------


def _manager(email: str) -> StaffUser:
    manager, _ = make_user(email)
    give(manager, make_role({"users.manage": "all", "roles.manage": "all"}))
    return manager


@RACE
def test_an_invitation_in_flight_while_the_inviter_is_deactivated_does_not_commit(monkeypatch):
    owner, _ = make_user("owner-a1@example.test", owner=True)
    manager = _manager("manager-a1@example.test")
    entered, release = _pause_before(monkeypatch, accounts, "email_taken", "invite")
    results: dict = {}
    request = _request(manager)  # the middleware admitted the manager's live session
    inviting = _run_named(
        "invite",
        lambda: staff.invite(manager, email="late@example.test", name="", roles=[], request=request),
        results,
    )
    assert entered.wait(timeout=10)  # the invitation has read its actor; its transaction has not started
    _in_another_connection(lambda: results.update(deactivate=_deactivation(owner, manager)()))
    assert "deactivate" in results and results["deactivate"] is None, results
    release.set()
    _join(inviting)
    assert isinstance(results["invite"], Forbidden), results["invite"]
    assert not StaffUser.objects.filter(email="late@example.test").exists()
    assert not [m for m in mail.outbox if m.to == ["late@example.test"]]


def _state():
    return (
        sorted(StaffUser.objects.values_list("email", "is_active", "activated_at", "password")),
        sorted(Role.objects.values_list("name", "description")),
        sorted((str(u), str(r)) for u, r in UserRole.objects.values_list("user_id", "role_id")),
        AccountLink.objects.filter(used_at__isnull=True).count(),
    )


@RACE
@pytest.mark.parametrize(
    "operation",
    ["resend", "cancel", "reinvite", "deactivate", "set_roles", "create_role", "update_role", "delete_role"],
)
def test_an_operation_admitted_before_its_actor_was_deactivated_does_not_commit(operation):
    owner, _ = make_user("owner-a2@example.test", owner=True)
    manager = _manager("manager-a2@example.test")
    invited, _ = make_user("invited-a2@example.test", with_totp=False, activated_at=None)
    accounts.create_link(invited, AccountLink.Purpose.ENROLMENT)
    closed, _ = make_user("closed-a2@example.test", is_active=False)
    active, _ = make_user("active-a2@example.test")
    spare = make_role({}, name="Spare a2")
    purpose = staff.DEACTIVATE_PURPOSE if operation == "deactivate" else None
    request = _request(manager, purpose)  # admitted: authenticated, active, holding users.manage and roles.manage
    stale = StaffUser.objects.get(pk=manager.pk)
    _in_another_connection(_deactivation(owner, manager))
    assert not StaffUser.objects.get(pk=manager.pk).is_active
    work = {
        "resend": lambda: staff.resend(stale, invited, request=request),
        "cancel": lambda: staff.cancel(stale, invited, request=request),
        "reinvite": lambda: staff.reinvite(stale, closed, roles=[], request=request),
        "deactivate": lambda: staff.deactivate(stale, active, request=request),
        "set_roles": lambda: rbac.set_roles(stale, active, [spare], version=roles_version(active), request=request),
        "create_role": lambda: rbac.create_role(stale, name="Made late", permissions={}, request=request),
        "update_role": lambda: rbac.update_role(
            stale, spare, description="changed late", version=role_version(spare), request=request
        ),
        "delete_role": lambda: rbac.delete_role(stale, spare, request=request),
    }[operation]
    before = _state()
    mail.outbox.clear()
    with pytest.raises((Forbidden, StepUpRequired)) as refused:
        work()
    assert _state() == before, "a deactivated actor's operation changed something"
    assert not mail.outbox
    if isinstance(refused.value, Forbidden):
        # guard: not-a-secret: an API error code, not a secret
        assert refused.value.code == "actor_inactive", refused.value.code


@RACE
@pytest.mark.parametrize("operation", ["reset_totp", "cancel_wait"])
def test_an_owner_action_admitted_before_its_actor_lost_the_owner_role_does_not_commit(operation):
    make_user("keeper-a3@example.test", owner=True)
    leaving, _ = make_user("leaving-a3@example.test", owner=True)
    target, _ = make_user("target-a3@example.test")
    StaffUser.objects.filter(pk=target.pk).update(dangerous_suspended_until=timezone.now() + timedelta(hours=5))
    request = _request(leaving)
    stale = StaffUser.objects.get(pk=leaving.pk)
    _in_another_connection(lambda: rbac.remove_owner_on_host(StaffUser.objects.get(pk=leaving.pk), None))
    assert not rbac.holds_owner_role(stale)
    target.refresh_from_db()
    work = {
        "reset_totp": lambda: accounts.reset_totp(stale, target, "verified by a video call", request),
        "cancel_wait": lambda: accounts.cancel_dangerous_wait(stale, target, "verified by a video call", request),
    }[operation]
    with pytest.raises(Forbidden):
        work()
    after = StaffUser.objects.get(pk=target.pk)
    assert after.has_totp and after.dangerous_suspended_until == target.dangerous_suspended_until
    assert not AccountLink.objects.filter(user=target).exists()


# --- 3. credential writers against a deactivation --------------------------------------------------------------------


def _assert_nothing_left(target) -> None:
    target.refresh_from_db()
    assert not target.is_active
    assert not RecoveryCode.objects.filter(user=target).exists(), "a recovery code was written after the closure"
    assert not AccountLink.objects.filter(user=target, used_at__isnull=True).exists(), "a live link survived"
    assert not UserSession.objects.filter(user=target, pending_totp_ciphertext__isnull=False).exists(), "a seed"
    assert not UserSession.objects.filter(user=target, revoked_at__isnull=True).exists()


def _close_while_paused(entered, release, writer, owner, target, *, writer_outcome) -> dict:
    """The writer thread was admitted and is paused before its write; a deactivation runs meanwhile. It commits at
    once if nothing holds the account row, and waits otherwise. Then the writer continues. ``writer_outcome`` checks
    what the writer returned or raised: the outcome the lock order gives, so an unrelated failure of the writer cannot
    pass for it."""
    results: dict = {}
    writing = _run_named("writer", writer, results)
    assert entered.wait(timeout=10)
    closing = _run_named("close", _deactivation(owner, target), results)
    _wait_until(lambda: "close" in results or _lock_waiters() >= 1, "the deactivation to finish or wait")
    release.set()
    _join(writing, closing)
    assert not _deadlocks(results), results
    assert results["close"] is None, results["close"]
    assert writer_outcome(results["writer"]), results["writer"]
    return results


@RACE
def test_recovery_codes_regenerated_across_a_deactivation_leave_none(monkeypatch):
    owner, _ = make_user("owner-w1@example.test", owner=True)
    target, _ = make_user("target-w1@example.test")
    request = _request(target)
    stale = StaffUser.objects.get(pk=target.pk)
    entered, release = _pause_before(monkeypatch, accounts, "generate_recovery_codes", "writer")
    # The writer holds the account row while paused: the deactivation waits, then removes the codes it wrote.
    _close_while_paused(
        entered,
        release,
        lambda: accounts.regenerate_recovery_codes(stale, request),
        owner,
        target,
        writer_outcome=lambda out: isinstance(out, list) and len(out) == 10,
    )
    _assert_nothing_left(target)


@RACE
def test_an_enrolment_started_across_a_deactivation_leaves_no_seed(monkeypatch):
    owner, _ = make_user("owner-w2@example.test", owner=True)
    target, _ = make_user("target-w2@example.test", with_totp=False)
    session = accounts.create_session(target, _request(), UserSession.Stage.ENROLMENT, via_enrolment_link=True)
    entered, release = _pause_before(monkeypatch, totp, "new_secret", "writer")
    # The deactivation commits first (the writer holds no row yet) and revokes the enrolment session.
    _close_while_paused(
        entered,
        release,
        lambda: accounts.start_enrolment(session),
        owner,
        target,
        writer_outcome=lambda out: isinstance(out, SessionEnded),
    )
    _assert_nothing_left(target)


@RACE
def test_a_reset_email_worker_across_a_deactivation_leaves_no_link(monkeypatch):
    owner, _ = make_user("owner-w3@example.test", owner=True)
    target, _ = make_user("target-w3@example.test")
    entered, release = _pause_before(monkeypatch, accounts, "create_link", "writer")
    _close_while_paused(
        entered,
        release,
        lambda: accounts.send_password_reset_email(str(target.pk)),
        owner,
        target,
        writer_outcome=lambda out: out is None,  # the worker finishes without an error either way
    )
    _assert_nothing_left(target)


@RACE
def test_an_owner_totp_reset_across_a_deactivation_leaves_no_link(monkeypatch):
    owner, _ = make_user("owner-w4@example.test", owner=True)
    target, _ = make_user("target-w4@example.test")
    request = _request(owner)
    stale = StaffUser.objects.get(pk=target.pk)
    entered, release = _pause_before(monkeypatch, accounts, "_clear_totp", "writer")
    _close_while_paused(
        entered,
        release,
        lambda: accounts.reset_totp(owner, stale, "verified by a video call", request),
        owner,
        target,
        writer_outcome=lambda out: out is None,  # the reset completed; the deactivation then voids its link
    )
    _assert_nothing_left(target)


# --- 4. lock order: no deadlock --------------------------------------------------------------------------------------


@RACE
def test_a_recovery_code_sign_in_and_a_deactivation_never_deadlock(monkeypatch):
    owner, _ = make_user("owner-d1@example.test", owner=True)
    target, _ = make_user("target-d1@example.test")
    codes = accounts.generate_recovery_codes(target)
    session = accounts.create_session(target, _request(), UserSession.Stage.MFA_PENDING)
    entered, release = _pause_after(monkeypatch, accounts, "use_recovery_code", "writer")
    _close_while_paused(
        entered,
        release,
        lambda: accounts.verify_mfa(session, _request(ip="198.51.100.9"), recovery_code=codes[0]),
        owner,
        target,
        writer_outcome=lambda out: out in (None, UserSession.Stage.ENROLMENT),
    )
    _assert_nothing_left(target)


@RACE
def test_reciprocal_deactivations_never_deadlock(monkeypatch):
    first = _manager("first-d2@example.test")
    second = _manager("second-d2@example.test")
    both_proved = threading.Barrier(2, timeout=3)
    original = accounts.require_step_up

    def prove_then_meet(session, purpose):
        original(session, purpose)
        # each has spent its own step-up proof before either revokes the other's sessions; a broken barrier means the
        # other request is waiting on a lock this one holds: nothing to meet
        with suppress(threading.BrokenBarrierError):
            both_proved.wait()

    monkeypatch.setattr(accounts, "require_step_up", prove_then_meet)
    results: dict = {}
    threads = [
        _run_named("first", _deactivation(first, second), results),
        _run_named("second", _deactivation(second, first), results),
    ]
    _join(*threads)
    assert not _deadlocks(results), results
    outcomes = sorted(type(value).__name__ for value in results.values())
    assert outcomes == ["Forbidden", "NoneType"], results
    refused = next(value for value in results.values() if isinstance(value, Forbidden))
    # guard: not-a-secret: an API error code, not a secret
    assert refused.code == "actor_inactive"
    assert sorted(StaffUser.objects.filter(pk__in=[first.pk, second.pk]).values_list("is_active", flat=True)) == [
        False,
        True,
    ]


# --- 5. update_role decides on the actor's permissions read after the role-edit lock -----------------------------


@RACE
def test_a_role_edit_waiting_behind_one_that_removes_the_actors_grant_is_refused(monkeypatch):
    owner, _ = make_user("owner-e1@example.test", owner=True)
    editor, _ = make_user("editor-e1@example.test")
    give(editor, make_role({"roles.manage": "all"}, name="Role editors e1"))
    shared = make_role({"users.view": "all"}, name="Shared e1")  # P = users.view, not dangerous
    give(editor, shared)
    target = make_role({}, name="Target e1")
    entered, release = _pause_after(monkeypatch, rbac, "_revoke_if_lost", "remove")
    results: dict = {}
    removing = _run_named(
        "remove",
        lambda: rbac.update_role(owner, shared, permissions={}, version=role_version(shared), request=_request(owner)),
        results,
    )
    assert entered.wait(timeout=10)  # P is removed from the shared role; that edit has not committed
    granting = _run_named(
        "grant",
        lambda: rbac.update_role(
            editor, target, permissions={"users.view": "all"}, version=role_version(target), request=_request(editor)
        ),
        results,
    )
    _wait_until(lambda: _lock_waiters() >= 1, "the second edit to wait on the role-edit lock")
    release.set()
    _join(removing, granting)
    assert results["remove"] == shared, results["remove"]
    assert isinstance(results["grant"], Forbidden), results["grant"]
    # guard: not-a-secret: an API error code, not a secret
    assert results["grant"].code == "escalation"
    assert rbac.role_permissions(Role.objects.get(pk=target.pk)) == {}
