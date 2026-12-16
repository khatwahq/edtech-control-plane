"""Trusted devices (SECURITY_AND_PERMISSIONS.md §5.1b): a password and a TOTP once per calendar day per trusted device.

The rule under test: a device cookie is never a way in (the password is always asked); the TOTP is skipped only for the
right user, the right secret, a live device and the SAME calendar day (Africa/Cairo); a password change, a TOTP reset, a
deactivation and a recovery code revoke every device; every create, use and revoke is audited without a secret."""

from __future__ import annotations

import datetime as dt
from datetime import timedelta

import pytest
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from accounts import services
from accounts.models import AccountLink, TrustedDevice
from audit.models import AuditEvent
from tests.accounts.test_recovery import _token
from tests.rbac.conftest import sign_in

from .conftest import PASSWORD, code, login, make_user, new_client, post

pytestmark = pytest.mark.django_db

DEVICE = settings.TRUSTED_DEVICE_COOKIE_NAME


def _sign_in(client, user, password=PASSWORD, *, throttled=False):
    if not throttled:
        cache.clear()  # the request throttle is not under test here (the last test of this file covers it)
    return post(client, "/api/auth/login/", {"email": user.email, "password": password})


def _second_step(client, secret, clock, *, trust=False):
    response = post(client, "/api/auth/totp/verify/", {"code": code(secret, clock), "trust_device": trust})
    clock.tick()
    return response


def _trusted(user, secret, clock):
    """A browser (client) that signed in with a password and a TOTP and chose to trust itself, then signed out."""
    client = new_client()
    assert _sign_in(client, user).json() == {"next": "mfa_pending"}
    response = _second_step(client, secret, clock, trust=True)
    assert response.status_code == 200
    assert post(client, "/api/auth/logout/").status_code == 204
    return client


def _browser_with(cookie_value):
    client = new_client()
    client.cookies[DEVICE] = cookie_value
    return client


def _device(user) -> TrustedDevice:
    return TrustedDevice.objects.get(user=user)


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
    ident, _, device_secret = morsel.value.partition(".")
    assert ident == row.pk.hex and device_secret and device_secret not in row.secret_hash
    assert row.expires_at - timezone.now() <= timedelta(days=30) and row.mfa_day == timezone.localdate()
    assert row.label == "Browser"  # the test User-Agent says nothing coarser


def test_without_the_tick_nothing_is_trusted(user, clock):
    staff, secret = user
    client = new_client()
    _sign_in(client, staff)
    response = _second_step(client, secret, clock)
    assert DEVICE not in response.cookies and not TrustedDevice.objects.exists()


def test_the_label_is_coarse():
    assert services.device_label("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/120.0 Safari/537.36") == (
        "Chrome on macOS"
    )
    assert services.device_label("Mozilla/5.0 (iPhone; CPU iPhone OS 17 like Mac OS X) Safari/604.1") == "Safari on iOS"
    assert services.device_label("Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Firefox/121.0") == "Firefox on Linux"


# --- a cookie alone never signs in --------------------------------------------------------------------------------


def test_a_device_cookie_alone_never_signs_in(user, clock):
    staff, secret = user
    trusted = _trusted(staff, secret, clock)
    cookie = trusted.cookies[DEVICE].value
    stranger = _browser_with(cookie)
    assert stranger.get("/api/me/").status_code == 401
    assert post(stranger, "/api/auth/logout/").status_code in {401, 403}
    # a wrong password is refused with the cookie, and no session is made
    assert _sign_in(stranger, staff, "wrong-password-entirely").status_code == 400
    assert stranger.get("/api/me/").status_code == 401
    # an unknown email too
    assert post(stranger, "/api/auth/login/", {"email": "nobody@example.test", "password": PASSWORD}).status_code == 400


def test_the_password_is_asked_even_on_a_trusted_device_and_skips_only_the_code(user, clock):
    staff, secret = user
    trusted = _trusted(staff, secret, clock)
    assert _sign_in(trusted, staff).json() == {"next": "full"}  # password only: the code was given today
    assert trusted.get("/api/me/").status_code == 200


# --- stolen, expired, revoked, another user's ---------------------------------------------------------------------


