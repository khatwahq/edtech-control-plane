"""The step-up grace window (SECURITY_AND_PERMISSIONS.md §5.1a): after one step-up, further dangerous actions of the
session pass without a new code for STEP_UP_GRACE_SECONDS, except the "always ask" ones. It ends with the window, a
logout or revocation, a password change, a change of the person's roles and a change of network; it is never shared
across sessions."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from accounts import services
from accounts.exceptions import StepUpRequired
from accounts.models import StaffUser, UserSession
from tests.rbac.conftest import make_role, roles_version, sign_in

from .conftest import code, cookie, login, new_client, post

pytestmark = pytest.mark.django_db

GRACE = 600


@pytest.fixture(autouse=True)
def grace_on(settings):
    settings.ACCOUNTS = {**settings.ACCOUNTS, "STEP_UP_GRACE_SECONDS": GRACE}


GRACE_PURPOSE = "finance.settings"  # a grace-allowed purpose; the service call below is what the permission class makes


def _step_up(client, secret, clock, purpose=GRACE_PURPOSE):
    response = post(client, "/api/auth/step-up/", {"purpose": purpose, "code": code(secret, clock)})
    clock.tick()
    return response


def _guarded(client):
    """What a dangerous action of a grace-allowed purpose does at the door: the very call the permission class and
    ``require_step_up`` make. 200 when it passes, 403 when a code is asked."""
    passed = services.consume_step_up(_session(client), GRACE_PURPOSE)
    return SimpleNamespace(status_code=200 if passed else 403, json=lambda: {"ok": True})


def _always_ask(client):
    return post(client, "/api/auth/recovery-codes/")  # purpose recovery_codes.regenerate: always asks


def _session(client) -> UserSession:
    return UserSession.objects.get(pk=cookie(client).split(".")[0])


# --- the registry -------------------------------------------------------------------------------------------------


def test_every_dangerous_action_is_classified_and_the_lists_do_not_overlap():
    purposes = set(services.STEP_UP_PURPOSES)
    assert purposes >= services.GRACE_ALLOWED and set(services.ALWAYS_ASK) <= purposes
    assert not services.GRACE_ALLOWED & set(services.ALWAYS_ASK)
    unclassified = purposes - services.GRACE_ALLOWED - set(services.ALWAYS_ASK)
    assert not unclassified, f"decide for {sorted(unclassified)}: grace allowed, or always ask (services.py)"
    assert all(reason.strip() for reason in services.STEP_UP_PURPOSES.values())
    assert all(reason.strip() for reason in services.ALWAYS_ASK.values())


def test_signing_and_account_takeover_actions_always_ask():
    for purpose in (
        "features.sign",
        "features.mac_rotation",
        "features.hold_cancel",
        "clients.suspend",
        "rbac.dangerous_grant",
        "users.reset_totp",
        "users.deactivate",
        "recovery_codes.regenerate",
        "session.ip_changed",
    ):
        assert purpose in services.ALWAYS_ASK and purpose not in services.GRACE_ALLOWED


# --- the window ---------------------------------------------------------------------------------------------------


def test_grace_covers_further_dangerous_actions_for_its_length_only(signed_in, clock):
    client, _, secret = signed_in
    assert _guarded(client).status_code == 403
    assert _step_up(client, secret, clock).status_code == 204
    assert _guarded(client).json() == {"ok": True}  # spends the proof
    assert _guarded(client).json() == {"ok": True}  # grace
    assert _guarded(client).json() == {"ok": True}
    grace = services.grace_until(_session(client))
    assert grace is not None and timedelta(seconds=GRACE - 5) < grace - timezone.now() <= timedelta(seconds=GRACE)
    UserSession.objects.update(step_up_grace_until=timezone.now() - timedelta(seconds=1))
    assert _guarded(client).status_code == 403  # over: a code is asked again


def test_me_tells_the_window_and_the_always_ask_list(signed_in, clock):
    client, _, secret = signed_in
    before = client.get("/api/me/").json()["step_up"]
    assert before["grace_seconds"] == GRACE and before["grace_until"] is None
    assert "features.sign" in before["always_ask"] and GRACE_PURPOSE not in before["always_ask"]
    _step_up(client, secret, clock)
    assert client.get("/api/me/").json()["step_up"]["grace_until"] is not None


def test_an_always_ask_action_ignores_grace_and_does_not_start_one(signed_in, clock):
    client, _, secret = signed_in
    _step_up(client, secret, clock)  # grace is running
    assert _always_ask(client).status_code == 403 and _always_ask(client).json()["code"] == "step_up_required"
    # a step-up for an always-ask purpose opens no window of its own
    other = new_client()
    staff = StaffUser.objects.get()
    login(other, staff, secret, clock)
    assert _step_up(other, secret, clock, "recovery_codes.regenerate").status_code == 204
    assert _always_ask(other).status_code == 200  # its own proof, once
    assert _guarded(other).status_code == 403  # nothing else rides on it
    assert services.grace_until(_session(other)) is None


def test_the_signers_fresh_proofs_never_use_grace(signed_in, clock):
    client, _, secret = signed_in
    _step_up(client, secret, clock)
    with pytest.raises(StepUpRequired):
        services.take_step_up(_session(client), "features.sign")


def test_grace_is_off_when_the_setting_is_zero(signed_in, clock, settings):
    settings.ACCOUNTS = {**settings.ACCOUNTS, "STEP_UP_GRACE_SECONDS": 0}
    client, _, secret = signed_in
    _step_up(client, secret, clock)
    assert _guarded(client).status_code == 200
    assert _guarded(client).status_code == 403  # exactly as before: one proof, one action


# --- what ends it -------------------------------------------------------------------------------------------------


def test_grace_ends_on_logout_and_a_new_session_does_not_inherit_it(signed_in, clock):
    client, staff, secret = signed_in
    _step_up(client, secret, clock)
    assert _guarded(client).status_code == 200
    post(client, "/api/auth/logout/")
    again = new_client()
    login(again, staff, secret, clock)
    assert _guarded(again).status_code == 403


def test_grace_is_never_shared_across_sessions(signed_in, clock):
    first, staff, secret = signed_in
    second = new_client()
    login(second, staff, secret, clock)
    _step_up(first, secret, clock)
    assert _guarded(first).status_code == 200 and _guarded(first).status_code == 200
    assert _guarded(second).status_code == 403
    assert services.grace_until(_session(second)) is None and services.grace_until(_session(first)) is not None


def test_grace_ends_when_the_session_is_revoked(signed_in, clock):
    client, _, secret = signed_in
    _step_up(client, secret, clock)
    session = _session(client)
    services.revoke(session, "revoked_by_user")
    assert services.grace_until(session) is None
    assert services.consume_step_up(session, GRACE_PURPOSE) is False
    assert _guarded(client).status_code == 403


def test_grace_ends_when_the_password_changes(signed_in, clock):
    client, staff, secret = signed_in
    _step_up(client, secret, clock)
    session = _session(client)
    services.revoke_all(staff, "password_changed")  # what a reset does to every session
    assert services.grace_until(session) is None and _guarded(client).status_code == 403


def test_grace_ends_when_the_persons_roles_change(signed_in, clock):
    client, staff, secret = signed_in
    owner = sign_in(clock, "owner@example.test", owner=True)
    _step_up(client, secret, clock)
    assert _guarded(client).status_code == 200 and _guarded(client).status_code == 200
    plain = make_role({"users.view": "all"})
    changed = owner.send(
        "put", f"/api/users/{staff.pk}/roles/", {"version": roles_version(staff), "roles": [str(plain.pk)]}
    )
    assert changed.status_code == 200, changed.content  # a real change of the role set, through the API
    assert _guarded(client).status_code == 403  # the window does not survive an elevation


def test_grace_ends_when_the_network_changes(signed_in, clock):
    client, _, secret = signed_in
    _step_up(client, secret, clock)
    assert _guarded(client).status_code == 200 and _guarded(client).status_code == 200
    moved = client.get("/api/me/", REMOTE_ADDR="198.51.100.77")  # reads continue
    assert moved.status_code == 200
    assert services.grace_until(_session(client)) is None
    assert _guarded(client).status_code == 403


def test_a_step_up_again_extends_the_window(signed_in, clock):
    client, _, secret = signed_in
    _step_up(client, secret, clock)
    UserSession.objects.update(step_up_grace_until=timezone.now() + timedelta(seconds=20))
    _step_up(client, secret, clock)
    assert services.grace_until(_session(client)) - timezone.now() > timedelta(seconds=GRACE - 10)


def test_the_harmless_test_step_up_opens_no_window_and_money_and_deploys_always_ask(signed_in, clock):
    client, _, secret = signed_in
    assert _step_up(client, secret, clock, "step_up.test").status_code == 204
    assert services.grace_until(_session(client)) is None and _guarded(client).status_code == 403
    for purpose in ("step_up.test", "finance.payment", "deploy.request"):
        assert purpose in services.ALWAYS_ASK and purpose not in services.GRACE_ALLOWED
    assert len(services.GRACE_ALLOWED) == 9
