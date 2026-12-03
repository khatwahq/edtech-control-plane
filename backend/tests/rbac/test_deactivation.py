"""Deactivation and reactivation (re-invitation), phase 1 PR 3d: completeness in one transaction, rule 9 with pending
and suspended permissions, the Owner, one's own account, step-up purposes, credentials wiped, and the API shape."""

from __future__ import annotations

import logging
import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from accounts import services as accounts
from accounts.models import AccountLink, LoginLock, RecoveryCode, StaffUser, UserSession
from rbac import services as rbac
from rbac.models import Role, UserRole
from tests.accounts.conftest import PASSWORD, code, login, make_user, new_client, post
from tests.accounts.test_recovery import _enrol, _token

from .conftest import give, make_role, roles_version, sign_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("commit_per_request")]

DEACTIVATE = "users.deactivate"
REINVITE = "users.reinvite"
NEW_PASSWORD = "a-returning-passphrase-" + "y" * 8


@pytest.fixture
def manager(clock):
    return sign_in(clock, "manager@example.test", {"users.manage": "all", "users.view": "all"})


def _deactivate(actor, target, clock=None, purpose=DEACTIVATE):
    if clock is not None:
        actor.step_up(clock, purpose)
    return actor.send("post", f"/api/users/{target.pk}/deactivate/")


def _reinvite(actor, target, roles=()):
    return actor.send("post", f"/api/users/{target.pk}/reinvite/", {"roles": [str(r.pk) for r in roles]})


def _last_link(to: str) -> str:
    body = [m for m in mail.outbox if m.to == [to] and "invited" in m.subject][-1].body
    return re.search(r"https?://\S+#token=\S+", body).group(0)


# --- completeness -----------------------------------------------------------------------------------------------------


def test_deactivation_ends_everything_that_could_authenticate_the_user(manager, clock, caplog):
    caplog.set_level(logging.DEBUG)
    target, secret = make_user("target@example.test")
    full = new_client()
    login(full, target, secret, clock)
    # a step-up proof on the full session
    assert post(full, "/api/auth/step-up/", {"purpose": "step_up.test", "code": code(secret, clock)}).status_code == 204
    clock.tick()
    pending = new_client()  # a sign-in half way (password done, TOTP next)
    assert post(pending, "/api/auth/login/", {"email": target.email, "password": PASSWORD}).status_code == 200
    reset_token = _token(accounts.create_link(target, AccountLink.Purpose.PASSWORD_RESET))
    enrol_token = _token(accounts.create_link(target, AccountLink.Purpose.ENROLMENT))
    accounts.generate_recovery_codes(target)
    LoginLock.objects.create(user=target, network="203.0.113.0/32", failures=1)
    session_rows = list(UserSession.objects.filter(user=target).values_list("pk", flat=True))

    response = _deactivate(manager, target, clock)
    assert response.status_code == 200 and response.json()["status"] == "inactive", response.content

    target.refresh_from_db()
    assert not target.is_active
    assert not UserSession.objects.filter(user=target, revoked_at__isnull=True).exists()
    assert not UserSession.objects.filter(pk__in=session_rows).exclude(step_up_purpose="").exists()
    assert not UserSession.objects.filter(pk__in=session_rows, step_up_at__isnull=False).exists()
    assert not UserSession.objects.filter(pk__in=session_rows, pending_totp_ciphertext__isnull=False).exists()
    assert not AccountLink.objects.filter(user=target, used_at__isnull=True).exists()
    assert not RecoveryCode.objects.filter(user=target).exists()
    assert not LoginLock.objects.filter(user=target).exists()
    # nothing authenticates any more
    assert full.get("/api/me/").status_code == 401
    assert post(pending, "/api/auth/totp/verify/", {"code": code(secret, clock)}).status_code in {401, 403}
    login_again = post(new_client(), "/api/auth/login/", {"email": target.email, "password": PASSWORD})
    assert login_again.status_code == 400 and login_again.json()["code"] == "invalid_credentials"
    mail.outbox.clear()
    assert post(new_client(), "/api/auth/password-reset/", {"email": target.email}).status_code == 202
    assert not [m for m in mail.outbox if m.to == [target.email]], "a reset link was sent to an inactive account"
    reset = post(
        new_client(),
        "/api/auth/password-reset/confirm/",
        {"token": reset_token, "new_password": "another-good-passphrase-1", "code": code(secret, clock, 1)},
    )
    assert reset.status_code == 400
    enrol = post(
        new_client(), "/api/auth/enrolment-link/", {"token": enrol_token, "email": target.email, "password": PASSWORD}
    )
    assert enrol.status_code == 400
    assert rbac.effective_permissions(target) == {}
    # audited, with no secret in the payload
    events = [r.getMessage() for r in caplog.records if r.name == "audit" and "users.deactivated" in r.getMessage()]
    assert len(events) == 1
    for token in (reset_token, enrol_token):
        assert token.split(".", 1)[1] not in caplog.text


