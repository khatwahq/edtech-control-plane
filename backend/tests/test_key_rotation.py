import base64
import secrets

import pytest
from django.test import RequestFactory

from accounts import services, totp
from accounts.models import AccountLink, RecoveryCode, UserSession

from .accounts.conftest import make_user


@pytest.mark.django_db
def test_rotation_and_retirement_of_session_codes_link_and_seed(settings):
    staff, seed = make_user()
    request = RequestFactory().get("/")
    session = services.create_session(staff, request, UserSession.Stage.FULL)
    request.COOKIES[settings.SESSION_COOKIE_NAME] = request.new_session_cookie
    first, second, *_ = services.generate_recovery_codes(staff)
    purpose = AccountLink.Purpose.ENROLMENT
    token = services.create_link(staff, purpose).split("#token=")[1]
    assert session.session_key_hash.startswith("1$")
    settings.DATA_KEK_RETIRED = f"1:{settings.DATA_KEK}"
    settings.DATA_KEK = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    settings.DATA_KEK_ID = 2

    assert services.resolve_session(request).state == "ok"
    assert services.use_recovery_code(staff, first)
    assert services._valid_link(token, {purpose})
    step = totp.current_step()
    assert services.verify_user_totp(staff, totp.code_at(seed, step))
    new, _ = make_user("new@example.test")
    assert new.totp_key_version == 2
    current_session = services.create_session(new, RequestFactory().get("/"), UserSession.Stage.FULL)
    assert current_session.session_key_hash.startswith("2$")
    services.generate_recovery_codes(new)
    assert all(row.code_hmac.startswith("2$") for row in RecoveryCode.objects.filter(user=new))
    services.create_link(new, purpose)
    assert AccountLink.objects.get(user=new).token_hmac.startswith("2$")

    settings.DATA_KEK_RETIRED = ""
    assert services.resolve_session(request).state == "expired"
    assert not services.use_recovery_code(staff, second)
    assert not services._valid_link(token, {purpose})
    assert not services.verify_user_totp(staff, totp.code_at(seed, step + 1))


@pytest.mark.django_db
def test_pending_seed_can_be_confirmed_across_rotation(settings):
    from .accounts.test_recovery import _secret_from

    staff, _ = make_user(with_totp=False)
    request = RequestFactory().get("/")
    session = services.create_session(staff, request, UserSession.Stage.ENROLMENT)
    seed = _secret_from(services.start_enrolment(session)["otpauth_uri"])
    settings.DATA_KEK_RETIRED = f"1:{settings.DATA_KEK}"
    settings.DATA_KEK = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    settings.DATA_KEK_ID = 2
    assert services.confirm_enrolment(session, totp.code_at(seed, totp.current_step()), request)
    staff.refresh_from_db()
    assert staff.totp_key_version == 2
