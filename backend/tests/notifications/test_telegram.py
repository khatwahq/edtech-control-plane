"""notifications.telegram, the second network module: the fixed host, verified TLS, a short timeout, POST only, plain
text, no redirect followed, a capped and strict answer, fixed error codes, and the token only in the request path,
never in an error (Telegram is faked at the HTTP boundary)."""

from __future__ import annotations

import http.client
import json
import ssl

import pytest

from notifications import telegram

from .conftest import FAKE_CHAT, FAKE_TOKEN

CODES = {"network", "rate_limited", "unauthorized", "bad_request", "bad_response", "not_configured"}


def _error() -> str:
    with pytest.raises(telegram.SendError) as caught:
        telegram.send("hello")
    assert str(caught.value) in CODES  # the text is the code only
    assert FAKE_TOKEN not in repr(caught.value) and caught.value.__cause__ is None
    return caught.value.code


def test_one_post_to_the_fixed_host_over_verified_tls_with_a_short_timeout(fake_telegram):
    telegram.send("Server down: example")
    (request,) = fake_telegram.requests
    assert (request["host"], request["port"], request["method"]) == ("api.telegram.org", 443, "POST")
    assert request["timeout"] <= 10
    context = request["context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    # guard: not-a-secret: compares the request path to the fake token this test set (Telegram's API puts it there)
    assert request["path"] == f"/bot{FAKE_TOKEN}/sendMessage"
    body = json.loads(request["body"])
    assert body == {"chat_id": FAKE_CHAT, "text": "Server down: example", "disable_web_page_preview": True}
    assert "parse_mode" not in body  # plain text: nothing in a text is read as markup
    assert FAKE_TOKEN not in json.dumps(request["headers"]) + request["body"].decode()


def test_a_long_text_is_cut_to_telegrams_limit(fake_telegram):
    telegram.send("x" * 5000)
    assert len(json.loads(fake_telegram.requests[0]["body"])["text"]) == telegram.MAX_TEXT


@pytest.mark.parametrize(
    ("name", "value"),
    [
        (telegram.TOKEN_ENV, ""),
        (telegram.TOKEN_ENV, "not-a-token"),
        (telegram.TOKEN_ENV, FAKE_TOKEN + "\n"),
        (telegram.TOKEN_ENV, FAKE_TOKEN + "/../x"),
        (telegram.CHAT_ENV, ""),
        (telegram.CHAT_ENV, "12 34"),
        (telegram.CHAT_ENV, "-100\n1"),
    ],
)
def test_a_missing_or_malformed_setting_is_not_configured_and_nothing_is_sent(fake_telegram, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert not telegram.configured()
    assert _error() == "not_configured"
    assert fake_telegram.requests == []


def test_an_unset_setting_has_no_default(fake_telegram, monkeypatch):
    monkeypatch.delenv(telegram.TOKEN_ENV)
    assert _error() == "not_configured"
    monkeypatch.setenv(telegram.TOKEN_ENV, FAKE_TOKEN)
    monkeypatch.delenv(telegram.CHAT_ENV)
    assert _error() == "not_configured"
    assert fake_telegram.requests == []


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (429, "rate_limited"),
        (401, "unauthorized"),
        (403, "unauthorized"),
        (404, "unauthorized"),
        (400, "bad_request"),
        (500, "bad_response"),
        (502, "bad_response"),
        (301, "bad_response"),
        (302, "bad_response"),
        (307, "bad_response"),
    ],
)
def test_each_failure_is_a_fixed_code_and_a_redirect_is_never_followed(fake_telegram, status, code):
    fake_telegram.answer((status, b'{"ok": false, "description": "the token ' + FAKE_TOKEN.encode() + b' is wrong"}'))
    # guard: not-a-secret: an error code (rate_limited, unauthorized, ...), not a credential
    assert _error() == code
    assert len(fake_telegram.requests) == 1  # one attempt; retries belong to services.deliver


@pytest.mark.parametrize(
    "body",
    [b"not json", b'{"ok": false}', b"[]", b'{"ok": NaN}', b"\xff\xfe", b'{"ok": true}' + b" " * (64 * 1024)],
)
def test_an_answer_that_is_not_a_small_ok_object_is_a_bad_response(fake_telegram, body):
    fake_telegram.answer((200, body))
    assert _error() == "bad_response"


@pytest.mark.parametrize(
    "error",
    [
        OSError("connection refused"),
        TimeoutError("timed out"),
        ssl.SSLError("certificate verify failed"),
        http.client.RemoteDisconnected("closed"),
        ValueError(f"Invalid URL /bot{FAKE_TOKEN}/sendMessage"),
    ],
)
def test_a_network_failure_is_network_and_its_text_is_dropped(fake_telegram, error):
    fake_telegram.down(error)
    assert _error() == "network"
