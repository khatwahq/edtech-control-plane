"""Secrets never appear in logs or API responses (except the one response that must show them once)."""

import base64
import json
import logging
import re

import pytest
from django.conf import settings
from django.core import mail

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


def test_audit_redacts_secret_keys_and_rejects_unknown_actor_types(caplog):
    caplog.set_level(logging.INFO, logger="audit")
    event = record(
        "test.event",
        changes={
            "password": "p",
            "nested": {"totp_secret": "s", "recovery_codes": ["a"], "name": "kept"},
            "fingerprint": "f1",
            "session_key": "k",
        },
    )
    assert event["changes"] == {
        "password": "<redacted>",
        "nested": {"totp_secret": "<redacted>", "recovery_codes": "<redacted>", "name": "kept"},
        "fingerprint": "f1",
        "session_key": "<redacted>",
    }
    logged = json.loads(caplog.records[-1].getMessage().split(" ", 1)[1])
    # guard: not-a-secret: a test assertion on test values, not a runtime check
    assert logged["action"] == "test.event" and logged["changes"]["password"] == "<redacted>"
    with pytest.raises(ValueError):
        record("x", actor_type="robot")
