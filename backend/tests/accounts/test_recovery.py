"""TOTP enrolment, recovery codes, reset and enrolment links, the Owner TOTP reset, and the host commands."""

import base64
import re
from datetime import timedelta
from io import StringIO

import pytest
from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.utils import timezone

from accounts import services, totp
from accounts.models import AccountLink, RecoveryCode, StaffUser, UserSession
from audit.models import AuditEvent
from rbac import services as rbac
from vault import services as vault

from .conftest import PASSWORD, code, cookie, login, make_user, new_client, post

pytestmark = pytest.mark.django_db


def _secret_from(uri: str) -> bytes:
    encoded = re.search(r"secret=([A-Z2-7]+)", uri).group(1)
    return base64.b32decode(encoded + "=" * (-len(encoded) % 8))


def _enrol(client, clock) -> tuple[bytes, list[str]]:
    started = post(client, "/api/auth/totp/enrol/")
    assert started.status_code == 200, started.content
    secret = _secret_from(started.json()["otpauth_uri"])
    confirmed = post(client, "/api/auth/totp/enrol/confirm/", {"code": code(secret, clock)})
    assert confirmed.status_code == 200, confirmed.content
    clock.tick()
    return secret, confirmed.json()["recovery_codes"]


def _token(url: str) -> str:
    assert "#token=" in url  # in the fragment: never sent to a server
    return url.split("#token=", 1)[1]


def _link_from_mail(index: int = -1) -> str:
    return re.search(r"https?://\S+#token=\S+", mail.outbox[index].body).group(0)


# --- first sign-in: enrolment is mandatory ---------------------------------------------------------------------------