def test_beat_sends_no_return_notice_to_a_deactivated_user(manager, clock):
    target, _ = make_user("suspended@example.test")
    StaffUser.objects.filter(pk=target.pk).update(
        dangerous_suspended_until=timezone.now() - timedelta(minutes=1), dangerous_return_notice_pending=True
    )
    assert _deactivate(manager, target, clock).status_code == 200
    mail.outbox.clear()
    assert accounts.announce_returned_permissions() == 0
    assert not mail.outbox


# --- who may deactivate whom ------------------------------------------------------------------------------------------


def test_deactivation_needs_a_fresh_step_up_for_its_own_purpose(manager, clock):
    target, _ = make_user("target@example.test")
    first = _deactivate(manager, target)
    assert first.status_code == 403
    assert (first.json()["code"], first.json()["purpose"]) == ("step_up_required", DEACTIVATE)
    assert _deactivate(manager, target, clock, purpose="step_up.test").status_code == 403
    target.refresh_from_db()
    assert target.is_active
    assert _deactivate(manager, target, clock).status_code == 200
    other, _ = make_user("other@example.test")
    reused = _deactivate(manager, other)
    assert reused.status_code == 403 and reused.json()["code"] == "step_up_required"


def test_a_refused_deactivation_does_not_spend_the_proof(manager, clock):
    owner_target, _ = make_user("owner2@example.test", owner=True)
    manager.step_up(clock, DEACTIVATE)
    assert _deactivate(manager, owner_target).status_code == 403
    target, _ = make_user("target@example.test")
    assert _deactivate(manager, target).status_code == 200


def test_nobody_deactivates_themselves(manager, owner, clock):
    for actor in (manager, owner):
        response = _deactivate(actor, actor.user, clock)
        assert response.status_code == 403 and response.json()["code"] == "own_account"
        actor.user.refresh_from_db()
        assert actor.user.is_active


def test_an_owner_is_never_deactivated_through_the_api(owner, clock):
    other_owner, _ = make_user("owner2@example.test", owner=True)
    response = _deactivate(owner, other_owner, clock)
    assert response.status_code == 403 and response.json()["code"] == "owner_host_only"
    other_owner.refresh_from_db()
    assert other_owner.is_active


@pytest.mark.parametrize("state", ["effective", "pending", "suspended"])
def test_deactivation_needs_the_target_to_be_a_subset(manager, clock, state):
    target, _ = make_user("bigger@example.test")
    if state == "pending":
        give(target, make_role({"roles.manage": "all"}), effective_at=timezone.now() + timedelta(hours=20))
    else:
        give(target, make_role({"roles.manage": "all"}))
    if state == "suspended":
        StaffUser.objects.filter(pk=target.pk).update(dangerous_suspended_until=timezone.now() + timedelta(hours=40))
    response = _deactivate(manager, target, clock)
    assert response.status_code == 403 and response.json()["code"] == "not_a_subset", state
    target.refresh_from_db()
    assert target.is_active