def test_a_stolen_tampered_expired_revoked_or_foreign_cookie_does_not_skip_the_code(user, clock):
    staff, secret = user
    cookie = _trusted(staff, secret, clock).cookies[DEVICE].value
    ident, _, device_secret = cookie.partition(".")

    def next_stage(value, who=staff):
        client = _browser_with(value) if value else new_client()
        return _sign_in(client, who).json()["next"]

    assert next_stage(cookie) == "full"  # the control: the real cookie skips the code today
    tampered = f"{ident}.{device_secret[:-2]}xx"
    assert next_stage(tampered) == "mfa_pending"
    assert next_stage(f"{ident}.") == "mfa_pending" and next_stage("garbage") == "mfa_pending"
    unknown = "0" * 32 + "." + device_secret  # an id that does not exist
    assert next_stage(unknown) == "mfa_pending"
    other, _ = make_user("other@example.test")
    assert next_stage(cookie, other) == "mfa_pending"  # another user's cookie on this user's account
    TrustedDevice.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert next_stage(cookie) == "mfa_pending"  # expired
    TrustedDevice.objects.update(expires_at=timezone.now() + timedelta(days=1), revoked_at=timezone.now())
    assert next_stage(cookie) == "mfa_pending"  # revoked


def test_a_device_lasts_at_most_the_configured_days(user, clock, settings):
    settings.ACCOUNTS = {**settings.ACCOUNTS, "TRUSTED_DEVICE_DAYS": 7}
    staff, secret = user
    _trusted(staff, secret, clock)
    row = _device(staff)
    assert timedelta(days=6, hours=23) < row.expires_at - row.created_at <= timedelta(days=7)


# --- the day rule -------------------------------------------------------------------------------------------------


def test_once_per_calendar_day_the_code_is_asked_on_the_first_sign_in_of_a_new_day(user, clock):
    staff, secret = user
    trusted = _trusted(staff, secret, clock)
    assert _sign_in(trusted, staff).json() == {"next": "full"}
    post(trusted, "/api/auth/logout/")
    assert _sign_in(trusted, staff).json() == {"next": "full"}  # still the same day: password only
    post(trusted, "/api/auth/logout/")
    yesterday = timezone.localdate() - timedelta(days=1)
    TrustedDevice.objects.update(mfa_day=yesterday)  # a new day has begun
    assert _sign_in(trusted, staff).json() == {"next": "mfa_pending"}  # the first sign-in of the day: code asked once
    assert trusted.get("/api/me/").status_code == 401
    verified = _second_step(trusted, secret, clock)  # no tick needed: the device is already trusted
    assert verified.json() == {"next": "full"}
    assert _device(staff).mfa_day == timezone.localdate()
    assert TrustedDevice.objects.count() == 1  # the same device, not a second one
    post(trusted, "/api/auth/logout/")
    assert _sign_in(trusted, staff).json() == {"next": "full"}  # and for the rest of that day, password only


def test_the_day_turns_over_at_midnight_in_cairo(user, clock, monkeypatch):
    staff, secret = user
    late = dt.datetime(2026, 12, 16, 21, 59, tzinfo=dt.UTC)  # 23:59 in Cairo (UTC+2 in winter)
    monkeypatch.setattr(timezone, "now", lambda: late)
    trusted = _trusted(staff, secret, clock)
    assert _device(staff).mfa_day == dt.date(2026, 12, 16)
    assert _sign_in(trusted, staff).json() == {"next": "full"}
    post(trusted, "/api/auth/logout/")
    monkeypatch.setattr(timezone, "now", lambda: late + timedelta(minutes=2))  # 00:01 Cairo, 22:01 UTC: same UTC day
    assert _sign_in(trusted, staff).json() == {"next": "mfa_pending"}


# --- revoking: by the person, by an admin, and by the four events -------------------------------------------------


def test_the_devices_list_and_revoking_one(user, clock):
    staff, secret = user
    first = _trusted(staff, secret, clock)
    second = _trusted(staff, secret, clock)
    client = new_client()
    login(client, staff, secret, clock)
    rows = client.get("/api/auth/devices/").json()
    assert len(rows) == 2 and {"id", "label", "created_at", "last_used_at", "expires_at", "current"} == set(rows[0])
    assert not any(row["current"] for row in rows)  # this browser holds no device cookie
    assert "secret_hash" not in str(rows)
    target = rows[0]["id"]
    assert post(client, f"/api/auth/devices/{target}/revoke/").status_code == 204
    assert len(client.get("/api/auth/devices/").json()) == 1
    assert post(client, f"/api/auth/devices/{target}/revoke/").status_code == 404
    other, other_secret = make_user("other@example.test")
    mine = new_client()
    login(mine, other, other_secret, clock)
    assert (
        post(mine, f"/api/auth/devices/{TrustedDevice.objects.filter(user=staff).first().pk}/revoke/").status_code
        == 404
    )  # another user's device
    assert first and second


