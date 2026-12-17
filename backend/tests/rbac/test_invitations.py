"""Invitations (phase 1 PR 3d): invite, accept, activate, resend, cancel. Escalation, step-up purposes, the wait from
activation, link handling, email content, rate limit and mass assignment."""

from __future__ import annotations

import logging
import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from accounts import services as accounts
from accounts.models import AccountLink, LoginLock, StaffUser, UserSession
from rbac import services as rbac
from rbac.models import Role, UserRole
from tests.accounts.conftest import PASSWORD, code, make_user, new_client, post
from tests.accounts.test_recovery import _enrol, _token

from .conftest import make_role, roles_version, sign_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("commit_per_request")]

NEW_PASSWORD = "an-invited-passphrase-" + "x" * 8
INVITE = "users.invite"


INVITED = "[Control Plane] You are invited to the control plane"


def _invitations():
    return [m for m in mail.outbox if m.subject == INVITED]


def _link_from_mail() -> str:
    return re.search(r"https?://\S+#token=\S+", _invitations()[-1].body).group(0)


def _invite(actor, email="new@example.test", roles=(), **extra):
    return actor.send("post", "/api/users/", {"email": email, "roles": [str(r.pk) for r in roles], **extra})


def _accept(token, email, new_password=NEW_PASSWORD, client=None):
    client = client or new_client()
    response = post(client, "/api/auth/enrolment-link/", {"token": token, "email": email, "new_password": new_password})
    return client, response


def _activate(token, email, clock):
    client, response = _accept(token, email)
    assert response.status_code == 200 and response.json() == {"next": "enrolment"}, response.content
    secret, codes = _enrol(client, clock)
    return client, secret, codes


@pytest.fixture
def manager(clock):
    return sign_in(clock, "manager@example.test", {"users.manage": "all", "users.view": "all"})


# --- invite -----------------------------------------------------------------------------------------------------------


def test_an_invitation_creates_an_invited_account_and_emails_the_link_after_commit(manager, caplog, settings):
    settings.PUBLIC_BASE_URL = "https://panel.example.test"
    caplog.set_level(logging.DEBUG)
    role = make_role({"users.view": "all"})
    response = _invite(manager, "New.Person@Example.test", [role], name="New Person")
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["status"] == "invited" and body["email"] == "new.person@example.test"
    assert body["activated_at"] is None and body["invited_at"]
    invited = StaffUser.objects.get(email="new.person@example.test")
    assert not invited.has_usable_password() and not invited.has_totp and invited.enrolment_link_required
    assert invited.invited_by_id == manager.user.pk
    assert [r.role_id for r in UserRole.objects.filter(user=invited)] == [role.pk]
    assert len(_invitations()) == 1 and _invitations()[0].to == ["new.person@example.test"]
    url = _link_from_mail()
    (message,) = _invitations()
    assert message.body == (
        "Open this link within 30 minutes, enter this email address, choose a password and enrol an "
        f"authenticator app:\n\n{url}\n\nIf you did not expect this, ignore this email."
    )
    ((html, mime),) = message.alternatives
    assert mime == "text/html" and "STAFF INVITE" in html
    assert "Email address" in html and html.count(invited.email) == 1 and manager.user.email not in html
    assert "Expires in" in html and "Environment" in html
    assert f'href="{url}"' in html and html.count(url) == 2
    token = _token(url)
    secret_part = token.split(".", 1)[1]
    # the link is never returned, logged or audited
    assert secret_part not in response.content.decode() and "#token=" not in response.content.decode()
    assert secret_part not in caplog.text and url not in caplog.text
    link = AccountLink.objects.get(user=invited)
    assert link.purpose == "enrolment" and link.created_by_id == manager.user.pk
    assert secret_part not in link.token_hmac
    actions = [r.getMessage() for r in caplog.records if r.name == "audit"]
    assert any('"action": "users.invited"' in a for a in actions)


def test_an_invited_account_holds_nothing_and_cannot_sign_in(manager):
    role = make_role({"users.view": "all"})
    assert _invite(manager, roles=[role]).status_code == 201
    invited = StaffUser.objects.get(email="new@example.test")
    assert rbac.effective_permissions(invited) == {}
    assert rbac.pending_permissions(invited) == []
    assert StaffUser.objects.for_user(invited, "users.view").count() == 0
    # even with the password chosen through the link, before the TOTP enrolment completes
    _accept(_token(_link_from_mail()), invited.email)
    login = post(new_client(), "/api/auth/login/", {"email": invited.email, "password": NEW_PASSWORD})
    assert login.status_code == 400 and login.json()["code"] == "invalid_credentials"