def test_owners_are_told_only_when_the_target_held_a_dangerous_permission(manager, owner, clock):
    plain, _ = make_user("plain@example.test")
    give(plain, make_role({"users.view": "all"}))
    mail.outbox.clear()
    assert _deactivate(manager, plain, clock).status_code == 200
    assert not [m for m in mail.outbox if m.to == [owner.user.email]]
    risky, _ = make_user("risky@example.test")
    give(risky, make_role({"users.manage": "all"}), effective_at=timezone.now() + timedelta(hours=3))  # pending
    assert _deactivate(manager, risky, clock).status_code == 200
    notices = [m for m in mail.outbox if m.to == [owner.user.email]]
    assert len(notices) == 1
    assert risky.email not in notices[0].subject and "users.manage" in notices[0].body


def test_deactivation_answers_409_on_an_inactive_or_invited_account(manager, clock):
    gone, _ = make_user("gone@example.test", is_active=False)
    manager.step_up(clock, DEACTIVATE)
    assert _deactivate(manager, gone).json()["code"] == "user_inactive"
    invited, _ = make_user("invited@example.test", with_totp=False, activated_at=None)
    assert _deactivate(manager, invited).json()["code"] == "not_activated"
    assert _deactivate(manager, make_user("ok@example.test")[0]).status_code == 200, "the proof was not spent"


def test_roles_cannot_be_given_to_a_deactivated_user(owner, clock):
    target, _ = make_user("target@example.test")
    _deactivate(owner, target, clock)
    response = owner.send(
        "put", f"/api/users/{target.pk}/roles/", {"version": roles_version(target), "roles": [str(make_role({}).pk)]}
    )
    assert response.status_code == 409 and response.json()["code"] == "user_inactive"
    assert not UserRole.objects.filter(user=target).exists()


def test_the_deactivate_body_refuses_any_field(manager, clock):
    target, _ = make_user("target@example.test")
    manager.step_up(clock, DEACTIVATE)
    response = manager.send("post", f"/api/users/{target.pk}/deactivate/", {"is_active": True})
    assert response.status_code == 400
    target.refresh_from_db()
    assert target.is_active


# --- reactivation is a re-invitation ----------------------------------------------------------------------------------


def test_reinvitation_wipes_every_credential_and_starts_a_new_invitation(manager, clock):
    target, secret = make_user("back@example.test")
    old_codes = accounts.generate_recovery_codes(target)
    give(target, make_role({"users.view": "all"}))
    _deactivate(manager, target, clock)
    role = make_role({"users.view": "all"})
    response = _reinvite(manager, target, [role])
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["status"] == "invited" and body["activated_at"] is None and "#token=" not in response.content.decode()
    assert [r["id"] for r in body["roles"]] == [str(role.pk)]
    target.refresh_from_db()
    assert target.is_active and target.activated_at is None and target.invited_by_id == manager.user.pk
    assert not target.has_usable_password() and not target.has_totp and target.enrolment_link_required
    assert target.totp_ciphertext is None and target.last_totp_step is None
    assert not RecoveryCode.objects.filter(user=target).exists()
    assert rbac.effective_permissions(target) == {}
    # the old password, TOTP and recovery codes do nothing
    assert post(new_client(), "/api/auth/login/", {"email": target.email, "password": PASSWORD}).status_code == 400
    assert not accounts.use_recovery_code(target, old_codes[0])
    assert not accounts.verify_user_totp(target, code(secret, clock))
    # the new link activates it again with new credentials
    client = new_client()
    token = _token(_last_link(target.email))
    accepted = post(
        client, "/api/auth/enrolment-link/", {"token": token, "email": target.email, "new_password": NEW_PASSWORD}
    )
    assert accepted.status_code == 200
    _enrol(client, clock)
    target.refresh_from_db()
    assert target.status == "active" and client.get("/api/me/").json()["permissions"] == {"users.view": "all"}