def test_first_sign_in_must_enrol_before_anything_else(clock):
    staff, _ = make_user("new@example.test", with_totp=False)
    client = new_client()
    # guard: not-a-secret: a test assertion on test values, not a runtime check
    assert post(client, "/api/auth/login/", {"email": staff.email, "password": PASSWORD}).json() == {
        "next": "enrolment"
    }
    assert client.get("/api/me/").status_code == 401
    assert post(client, "/api/auth/totp/verify/", {"code": "123456"}).status_code == 401  # wrong stage
    started = post(client, "/api/auth/totp/enrol/").json()
    assert started["otpauth_uri"].startswith("otpauth://totp/") and set(started["qr"][0]) <= {"0", "1"}
    secret = _secret_from(started["otpauth_uri"])
    assert post(client, "/api/auth/totp/enrol/confirm/", {"code": "000000"}).status_code == 400
    confirmed = post(client, "/api/auth/totp/enrol/confirm/", {"code": code(secret, clock)})
    codes = confirmed.json()["recovery_codes"]
    assert len(codes) == 10 and all(re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{5}-[0-9A-HJKMNP-TV-Z]{5}", c) for c in codes)
    assert client.get("/api/me/").status_code == 200
    staff.refresh_from_db()
    assert staff.has_totp and RecoveryCode.objects.filter(user=staff).count() == 10
    # never returned again: the enrolment endpoints refuse a full session
    assert post(client, "/api/auth/totp/enrol/").status_code in {401, 403}


def test_totp_secret_is_stored_encrypted_and_bound_to_its_row(clock):
    staff, _ = make_user("new@example.test", with_totp=False)
    client = new_client()
    post(client, "/api/auth/login/", {"email": staff.email, "password": PASSWORD})
    secret, _ = _enrol(client, clock)
    staff.refresh_from_db()
    assert secret not in bytes(staff.totp_ciphertext) and base64.b32encode(secret) not in bytes(staff.totp_ciphertext)
    value = vault.EncryptedValue(staff.totp_key_version, staff.totp_nonce, staff.totp_ciphertext, "")
    # guard: not-a-secret: a test assertion on test values, not a runtime check
    assert vault.decrypt(value, table="accounts_staffuser", row_id=str(staff.pk), field="totp_secret") == secret
    other, _ = make_user("other@example.test", with_totp=False)
    with pytest.raises(vault.DecryptionError):  # copied to another row: does not decrypt
        vault.decrypt(value, table="accounts_staffuser", row_id=str(other.pk), field="totp_secret")


# --- recovery codes ---------------------------------------------------------------------------------------------------


def _codes_for(staff, clock, secret):
    client = new_client()
    login(client, staff, secret, clock)
    post(client, "/api/auth/step-up/", {"purpose": "recovery_codes.regenerate", "code": code(secret, clock)})
    clock.tick()
    return client, post(client, "/api/auth/recovery-codes/").json()["recovery_codes"]


def _recovery_login(staff, recovery_code):
    client = new_client()
    post(client, "/api/auth/login/", {"email": staff.email, "password": PASSWORD})
    return client, post(client, "/api/auth/totp/verify/", {"recovery_code": recovery_code})


def test_regenerating_codes_needs_a_step_up(signed_in):
    client, *_ = signed_in
    response = post(client, "/api/auth/recovery-codes/")
    assert response.status_code == 403 and response.json()["purpose"] == "recovery_codes.regenerate"


def test_recovery_code_is_single_use_and_old_sets_stop_working(user, clock):
    staff, secret = user
    _, old_codes = _codes_for(staff, clock, secret)
    _, codes = _codes_for(staff, clock, secret)
    _, response = _recovery_login(staff, old_codes[0])  # superseded ("expired") set
    assert response.status_code == 400 and response.json()["code"] == "invalid_credentials"
    _, first = _recovery_login(staff, codes[0].lower().replace("-", " "))  # typed loosely: still accepted
    assert first.json() == {"next": "enrolment"}
    _, again = _recovery_login(staff, codes[0])  # reused
    assert again.status_code == 400


def test_recovery_code_login_suspends_dangerous_permissions_and_forces_enrolment(user, clock):
    staff, secret = user
    old_client, codes = _codes_for(staff, clock, secret)
    owner, _ = make_user("owner@example.test", owner=True)
    mail.outbox.clear()
    client, response = _recovery_login(staff, codes[3])
    assert response.json() == {"next": "enrolment"}
    staff.refresh_from_db()
    assert staff.dangerous_suspended_until - timezone.now() > timedelta(hours=23, minutes=59)
    assert {m.to[0] for m in mail.outbox} == {staff.email, owner.email}  # the user and the Owners are told
    assert client.get("/api/me/").status_code == 401  # nothing before the new enrolment
    assert old_client.get("/api/me/").status_code == 200  # other sessions end only once the new TOTP is enrolled

    new_secret, new_codes = _enrol(client, clock)
    assert old_client.get("/api/me/").status_code == 401
    assert client.get("/api/me/").json()["dangerous_suspended_until"] is not None
    assert not set(new_codes) & set(codes)
    _, unused_old = _recovery_login(staff, codes[4])  # the unused codes were replaced
    assert unused_old.status_code == 400
    # guard: not-a-secret: a test assertion on test values, not a runtime check
    assert new_secret != secret


# --- password reset link ---------------------------------------------------------------------------------------------


def test_reset_request_answers_the_same_for_known_and_unknown_emails(user, settings):
    settings.PUBLIC_BASE_URL = "https://panel.example.test"
    staff, _ = user
    known = post(new_client(), "/api/auth/password-reset/", {"email": staff.email})
    unknown = post(new_client(), "/api/auth/password-reset/", {"email": "nobody@example.test"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert known.status_code == 202 and len(mail.outbox) == 1 and mail.outbox[0].to == [staff.email]
    (message,) = mail.outbox
    url = _link_from_mail()
    assert message.subject == "[Control Plane] Reset your password"
    assert message.body == (
        "Open this link within 30 minutes to choose a new password. You will need your authenticator code.\n\n"
        f"{url}\n\nIf you did not ask for this, ignore this email."
    )
    ((html, mime),) = message.alternatives
    assert mime == "text/html" and "PASSWORD RESET" in html
    assert "Email address" in html and html.count(staff.email) == 1 and f'href="{url}"' in html


def test_reset_needs_the_link_and_a_totp_and_works_once(user, clock):
    staff, secret = user
    signed_in = new_client()
    login(signed_in, staff, secret, clock)
    post(new_client(), "/api/auth/password-reset/", {"email": staff.email})
    token = _token(_link_from_mail())
    new_password = "a-brand-new-passphrase-42"
    attempt = {"token": token, "new_password": new_password}
    assert post(new_client(), "/api/auth/password-reset/confirm/", {**attempt, "code": "000000"}).status_code == 400
    forged = {**attempt, "token": token[:-4] + "AAAA", "code": code(secret, clock)}
    assert post(new_client(), "/api/auth/password-reset/confirm/", forged).json()["code"] == "invalid_link"
    cache.clear()  # this test is about the link, not the 5/min limit (tested below)
    weak = {**attempt, "new_password": "short", "code": code(secret, clock)}
    assert post(new_client(), "/api/auth/password-reset/confirm/", weak).json()["fields"]["new_password"]
    clock.tick()
    ok = post(new_client(), "/api/auth/password-reset/confirm/", {**attempt, "code": code(secret, clock)})
    assert ok.status_code == 204
    assert signed_in.get("/api/me/").status_code == 401  # every session revoked
    clock.tick()
    reuse = post(new_client(), "/api/auth/password-reset/confirm/", {**attempt, "code": code(secret, clock)})
    assert reuse.json()["code"] == "invalid_link"
    staff.refresh_from_db()
    assert staff.check_password(new_password)


def test_a_reset_link_without_the_authenticator_learns_nothing_about_the_address(user, clock):
    staff, secret = user
    token = _token(services.create_link(staff, AccountLink.Purpose.PASSWORD_RESET))
    # The address itself as the new password: only the similarity rule, which reads the account, refuses it.
    guess = {"token": token, "new_password": staff.email, "code": "000000"}
    response = post(new_client(), "/api/auth/password-reset/confirm/", guess)
    assert response.status_code == 400
    assert "fields" not in response.json() or not response.json()["fields"], response.json()
    assert AccountLink.objects.get(user=staff).attempts == 1  # the wrong code used an attempt
    # With the authenticator code, the rule that reads the account answers.
    proven = {**guess, "code": code(secret, clock)}
    response = post(new_client(), "/api/auth/password-reset/confirm/", proven)
    assert response.json()["fields"]["new_password"]
    staff.refresh_from_db()
    assert staff.check_password(PASSWORD)


def test_expired_reset_link_is_refused(user, clock):
    staff, secret = user
    url = services.create_link(staff, AccountLink.Purpose.PASSWORD_RESET)
    AccountLink.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    body = {"token": _token(url), "new_password": "a-brand-new-passphrase-42", "code": code(secret, clock)}
    assert post(new_client(), "/api/auth/password-reset/confirm/", body).json()["code"] == "invalid_link"


def test_reset_and_link_endpoints_are_rate_limited(user):
    statuses = [
        post(new_client(), "/api/auth/password-reset/confirm/", {"token": "x.y", "new_password": "p" * 12}).status_code
        for _ in range(6)
    ]
    assert statuses[-1] == 429


# --- Owner TOTP reset and the enrolment link --------------------------------------------------------------------------


def _owner_client(clock):
    owner, owner_secret = make_user("owner@example.test", owner=True)
    client = new_client()
    login(client, owner, owner_secret, clock)
    return client, owner, owner_secret


def test_only_an_owner_with_a_step_up_resets_another_users_totp(user, clock):
    staff, secret = user
    not_owner = new_client()
    login(not_owner, staff, secret, clock)
    target, _ = make_user("target@example.test")
    reason = {"reason": "verified on a video call today"}
    assert post(not_owner, f"/api/users/{target.pk}/reset-totp/", reason).status_code == 403
    owner_client, owner, owner_secret = _owner_client(clock)
    needs = post(owner_client, f"/api/users/{target.pk}/reset-totp/", reason)
    assert needs.json()["purpose"] == "users.reset_totp"
    post(owner_client, "/api/auth/step-up/", {"purpose": "users.reset_totp", "code": code(owner_secret, clock)})
    clock.tick()
    assert post(owner_client, f"/api/users/{owner.pk}/reset-totp/", reason).status_code == 403  # not their own
    post(owner_client, "/api/auth/step-up/", {"purpose": "users.reset_totp", "code": code(owner_secret, clock)})
    clock.tick()
    assert post(owner_client, f"/api/users/{target.pk}/reset-totp/", {"reason": "short"}).status_code == 400


def test_totp_reset_then_enrolment_link(clock):
    target, target_secret = make_user("target@example.test")
    target_client = new_client()
    login(target_client, target, target_secret, clock)
    owner_client, _owner, owner_secret = _owner_client(clock)
    post(owner_client, "/api/auth/step-up/", {"purpose": "users.reset_totp", "code": code(owner_secret, clock)})
    clock.tick()
    mail.outbox.clear()
    response = post(owner_client, f"/api/users/{target.pk}/reset-totp/", {"reason": "verified on a video call"})
    assert response.status_code == 204
    target.refresh_from_db()
    assert not target.has_totp and target.enrolment_link_required
    assert target.dangerous_suspended_until - timezone.now() > timedelta(hours=47)
    assert target_client.get("/api/me/").status_code == 401  # sessions revoked
    assert RecoveryCode.objects.filter(user=target).count() == 0

    # the password alone no longer enrols anything
    refused = post(new_client(), "/api/auth/login/", {"email": target.email, "password": PASSWORD})
    assert refused.json()["code"] == "invalid_credentials"

    token = _token(_link_from_mail(0))
    assert mail.outbox[0].to == [target.email]
    wrong = post(
        new_client(),
        "/api/auth/enrolment-link/",
        {"token": token, "email": target.email, "password": "wrong-password-123"},
    )
    assert wrong.json()["code"] == "invalid_link"
    client = new_client()
    ok = post(client, "/api/auth/enrolment-link/", {"token": token, "email": target.email, "password": PASSWORD})
    assert ok.json() == {"next": "enrolment"}
    _enrol(client, clock)
    assert client.get("/api/me/").status_code == 200
    again = post(
        new_client(), "/api/auth/enrolment-link/", {"token": token, "email": target.email, "password": PASSWORD}
    )
    assert again.json()["code"] == "invalid_link"  # single use


# --- host commands ----------------------------------------------------------------------------------------------------


def test_create_owner_prompts_for_the_password_and_refuses_a_second_owner(monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "a-long-owner-passphrase-1")
    out = StringIO()
    call_command("create_owner", "--email", "First@Example.test", "--name", "First", stdout=out)
    owner = StaffUser.objects.get()
    assert rbac.holds_owner_role(owner) and owner.email == "first@example.test" and not owner.has_totp
    typed = "a-long-owner-passphrase-1"
    assert typed not in out.getvalue()
    credentials = {"email": owner.email, "password": typed}
    client = new_client()
    assert post(client, "/api/auth/login/", credentials).status_code == 400
    body = {**credentials, "token": _token(out.getvalue().splitlines()[-1])}
    assert post(client, "/api/auth/enrolment-link/", body).json() == {"next": "enrolment"}
    assert post(client, "/api/auth/enrolment-link/", body).status_code == 400
    with pytest.raises(CommandError, match="already exists"):
        call_command("create_owner", "--email", "second@example.test", "--name", "Second", stdout=StringIO())


def test_create_owner_refuses_a_weak_or_mistyped_password(monkeypatch):
    answers = iter(["a-long-owner-passphrase-1", "a-long-owner-passphrase-2"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    with pytest.raises(CommandError, match="differ"):
        call_command("create_owner", "--email", "o@example.test", "--name", "O", stdout=StringIO())
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "short")
    with pytest.raises(CommandError):
        call_command("create_owner", "--email", "o@example.test", "--name", "O", stdout=StringIO())
    assert StaffUser.objects.count() == 0


def test_recover_owner_refuses_when_another_owner_with_totp_exists(clock):
    lost, _ = make_user("lost@example.test", owner=True)
    make_user("other-owner@example.test", owner=True)
    with pytest.raises(CommandError, match="another active Owner"):
        call_command("recover_owner", "--email", lost.email, stdout=StringIO())
    staff, _ = make_user("staff2@example.test")
    with pytest.raises(CommandError, match="no active Owner"):
        call_command("recover_owner", "--email", staff.email, stdout=StringIO())


def test_recover_owner_does_exactly_what_the_docs_say(clock, caplog):
    lost, secret = make_user("lost@example.test", owner=True)
    lost.dangerous_suspended_until = timezone.now() + timedelta(hours=1)
    lost.save(update_fields=["dangerous_suspended_until"])
    old_session = new_client()
    login(old_session, lost, secret, clock)
    mail.outbox.clear()
    out = StringIO()
    with caplog.at_level("DEBUG"):
        call_command("recover_owner", "--email", lost.email, "--reset-password", stdout=out)
    printed = out.getvalue()
    links = re.findall(r"https?://\S+#token=\S+", printed)
    assert len(links) == 2
    lost.refresh_from_db()
    assert not lost.has_totp and lost.enrolment_link_required
    assert lost.dangerous_suspended_until - timezone.now() > timedelta(hours=47)
    assert old_session.get("/api/me/").status_code == 401
    [event] = AuditEvent.objects.filter(action="host.recover_owner")
    assert (event.actor_id, event.actor_label, event.target_id) == (None, "host", str(lost.pk))
    assert event.details["sign_in_reset"] is True
    for link in links:  # terminal only
        token = _token(link)
        assert token not in caplog.text and all(token not in m.body for m in mail.outbox)
    assert [m.to for m in mail.outbox] == [[lost.email]]

    # 4. the owner sets the password, then enrols
    password_token = _token(next(link for link in links if "reset-password" in link))
    enrol_token = _token(next(link for link in links if "/enrol#" in link))
    new_password = "the-recovered-owner-passphrase"
    assert (
        post(
            new_client(), "/api/auth/password-reset/confirm/", {"token": password_token, "new_password": new_password}
        ).status_code
        == 204
    )
    client = new_client()
    ok = post(
        client, "/api/auth/enrolment-link/", {"token": enrol_token, "email": lost.email, "password": new_password}
    )
    assert ok.json() == {"next": "enrolment"}
    _enrol(client, clock)
    assert client.get("/api/me/").status_code == 200


def test_owner_role_is_not_settable_through_me(signed_in):
    client, staff, _ = signed_in
    body = client.get("/api/me/").json()
    assert "is_owner" not in body and "is_system" not in body and body["roles"] == []
    owner_role = rbac.owner_role()
    for method in ("patch", "put", "post"):
        for payload in ({"is_owner": True}, {"roles": [str(owner_role.pk)]}, {"roles": [{"id": str(owner_role.pk)}]}):
            response = getattr(client, method)("/api/me/", payload, content_type="application/json")
            # PATCH is the preferences write (DS-1): it refuses a body with neither field; PUT and POST do not exist
            assert response.status_code == (400 if method == "patch" else 405)
    assert not rbac.holds_owner_role(staff)
    # a role next to a valid preference is refused whole: neither the role nor the language changes
    for payload in ({"roles": [str(owner_role.pk)], "language": "ar"}, {"is_owner": True, "language": "ar"}):
        response = client.patch("/api/me/", payload, content_type="application/json")
        assert response.status_code == 400
    staff.refresh_from_db()
    assert not rbac.holds_owner_role(staff) and staff.language == ""


def test_session_record_never_holds_the_plain_secret(signed_in):
    client, *_ = signed_in
    secret = cookie(client).split(".", 1)[1]
    session = UserSession.objects.get()
    assert secret not in session.session_key_hash and re.fullmatch(r"1\$[0-9a-f]{64}", session.session_key_hash)


def test_totp_helpers_refuse_malformed_codes():
    secret = totp.new_secret()
    for bad in ("", "12345", "1234567", "abcdef", None):
        assert totp.matching_step(secret, bad) is None