def test_accepting_then_enrolling_activates_the_account(manager, clock):
    role = make_role({"users.view": "all"})
    _invite(manager, roles=[role])
    client, secret, codes = _activate(_token(_link_from_mail()), "new@example.test", clock)
    invited = StaffUser.objects.get(email="new@example.test")
    assert invited.status == "active" and invited.activated_at is not None and len(codes) == 10
    assert client.get("/api/me/").json()["permissions"] == {"users.view": "all"}
    # and from now on the normal sign-in works
    other = new_client()
    assert post(other, "/api/auth/login/", {"email": invited.email, "password": NEW_PASSWORD}).status_code == 200
    assert post(other, "/api/auth/totp/verify/", {"code": code(secret, clock)}).status_code == 200


def test_the_invitation_link_is_single_use(manager, clock):
    _invite(manager)
    token = _token(_link_from_mail())
    _activate(token, "new@example.test", clock)
    _, again = _accept(token, "new@example.test")
    assert again.status_code == 400 and again.json()["code"] == "invalid_link"


def test_the_link_needs_the_invited_address_and_burns_after_5_wrong_ones(manager):
    _invite(manager)
    token = _token(_link_from_mail())
    for i in range(5):
        _, response = _accept(token, f"someone-{i}@example.test", client=new_client(REMOTE_ADDR=f"198.51.100.{i}"))
        assert response.status_code == 400
    _, right = _accept(token, "new@example.test", client=new_client(REMOTE_ADDR="198.51.100.99"))
    assert right.status_code == 400, "the link survived 5 failed checks"
    assert AccountLink.objects.get(user__email="new@example.test").attempts == 5


def test_failed_sign_ins_on_an_invited_address_neither_lock_it_nor_burn_its_link(manager, clock):
    _invite(manager)
    token = _token(_link_from_mail())
    stranger = new_client(REMOTE_ADDR="203.0.113.66")
    for _ in range(7):  # more than the lockout threshold, from one address
        post(stranger, "/api/auth/login/", {"email": "new@example.test", "password": "guessing-" + "z" * 8})
    assert not LoginLock.objects.filter(user__email="new@example.test").exists()
    _activate(token, "new@example.test", clock)  # the link was not spent by a lock


def test_a_weak_password_uses_no_attempt(manager):
    _invite(manager)
    token = _token(_link_from_mail())
    _, response = _accept(token, "new@example.test", new_password="short")
    assert response.status_code == 400 and "new_password" in response.json()["fields"]
    assert AccountLink.objects.get(user__email="new@example.test").attempts == 0


def test_an_expired_invitation_link_is_refused(manager):
    _invite(manager)
    token = _token(_link_from_mail())
    AccountLink.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert _accept(token, "new@example.test")[1].status_code == 400


def test_invitation_and_reset_links_do_not_cross_paths(manager, clock):
    _invite(manager)
    token = _token(_link_from_mail())
    # the invitation link with the "existing password" form is refused
    wrong_path = post(
        new_client(), "/api/auth/enrolment-link/", {"token": token, "email": "new@example.test", "password": "x" * 12}
    )
    assert wrong_path.status_code == 400
    # an existing account's enrolment link (after a TOTP reset) never takes a new password
    staff, _ = make_user("existing@example.test")
    reset_token = _token(accounts.create_link(staff, AccountLink.Purpose.ENROLMENT))
    assert _accept(reset_token, staff.email)[1].status_code == 400
    staff.refresh_from_db()
    assert staff.check_password(PASSWORD)


def test_the_body_takes_exactly_one_password_field(manager):
    _invite(manager)
    token = _token(_link_from_mail())
    both = post(
        new_client(),
        "/api/auth/enrolment-link/",
        {"token": token, "email": "new@example.test", "password": "x" * 12, "new_password": NEW_PASSWORD},
    )
    assert both.status_code == 400


