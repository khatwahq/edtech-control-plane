"""Fakes for the releases tests. GitHub is replaced at the HTTP boundary (``http.client.HTTPSConnection``, the one
client ``releases.github`` uses): no test reaches the network. Every value is fake: the repository is
``example-owner/example-repo`` and tokens are sentinels."""

from __future__ import annotations

import http.client
import json

import pytest

from releases import github
from tests.accounts.conftest import clock  # noqa: F401  (a fixture, re-exported)
from tests.rbac.conftest import owner, sign_in  # noqa: F401  (owner: a fixture, re-exported)

REPO = "example-owner/example-repo"
SHA_A = "a" * 40
SHA_B = "b" * 40


def sha(n: int) -> str:
    return f"{n:040x}"


def release(tag: str, *, prerelease: bool = False, draft: bool = False, repo: str = REPO, **extra) -> dict:
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "published_at": "2026-11-01T10:00:00Z",
        "html_url": f"https://github.com/{repo}/releases/tag/{tag}",
        "body": "<script>release notes are never stored</script>",
        **extra,
    }


class Response:
    def __init__(self, status: int, body: bytes, headers: dict | None = None):
        self.status, self._body, self._headers = status, body, headers or {}

    reads: list[int] = []  # every amount asked for, across responses

    def read(self, amount: int = -1) -> bytes:
        Response.reads.append(amount)
        return self._body if amount < 0 else self._body[:amount]

    def getheader(self, name: str, default=None):
        return self._headers.get(name, default)


class FakeGitHub:
    """Answers by path (without the query string) and records every connection and request."""

    def __init__(self):
        self.routes: dict[str, list] = {}  # path -> list of Response (one per page; the last repeats)
        self.requests: list[dict] = []
        self.error: Exception | None = None

    def serve(self, tags: dict[str, str], releases: list[dict]) -> None:
        self.routes[f"/repos/{REPO}/tags"] = [
            Response(200, json.dumps([{"name": t, "commit": {"sha": s}} for t, s in tags.items()]).encode())
        ]
        self.routes[f"/repos/{REPO}/releases"] = [Response(200, json.dumps(releases).encode())]

    def answer(self, status: int, body: bytes = b"[]", headers: dict | None = None) -> None:
        for path in (f"/repos/{REPO}/tags", f"/repos/{REPO}/releases"):
            self.routes[path] = [Response(status, body, headers)]

    def connection_class(self):
        fake = self

        class Connection:
            def __init__(self, host, port=None, timeout=None, context=None):
                self.host, self.port, self.timeout, self.context = host, port, timeout, context

            def request(self, method, path, body=None, headers=None):
                for name, value in (headers or {}).items():  # http.client's own header check, as the real one runs it
                    if http.client._is_illegal_header_value(str(value).encode("latin-1", "replace")):
                        raise ValueError(f"Invalid header value {value!r} for {name}")
                fake.requests.append(
                    {
                        "host": self.host,
                        "port": self.port,
                        "timeout": self.timeout,
                        "context": self.context,
                        "method": method,
                        "path": path,
                        "headers": dict(headers or {}),
                    }
                )
                if fake.error is not None:
                    raise fake.error
                self._path = path

            def getresponse(self):
                route, _, query = self._path.partition("?")
                pages = fake.routes.get(route)
                if not pages:
                    raise OSError("no fake route")  # behaves like a network failure
                page = int(dict(p.split("=") for p in query.split("&")).get("page", "1")) if query else 1
                return pages[min(page, len(pages)) - 1]

            def close(self):
                pass

        return Connection


@pytest.fixture(autouse=True)
def fake_github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(github.http.client, "HTTPSConnection", fake.connection_class())
    monkeypatch.setenv(github.REPO_ENV, REPO)
    monkeypatch.delenv(github.TOKEN_ENV, raising=False)
    return fake
