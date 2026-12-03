"""Account recovery during a lock on any network."""

from datetime import timedelta
from io import StringIO

import pytest
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.utils import timezone

from accounts import services
from accounts.models import AccountLink, LoginLock, StaffUser

from .conftest import PASSWORD, code, login, make_user, new_client, post
from .test_recovery import _enrol, _link_from_mail, _owner_client, _token

pytestmark = pytest.mark.django_db

ATTACKER_IP = "203.0.113.66"


def _lock_from_outside(user: StaffUser) -> None:
    """A third party sends wrong passwords from their own address until the account is locked."""
    cache.clear()  # fresh rate-limit windows: the lock, not the throttle, is what is under test
    for _ in range(5):
        response = post(
            new_client(), "/api/auth/login/", {"email": user.email, "password": "wrong-guess"}, REMOTE_ADDR=ATTACKER_IP
        )
        assert response.json()["code"] == "invalid_credentials"
    user.refresh_from_db()
    assert LoginLock.objects.get(user=user).locked_until > timezone.now()
    cache.clear()


def _assert_unlocked(user: StaffUser) -> None:
    user.refresh_from_db()
    assert not LoginLock.objects.filter(user=user).exists()


def _sign_in_again(user: StaffUser, secret: bytes, clock) -> None:
    client = new_client()
    login(client, user, secret, clock)
    assert client.get("/api/me/").status_code == 200


def _redeem_enrolment_link_and_enrol(user: StaffUser, token: str, clock) -> bytes:
    client = new_client()
    ok = post(client, "/api/auth/enrolment-link/", {"token": token, "email": user.email, "password": PASSWORD})
    assert ok.status_code == 200, ok.content
    assert ok.json() == {"next": "enrolment"}
    _assert_unlocked(user)  # a successful redemption lifts the lock
    secret, _codes = _enrol(client, clock)
    assert client.get("/api/me/").status_code == 200
    return secret


def test_recover_owner_gets_a_locked_owner_back_in_even_if_the_lock_is_renewed(clock):
    owner, _ = make_user("owner@example.test", owner=True)
    _lock_from_outside(owner)

    out = StringIO()
    call_command("recover_owner", "--email", owner.email, stdout=out)
    _assert_unlocked(owner)  # the host command clears the lock
    token = _token(next(line for line in out.getvalue().split() if "#token=" in line))

    _lock_from_outside(owner)  # the third party locks the account again before the Owner opens the link
    secret = _redeem_enrolment_link_and_enrol(owner, token, clock)
    _sign_in_again(owner, secret, clock)


def test_owner_totp_reset_gets_a_locked_user_back_in_even_if_the_lock_is_renewed(clock):
    target, _ = make_user("target@example.test")
    owner_client, _owner, owner_secret = _owner_client(clock)
    _lock_from_outside(target)

    post(owner_client, "/api/auth/step-up/", {"purpose": "users.reset_totp", "code": code(owner_secret, clock)})
    clock.tick()
    mail.outbox.clear()
    response = post(owner_client, f"/api/users/{target.pk}/reset-totp/", {"reason": "verified on a video call"})
    assert response.status_code == 204
    _assert_unlocked(target)  # the Owner's TOTP reset clears the lock
    token = _token(_link_from_mail(0))

    _lock_from_outside(target)
    secret = _redeem_enrolment_link_and_enrol(target, token, clock)
    _sign_in_again(target, secret, clock)


def test_a_valid_reset_link_redeems_while_locked_and_clears_the_lock(user, clock):
    staff, secret = user
    _lock_from_outside(staff)
    mail.outbox.clear()
    assert post(new_client(), "/api/auth/password-reset/", {"email": staff.email}).status_code == 202
    token = _token(_link_from_mail())
    new_password = "a-brand-new-passphrase-after-lock"
    body = {"token": token, "new_password": new_password, "code": code(secret, clock)}
    assert post(new_client(), "/api/auth/password-reset/confirm/", body).status_code == 204
    clock.tick()
    _assert_unlocked(staff)
    old = post(new_client(), "/api/auth/login/", {"email": staff.email, "password": PASSWORD})
    assert old.json()["code"] == "invalid_credentials"  # the old password no longer works
    client = new_client()
    login(client, staff, secret, clock, password=new_password)
    assert client.get("/api/me/").status_code == 200


# --- the lock still applies to everything else (regression guards: these also pass on the code before the fix) ----


