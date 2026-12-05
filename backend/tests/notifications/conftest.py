"""Fakes for the alerts tests. Telegram is replaced at the HTTP boundary (``http.client.HTTPSConnection``, the one
client ``notifications.telegram`` uses) and email by Django's locmem backend (test settings): no test reaches a
network. The bot token is a sentinel built here (all ones as the bot id), and the chat id is fake."""

from __future__ import annotations

import json

import pytest

from notifications import telegram
from tests.accounts.conftest import clock  # noqa: F401  (a fixture, re-exported)
from tests.rbac.conftest import owner, sign_in  # noqa: F401  (owner: a fixture, re-exported)

# guard: not-a-secret: a fake, well-formed token built for these tests; the tests look for it where it must not be
FAKE_TOKEN = "1" * 9 + ":" + "sentinel-bot-token-" + "q" * 16
FAKE_CHAT = "-100123"


class Response:
    def __init__(self, status: int, body: bytes):
        self.status, self._body = status, body

    def read(self, amount: int = -1) -> bytes:
        return self._body if amount < 0 else self._body[:amount]


OK = (200, json.dumps({"ok": True, "result": {"message_id": 1}}).encode())


class FakeTelegram:
    """Records every request; answers with the queued answers in order (the last one repeats), or raises ``error``."""

    def __init__(self):
        self.requests: list[dict] = []
        self.answers: list[tuple[int, bytes]] = [OK]
        self.error: Exception | None = None

    def answer(self, *answers: tuple[int, bytes]) -> None:
        self.answers = list(answers)

    def down(self, error: Exception | None = None) -> None:
        self.error = error or OSError("connection refused")

    def up(self) -> None:
        self.error, self.answers = None, [OK]

    @property
    def texts(self) -> list[str]:
        return [json.loads(r["body"])["text"] for r in self.requests]

    def connection_class(self):
        fake = self

        class Connection:
            def __init__(self, host, port=None, timeout=None, context=None):
                self.host, self.port, self.timeout, self.context = host, port, timeout, context

            def request(self, method, path, body=None, headers=None):
                fake.requests.append(
                    {
                        "host": self.host,
                        "port": self.port,
                        "timeout": self.timeout,
                        "context": self.context,
                        "method": method,
                        "path": path,
                        "body": body,
                        "headers": dict(headers or {}),
                    }
                )
                if fake.error is not None:
                    raise fake.error

            def getresponse(self):
                status, body = fake.answers[0] if len(fake.answers) == 1 else fake.answers.pop(0)
                return Response(status, body)

            def close(self):
                pass

        return Connection


@pytest.fixture(autouse=True)
def fake_telegram(monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setattr(telegram.http.client, "HTTPSConnection", fake.connection_class())
    monkeypatch.setenv(telegram.TOKEN_ENV, FAKE_TOKEN)
    monkeypatch.setenv(telegram.CHAT_ENV, FAKE_CHAT)
    return fake
