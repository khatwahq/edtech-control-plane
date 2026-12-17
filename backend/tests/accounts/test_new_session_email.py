from datetime import UTC

import pytest
from django.core import mail

from accounts.models import UserSession

from .conftest import PASSWORD, code, login, make_user, new_client, post
from .test_recovery import _enrol

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("first_enrolment", [False, True])
def test_new_session_email_only_after_commit(first_enrolment, clock, django_capture_on_commit_callbacks):
    user, secret = make_user(with_totp=not first_enrolment)
    agent = "browser" * 40
    client = new_client(REMOTE_ADDR="2001:db8:11:22::1")
    client.defaults["HTTP_USER_AGENT"] = agent
    assert post(client, "/api/auth/login/", {"email": user.email, "password": PASSWORD}).status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        if first_enrolment:
            _enrol(client, clock)
        else:
            response = post(client, "/api/auth/totp/verify/", {"code": code(secret, clock)})
            assert response.json() == {"next": "full"}
        assert all("New sign-in" not in msg.subject for msg in mail.outbox)
        # The worker may pick up the notice after the user moves to another network.
        assert client.get("/api/me/", REMOTE_ADDR="198.51.100.44").status_code == 200
    [message] = [msg for msg in mail.outbox if "New sign-in" in msg.subject]
    assert message.to == [user.email]
    stamp = UserSession.objects.get().mfa_at.astimezone(UTC).isoformat()
    assert message.body == f"Time (UTC): {stamp}\nNetwork: 2001:db8:11:22::/64\nUser agent: {agent[:200]}"


@pytest.mark.parametrize(
    "target", ["django.core.mail.EmailMultiAlternatives.send", "accounts.tasks.send_new_session_email.delay"]
)
def test_notification_outage_still_allows_full_login(
    target, user, clock, monkeypatch, django_capture_on_commit_callbacks, caplog
):
    def unavailable(*args, **kwargs):
        raise RuntimeError("private transport detail")

    monkeypatch.setattr(target, unavailable)
    with django_capture_on_commit_callbacks(execute=True):
        response = login(new_client(), *user, clock)
    assert response.json() == {"next": "full"}
    assert "private transport detail" not in caplog.text