def test_an_existing_address_is_a_conflict_for_the_inviter(manager):
    make_user("taken@example.test")
    make_user("gone@example.test", is_active=False)
    for email in ("taken@example.test", "TAKEN@example.test ", "gone@example.test", manager.user.email):
        response = _invite(manager, email)
        assert response.status_code == 409 and response.json()["code"] == "email_taken", email
    assert _invitations() == []


def test_mass_assignment_is_refused(manager):
    for extra in (
        {"is_active": False},
        {"activated_at": "2020-01-01T00:00:00Z"},
        {"is_owner": True},
        {"is_system": True},
        {"password": "a-chosen-passphrase-1"},
        {"invited_by": str(manager.user.pk)},
        {"id": "00000000-0000-0000-0000-000000000001"},
        {"totp_confirmed_at": "2020-01-01T00:00:00Z"},
        {"enrolment_link_required": False},
    ):
        response = _invite(manager, "mass@example.test", **extra)
        assert response.status_code == 400, extra
    assert not StaffUser.objects.filter(email="mass@example.test").exists()


def test_invalid_email_or_duplicate_roles_are_refused(manager):
    role = make_role({})
    assert _invite(manager, "not-an-email").status_code == 400
    assert _invite(manager, "a@example.test\r\nBcc: x@example.test").status_code == 400
    assert _invite(manager, "dup@example.test", [role, role]).status_code == 400
    missing = manager.send("post", "/api/users/", {"email": "m@example.test", "roles": [str(manager.user.pk)]})
    assert missing.status_code == 404
    assert not StaffUser.objects.filter(email__in=["dup@example.test", "m@example.test"]).exists()


def test_the_email_carries_no_untrusted_text_in_its_subject_or_body(manager):
    name = "Mallory\r\nBcc: victim@example.test <b>hi</b>"
    assert _invite(manager, "plain@example.test", name=name).status_code == 201
    (message,) = _invitations()
    assert "Mallory" not in message.body and "<b>" not in message.body and "Bcc" not in message.body
    assert manager.user.email not in message.body
    # the HTML part is the layout around the same text (core/email.py): no untrusted text there either
    ((html, kind),) = message.alternatives
    assert kind == "text/html" and "Mallory" not in html and "<b>" not in html and "Bcc" not in html
    assert manager.user.email not in html
    assert message.to == ["plain@example.test"] and not message.bcc and not message.cc
    assert message.extra_headers == {}


def test_invitations_are_rate_limited_per_actor(manager):
    for i in range(10):
        assert _invite(manager, f"bulk-{i}@example.test").status_code == 201
    limited = _invite(manager, "bulk-10@example.test")
    assert limited.status_code == 429
    assert not StaffUser.objects.filter(email="bulk-10@example.test").exists()
    assert len(_invitations()) == 10


# --- escalation -------------------------------------------------------------------------------------------------------


def test_inviting_with_a_role_you_do_not_hold_is_refused(manager):
    role = make_role({"roles.manage": "all"})
    response = _invite(manager, roles=[role])
    assert response.status_code == 403 and response.json()["code"] == "escalation"
    assert not StaffUser.objects.filter(email="new@example.test").exists() and not _invitations()


def test_inviting_with_the_owner_role_is_refused_even_for_an_owner(owner):
    response = _invite(owner, roles=[Role.objects.get(is_system=True)])
    assert response.status_code == 403 and response.json()["code"] == "owner_role_locked"
    assert not StaffUser.objects.filter(email="new@example.test").exists()


def test_a_dangerous_role_needs_a_fresh_step_up_for_users_invite(owner, clock):
    role = make_role({"users.manage": "all"})
    response = _invite(owner, roles=[role])
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert response.json()["purpose"] == INVITE
    assert not StaffUser.objects.filter(email="new@example.test").exists() and not _invitations()
    # a proof for another purpose does not count, and is not spent
    owner.step_up(clock, "rbac.dangerous_grant")
    assert _invite(owner, roles=[role]).status_code == 403
    assert UserSession.objects.get(pk=owner.client.cookies["__Host-cp_session"].value.split(".")[0]).step_up_purpose
    owner.step_up(clock, INVITE)
    assert _invite(owner, roles=[role]).status_code == 201
    # the proof was used once
    second = _invite(owner, "second@example.test", roles=[role])
    assert second.status_code == 403 and second.json()["code"] == "step_up_required"


