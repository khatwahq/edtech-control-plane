"""Server-side sessions: revoked, idle, absolute, browser and IP binding, logout, own-session list; step-up."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.utils import timezone

from accounts.models import UserSession

from .conftest import PASSWORD, UA, code, cookie, login, make_user, new_client, post

pytestmark = pytest.mark.django_db


def _session(client) -> UserSession:
    return UserSession.objects.get(pk=cookie(client).split(".")[0])


def _expired(response):
    return response.status_code == 401 and response.json()["code"] == "session_expired"


# --- the session ends ------------------------------------------------------------------------------------------------


def test_revoked_session_is_refused_on_the_next_request(signed_in):
    client, *_ = signed_in
    UserSession.objects.update(revoked_at=timezone.now(), revoked_reason="test")
    response = client.get("/api/me/")
    assert _expired(response)
    assert response.cookies[settings.SESSION_COOKIE_NAME].value == ""  # the stale cookie is cleared


def test_idle_timeout_60_minutes(signed_in):
    client, *_ = signed_in
    UserSession.objects.update(last_seen_at=timezone.now() - timedelta(minutes=59))
    assert client.get("/api/me/").status_code == 200  # activity keeps it alive
    UserSession.objects.update(last_seen_at=timezone.now() - timedelta(minutes=60, seconds=1))
    assert _expired(client.get("/api/me/"))
    assert UserSession.objects.get().revoked_reason == "idle_timeout"


def test_absolute_timeout_14_hours_even_when_active(signed_in):
    client, *_ = signed_in
    UserSession.objects.update(created_at=timezone.now() - timedelta(hours=14, seconds=1), last_seen_at=timezone.now())
    assert _expired(client.get("/api/me/"))
    assert UserSession.objects.get().revoked_reason == "absolute_timeout"


def test_another_browser_revokes_the_session(signed_in):
    client, *_ = signed_in
    response = client.get("/api/me/", HTTP_USER_AGENT=UA + " changed")
    assert _expired(response)
    assert client.get("/api/me/").status_code == 401  # revoked for good, even back in the first browser
    assert UserSession.objects.get().revoked_reason == "ua_changed"


def test_deactivated_user_loses_every_session(signed_in):
    client, staff, _ = signed_in
    staff.is_active = False
    staff.save()
    assert _expired(client.get("/api/me/"))


def test_ip_range_change_lets_reads_continue_and_asks_a_step_up_before_the_next_write(signed_in, clock):
    client, _staff, secret = signed_in
    assert client.get("/api/me/", REMOTE_ADDR="127.0.0.200").status_code == 200  # same /24: nothing happens
    assert not _session(client).ip_change_pending

    assert client.get("/api/me/", REMOTE_ADDR="198.51.100.7").status_code == 200  # reads continue
    session = _session(client)
    assert session.ip_change_pending and session.ip_prefix == "198.51.100.0/24"
    blocked = post(client, "/api/auth/step-up/test/", REMOTE_ADDR="198.51.100.7")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "step_up_required" and blocked.json()["purpose"] == "session.ip_changed"

    ok = post(
        client,
        "/api/auth/step-up/",
        {"purpose": "session.ip_changed", "code": code(secret, clock)},
        REMOTE_ADDR="198.51.100.7",
    )
    assert ok.status_code == 204
    assert not _session(client).ip_change_pending
    # the write is no longer blocked by the IP change (it now needs its own step-up purpose)
    assert post(client, "/api/auth/step-up/test/", REMOTE_ADDR="198.51.100.7").json()["purpose"] == "step_up.test"


def test_ipv6_prefix_is_48_bits():
    from core.net import ip_prefix

    assert ip_prefix("2001:db8:1:2::1") == "2001:db8:1::/48"
    assert ip_prefix("::ffff:203.0.113.9") == "203.0.113.0/24"
    assert ip_prefix(None) == ""


# --- logout and own sessions ------------------------------------------------------------------------------------------


def test_logout_destroys_the_record(signed_in):
    client, *_ = signed_in
    old = cookie(client)
    response = post(client, "/api/auth/logout/")
    assert response.status_code == 204 and response.cookies[settings.SESSION_COOKIE_NAME].value == ""
    session = UserSession.objects.get(pk=old.split(".")[0])
    assert session.revoked_at is not None and session.revoked_reason == "logout"
    replay = new_client()
    replay.cookies[settings.SESSION_COOKIE_NAME] = old
    assert replay.get("/api/me/").status_code == 401


def test_user_lists_and_revokes_own_sessions_only(signed_in, clock):
    client, staff, secret = signed_in
    laptop = new_client()
    login(laptop, staff, secret, clock)
    other, other_secret = make_user("other@example.test")
    other_client = new_client()
    login(other_client, other, other_secret, clock)

    listed = client.get("/api/auth/sessions/").json()
    assert len(listed) == 2 and sum(item["current"] for item in listed) == 1
    # no hash, no UA hash, no key
    assert set(listed[0]) == {"id", "created_at", "last_seen_at", "ip", "current", "trusted_device"}

    foreign = _session(other_client).pk
    assert post(client, f"/api/auth/sessions/{foreign}/revoke/").status_code == 404
    assert other_client.get("/api/me/").status_code == 200

    laptop_id = _session(laptop).pk
    assert post(client, f"/api/auth/sessions/{laptop_id}/revoke/").status_code == 204
    assert laptop.get("/api/me/").status_code == 401
    assert client.get("/api/me/").status_code == 200


# --- step-up --------------------------------------------------------------------------------------------------------


def _step_up(client, secret, clock, purpose="step_up.test", offset=0):
    return post(client, "/api/auth/step-up/", {"purpose": purpose, "code": code(secret, clock, offset)})


def test_step_up_endpoint_answers_step_up_required_until_a_fresh_totp(signed_in):
    client, *_ = signed_in
    response = post(client, "/api/auth/step-up/test/")
    assert response.status_code == 403
    assert response.json() == {
        "status": 403,
        "code": "step_up_required",
        "message": "Confirm with a code from your authenticator.",
        "fields": {},
        "purpose": "step_up.test",
    }


def test_step_up_proof_works_once_for_its_purpose_only(signed_in, clock):
    client, _, secret = signed_in
    assert _step_up(client, secret, clock, purpose="recovery_codes.regenerate").status_code == 204
    assert post(client, "/api/auth/step-up/test/").status_code == 403  # another purpose's proof does not count
    clock.tick()
    assert _step_up(client, secret, clock).status_code == 204
    assert post(client, "/api/auth/step-up/test/").json() == {"ok": True}
    assert post(client, "/api/auth/step-up/test/").status_code == 403  # single use


def test_step_up_proof_expires_after_5_minutes(signed_in, clock):
    client, _, secret = signed_in
    _step_up(client, secret, clock)
    UserSession.objects.update(step_up_at=timezone.now() - timedelta(minutes=5, seconds=1))
    assert post(client, "/api/auth/step-up/test/").status_code == 403


def test_step_up_bypass_attempts_fail(signed_in, clock):
    client, staff, secret = signed_in
    used = code(secret, clock, -1)  # the login used the step before this one: replay
    assert post(client, "/api/auth/step-up/", {"purpose": "step_up.test", "code": used}).status_code == 400
    assert post(client, "/api/auth/step-up/", {"purpose": "step_up.test", "code": "123456"}).status_code == 400
    assert _step_up(client, secret, clock, purpose="anything.else").status_code == 400  # unknown purpose
    # a proof claimed in the request body or set by a client header means nothing
    assert post(client, "/api/auth/step-up/test/", {"step_up": True}, HTTP_X_STEP_UP="1").status_code == 403
    # a pending (password-only) session cannot step up
    pending = new_client()
    post(pending, "/api/auth/login/", {"email": staff.email, "password": PASSWORD})
    assert _step_up(pending, secret, clock).status_code == 401
    assert post(client, "/api/auth/step-up/test/").status_code == 403


def test_step_up_rotates_the_session_key(signed_in, clock):
    client, _, secret = signed_in
    before = cookie(client)
    _step_up(client, secret, clock)
    after = cookie(client)
    assert before != after and before.split(".")[0] == after.split(".")[0]
    stale = new_client()
    stale.cookies[settings.SESSION_COOKIE_NAME] = before
    assert stale.get("/api/me/").status_code == 401


def test_step_up_is_rate_limited_per_session(signed_in):
    client, *_ = signed_in
    statuses = [
        post(client, "/api/auth/step-up/", {"purpose": "step_up.test", "code": "000000"}).status_code for _ in range(6)
    ]
    assert statuses[:5] == [400] * 5 and statuses[5] == 429


def test_only_served_unsafe_method_spends_a_step_up_proof(signed_in, clock):
    client, _, secret = signed_in
    _step_up(client, secret, clock)
    for method in ("GET", "HEAD", "OPTIONS", "PUT"):
        assert client.generic(method, "/api/auth/step-up/test/").status_code == 403
    assert post(client, "/api/auth/step-up/test/").json() == {"ok": True}

    assert post(client, "/api/auth/step-up/test/").status_code == 403


def test_failures_during_a_lock_do_not_extend_it(signed_in, clock):
    from accounts.models import LoginLock

    client, staff, _ = signed_in
    until = timezone.now() + timedelta(seconds=30)
    lock = LoginLock.objects.create(user=staff, network="127.0.0.0/24", locked_until=until, failures=5)
    for _ in range(3):
        post(client, "/api/auth/step-up/", {"purpose": "step_up.test", "code": "000000"})
    lock.refresh_from_db()
    assert lock.locked_until == until and lock.failures == 5
