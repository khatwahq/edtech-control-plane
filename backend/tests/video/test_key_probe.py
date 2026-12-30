"""``manage.py vstream_key_probe``: what one library's credential looks like, without its value."""

from __future__ import annotations

import http.client
import io
import json
import uuid

import pytest
from django.core.management import CommandError, call_command

from remote import vstream
from remote.management.commands.vstream_key_probe import shape

from .conftest import link, make_client
from .test_library_jobs import Connection

pytestmark = pytest.mark.django_db
ACCOUNT = "account-" + "x" * 24  # made up
KEY = "vsk_" + "live_" + "Q7" * 16  # made up
CODE = "vswp_" + "R8" * 12
SECRET, HOOK = "S9" * 24, "whsec_" + "T5" * 16
TEST, OTHER = uuid.uuid4(), uuid.uuid4()
SITE = "https://test.example.test"
ROW = {"uuid": str(TEST), "name": "test", "require_signed_urls": True}
CREDENTIALS = {"data": {"signing_key_id": "K1" * 8, "signing_secret": SECRET, "webhook_secret": HOOK}}
GIVEN = {
    "api_key": KEY, "scopes": ["videos:read", "videos:write"], "library_access_mode": "selected", "expires_at": None,
    "libraries": [{"uuid": str(TEST), "signing_secret": SECRET, "scopes": SECRET}],
}  # fmt: skip


@pytest.fixture(autouse=True)
def service(monkeypatch):
    monkeypatch.setenv("VSTREAM_ADMIN_KEY", ACCOUNT)
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    seen = []

    def request(self, method, path, body=None, headers=None):
        seen.append((method, path, headers.get("Authorization"), json.loads(body) if body else None))

    monkeypatch.setattr(Connection, "request", request)
    Connection.calls, Connection.answers, Connection.refuse = [], [], False
    return seen


def probe(*answers, **options) -> str:
    Connection.answers, out = list(answers), io.StringIO()
    options = {"library": str(TEST), "other": str(OTHER), "site": SITE, "make_one_key": True, **options}
    try:
        call_command("vstream_key_probe", stdout=out, **options)
    finally:
        said = out.getvalue()
        for secret in (ACCOUNT, KEY, CODE, SECRET, HOOK, KEY[:-4], "K1K1"):
            assert secret not in said
    assert Connection.answers == []
    return said


def ok(body, status=200):
    return status, body


GOOD = (ok({"data": ROW}), ok(CREDENTIALS), ok({"connect_code": CODE, "expires_in": 300}, 201), ok(GIVEN))


def test_it_shows_names_lengths_and_scopes_and_proves_the_key_is_of_one_library(service):
    said = probe(*GOOD, ok({}), ok({}, 403), ok({"data": ROW}))
    for line in (
        f"data.webhook_secret: text of {len(HOOK)} characters", f"api_key: text of {len(KEY)} characters",
        'scopes[]: "videos:read"', 'library_access_mode: "selected"', "expires_at: none",
        f"libraries[].scopes: text of {len(SECRET)} characters", "this library: reached",
        "the other library: not reached, right", "the library's settings: unchanged",
    ):  # fmt: skip
        assert line in said, said
    assert f"DELETE BY HAND: this made one key in the test library; its last 4 characters are {KEY[-4:]}." in said
    account, own = f"Bearer {ACCOUNT}", f"Bearer {KEY}"
    # guard: not-a-secret: made-up values
    assert [auth for _, _, auth, _ in service] == [account, account, account, None, own, own, account]
    asked = service[2][3]
    assert (asked["library_uuids"], asked["library_access_mode"], asked["auto_add_domain"]) == (
        [str(TEST)], "selected", False,
    )  # fmt: skip


def test_without_the_yes_no_key_is_made(service):
    said = probe(*GOOD[:2], make_one_key=False)
    assert "no key was made" in said and "DELETE" not in said and {method for method, *_ in service} == {"GET"}