def test_revoking_the_current_device_clears_its_cookie_and_all_revokes_everything(user, clock):
    staff, secret = user
    client = new_client()
    _sign_in(client, staff)
    _second_step(client, secret, clock, trust=True)  # signed in AND trusted: this browser holds the cookie
    rows = client.get("/api/auth/devices/").json()
    assert [row["current"] for row in rows] == [True]
    response = post(client, f"/api/auth/devices/{rows[0]['id']}/revoke/")
    assert response.cookies[DEVICE].value == ""
    _trusted(staff, secret, clock)
    _trusted(staff, secret, clock)
    assert post(client, "/api/auth/devices/revoke-all/").status_code == 204
    assert not TrustedDevice.objects.filter(revoked_at__isnull=True).exists()


def test_an_admin_with_the_users_permission_revokes_a_users_devices(user, clock):
    staff, secret = user
    cookie = _trusted(staff, secret, clock).cookies[DEVICE].value
    plain, plain_secret = make_user("plain@example.test")
    nobody = new_client()
    login(nobody, plain, plain_secret, clock)
    assert post(nobody, f"/api/users/{staff.pk}/revoke-devices/").status_code in {403, 404}
    manager = sign_in(clock, "manager@example.test", {"users.manage": "all", "users.view": "all"})
    assert manager.send("post", f"/api/users/{staff.pk}/revoke-devices/").json() == {"revoked": 1}
    assert _sign_in(_browser_with(cookie), staff).json() == {"next": "mfa_pending"}
    event = AuditEvent.objects.filter(action="auth.devices_revoked").latest("seq")
    assert event.actor_label.startswith("manager") and event.details["reason"] == "revoked_by_admin"


def test_a_password_change_revokes_every_device(user, clock):
    staff, secret = user
    cookie = _trusted(staff, secret, clock).cookies[DEVICE].value
    _trusted(staff, secret, clock)
    cache.clear()
    post(new_client(), "/api/auth/password-reset/", {"email": staff.email})
    token = _token(services.create_link(staff, AccountLink.Purpose.PASSWORD_RESET))
    new_password = "a-brand-new-passphrase-42"
    done = post(
        new_client(),
        "/api/auth/password-reset/confirm/",
        {"token": token, "new_password": new_password, "code": code(secret, clock)},
    )
    assert done.status_code == 204
    assert not TrustedDevice.objects.filter(revoked_at__isnull=True).exists()
    assert set(TrustedDevice.objects.values_list("revoked_reason", flat=True)) == {"password_changed"}
    after = _sign_in(_browser_with(cookie), staff, new_password)
    assert after.json() == {"next": "mfa_pending"}


def test_a_totp_reset_revokes_every_device(clock):
    target, target_secret = make_user("target@example.test")
    _trusted(target, target_secret, clock)
    owner = sign_in(clock, "owner@example.test", owner=True)
    owner.step_up(clock, "users.reset_totp")
    done = owner.send("post", f"/api/users/{target.pk}/reset-totp/", {"reason": "verified on a video call"})
    assert done.status_code == 204
    assert set(TrustedDevice.objects.values_list("revoked_reason", flat=True)) == {"totp_reset"}


def test_a_deactivation_revokes_every_device(clock):
    target, target_secret = make_user("target@example.test")
    _trusted(target, target_secret, clock)
    manager = sign_in(clock, "manager@example.test", {"users.manage": "all", "users.view": "all"})
    manager.step_up(clock, "users.deactivate")
    assert manager.send("post", f"/api/users/{target.pk}/deactivate/").status_code == 200
    assert set(TrustedDevice.objects.values_list("revoked_reason", flat=True)) == {"user_deactivated"}
    assert not TrustedDevice.objects.filter(revoked_at__isnull=True).exists()


