"""Secrets never appear in logs or API responses (except the one response that must show them once)."""

import base64
import json
import logging
import re

import pytest
from django.conf import settings
from django.core import mail

from accounts.models import UserSession
from audit.models import AuditEvent
from audit.services import record

from .conftest import PASSWORD, code, cookie, make_user, new_client, post

pytestmark = pytest.mark.django_db


def test_a_full_journey_leaks_no_secret_into_logs_or_other_responses(caplog, clock):
    caplog.set_level(logging.DEBUG)
    staff, _ = make_user("journey@example.test", with_totp=False)
    responses = []

    def call(client, path, data=None):
        response = post(client, path, data)
        responses.append((path, response.content.decode()))
        return response

    client = new_client()
    call(client, "/api/auth/login/", {"email": staff.email, "password": PASSWORD})
    pending_cookie = cookie(client)
    uri = call(client, "/api/auth/totp/enrol/").json()["otpauth_uri"]
    b32 = re.search(r"secret=([A-Z2-7]+)", uri).group(1)
    secret = base64.b32decode(b32 + "=" * (-len(b32) % 8))
    first_code = code(secret, clock)
    codes = call(client, "/api/auth/totp/enrol/confirm/", {"code": first_code}).json()["recovery_codes"]
    full_cookie = cookie(client)
    clock.tick()
    step_code = code(secret, clock)
    call(client, "/api/auth/step-up/", {"purpose": "step_up.test", "code": step_code})
    call(client, "/api/auth/step-up/test/")
    responses.append(("/api/me/", client.get("/api/me/").content.decode()))
    responses.append(("/api/auth/sessions/", client.get("/api/auth/sessions/").content.decode()))
    call(client, "/api/auth/logout/")
    call(new_client(), "/api/auth/login/", {"email": staff.email, "password": "wrong-" + PASSWORD})
    call(new_client(), "/api/auth/password-reset/", {"email": staff.email})
    reset_token = mail.outbox[-1].body.split("#token=")[1].split()[0]

    secrets_ = {
        "password": PASSWORD,
        "totp secret (base32)": b32,
        "totp code": first_code,
        "step-up code": step_code,
        "session cookie (pending)": pending_cookie.split(".")[1],
        "session cookie (full)": full_cookie.split(".")[1],
        "reset token": reset_token.split(".")[1],
        **{f"recovery code {i}": c for i, c in enumerate(codes)},
        **{f"recovery code {i} (raw)": c.replace("-", "") for i, c in enumerate(codes)},
    }
    logs = caplog.text
    for name, value in secrets_.items():
        assert value not in logs, f"{name} is in the logs"
    for path, body in responses:
        for name, value in secrets_.items():
            allowed = (path == "/api/auth/totp/enrol/" and "totp secret" in name) or (
                path == "/api/auth/totp/enrol/confirm/" and name.startswith("recovery code")
            )
            if not allowed:
                assert value not in body, f"{name} is in the response of {path}"
    assert settings.SESSION_COOKIE_NAME not in logs
    # The audit table (PR 4): the journey's events are there, and none holds a secret, a cookie or a session id.
    rows = list(AuditEvent.objects.order_by("seq").values())
    assert {"auth.mfa_enrolled", "auth.step_up"} <= {row["action"] for row in rows}
    stored = json.dumps(rows, default=str)
    for name, value in secrets_.items():
        assert value not in stored, f"{name} is in the audit log"
    sessions = [str(pk) for pk in UserSession.objects.values_list("pk", flat=True)]
    assert sessions and not any(pk in stored for pk in sessions)


def test_audit_refuses_secret_fields_unknown_actions_and_unknown_actors():
    # PR 4: a secret-named or undeclared detail field is refused (not redacted), so nothing is written at all.
    for field in ("password", "token", "secret", "code", "session_key", "recovery_codes"):
        with pytest.raises(ValueError):
            record("auth.step_up", details={field: "x"})
    with pytest.raises(KeyError):
        record("test.event")
    with pytest.raises(ValueError):
        record("auth.step_up", actor="robot")