def test_a_key_that_reaches_another_library_or_changed_settings_is_said():
    said = probe(*GOOD, ok({}), ok({}), ok({"data": {**ROW, "require_signed_urls": False}}))
    assert "REACHED: it is no key of one library" in said and "CHANGED by the exchange" in said


@pytest.mark.parametrize(
    ("answers", "word", "dangling"),
    [
        ((ok({}, 401),), "unauthorized", ""),
        ((*GOOD[:2], ok({}, 403)), "unauthorized", ""),
        ((*GOOD[:2], ok({"connect_code": "short"}, 201)), "0 codes", ""),
        ((*GOOD[:3], TimeoutError()), "network", "LOOK IN THE DASHBOARD"),
        ((*GOOD[:3], ok({"token": "other"})), "", "LOOK IN THE DASHBOARD"),
        ((*GOOD, TimeoutError()), "network", "DELETE BY HAND"),
    ],
)
def test_a_stop_says_why_and_whether_a_key_may_be_left(answers, word, dangling, capsys):
    out = io.StringIO()
    Connection.answers = [*answers, *([ok({"data": ROW})] if not word else [])]
    try:
        call_command("vstream_key_probe", library=str(TEST), site=SITE, make_one_key=True, stdout=out)
    except CommandError as exc:
        assert word and word in str(exc)
    else:
        assert not word
    left = [text for text in ("LOOK IN THE DASHBOARD", "DELETE BY HAND") if text in out.getvalue()]
    assert left == ([dangling] if dangling else [])
    assert KEY not in out.getvalue() + str(capsys.readouterr())


def test_a_clients_library_and_a_bad_address_are_refused_before_any_call(manager, clock, service):
    link(manager, clock, make_client(), TEST)
    with pytest.raises(CommandError, match="is a client's"):
        probe()
    for bad in ({"library": "x"}, {"site": "http://a.test"}, {"site": SITE + "/path"}, {"library": str(OTHER)}):
        with pytest.raises(CommandError):
            probe(**bad)
    assert service == []


@pytest.mark.parametrize(
    "name", [KEY, ACCOUNT, SECRET, HOOK, KEY[:20], "abc", "A" * 64, "key_" + SECRET, "keyx", "KEY1"]
)
def test_a_secret_used_as_a_name_is_not_shown(name):
    told = "\n".join(shape({name: "x", "data": {name: [{name: 1}]}}))
    assert name not in told and f"<a name of {len(name)} characters>" in told


def test_names_made_of_known_words_are_shown():
    for name in ("api_key", "signingSecret", "library_uuids", "webhook_secret", "expires_at", "APIKey", "scopes"):
        assert shape({name: None}) == [f"{name}: none"]


def test_a_very_deep_answer_is_cut_and_an_echoed_account_key_is_no_new_one(service, monkeypatch):
    deep: dict = {}
    for _ in range(500):
        deep = {"data": deep}
    assert shape(deep)[-1].endswith("deeper than is shown")
    own = "vsk_" + "acct_" + "Z3" * 16  # made up
    monkeypatch.setenv("VSTREAM_ADMIN_KEY", own)
    said = probe(*GOOD[:3], ok({"api_key": own}), ok({"data": ROW}))
    assert "THE ACCOUNT'S OWN KEY IS IN THE ANSWER" in said and own[-4:] not in said and "LOOK IN THE DASHBOARD" in said


def test_a_long_or_mixed_text_is_never_shown_even_under_a_harmless_name():
    for text in (SECRET, KEY, "A" * 8, "abc123", "x" * 21, "videos:read extra"):
        assert shape({"scopes": [text], "scope": text})[-1] == f"scope: text of {len(text)} characters"
    # guard: not-a-secret: made-up texts, and what is said of them
    assert shape({SECRET + "-": 1}) == [f"<a name of {len(SECRET) + 1} characters>: number"]


def test_an_answer_that_is_no_object_is_refused():
    Connection.answers = [ok([1])]
    with pytest.raises(vstream.ServiceError):
        vstream.signing_credentials(TEST)