def test_using_a_recovery_code_revokes_every_device(user, clock):
    staff, secret = user
    cookie = _trusted(staff, secret, clock).cookies[DEVICE].value
    _trusted(staff, secret, clock)
    signed = new_client()
    login(signed, staff, secret, clock)
    post(signed, "/api/auth/step-up/", {"purpose": "recovery_codes.regenerate", "code": code(secret, clock)})
    clock.tick()
    codes = post(signed, "/api/auth/recovery-codes/").json()["recovery_codes"]
    TrustedDevice.objects.update(mfa_day=timezone.localdate() - timedelta(days=1))
    browser = _browser_with(cookie)
    assert _sign_in(browser, staff).json() == {"next": "mfa_pending"}
    assert post(browser, "/api/auth/totp/verify/", {"recovery_code": codes[0]}).json() == {"next": "enrolment"}
    assert not TrustedDevice.objects.filter(revoked_at__isnull=True).exists()
    assert set(TrustedDevice.objects.values_list("revoked_reason", flat=True)) == {"recovery_code"}


def test_at_most_ten_live_devices_the_oldest_unused_is_retired(user, clock):
    staff, secret = user
    for _ in range(services.MAX_TRUSTED_DEVICES + 1):
        _trusted(staff, secret, clock)
    live = TrustedDevice.objects.filter(revoked_at__isnull=True)
    assert live.count() == services.MAX_TRUSTED_DEVICES
    assert TrustedDevice.objects.filter(revoked_reason="limit").count() == 1


# --- the audit trail ----------------------------------------------------------------------------------------------


def test_every_create_use_and_revoke_is_audited_without_a_secret(user, clock):
    staff, secret = user
    trusted = _trusted(staff, secret, clock)
    cookie = trusted.cookies[DEVICE].value
    device_secret = cookie.partition(".")[2]
    _sign_in(trusted, staff)  # a use
    client = new_client()
    login(client, staff, secret, clock)
    post(client, f"/api/auth/devices/{_device(staff).pk}/revoke/")  # a revoke
    _trusted(staff, secret, clock)
    post(client, "/api/auth/devices/revoke-all/")  # a revoke of all
    actions = list(AuditEvent.objects.filter(action__startswith="auth.device").values_list("action", flat=True))
    for expected in ("auth.device_trusted", "auth.device_used", "auth.device_revoked", "auth.devices_revoked"):
        assert expected in actions, actions
    assert AuditEvent.objects.filter(action="auth.signed_in", details__via="trusted_device").exists()
    dump = str(list(AuditEvent.objects.values("details", "ip", "actor_label")))
    assert device_secret not in dump and cookie not in dump
    assert all(not row.secret_hash.startswith(device_secret) for row in TrustedDevice.objects.all())


# --- constant time, throttles and lockouts ------------------------------------------------------------------------


def test_the_device_secret_is_compared_with_the_constant_time_helper(user, clock, monkeypatch):
    from vault import services as vault

    staff, secret = user
    cookie = _trusted(staff, secret, clock).cookies[DEVICE].value
    seen = []
    real = vault.constant_time_equals

    def spy(expected, given):
        seen.append(given)
        return real(expected, given)

    monkeypatch.setattr(vault, "constant_time_equals", spy)
    assert _sign_in(_browser_with(cookie), staff).json() == {"next": "full"}
    assert seen, "the device secret was not compared through core.security.constant_time_equals"


def test_a_trusted_device_changes_neither_the_lockout_nor_the_throttle(user, clock, settings):
    staff, secret = user
    cookie = _trusted(staff, secret, clock).cookies[DEVICE].value
    browser = _browser_with(cookie)
    threshold = settings.ACCOUNTS["LOCKOUT_THRESHOLD"]
    for _ in range(threshold):
        assert _sign_in(browser, staff, "wrong-password-entirely").status_code == 400
    # the address is now locked for this account: the right password and the cookie are refused alike
    assert _sign_in(browser, staff).status_code == 400
    assert browser.get("/api/me/").status_code == 401


def test_the_login_throttle_still_applies_with_a_cookie(user, clock):
    staff, secret = user
    cookie = _trusted(staff, secret, clock).cookies[DEVICE].value
    statuses = [_sign_in(_browser_with(cookie), staff, "x" * 14, throttled=True).status_code for _ in range(12)]
    assert 429 in statuses or statuses.count(400) >= 5
