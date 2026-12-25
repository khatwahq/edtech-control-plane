"""cloudflare.api against a fake HTTPS connection: the host, the header, the fixed error codes, and no delete."""

from __future__ import annotations

import http.client
import json
import logging
from pathlib import Path

import pytest

from cloudflare import api
from core.security import constant_time_equals

TOKEN = "cfut_" + "t" * 40
ZONE = "a" * 32


class Connection:
    log: list = []
    replies: list = []

    def __init__(self, host, port, **kwargs):
        assert (host, port) == ("api.cloudflare.com", 443) and kwargs["context"].check_hostname

    def request(self, method, path, body=None, headers=None):
        self.log.append((method, path, json.loads(body) if body else None, headers))

    def getresponse(self):
        status, data = self.replies.pop(0)

        class Response:
            def read(self, limit):
                return data if isinstance(data, bytes) else json.dumps(data).encode()

        response = Response()
        response.status = status
        return response

    def close(self):
        pass


@pytest.fixture
def client(monkeypatch):
    Connection.log, Connection.replies = [], []
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    return api.Cloudflare()


def ok(result):
    return 200, {"success": True, "result": result, "errors": []}


def test_requests_and_the_header(client):
    zone = {"id": ZONE, "name": "example.test", "status": "pending", "name_servers": ["a.example.test"]}
    Connection.replies = [ok([zone]), ok(zone), ok({"id": ZONE}), ok({}), ok({})]
    assert client.find_zone("example.test", "b" * 32)["id"] == ZONE
    client.create_zone("example.test", "b" * 32)
    client.create_record(ZONE, {"type": "A"})
    client.update_record(ZONE, ZONE, {"proxied": True})
    client.set_ssl_strict(ZONE)
    assert [(m, p) for m, p, _, _ in Connection.log] == [
        ("GET", "/client/v4/zones?name=example.test&account.id=" + "b" * 32),
        ("POST", "/client/v4/zones"),
        ("POST", f"/client/v4/zones/{ZONE}/dns_records"),
        ("PATCH", f"/client/v4/zones/{ZONE}/dns_records/{ZONE}"),
        ("PATCH", f"/client/v4/zones/{ZONE}/settings/ssl"),
    ]
    assert list(Connection.log[-1][2].items()) == [("value", "strict")]
    assert constant_time_equals(Connection.log[0][3]["Authorization"], f"Bearer {TOKEN}")
    assert TOKEN not in repr(client)


def test_no_ruleset_yet_is_none(client):
    Connection.replies = [(404, {"success": False, "errors": []})]
    assert client.cache_ruleset(ZONE) is None


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (403, {"success": False, "errors": [{"code": 9109, "message": TOKEN}]}, "unauthorized"),
        (400, {"success": False, "errors": [{"code": 1061, "message": TOKEN}]}, "rejected"),
        (429, {}, "rate_limited"),
        (302, b"", "bad_response"),
        (200, b"not json", "bad_response"),
        (200, {"success": False}, "bad_response"),
    ],
)
def test_errors_are_fixed_codes_without_the_body(client, caplog, status, body, code):
    caplog.set_level(logging.DEBUG)
    Connection.replies = [(status, body)]
    with pytest.raises(api.ApiError) as raised:
        client.get_zone(ZONE)
    assert constant_time_equals(raised.value.code, code)
    assert TOKEN not in str(raised.value) + caplog.text + str(raised.value.numbers)


@pytest.mark.parametrize("token", ["", "short", "x" * 40 + "\nInjected: 1"])
def test_an_unusable_token_is_not_configured_and_never_sent(monkeypatch, token):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", token)
    with pytest.raises(api.ApiError) as raised:
        api.Cloudflare()
    assert constant_time_equals(raised.value.code, "not_configured")


def test_an_id_from_the_database_is_checked_before_it_reaches_a_path(client):
    with pytest.raises(api.ApiError):
        client.get_zone("../../accounts")
    assert Connection.log == []


REFUSED = (401, {"success": False, "errors": [{"code": 1000, "message": TOKEN}]})


def test_a_users_token_and_an_accounts_token_are_verified_with_reads(client):
    Connection.replies = [ok({"id": ZONE, "status": "active"}), REFUSED, ok({"status": "expired"})]
    assert client.verify_token("b" * 32) == "active"  # guard: not-a-secret: a status word, not the token
    assert client.verify_token("b" * 32) == "expired"  # guard: not-a-secret: a status word, not the token
    assert [(m, p) for m, p, _, _ in Connection.log] == [
        ("GET", "/client/v4/user/tokens/verify"),
        ("GET", "/client/v4/user/tokens/verify"),
        ("GET", f"/client/v4/accounts/{'b' * 32}/tokens/verify"),
    ]


@pytest.mark.parametrize(("account", "replies"), [("b" * 32, [REFUSED, REFUSED]), ("../../zones", [REFUSED])])
def test_a_token_nobody_accepts_is_a_fixed_code(client, account, replies):
    Connection.replies = list(replies)
    with pytest.raises(api.ApiError) as raised:
        client.verify_token(account)
    assert constant_time_equals(raised.value.code, "unauthorized")
    assert Connection.replies == [] and TOKEN not in str(raised.value)


def test_a_busy_cloudflare_is_not_asked_twice(client):
    Connection.replies = [(429, {})]
    with pytest.raises(api.ApiError) as raised:
        client.verify_token("b" * 32)
    assert constant_time_equals(raised.value.code, "rate_limited")


def test_the_connection_tests_reads(client):
    Connection.replies = [ok([]), ok([{"id": ZONE}]), ok([{"content": "192.0.2.1"}])]
    assert client.any_zone("b" * 32) is None
    assert client.any_zone("b" * 32) == ZONE
    assert client.read_dns(ZONE) is None
    assert {m for m, _, _, _ in Connection.log} == {"GET"}


def test_the_client_cannot_delete():
    source = Path(api.__file__).read_text(encoding="utf-8")
    assert '"DELETE"' not in source and not [n for n in dir(api.Cloudflare) if "delete" in n.lower()]


def test_an_answer_nested_too_deeply_is_a_bad_response(client):
    Connection.replies = [(200, b"[" * 200_000)]
    with pytest.raises(api.ApiError) as caught:
        client.get_zone(ZONE)
    assert caught.value.code == "bad_response"  # guard: not-a-secret: a fixed error code