def test_invalid_expired_or_used_links_are_still_refused_during_a_lock_with_the_same_answer(user, clock):
    staff, secret = user
    forged = {"token": "0" * 32 + ".forged", "new_password": "p" * 16, "code": "000000"}
    baseline = post(new_client(), "/api/auth/password-reset/confirm/", forged)
    assert baseline.status_code == 400 and baseline.json()["code"] == "invalid_link"
    enrol_forged = {"token": "0" * 32 + ".forged", "email": staff.email, "password": PASSWORD}
    enrol_baseline = post(new_client(), "/api/auth/enrolment-link/", enrol_forged)
    assert enrol_baseline.status_code == 400 and enrol_baseline.json()["code"] == "invalid_link"

    expired = _token(services.create_link(staff, AccountLink.Purpose.PASSWORD_RESET))
    used = _token(services.create_link(staff, AccountLink.Purpose.PASSWORD_RESET))
    AccountLink.objects.filter(pk=expired.split(".")[0]).update(expires_at=timezone.now() - timedelta(seconds=1))
    AccountLink.objects.filter(pk=used.split(".")[0]).update(used_at=timezone.now())
    expired_enrol = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    AccountLink.objects.filter(pk=expired_enrol.split(".")[0]).update(expires_at=timezone.now())

    _lock_from_outside(staff)
    for token in (forged["token"], expired, used):
        refused = post(
            new_client(), "/api/auth/password-reset/confirm/", {**forged, "token": token, "code": code(secret, clock)}
        )
        assert (refused.status_code, refused.json()) == (400, baseline.json())
    for token in (enrol_forged["token"], expired_enrol):
        refused = post(new_client(), "/api/auth/enrolment-link/", {**enrol_forged, "token": token})
        assert (refused.status_code, refused.json()) == (400, enrol_baseline.json())
    staff.refresh_from_db()
    assert LoginLock.objects.get(user=staff).locked_until > timezone.now()  # nothing above lifted the lock


def test_password_login_is_still_refused_while_locked_even_with_the_right_password(user):
    staff, _ = user
    _lock_from_outside(staff)
    wrong = post(
        new_client(REMOTE_ADDR=ATTACKER_IP), "/api/auth/login/", {"email": staff.email, "password": "wrong-guess"}
    )
    right = post(new_client(REMOTE_ADDR=ATTACKER_IP), "/api/auth/login/", {"email": staff.email, "password": PASSWORD})
    unknown = post(
        new_client(REMOTE_ADDR=ATTACKER_IP), "/api/auth/login/", {"email": "nobody@example.test", "password": PASSWORD}
    )
    assert right.status_code == wrong.status_code == unknown.status_code == 400
    assert right.json() == wrong.json() == unknown.json()


def test_a_wrong_code_with_a_valid_link_during_a_lock_spends_the_link(user, clock):
    """During a lock, failures are not counted, so a link must not become an unlimited guessing oracle."""
    staff, secret = user
    reset = _token(services.create_link(staff, AccountLink.Purpose.PASSWORD_RESET))
    _lock_from_outside(staff)
    body = {"token": reset, "new_password": "a-brand-new-passphrase-after-lock", "code": "000000"}
    assert post(new_client(), "/api/auth/password-reset/confirm/", body).json()["code"] == "invalid_link"
    retry = post(new_client(), "/api/auth/password-reset/confirm/", {**body, "code": code(secret, clock)})
    assert retry.json()["code"] == "invalid_link"  # spent

    StaffUser.objects.filter(pk=staff.pk).update(totp_confirmed_at=None, enrolment_link_required=True)
    enrol = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    wrong = {"token": enrol, "email": staff.email, "password": "wrong-guess"}
    assert post(new_client(), "/api/auth/enrolment-link/", wrong).json()["code"] == "invalid_link"
    right = post(new_client(), "/api/auth/enrolment-link/", {**wrong, "password": PASSWORD})
    assert right.json()["code"] == "invalid_link"  # spent
    staff.refresh_from_db()
    assert LoginLock.objects.get(user=staff).locked_until > timezone.now()


@pytest.mark.parametrize("purpose", [AccountLink.Purpose.PASSWORD_RESET, AccountLink.Purpose.ENROLMENT])
def test_lock_spends_link_before_credential_check(user, purpose, monkeypatch):
    staff, _ = user
    token = _token(services.create_link(staff, purpose))
    _lock_from_outside(staff)
    checks = []

    def check(*args):
        checks.append(AccountLink.objects.get(pk=token.split(".")[0]).used_at)
        return False

    if purpose == AccountLink.Purpose.ENROLMENT:
        monkeypatch.setattr(services, "_verify_password", lambda *args: (check(*args), None))
        response = post(
            new_client(), "/api/auth/enrolment-link/", {"token": token, "email": staff.email, "password": PASSWORD}
        )
    else:
        monkeypatch.setattr(services, "verify_user_totp", check)
        response = post(
            new_client(),
            "/api/auth/password-reset/confirm/",
            {"token": token, "new_password": PASSWORD, "code": "000000"},
        )
    assert response.status_code == 400
    assert len(checks) == 1 and checks[0] is not None


def test_wrong_enrolment_email_counts_even_with_right_password(user):
    staff, _ = user
    token = _token(services.create_link(staff, AccountLink.Purpose.ENROLMENT))
    response = post(
        new_client(),
        "/api/auth/enrolment-link/",
        {"token": token, "email": "different@example.test", "password": PASSWORD},
    )
    assert response.status_code == 400
    lock = LoginLock.objects.get(user=staff)
    assert lock.failures == 1 and lock.network == "127.0.0.1/32"
    assert AccountLink.objects.get().used_at is None
