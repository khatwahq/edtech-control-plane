"""The token never leaves the request header: a sentinel token is set, every path runs (success, each failure, the
API, the command, the beat task), and the sentinel is then searched for in the logs, every table of the database (the
audit log included), every API response and every exception text. Release notes are not stored either."""

from __future__ import annotations

import logging

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from releases import github, tasks
from releases.models import ReleasePollState

from .conftest import SHA_A, release, sign_in

SENTINEL = "SENTINEL_not_a_real_token_5e1f0c"


def _database_text() -> str:
    dumped = []
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names(cursor):
            cursor.execute(f'SELECT * FROM "{table}"')  # noqa: S608 (table names come from the database itself)
            dumped.append(repr(cursor.fetchall()))
    return "\n".join(dumped)


@pytest.mark.django_db
def test_the_token_appears_nowhere_but_the_authorization_header(clock, fake_github, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv(github.TOKEN_ENV, SENTINEL)
    manager = sign_in(clock, "token.check@example.test", {"releases.manage": "all"})
    seen: list[str] = []

    def reset():
        ReleasePollState.objects.filter(pk=1).update(last_attempt_at=None)

    fake_github.serve({"v1.0.0": SHA_A}, [release("v1.0.0", body=f"notes {SENTINEL}")])
    for response in (
        manager.send("post", "/api/releases/poll/", {}),
        manager.get("/api/releases/"),
        manager.get("/api/releases/poll/"),
    ):
        seen.append(response.content.decode())
    failures = [
        lambda: fake_github.answer(401, f'{{"message": "bad credentials {SENTINEL}"}}'.encode()),
        lambda: fake_github.answer(500, SENTINEL.encode()),
        lambda: fake_github.answer(302, b"", {"Location": f"https://evil.example/?t={SENTINEL}"}),
        lambda: setattr(fake_github, "error", TimeoutError(f"timed out {SENTINEL}")),
    ]
    for setup in failures:
        setup()
        reset()
        seen.append(manager.send("post", "/api/releases/poll/", {}).content.decode())
        reset()
        with pytest.raises(CommandError) as caught:
            call_command("poll_releases")
        seen.append(str(caught.value))
        reset()
        tasks.poll_releases.delay()
        reset()
        with pytest.raises(github.FetchError) as fetched:
            github.fetch()
        seen.append(str(fetched.value) + repr(fetched.value))
    for bad in (f"{SENTINEL}\nX-Injected: 1", f"{SENTINEL} trailing"):  # unusable tokens: refused, never echoed
        monkeypatch.setenv(github.TOKEN_ENV, bad)
        reset()
        seen.append(manager.send("post", "/api/releases/poll/", {}).content.decode())
        reset()
        with pytest.raises(CommandError) as caught:
            call_command("poll_releases")
        seen.append(str(caught.value))
    monkeypatch.setenv(github.TOKEN_ENV, SENTINEL)
    sent = [r["headers"].get("Authorization") for r in fake_github.requests]
    assert sent and all(header == f"Bearer {SENTINEL}" for header in sent)  # the token was in use throughout
    assert {r["host"] for r in fake_github.requests} == {"api.github.com"}
    assert SENTINEL not in caplog.text
    assert all(SENTINEL not in text for text in seen), [t for t in seen if SENTINEL in t]
    stored = _database_text()
    assert "v1.0.0" in stored  # the dump does read the tables
    assert SENTINEL not in stored and "release notes" not in stored and "notes " + SENTINEL not in stored
