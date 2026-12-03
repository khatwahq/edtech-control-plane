"""Login (password, then TOTP): enumeration, brute force, lockout, replay, CSRF, fixation. Negative cases first."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth.hashers import MD5PasswordHasher
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from accounts import totp
from accounts.models import LoginLock, StaffUser, UserSession

from .conftest import PASSWORD, code, cookie, login, make_user, new_client, post

pytestmark = pytest.mark.django_db

LOGIN = "/api/auth/login/"
VERIFY = "/api/auth/totp/verify/"


def _login(client, email, password=PASSWORD, ip="10.0.0.1"):
    return post(client, LOGIN, {"email": email, "password": password}, REMOTE_ADDR=ip)


# --- enumeration: one answer, one password-hash computation --------------------------------------------------------


def test_unknown_user_wrong_password_locked_and_inactive_answer_the_same(monkeypatch, user):
    staff, _ = user
    locked, _ = make_user("locked@example.test")
    LoginLock.objects.create(user=locked, network="10.0.1.2/32", locked_until=timezone.now() + timedelta(minutes=5))
    inactive, _ = make_user("gone@example.test", is_active=False)
    reset, _ = make_user("reset@example.test", with_totp=False, enrolment_link_required=True)
    calls = []
    original = MD5PasswordHasher.encode
    monkeypatch.setattr(
        MD5PasswordHasher, "encode", lambda self, *args, **kwargs: calls.append(1) or original(self, *args, **kwargs)
    )

    answers = []
    cases = [
        ("nobody@example.test", PASSWORD),  # unknown
        (staff.email, "wrong-" + PASSWORD),  # wrong password
        (locked.email, PASSWORD),  # locked, even with the right password
        (inactive.email, PASSWORD),  # deactivated
        (reset.email, PASSWORD),  # TOTP reset: the password alone must not enrol
    ]
    for index, (email, password) in enumerate(cases):
        calls.clear()
        response = _login(new_client(), email, password, ip=f"10.0.1.{index}")
        answers.append((response.status_code, response.content))
        assert len(calls) == 1, (email, calls)  # the same work for every case
        assert (
            settings.SESSION_COOKIE_NAME not in response.cookies
            or not response.cookies[settings.SESSION_COOKIE_NAME].value
        )
    assert all(answer == answers[0] for answer in answers), answers
    assert answers[0][0] == 400 and response.json()["code"] == "invalid_credentials"


def test_email_case_and_spaces_do_not_create_a_second_identity(user):
    _staff, _ = user
    response = _login(new_client(), "  STAFF@Example.TEST ")
    assert response.status_code == 200 and response.json() == {"next": "mfa_pending"}
    with pytest.raises(Exception):  # noqa: B017 - the unique constraint is on lower(email)
        StaffUser.objects.create(email="Staff@example.test", name="dup")


# --- brute force and lockout ---------------------------------------------------------------------------------------


def test_login_is_limited_to_5_per_minute_per_ip(user):
    client = new_client()
    statuses = [_login(client, f"u{i}@example.test", ip="10.0.2.1").status_code for i in range(6)]
    assert statuses[:5] == [400] * 5 and statuses[5] == 429


def test_login_is_limited_to_10_per_hour_per_account_and_address_for_unknown_emails_too(user):
    for email in (user[0].email, "nobody@example.test"):
        statuses = []
        for _ in range(11):
            cache.delete("throttle_login_ip_10.3.0.1")  # the per-IP limit aside: this test is about the account limit
            statuses.append(_login(new_client(), email, "wrong", ip="10.3.0.1").status_code)
        assert statuses[10] == 429, (email, statuses)
        neighbour = _login(new_client(), email, "wrong", ip="10.3.0.2").status_code
        assert neighbour == 400, (email, neighbour)  # the limit is per exact address


def test_lockout_after_5_failures_with_backoff(user):
    staff, _secret = user
    for _ in range(5):
        cache.clear()  # rate limits aside: this test is about the lockout
        assert _login(new_client(), staff.email, "wrong").status_code == 400
    cache.clear()
    staff.refresh_from_db()
    lock = LoginLock.objects.get(user=staff)
    first_lock = lock.locked_until - timezone.now()
    assert timedelta(seconds=50) < first_lock <= timedelta(seconds=60)
    # the right password during the lockout: the same refusal
    assert _login(new_client(), staff.email).json()["code"] == "invalid_credentials"
    # failures during the lock do not extend it; the next failure after it doubles the lock (backoff)
    LoginLock.objects.filter(user=staff).update(locked_until=timezone.now() - timedelta(seconds=1))
    cache.clear()
    _login(new_client(), staff.email, "wrong")
    lock.refresh_from_db()
    assert lock.locked_until - timezone.now() > timedelta(seconds=110)
    # once the lock has passed, the right password works and resets the counter after the TOTP
    LoginLock.objects.filter(user=staff).update(locked_until=timezone.now() - timedelta(seconds=1))
    cache.clear()
    response = _login(new_client(), staff.email)
    assert response.status_code == 200


# --- TOTP: window, replay, failures --------------------------------------------------------------------------------


def test_pending_session_is_not_a_signed_in_session(user):
    client = new_client()
    assert _login(client, user[0].email).json() == {"next": "mfa_pending"}
    assert client.get("/api/me/").status_code == 401
    assert post(client, "/api/auth/step-up/test/").status_code == 401


def test_totp_accepts_plus_minus_one_step_only(user, clock):
    staff, secret = user
    for offset, ok in ((-2, False), (2, False), (-1, True)):
        client = new_client()
        _login(client, staff.email)
        response = post(client, VERIFY, {"code": code(secret, clock, offset)})
        assert (response.status_code == 200) is ok, (offset, response.content)
        clock.tick(3)


def test_totp_code_cannot_be_replayed(user, clock):
    staff, secret = user
    used = code(secret, clock)
    first = new_client()
    _login(first, staff.email)
    assert post(first, VERIFY, {"code": used}).status_code == 200
    second = new_client()
    _login(second, staff.email)
    assert post(second, VERIFY, {"code": used}).json()["code"] == "invalid_credentials"
    # an older step inside the window is refused too once a later one was used
    assert post(second, VERIFY, {"code": code(secret, clock, -1)}).status_code == 400


def test_too_many_totp_failures_revoke_the_pending_session_and_count_towards_lockout(user, clock):
    staff, secret = user
    client = new_client()
    _login(client, staff.email)
    for _ in range(5):
        assert post(client, VERIFY, {"code": "000000"}).status_code == 400
    assert post(client, VERIFY, {"code": code(secret, clock)}).status_code == 401  # no pending session any more
    staff.refresh_from_db()
    lock = LoginLock.objects.get(user=staff)
    assert lock.failures == 5 and lock.locked_until is not None


def test_pending_session_expires_after_5_minutes(user, clock):
    staff, secret = user
    client = new_client()
    _login(client, staff.email)
    UserSession.objects.update(created_at=timezone.now() - timedelta(minutes=5, seconds=1))
    response = post(client, VERIFY, {"code": code(secret, clock)})
    assert response.status_code == 401 and response.json()["code"] == "session_expired"


def test_successful_login_gives_a_full_session_with_a_safe_cookie(user, clock):
    staff, secret = user
    client = new_client()
    response = _login(client, staff.email)
    pending_cookie = response.cookies[settings.SESSION_COOKIE_NAME]
    assert pending_cookie["httponly"] and pending_cookie["secure"] and pending_cookie["samesite"] == "Strict"
    assert pending_cookie["path"] == "/" and not pending_cookie["domain"]
    assert settings.SESSION_COOKIE_NAME.startswith("__Host-")
    # guard: not-a-secret: a test assertion on test values, not a runtime check
    assert post(client, VERIFY, {"code": code(secret, clock)}).json() == {"next": "full"}
    me = client.get("/api/me/")
    assert me.status_code == 200 and me.json()["email"] == staff.email
    assert me["Cache-Control"] == "no-store"
    staff.refresh_from_db()
    assert not LoginLock.objects.filter(user=staff).exists() and staff.last_login is not None


# --- session fixation ----------------------------------------------------------------------------------------------


def test_session_key_rotates_at_each_step_and_old_keys_die(user, clock):
    staff, secret = user
    client = new_client()
    _login(client, staff.email)
    pending = cookie(client)
    post(client, VERIFY, {"code": code(secret, clock)})
    full = cookie(client)
    assert pending and full and pending != full
    replay = new_client()
    replay.cookies[settings.SESSION_COOKIE_NAME] = pending
    assert replay.get("/api/me/").status_code == 401


def test_a_planted_session_cookie_is_not_upgraded_by_signing_in(user, clock):
    """An attacker signs in as themselves and plants their cookie in the victim's browser; the victim signs in. The
    planted session must be revoked and the victim must get a new one, never the planted id."""
    victim, victim_secret = user
    attacker, attacker_secret = make_user("attacker@example.test")
    attacker_client = new_client()
    login(attacker_client, attacker, attacker_secret, clock)
    planted = cookie(attacker_client)

    browser = new_client()
    browser.cookies[settings.SESSION_COOKIE_NAME] = planted
    login(browser, victim, victim_secret, clock)
    assert cookie(browser) != planted
    assert cookie(browser).split(".")[0] != planted.split(".")[0]
    assert browser.get("/api/me/").json()["email"] == victim.email
    assert attacker_client.get("/api/me/").status_code == 401  # the planted session was revoked
    assert UserSession.objects.get(pk=planted.split(".")[0]).revoked_reason == "replaced"


def test_a_forged_or_malformed_cookie_is_refused(user, clock):
    staff, secret = user
    client = new_client()
    login(client, staff, secret, clock)
    ident = cookie(client).split(".")[0]
    for value in (f"{ident}.forged", "garbage", f"{ident}", "a" * 500):
        other = new_client()
        other.cookies[settings.SESSION_COOKIE_NAME] = value
        response = other.get("/api/me/")
        assert response.status_code == 401 and response.json()["code"] == "session_expired"


# --- CSRF ---------------------------------------------------------------------------------------------------------


def test_login_without_a_csrf_token_is_refused():
    client = new_client(enforce_csrf_checks=True)
    response = _login(client, "nobody@example.test")
    assert response.status_code == 403 and response.json()["code"] == "csrf_failed"


def test_login_with_the_csrf_cookie_and_header_passes_the_csrf_check(user):
    client = new_client(enforce_csrf_checks=True)
    assert client.get("/api/auth/csrf/").status_code == 200
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    response = post(client, LOGIN, {"email": user[0].email, "password": PASSWORD}, HTTP_X_CSRFTOKEN=token)
    assert response.status_code == 200


def test_authenticated_writes_without_csrf_are_refused(user, clock):
    staff, secret = user
    client = new_client(enforce_csrf_checks=True)
    client.get("/api/auth/csrf/")
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    post(client, LOGIN, {"email": staff.email, "password": PASSWORD}, HTTP_X_CSRFTOKEN=token)
    post(client, VERIFY, {"code": code(secret, clock)}, HTTP_X_CSRFTOKEN=token)
    assert client.get("/api/me/").status_code == 200
    assert post(client, "/api/auth/logout/").status_code == 403
    assert post(client, "/api/auth/logout/", HTTP_X_CSRFTOKEN="wrong" * 8).status_code == 403
    assert post(client, "/api/auth/logout/", HTTP_X_CSRFTOKEN=token).status_code == 204


# --- password hashing ------------------------------------------------------------------------------------------------


def test_base_settings_hash_passwords_with_argon2id():
    from config.settings import base

    # guard: not-a-secret: a test assertion on test values, not a runtime check
    assert base.PASSWORD_HASHERS == ["django.contrib.auth.hashers.Argon2PasswordHasher"]
    with override_settings(PASSWORD_HASHERS=base.PASSWORD_HASHERS):
        from django.contrib.auth.hashers import make_password

        assert make_password("x" * 16).startswith("argon2$argon2id$")


def test_password_policy_applies():
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError

    for weak in ("short", "password1234", "123456789012"):
        with pytest.raises(ValidationError):
            validate_password(weak)


def test_there_is_no_sign_up():
    client = new_client()
    for path in ("/api/auth/signup/", "/api/auth/register/", "/api/users/"):
        assert post(client, path, {"email": "x@example.test", "password": PASSWORD}).status_code in {401, 404, 405}
    assert StaffUser.objects.count() == 0


def test_rfc6238_vector():
    # RFC 6238 appendix B, SHA-1, T = 59 s: 94287082 (8 digits); our 6-digit code is the same value mod 10^6.
    # guard: not-a-secret: a test assertion on test values, not a runtime check
    assert totp.code_at(b"12345678901234567890", 59 // 30) == "287082"