def test_a_refused_invitation_does_not_spend_the_proof(owner, clock):
    role = make_role({"users.manage": "all"})
    make_user("taken@example.test")
    owner.step_up(clock, INVITE)
    assert _invite(owner, "taken@example.test", roles=[role]).status_code == 409
    assert _invite(owner, roles=[role]).status_code == 201


def test_a_non_dangerous_role_needs_no_step_up(manager):
    assert _invite(manager, roles=[make_role({"users.view": "all"})]).status_code == 201


# --- the wait runs from activation ------------------------------------------------------------------------------------


def test_dangerous_permissions_wait_24h_from_activation_and_owners_are_told_then(owner, clock):
    role = make_role({"users.manage": "all", "users.view": "all"})
    owner.step_up(clock, INVITE)
    assert _invite(owner, roles=[role]).status_code == 201
    assert len(_invitations()) == 1
    assert not [m for m in mail.outbox if m.to == [owner.user.email] and "activated" in m.subject], "notice too early"
    invited = StaffUser.objects.get(email="new@example.test")
    # the invitation is old: whatever was set at invite time has long passed
    UserRole.objects.filter(user=invited).update(effective_at=timezone.now() - timedelta(days=3))
    assert rbac.effective_permissions(invited) == {}
    client, _, _ = _activate(_token(_link_from_mail()), invited.email, clock)
    invited.refresh_from_db()
    assignment = UserRole.objects.get(user=invited)
    assert assignment.effective_at >= invited.activated_at + timedelta(hours=24) - timedelta(seconds=1)
    me = client.get("/api/me/").json()
    assert me["permissions"] == {"users.view": "all"}, "users.manage must wait 24 h from activation"
    assert [p["key"] for p in me["pending_permissions"]] == ["users.manage"]
    notices = [m for m in mail.outbox if m.to == [owner.user.email] and "activated" in m.subject]
    assert len(notices) == 1 and notices[0].subject.endswith("Staff account activated with dangerous permissions")
    assert invited.email not in notices[0].subject and "users.manage" in notices[0].body
    later = timezone.now() + timedelta(hours=24, minutes=1)
    assert rbac.effective_permissions(invited, now=later)["users.manage"] == "all"


def test_beat_records_no_grant_for_an_invited_account(owner, clock):
    role = make_role({"users.manage": "all"})
    owner.step_up(clock, INVITE)
    _invite(owner, roles=[role])
    invited = StaffUser.objects.get(email="new@example.test")
    UserRole.objects.filter(user=invited).update(effective_at=timezone.now() - timedelta(days=3))
    rbac.record_effective_grants()
    assert UserRole.objects.get(user=invited).effective_recorded_at is None


def test_roles_changed_before_activation_also_wait_from_activation(owner, clock):
    _invite(owner)
    invited = StaffUser.objects.get(email="new@example.test")
    role = make_role({"roles.manage": "all"})
    path = f"/api/users/{invited.pk}/roles/"
    # set_roles on an invited account: the gain is dangerous (step-up), and immediate is refused
    assert (
        owner.send("put", path, {"version": roles_version(invited), "roles": [str(role.pk)]}).json()["code"]
        == "step_up_required"
    )
    owner.step_up(clock)
    immediate = owner.send(
        "put", path, {"version": roles_version(invited), "roles": [str(role.pk)], "immediate": True, "reason": "x" * 12}
    )
    assert immediate.status_code == 400 and immediate.json()["code"] == "not_activated"
    owner.step_up(clock)
    assert owner.send("put", path, {"version": roles_version(invited), "roles": [str(role.pk)]}).status_code == 200
    UserRole.objects.filter(user=invited).update(effective_at=timezone.now() - timedelta(days=3))
    client, _, _ = _activate(_token(_link_from_mail()), invited.email, clock)
    assert "roles.manage" not in client.get("/api/me/").json()["permissions"]


# --- resend and cancel ------------------------------------------------------------------------------------------------