def test_reinvitation_follows_the_invitation_rules(manager, owner, clock):
    target, _ = make_user("back@example.test")
    _deactivate(owner, target, clock)
    escalation = _reinvite(manager, target, [make_role({"roles.manage": "all"})])
    assert escalation.status_code == 403 and escalation.json()["code"] == "escalation"
    owner_role = _reinvite(owner, target, [Role.objects.get(is_system=True)])
    assert owner_role.status_code == 403 and owner_role.json()["code"] == "owner_role_locked"
    dangerous = make_role({"users.manage": "all"})
    needs = _reinvite(owner, target, [dangerous])
    assert needs.status_code == 403 and needs.json()["purpose"] == REINVITE
    owner.step_up(clock, "users.invite")  # another purpose
    assert _reinvite(owner, target, [dangerous]).status_code == 403
    owner.step_up(clock, REINVITE)
    assert _reinvite(owner, target, [dangerous]).status_code == 200
    target.refresh_from_db()
    assert target.status == "invited"


def test_reinvitation_needs_the_old_roles_to_be_a_subset(manager, owner, clock):
    target, _ = make_user("back@example.test")
    give(target, make_role({"roles.manage": "all"}))
    _deactivate(owner, target, clock)
    response = _reinvite(manager, target, [])
    assert response.status_code == 403 and response.json()["code"] == "not_a_subset"
    target.refresh_from_db()
    assert not target.is_active


def test_reinvitation_refuses_an_active_account_and_a_deactivated_owner(owner, clock):
    active, _ = make_user("active@example.test")
    assert _reinvite(owner, active).json()["code"] == "user_active"
    old_owner, _ = make_user("oldowner@example.test", owner=True)
    StaffUser.objects.filter(pk=old_owner.pk).update(is_active=False)  # only possible outside the API
    response = _reinvite(owner, old_owner)
    assert response.status_code == 403 and response.json()["code"] == "owner_host_only"
    old_owner.refresh_from_db()
    assert not old_owner.is_active


def test_the_reinvite_body_refuses_any_other_field(owner, clock):
    target, _ = make_user("back@example.test")
    _deactivate(owner, target, clock)
    for extra in ({"is_active": True}, {"activated_at": "2020-01-01T00:00:00Z"}, {"email": "x@example.test"}):
        response = owner.send("post", f"/api/users/{target.pk}/reinvite/", {"roles": [], **extra})
        assert response.status_code == 400, extra
    target.refresh_from_db()
    assert not target.is_active


# --- the staff list and detail ----------------------------------------------------------------------------------------


def test_the_staff_api_shows_status_and_roles_with_explicit_fields(manager, owner, clock):
    viewer = sign_in(clock, "viewer@example.test", {"users.view": "all"})
    make_user("invited@example.test", with_totp=False, activated_at=None)
    gone, _ = make_user("gone@example.test", is_active=False)
    listing = {u["email"]: u for u in viewer.get("/api/users/").json()}
    assert listing["invited@example.test"]["status"] == "invited"
    assert listing["gone@example.test"]["status"] == "inactive"
    assert listing[manager.user.email]["status"] == "active"
    expected = {"id", "email", "name", "is_active", "status", "invited_at", "activated_at", "roles", "roles_version"}
    assert set(listing[manager.user.email]) == expected  # users.view: no countdown
    detail = manager.get(f"/api/users/{gone.pk}/").json()
    assert set(detail) == expected | {"dangerous_suspended_until"}
    for forbidden in ("password", "totp", "last_totp_step", "enrolment_link_required", "invited_by", "token"):
        assert not any(forbidden in key for key in detail), forbidden


def test_staff_routes_are_scoped_and_unknown_ids_are_404(manager, clock):
    nobody = sign_in(clock, "nobody@example.test", {})
    target, _ = make_user("target@example.test")
    assert nobody.get("/api/users/").status_code == 403
    assert nobody.get(f"/api/users/{target.pk}/").status_code == 403
    missing = "00000000-0000-0000-0000-00000000abcd"
    manager.step_up(clock, DEACTIVATE)
    for action in ("deactivate", "resend-invitation", "cancel-invitation", "reinvite"):
        body = {"roles": []} if action == "reinvite" else {}
        assert manager.send("post", f"/api/users/{missing}/{action}/", body).status_code == 404, action
