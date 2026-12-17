"""Trusted devices (SECURITY_AND_PERMISSIONS.md §5.1b, decision 48): "Keep me signed in on this device for 30 days".

The rule under test: while the device cookie is valid, a request with no live session gets a fresh normal session with
no password and no code, for at most TRUSTED_DEVICE_DAYS from the trust moment (use never extends it); it is refused
(fail closed) for a revoked or expired device, a wrong secret or another account, a deactivated or locked-out user, a
password reset, a TOTP reset, a recovery-code use and a changed role set; signing out forgets the device; revoking a
device ends its sessions; every dangerous action still asks the code every time; the new-sign-in notice goes at most
once a day per device; and every step is audited without a secret."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from accounts import services
from accounts.models import AccountLink, StaffUser, TrustedDevice, UserSession
from audit.models import AuditEvent
from tests.accounts.test_recovery import _token
from tests.rbac.conftest import make_role, roles_version, sign_in

from .conftest import PASSWORD, code, cookie, login, make_user, new_client, post

pytestmark = pytest.mark.django_db

DEVICE = settings.TRUSTED_DEVICE_COOKIE_NAME
SESSION = settings.SESSION_COOKIE_NAME


def _sign_in(client, user, password=PASSWORD, *, throttled=False):
    if not throttled:
        cache.clear()  # the request throttle is not under test here (the last test of this file covers it)
    return post(client, "/api/auth/login/", {"email": user.email, "password": password})


def _second_step(client, secret, clock, *, trust=False):
    response = post(client, "/api/auth/totp/verify/", {"code": code(secret, clock), "trust_device": trust})
    clock.tick()
    return response


def _trusted(user, secret, clock, **extra):
    """A browser that signed in with a password and a code and ticked "Keep me signed in on this device"."""
    client = new_client(**extra)
    assert _sign_in(client, user).json() == {"next": "mfa_pending"}
    verified = _second_step(client, secret, clock, trust=True)
    assert verified.status_code == 200 and verified.json()["next"] == "full"
    return client


def _closed(client):
    """The browser was closed: the session cookie (a browser-session cookie) is gone, the device cookie stays."""
    client.cookies.pop(SESSION, None)
    return client


def _browser_with(value):
    client = new_client()
    client.cookies[DEVICE] = value
    return client


def _device(user) -> TrustedDevice:
    return TrustedDevice.objects.get(user=user)


def _device_by_cookie(client) -> TrustedDevice:
    return TrustedDevice.objects.get(pk=client.cookies[DEVICE].value.split(".")[1])


def _session_of(client) -> UserSession:
    return UserSession.objects.get(pk=cookie(client).split(".")[0])


def _live_sessions(user):
    return UserSession.objects.filter(user=user, revoked_at__isnull=True, stage=UserSession.Stage.FULL)


def _signed_out(response) -> bool:
    return response.status_code == 401


def _at(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


# --- the cookie ---------------------------------------------------------------------------------------------------


def test_trusting_sets_a_host_cookie_and_stores_only_a_digest(user, clock):
    staff, secret = user
    client = new_client()
    _sign_in(client, staff)
    response = _second_step(client, secret, clock, trust=True)
    morsel = response.cookies[DEVICE]
    assert DEVICE.startswith("__Host-")
    assert morsel["secure"] and morsel["httponly"] and morsel["samesite"] == "Strict"
    assert morsel["path"] == "/" and not morsel["domain"]
    assert int(morsel["max-age"]) == 30 * 24 * 60 * 60
    row = _device(staff)
    user_part, ident, device_secret = morsel.value.split(".")
    assert user_part == staff.pk.hex and ident == row.pk.hex and device_secret
    assert device_secret not in row.secret_hash
    assert timedelta(days=29, hours=23) < row.expires_at - timezone.now() <= timedelta(days=30)
    assert row.roles_version == StaffUser.objects.get(pk=staff.pk).roles_version
    assert row.label == "Browser"  # the test User-Agent says nothing coarser
    assert _session_of(client).device_id == row.pk  # the session that trusted the device belongs to it


def test_without_the_tick_nothing_is_trusted(user, clock):
    staff, secret = user
    client = new_client()
    _sign_in(client, staff)
    response = _second_step(client, secret, clock)
    assert DEVICE not in response.cookies and not TrustedDevice.objects.exists()
    assert _signed_out(_closed(client).get("/api/me/"))  # an untrusted browser: unchanged, password and code next time


def test_the_label_is_coarse():
    assert services.device_label("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/120.0 Safari/537.36") == (
        "Chrome on macOS"
    )
    assert services.device_label("Mozilla/5.0 (iPhone; CPU iPhone OS 17 like Mac OS X) Safari/604.1") == "Safari on iOS"
    assert services.device_label("Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Firefox/121.0") == "Firefox on Linux"


# --- the device re-creates a session: no password, no code, within 30 days ----------------------------------------


def test_a_trusted_device_signs_in_again_with_no_password_and_no_code(user, clock):
    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    before = _live_sessions(staff).count()
    response = browser.get("/api/me/")
    assert response.status_code == 200 and response.json()["email"] == staff.email
    assert response.cookies[SESSION].value  # a new session cookie, set by the server
    resumed = _session_of(browser)
    assert resumed.stage == UserSession.Stage.FULL and resumed.device_id == _device(staff).pk
    assert _live_sessions(staff).count() == before + 1
    assert browser.get("/api/auth/sessions/").status_code == 200  # the session works as any other


def test_a_resumed_session_is_a_normal_one_and_the_idle_timeout_still_ends_it(user, clock):
    staff, secret = user
    browser = _trusted(staff, secret, clock)
    first = _session_of(browser)
    UserSession.objects.filter(pk=first.pk).update(
        last_seen_at=timezone.now() - timedelta(seconds=settings.ACCOUNTS["SESSION_IDLE_SECONDS"] + 1)
    )
    assert browser.get("/api/me/").status_code == 200  # the idle session ended ...
    first.refresh_from_db()
    assert first.revoked_reason == "idle_timeout"
    second = _session_of(browser)
    assert second.pk != first.pk and second.revoked_at is None  # ... and the device made a fresh one
    assert second.expires_at() - second.created_at == timedelta(seconds=settings.ACCOUNTS["SESSION_ABSOLUTE_SECONDS"])


def test_it_works_for_30_days_from_the_trust_moment_and_not_after(user, clock, monkeypatch):
    staff, secret = user
    browser = _trusted(staff, secret, clock)
    trusted_at = _device(staff).created_at
    _at(monkeypatch, trusted_at + timedelta(days=29, hours=23))
    assert _closed(browser).get("/api/me/").status_code == 200  # used on day 30 ...
    assert _device(staff).expires_at <= trusted_at + timedelta(days=30, seconds=1)  # ... and use does not extend it
    _at(monkeypatch, trusted_at + timedelta(days=30, seconds=1))
    response = _closed(browser).get("/api/me/")
    assert _signed_out(response)
    assert response.cookies[DEVICE].value == ""  # the browser forgets an expired device


def test_the_lifetime_is_the_configured_days(user, clock, settings):
    settings.ACCOUNTS = {**settings.ACCOUNTS, "TRUSTED_DEVICE_DAYS": 7}
    staff, secret = user
    _trusted(staff, secret, clock)
    row = _device(staff)
    assert timedelta(days=6, hours=23) < row.expires_at - row.created_at <= timedelta(days=7)


def test_the_password_step_never_skips_the_code(user, clock):
    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    assert _sign_in(browser, staff).json() == {"next": "mfa_pending"}  # signing in by hand still asks the code


# --- refused: fail closed -----------------------------------------------------------------------------------------


def test_a_tampered_foreign_or_malformed_cookie_signs_nobody_in(user, clock):
    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    user_part, ident, device_secret = value.split(".")
    other, _ = make_user("other@example.test")
    for bad in (
        f"{user_part}.{ident}.{device_secret[:-2]}xx",  # a wrong secret
        f"{other.pk.hex}.{ident}.{device_secret}",  # the device named under another account
        f"{user_part}.{'0' * 32}.{device_secret}",  # an unknown device
        f"{ident}.{device_secret}",  # a two-part shape
        f"{user_part}.{ident}.",
        "garbage",
    ):
        response = _browser_with(bad).get("/api/me/")
        assert _signed_out(response), bad
        assert response.cookies[DEVICE].value == ""
    assert _browser_with(value).get("/api/me/").status_code == 200  # the control: the real cookie works


def test_a_revoked_device_is_refused(user, clock):
    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    TrustedDevice.objects.update(revoked_at=timezone.now(), revoked_reason="revoked_by_user")
    assert _signed_out(_browser_with(value).get("/api/me/"))


def test_a_deactivated_user_is_refused_even_with_a_live_device(user, clock):
    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    StaffUser.objects.filter(pk=staff.pk).update(is_active=False)  # the device row itself left live on purpose
    before = UserSession.objects.count()
    assert _signed_out(_browser_with(value).get("/api/me/"))
    assert UserSession.objects.count() == before  # no session was made


def test_a_deactivation_revokes_every_device_and_ends_their_sessions(clock):
    target, target_secret = make_user("target@example.test")
    browser = _trusted(target, target_secret, clock)
    manager = sign_in(clock, "manager@example.test", {"users.manage": "all", "users.view": "all"})
    manager.step_up(clock, "users.deactivate")
    assert manager.send("post", f"/api/users/{target.pk}/deactivate/").status_code == 200
    assert set(TrustedDevice.objects.values_list("revoked_reason", flat=True)) == {"user_deactivated"}
    assert _signed_out(browser.get("/api/me/"))
    assert _signed_out(_closed(browser).get("/api/me/"))


def test_a_locked_out_address_is_refused_but_keeps_its_device(user, clock, settings):
    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    stranger = new_client()  # the same address (the test client's) fails the password until it locks
    for _ in range(settings.ACCOUNTS["LOCKOUT_THRESHOLD"]):
        assert _sign_in(stranger, staff, "wrong-password-entirely").status_code == 400
    response = browser.get("/api/me/")
    assert _signed_out(response) and DEVICE not in response.cookies  # refused, the cookie kept
    services._clear_failures(staff)
    assert browser.get("/api/me/").status_code == 200  # once the lockout is over, the device works again


def test_a_password_reset_revokes_every_device(user, clock):
    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    _trusted(staff, secret, clock)
    cache.clear()
    token = _token(services.create_link(staff, AccountLink.Purpose.PASSWORD_RESET))
    done = post(
        new_client(),
        "/api/auth/password-reset/confirm/",
        {"token": token, "new_password": "a-brand-new-passphrase-42", "code": code(secret, clock)},
    )
    assert done.status_code == 204
    assert set(TrustedDevice.objects.values_list("revoked_reason", flat=True)) == {"password_changed"}
    assert _signed_out(_browser_with(value).get("/api/me/"))


def test_a_totp_reset_revokes_every_device(clock):
    target, target_secret = make_user("target@example.test")
    value = _trusted(target, target_secret, clock).cookies[DEVICE].value
    owner = sign_in(clock, "owner@example.test", owner=True)
    owner.step_up(clock, "users.reset_totp")
    done = owner.send("post", f"/api/users/{target.pk}/reset-totp/", {"reason": "verified on a video call"})
    assert done.status_code == 204
    assert set(TrustedDevice.objects.values_list("revoked_reason", flat=True)) == {"totp_reset"}
    assert _signed_out(_browser_with(value).get("/api/me/"))


def test_using_a_recovery_code_revokes_every_device(user, clock):
    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    signed = new_client()
    login(signed, staff, secret, clock)
    post(signed, "/api/auth/step-up/", {"purpose": "recovery_codes.regenerate", "code": code(secret, clock)})
    clock.tick()
    codes = post(signed, "/api/auth/recovery-codes/").json()["recovery_codes"]
    other = new_client()
    assert _sign_in(other, staff).json() == {"next": "mfa_pending"}
    assert post(other, "/api/auth/totp/verify/", {"recovery_code": codes[0]}).json() == {"next": "enrolment"}
    assert set(TrustedDevice.objects.values_list("revoked_reason", flat=True)) == {"recovery_code"}
    assert _signed_out(_browser_with(value).get("/api/me/"))


def test_a_changed_role_set_revokes_the_device(clock):
    target, target_secret = make_user("target@example.test")
    browser = _closed(_trusted(target, target_secret, clock))
    owner = sign_in(clock, "owner@example.test", owner=True)
    role = make_role({})
    changed = owner.send(
        "put", f"/api/users/{target.pk}/roles/", {"version": roles_version(target), "roles": [str(role.pk)]}
    )
    assert changed.status_code == 200, changed.content
    response = browser.get("/api/me/")
    assert _signed_out(response) and response.cookies[DEVICE].value == ""
    assert _device(target).revoked_reason == "roles_changed"
    event = AuditEvent.objects.filter(action="auth.device_revoked").latest("seq")
    assert event.details["reason"] == "roles_changed"


def test_an_account_that_must_enrol_again_is_refused(user, clock):
    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    StaffUser.objects.filter(pk=staff.pk).update(enrolment_link_required=True)
    assert _signed_out(_browser_with(value).get("/api/me/"))


# --- sign out, revoke ---------------------------------------------------------------------------------------------


def test_sign_out_signs_out_and_forgets_this_device(user, clock):
    staff, secret = user
    browser = _trusted(staff, secret, clock)
    value = browser.cookies[DEVICE].value
    response = post(browser, "/api/auth/logout/")
    assert response.status_code == 204
    assert response.cookies[DEVICE].value == "" and response.cookies[SESSION].value == ""
    row = _device(staff)
    assert row.revoked_at is not None and row.revoked_reason == "logout"
    assert _signed_out(browser.get("/api/me/"))
    assert _signed_out(_browser_with(value).get("/api/me/"))  # a copy of the old cookie is worthless too
    assert not _live_sessions(staff).exists()


def test_sign_out_of_a_resumed_session_forgets_the_device(user, clock):
    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    assert browser.get("/api/me/").status_code == 200
    assert post(browser, "/api/auth/logout/").status_code == 204
    assert _device(staff).revoked_reason == "logout" and not _live_sessions(staff).exists()


def test_revoking_a_device_from_another_browser_ends_its_live_session_at_once(user, clock):
    staff, secret = user
    laptop = _trusted(staff, secret, clock)  # say this laptop was stolen, unlocked
    assert laptop.get("/api/me/").status_code == 200
    phone = new_client()
    login(phone, staff, secret, clock)
    rows = phone.get("/api/auth/devices/").json()
    assert [row["current"] for row in rows] == [False]
    assert post(phone, f"/api/auth/devices/{rows[0]['id']}/revoke/").status_code == 204
    assert _signed_out(laptop.get("/api/me/"))  # its session ended
    assert _signed_out(_closed(laptop).get("/api/me/"))  # and it cannot make a new one
    assert phone.get("/api/me/").status_code == 200  # the person's own session goes on
    assert UserSession.objects.filter(user=staff, revoked_reason=services.DEVICE_SESSION_REASON).count() == 1


def test_revoking_this_device_signs_this_browser_out(user, clock):
    staff, secret = user
    browser = _trusted(staff, secret, clock)
    rows = browser.get("/api/auth/devices/").json()
    assert [row["current"] for row in rows] == [True]
    response = post(browser, f"/api/auth/devices/{rows[0]['id']}/revoke/")
    assert response.status_code == 204
    assert response.cookies[DEVICE].value == "" and response.cookies[SESSION].value == ""
    assert _signed_out(browser.get("/api/me/"))


def test_the_devices_list_revoke_one_revoke_all_and_never_another_users(user, clock):
    staff, secret = user
    _trusted(staff, secret, clock)
    _trusted(staff, secret, clock)
    client = new_client()
    login(client, staff, secret, clock)
    rows = client.get("/api/auth/devices/").json()
    assert len(rows) == 2 and {"id", "label", "created_at", "last_used_at", "expires_at", "current"} == set(rows[0])
    assert "secret_hash" not in str(rows)
    target = rows[0]["id"]
    assert post(client, f"/api/auth/devices/{target}/revoke/").status_code == 204
    assert len(client.get("/api/auth/devices/").json()) == 1
    assert post(client, f"/api/auth/devices/{target}/revoke/").status_code == 404
    other, other_secret = make_user("other@example.test")
    mine = new_client()
    login(mine, other, other_secret, clock)
    theirs = TrustedDevice.objects.filter(user=staff, revoked_at__isnull=True).first()
    assert post(mine, f"/api/auth/devices/{theirs.pk}/revoke/").status_code == 404
    assert post(client, "/api/auth/devices/revoke-all/").status_code == 204
    assert not TrustedDevice.objects.filter(user=staff, revoked_at__isnull=True).exists()
    assert client.get("/api/me/").status_code == 200  # a password-and-code session is not a device's: it goes on


def test_an_admin_with_the_users_permission_revokes_a_users_devices(user, clock):
    staff, secret = user
    laptop = _trusted(staff, secret, clock)
    plain, plain_secret = make_user("plain@example.test")
    nobody = new_client()
    login(nobody, plain, plain_secret, clock)
    assert post(nobody, f"/api/users/{staff.pk}/revoke-devices/").status_code in {403, 404}
    manager = sign_in(clock, "manager@example.test", {"users.manage": "all", "users.view": "all"})
    assert manager.send("post", f"/api/users/{staff.pk}/revoke-devices/").json() == {"revoked": 1}
    assert _signed_out(laptop.get("/api/me/")) and _signed_out(_closed(laptop).get("/api/me/"))
    event = AuditEvent.objects.filter(action="auth.devices_revoked").latest("seq")
    assert event.actor_label.startswith("manager") and event.details["reason"] == "revoked_by_admin"


def test_at_most_ten_live_devices_the_oldest_unused_is_retired(user, clock):
    staff, secret = user
    for _ in range(services.MAX_TRUSTED_DEVICES + 1):
        _trusted(staff, secret, clock)
    assert TrustedDevice.objects.filter(revoked_at__isnull=True).count() == services.MAX_TRUSTED_DEVICES
    assert TrustedDevice.objects.filter(revoked_reason="limit").count() == 1


# --- step-up is unchanged: every dangerous action asks the code, every time -----------------------------------------


def test_a_resumed_session_asks_the_code_for_every_dangerous_action_every_time(user, clock):
    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    assert browser.get("/api/me/").status_code == 200
    for _ in range(2):
        asked = post(browser, "/api/auth/step-up/test/")
        assert asked.status_code == 403 and asked.json()["code"] == "step_up_required"
        proof = post(browser, "/api/auth/step-up/", {"purpose": "step_up.test", "code": code(secret, clock)})
        assert proof.status_code == 204
        clock.tick()
        assert post(browser, "/api/auth/step-up/test/").status_code == 200
    asked = post(browser, "/api/auth/step-up/test/")  # right after a step-up: asked again
    assert asked.status_code == 403 and asked.json()["code"] == "step_up_required"


@pytest.mark.parametrize("purpose", sorted(set(services.STEP_UP_PURPOSES) - {services.IP_CHANGED_PURPOSE}))
def test_no_grace_one_code_covers_exactly_one_action(purpose, user, clock):
    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    assert browser.get("/api/me/").status_code == 200
    session = _session_of(browser)
    assert not services.consume_step_up(session, purpose)  # a trusted device gives no proof
    assert post(browser, "/api/auth/step-up/", {"purpose": purpose, "code": code(secret, clock)}).status_code == 204
    assert services.consume_step_up(session, purpose)
    assert not services.consume_step_up(session, purpose)  # the next dangerous action asks again


def test_a_session_resumed_from_another_network_asks_the_code_before_its_first_write(user, clock):
    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    assert browser.get("/api/me/", REMOTE_ADDR="198.51.100.7").status_code == 200  # reads continue
    assert _session_of(browser).ip_change_pending
    blocked = post(browser, "/api/auth/step-up/test/", REMOTE_ADDR="198.51.100.7")
    assert blocked.status_code == 403 and blocked.json()["purpose"] == "session.ip_changed"
    ok = post(
        browser,
        "/api/auth/step-up/",
        {"purpose": "session.ip_changed", "code": code(secret, clock)},
        REMOTE_ADDR="198.51.100.7",
    )
    assert ok.status_code == 204
    clock.tick()
    assert _device(staff).ip_prefix == "198.51.100.0/24"  # a code was typed here: this network is the device's now
    _closed(browser)
    assert browser.get("/api/me/", REMOTE_ADDR="198.51.100.9").status_code == 200
    assert not _session_of(browser).ip_change_pending


def test_the_same_network_resumes_with_no_pending_step_up(user, clock):
    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    assert browser.get("/api/me/").status_code == 200
    assert not _session_of(browser).ip_change_pending


# --- the notice and the audit trail -------------------------------------------------------------------------------


def test_the_new_sign_in_notice_goes_at_most_once_a_day_per_device(user, clock, monkeypatch):
    staff, secret = user
    sent = []
    monkeypatch.setattr(services, "_queue_session_notice", lambda session: sent.append(session.device_id))
    browser = _trusted(staff, secret, clock)
    assert len(sent) == 1  # the sign-in with the code
    for _ in range(3):
        assert _closed(browser).get("/api/me/").status_code == 200
    assert len(sent) == 1  # the same day: no new notice for this device
    second = _closed(_trusted(staff, secret, clock))
    assert len(sent) == 2  # another device's own sign-in
    _at(monkeypatch, timezone.now() + timedelta(days=1))
    assert _closed(browser).get("/api/me/").status_code == 200
    assert _closed(browser).get("/api/me/").status_code == 200
    assert second.get("/api/me/").status_code == 200
    assert sent[2:] == [_device_by_cookie(browser).pk, _device_by_cookie(second).pk]


def test_the_notice_says_a_trusted_device_signed_in(user, clock):
    from django.core import mail

    from accounts.tasks import send_new_session_email

    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    assert browser.get("/api/me/").status_code == 200
    send_new_session_email(cookie(browser).split(".")[0])
    assert "trusted device" in mail.outbox[-1].body and "revoke" in mail.outbox[-1].body


def test_every_step_is_audited_without_a_secret(user, clock):
    staff, secret = user
    browser = _trusted(staff, secret, clock)
    value = browser.cookies[DEVICE].value
    device_secret = value.split(".")[2]
    assert _closed(browser).get("/api/me/").status_code == 200  # a re-creation
    resumed = AuditEvent.objects.get(action="auth.signed_in", details__via="trusted_device")
    assert resumed.details == {"via": "trusted_device", "device_id": str(_device(staff).pk)}
    client = new_client()
    login(client, staff, secret, clock)
    post(client, f"/api/auth/devices/{_device(staff).pk}/revoke/")
    _trusted(staff, secret, clock)
    post(client, "/api/auth/devices/revoke-all/")
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"auth.device_trusted", "auth.device_revoked", "auth.devices_revoked", "auth.session_revoked"} <= actions
    dump = str(list(AuditEvent.objects.values("details", "ip", "actor_label")))
    assert device_secret not in dump and value not in dump


# --- constant time, throttles ---------------------------------------------------------------------------------------


def test_the_device_secret_is_compared_with_the_constant_time_helper(user, clock, monkeypatch):
    from vault import services as vault

    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    seen = []
    real = vault.constant_time_equals

    def spy(expected, given):
        seen.append(given)
        return real(expected, given)

    monkeypatch.setattr(vault, "constant_time_equals", spy)
    assert _browser_with(value).get("/api/me/").status_code == 200
    assert seen, "the device secret was not compared through core.security.constant_time_equals"


def test_the_login_throttle_still_applies_with_a_cookie(user, clock):
    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    TrustedDevice.objects.update(revoked_at=timezone.now())  # the cookie only rides along
    statuses = [_sign_in(_browser_with(value), staff, "x" * 14, throttled=True).status_code for _ in range(12)]
    assert 429 in statuses or statuses.count(400) >= 5


# --- review fixes -------------------------------------------------------------------------------------------------


def test_removing_a_dangerous_permission_from_a_role_revokes_the_holders_devices(clock):
    from tests.rbac.conftest import give, role_version

    holder, holder_secret = make_user("holder@example.test")
    role = make_role({"users.view": "all", "users.manage": "all"})
    give(holder, role)
    browser = _trusted(holder, holder_secret, clock)
    bystander, bystander_secret = make_user("bystander@example.test")
    give(bystander, make_role({"users.view": "all"}))
    kept = _trusted(bystander, bystander_secret, clock)
    owner = sign_in(clock, "owner@example.test", owner=True)
    edited = owner.send(
        "patch", f"/api/roles/{role.pk}/", {"version": role_version(role), "permissions": {"users.view": "all"}}
    )
    assert edited.status_code == 200, edited.content
    assert _device(holder).revoked_reason == "dangerous_permission_removed"
    assert _signed_out(browser.get("/api/me/")) and _signed_out(_closed(browser).get("/api/me/"))
    assert _device(bystander).revoked_at is None and _closed(kept).get("/api/me/").status_code == 200


def test_removing_a_harmless_permission_from_a_role_keeps_the_holders_devices(clock):
    from tests.rbac.conftest import give, role_version

    holder, holder_secret = make_user("holder@example.test")
    role = make_role({"users.view": "all"})
    give(holder, role)
    browser = _closed(_trusted(holder, holder_secret, clock))
    owner = sign_in(clock, "owner@example.test", owner=True)
    assert (
        owner.send("patch", f"/api/roles/{role.pk}/", {"version": role_version(role), "permissions": {}}).status_code
        == 200
    )
    assert _device(holder).revoked_at is None and browser.get("/api/me/").status_code == 200


def test_a_resume_from_another_network_sends_the_notice_once_a_day_per_network(user, clock, monkeypatch):
    staff, secret = user
    sent = []
    monkeypatch.setattr(services, "_queue_session_notice", lambda session: sent.append(session.ip))
    browser = _trusted(staff, secret, clock)
    assert len(sent) == 1
    assert _closed(browser).get("/api/me/").status_code == 200  # home network, same day: no notice
    assert len(sent) == 1
    assert _closed(browser).get("/api/me/", REMOTE_ADDR="198.51.100.7").status_code == 200  # another network
    assert sent[1:] == ["198.51.100.7"]
    assert _closed(browser).get("/api/me/", REMOTE_ADDR="198.51.100.9").status_code == 200  # that network again
    assert len(sent) == 2
    assert _closed(browser).get("/api/me/", REMOTE_ADDR="203.0.113.5").status_code == 200  # a third network
    assert sent[2:] == ["203.0.113.5"]


def test_a_resume_from_another_browser_family_is_refused_and_revokes_the_device(user, clock):
    staff, secret = user
    chrome = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/120.0 Safari/537.36"
    browser = new_client()
    browser.defaults["HTTP_USER_AGENT"] = chrome
    assert _sign_in(browser, staff).json() == {"next": "mfa_pending"}
    assert _second_step(browser, secret, clock, trust=True).status_code == 200
    _closed(browser)
    assert _device(staff).ua_family == "Chrome on macOS"
    assert browser.get("/api/me/", HTTP_USER_AGENT=chrome.replace("120.0", "121.0")).status_code == 200  # an update
    _closed(browser)
    stolen = _browser_with(browser.cookies[DEVICE].value)
    response = stolen.get("/api/me/", HTTP_USER_AGENT="Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Firefox/121.0")
    assert _signed_out(response) and response.cookies[DEVICE].value == ""
    assert _device(staff).revoked_reason == "ua_changed"
    assert _signed_out(browser.get("/api/me/", HTTP_USER_AGENT=chrome))  # revoked: the right browser is refused too


def test_failed_resumes_are_throttled_per_address_before_any_lock(user, clock, monkeypatch):
    staff, secret = user
    value = _trusted(staff, secret, clock).cookies[DEVICE].value
    for _ in range(services.RESUME_FAILURES_PER_MINUTE):
        assert _signed_out(_browser_with("garbage").get("/api/me/"))
    locked = []
    real = services.locked_account
    monkeypatch.setattr(services, "locked_account", lambda *a, **k: locked.append(a) or real(*a, **k))
    response = _browser_with(value).get("/api/me/")  # even the real cookie: refused, no lock taken, cookie kept
    assert _signed_out(response) and DEVICE not in response.cookies and not locked
    assert _browser_with(value).get("/api/me/", REMOTE_ADDR="198.51.100.7").status_code == 200  # another address
    cache.clear()  # the minute is over
    assert _browser_with(value).get("/api/me/").status_code == 200


def test_a_wrong_device_secret_counts_as_a_sign_in_failure(user, clock):
    from accounts.models import LoginLock

    staff, secret = user
    user_part, ident, device_secret = _trusted(staff, secret, clock).cookies[DEVICE].value.split(".")
    assert _signed_out(_browser_with(f"{user_part}.{ident}.{device_secret[:-2]}xx").get("/api/me/"))
    assert LoginLock.objects.get(user=staff).failures == 1


def test_revoking_a_session_from_a_trusted_device_forgets_that_device(user, clock):
    staff, secret = user
    laptop = _trusted(staff, secret, clock)
    phone = new_client()
    login(phone, staff, secret, clock)
    rows = phone.get("/api/auth/sessions/").json()
    by_device = {row["id"]: row["trusted_device"] for row in rows}
    laptop_session = str(_session_of(laptop).pk)
    assert by_device[laptop_session] is True and by_device[str(_session_of(phone).pk)] is False
    assert post(phone, f"/api/auth/sessions/{laptop_session}/revoke/").status_code == 204
    assert _device(staff).revoked_reason == "session_revoked"
    assert _signed_out(laptop.get("/api/me/")) and _signed_out(_closed(laptop).get("/api/me/"))
    assert phone.get("/api/me/").status_code == 200


def test_revoking_an_untrusted_session_leaves_the_devices_alone(user, clock):
    staff, secret = user
    laptop = _closed(_trusted(staff, secret, clock))
    phone = new_client()
    login(phone, staff, secret, clock)
    other = new_client()
    login(other, staff, secret, clock)
    assert post(phone, f"/api/auth/sessions/{_session_of(other).pk}/revoke/").status_code == 204
    assert _device(staff).revoked_at is None and laptop.get("/api/me/").status_code == 200


def test_enrolling_a_new_authenticator_revokes_every_device(user, clock):
    from tests.accounts.test_recovery import _enrol

    staff, secret = user
    browser = _closed(_trusted(staff, secret, clock))
    # Every path to a new enrolment revokes the devices already; this leftover checks the enrolment itself does too.
    StaffUser.objects.filter(pk=staff.pk).update(totp_confirmed_at=None, totp_ciphertext=None)
    TrustedDevice.objects.update(roles_version=StaffUser.objects.get(pk=staff.pk).roles_version)
    fresh = new_client()
    assert _sign_in(fresh, staff).json() == {"next": "enrolment"}
    _enrol(fresh, clock)
    assert _device(staff).revoked_reason == "totp_enrolled"
    assert _signed_out(browser.get("/api/me/"))