def test_resend_burns_the_previous_link_while_it_is_still_unused(manager, clock):
    _invite(manager)
    invited = StaffUser.objects.get(email="new@example.test")
    old_token = _token(_link_from_mail())  # never redeemed before the resend
    old_link = AccountLink.objects.get(user=invited, used_at__isnull=True)
    assert old_link.attempts == 0
    response = manager.send("post", f"/api/users/{invited.pk}/resend-invitation/")
    assert response.status_code == 200 and response.json()["status"] == "invited"
    new_token = _token(_link_from_mail())
    assert new_token != old_token  # guard: not-a-secret: a test checks the resend issued another link
    old_link.refresh_from_db()
    assert old_link.used_at is not None and old_link.attempts == 0  # burnt by the resend, not by a redemption
    assert _accept(old_token, invited.email)[1].status_code == 400  # redeemed only after the resend: refused
    invited.refresh_from_db()
    assert not invited.has_usable_password()
    _activate(new_token, invited.email, clock)


def test_resend_also_ends_what_an_already_redeemed_link_made(manager, clock):
    _invite(manager)
    invited = StaffUser.objects.get(email="new@example.test")
    old_token = _token(_link_from_mail())
    old_client, accepted = _accept(old_token, invited.email)  # someone used the old link and chose a password
    assert accepted.status_code == 200
    response = manager.send("post", f"/api/users/{invited.pk}/resend-invitation/")
    assert response.status_code == 200 and response.json()["status"] == "invited"
    assert "#token=" not in response.content.decode()
    new_token = _token(_link_from_mail())
    assert new_token != old_token  # guard: not-a-secret: a test checks the resend issued another link
    assert old_client.get("/api/me/").status_code == 401
    assert post(old_client, "/api/auth/totp/enrol/").status_code in {401, 403}
    invited.refresh_from_db()
    assert not invited.has_usable_password()
    assert not UserSession.objects.filter(user=invited, revoked_at__isnull=True).exists()
    assert _accept(old_token, invited.email)[1].status_code == 400
    _activate(new_token, invited.email, clock)


def test_cancel_burns_the_link_and_deactivates_the_invited_account(manager):
    _invite(manager)
    invited = StaffUser.objects.get(email="new@example.test")
    token = _token(_link_from_mail())
    enrolling, _ = _accept(token, invited.email)
    _invite(manager, "second@example.test")
    second = StaffUser.objects.get(email="second@example.test")
    second_token = _token(_link_from_mail())
    response = manager.send("post", f"/api/users/{second.pk}/cancel-invitation/")
    assert response.status_code == 200 and response.json()["status"] == "inactive"
    assert _accept(second_token, second.email)[1].status_code == 400
    # a cancellation also ends an enrolment already started with the link
    assert manager.send("post", f"/api/users/{invited.pk}/cancel-invitation/").status_code == 200
    assert post(enrolling, "/api/auth/totp/enrol/").status_code in {401, 403}
    assert not UserSession.objects.filter(user=invited, revoked_at__isnull=True).exists()
    assert not AccountLink.objects.filter(user__in=[invited, second], used_at__isnull=True).exists()


def test_resend_and_cancel_only_apply_to_an_open_invitation(manager):
    active, _ = make_user("active@example.test")
    for action in ("resend-invitation", "cancel-invitation"):
        response = manager.send("post", f"/api/users/{active.pk}/{action}/")
        assert response.status_code == 409 and response.json()["code"] == "not_invited", action


def test_resend_and_cancel_follow_rule_9(manager, owner, clock):
    role = make_role({"roles.manage": "all"})
    owner.step_up(clock, INVITE)
    _invite(owner, roles=[role])
    invited = StaffUser.objects.get(email="new@example.test")
    for action in ("resend-invitation", "cancel-invitation"):
        response = manager.send("post", f"/api/users/{invited.pk}/{action}/")
        assert response.status_code == 403 and response.json()["code"] == "not_a_subset", action
    invited.refresh_from_db()
    assert invited.status == "invited"


def test_resend_is_rate_limited_with_invitations(manager):
    _invite(manager)
    invited = StaffUser.objects.get(email="new@example.test")
    for _ in range(9):
        assert manager.send("post", f"/api/users/{invited.pk}/resend-invitation/").status_code == 200
    assert manager.send("post", f"/api/users/{invited.pk}/resend-invitation/").status_code == 429


def test_action_bodies_refuse_any_field(manager):
    _invite(manager)
    invited = StaffUser.objects.get(email="new@example.test")
    for action in ("resend-invitation", "cancel-invitation"):
        response = manager.send("post", f"/api/users/{invited.pk}/{action}/", {"is_active": True})
        assert response.status_code == 400, action
    invited.refresh_from_db()
    assert invited.status == "invited"
