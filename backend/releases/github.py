"""The ONLY network code of the project (an import-linter contract and a guard test keep it so): reads the platform's
releases and tags from the GitHub REST API. Record only: the caller stores what it finds, nothing trusts it.

- One fixed host, ``api.github.com``, over HTTPS on port 443 with certificate and host-name verification
  (``ssl.create_default_context``). Redirects are never followed: a 3xx is ``bad_response``.
- Short timeouts, at most ``MAX_BODY`` bytes per response, at most ``MAX_PAGES`` pages per list, strict JSON.
- One attempt per poll: no retry. A failure is an ``FetchError`` whose only content is a fixed code.
- The repository (``RELEASES_GITHUB_REPO``, ``owner/name``) and the optional read-only token
  (``RELEASES_GITHUB_TOKEN``) are read from the environment at call time. The token goes into the Authorization header
  of requests to this host and nowhere else: never stored, logged, audited, returned or put in an error.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import ssl
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)

HOST = "api.github.com"
PORT = 443
TIMEOUT_SECONDS = 10
MAX_BODY = 1024 * 1024  # bytes per page
PER_PAGE = 100
MAX_PAGES = 5
REPO_ENV = "RELEASES_GITHUB_REPO"
TOKEN_ENV = "RELEASES_GITHUB_TOKEN"  # noqa: S105 (the variable's name, not a token)
_REPO = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_TAG = re.compile(
    r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(-(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(\.(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?$"
)
_SHA = re.compile(r"^[0-9a-f]{40}$")
# GitHub tokens are ASCII letters, digits and underscores (ghp_..., github_pat_...). Anything else, a newline above all,
# is refused BEFORE it reaches http.client, whose header check would quote the whole value in its error. Every
# pattern here is applied with fullmatch: "$" alone would accept a trailing newline.
_TOKEN = re.compile(r"^[A-Za-z0-9_]{20,255}$")
MAX_TAG = 64

NETWORK, RATE_LIMITED, UNAUTHORIZED, BAD_RESPONSE, NOT_CONFIGURED = (
    "network",
    "rate_limited",
    "unauthorized",
    "bad_response",
    "not_configured",
)


class FetchError(Exception):
    """A failed fetch. Its text is the fixed code only."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Entry:
    tag: str
    commit_sha: str
    published_at: datetime | None
    prerelease: bool
    html_url: str


@dataclass(frozen=True)
class Fetched:
    entries: list[Entry]
    ignored: int  # releases skipped: drafts, a tag outside the pattern, no matching tag, a malformed field


def _repository() -> str:
    repo = os.environ.get(REPO_ENV, "").strip()
    if not _REPO.fullmatch(repo) or ".." in repo:
        raise FetchError(NOT_CONFIGURED)
    return repo


def _headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "control-plane-release-poller",
    }
    token = os.environ.get(TOKEN_ENV, "")
    if token:
        if not _TOKEN.fullmatch(token):
            raise FetchError(NOT_CONFIGURED)  # never echoed: the code says only that the setting is unusable
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _get(path: str) -> list:
    """One GET of ``path`` on the fixed host; a JSON list, or FetchError."""
    headers = _headers()
    connection = http.client.HTTPSConnection(HOST, PORT, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        body = response.read(MAX_BODY + 1)
        status = response.status
        remaining = response.getheader("X-RateLimit-Remaining")
    except (OSError, http.client.HTTPException, ValueError):  # ValueError's text may quote a header: dropped
        raise FetchError(NETWORK) from None
    finally:
        connection.close()
    if status in (403, 429) and (status == 429 or remaining == "0"):
        raise FetchError(RATE_LIMITED)
    if status in (401, 403):
        raise FetchError(UNAUTHORIZED)
    if status != 200 or len(body) > MAX_BODY:
        raise FetchError(BAD_RESPONSE)  # a redirect included: it is never followed
    try:
        data = json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError):
        raise FetchError(BAD_RESPONSE) from None
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise FetchError(BAD_RESPONSE)
    return data


def _pages(path: str) -> list[dict]:
    items: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        chunk = _get(f"{path}?per_page={PER_PAGE}&page={page}")
        items += chunk
        if len(chunk) < PER_PAGE:
            break
    return items


def _published(value) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("published_at")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def fetch() -> Fetched:
    """The releases with a strict-semver tag, each with the commit its tag points at now."""
    repo = _repository()
    _headers()  # an unusable token fails here, before any connection
    shas: dict[str, str] = {}
    for tag in _pages(f"/repos/{repo}/tags"):
        name, commit = tag.get("name"), tag.get("commit")
        sha = commit.get("sha") if isinstance(commit, dict) else None
        if isinstance(name, str) and isinstance(sha, str) and _SHA.fullmatch(sha):
            shas[name] = sha
    entries: dict[str, Entry] = {}
    ignored = 0
    url_prefix = f"https://github.com/{repo}/releases/tag/"
    for release in _pages(f"/repos/{repo}/releases"):
        tag, url = release.get("tag_name"), release.get("html_url")
        try:
            usable = (
                release.get("draft") is False
                and isinstance(tag, str)
                and len(tag) <= MAX_TAG
                and bool(_TAG.fullmatch(tag))
                and tag in shas
                and tag not in entries
                and isinstance(release.get("prerelease"), bool)
                and url == url_prefix + tag
            )
            published = _published(release.get("published_at")) if usable else None
        except ValueError:
            usable = False
        if not usable:
            ignored += 1
            continue
        entries[tag] = Entry(tag, shas[tag], published, release["prerelease"], url)
    return Fetched(sorted(entries.values(), key=lambda entry: entry.tag), ignored)


def repository() -> str:
    """The configured repository (``owner/name``), checked; ``FetchError(not_configured)`` otherwise. For the mirror
    (releases.mirror), which reads one release and its ``release.json`` from the same repository with the same token."""
    return _repository()


def request_headers() -> dict[str, str]:
    """The headers of a request to ``api.github.com``: the token, if set, in Authorization (checked first)."""
    return _headers()


MAX_SCRIPT = 1024 * 1024  # one server script (GAP 4); the files are a few KB to a few hundred KB
_SCRIPT_PATH = re.compile(r"scripts/server/[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def fetch_file(git_sha: str, path: str) -> bytes:
    """One file of the platform repository at commit ``git_sha`` (GAP 4: a server script listed in a verified
    release.json, docs/design/prepare-server.md §2), from the contents API with the raw media type, on the fixed host
    with the same read-only token. No redirect is followed, at most ``MAX_SCRIPT`` bytes. The caller checks the bytes
    against the signed sha256 before anything uses them; nothing here trusts them. ``FetchError`` with a fixed code."""
    repo = _repository()
    if not isinstance(git_sha, str) or not _SHA.fullmatch(git_sha):
        raise FetchError(BAD_RESPONSE)
    if not isinstance(path, str) or not _SCRIPT_PATH.fullmatch(path) or ".." in path:
        raise FetchError(BAD_RESPONSE)
    headers = {**_headers(), "Accept": "application/vnd.github.raw"}
    connection = http.client.HTTPSConnection(HOST, PORT, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
    try:
        connection.request("GET", f"/repos/{repo}/contents/{path}?ref={git_sha}", headers=headers)
        response = connection.getresponse()
        body = response.read(MAX_SCRIPT + 1)
        status = response.status
        remaining = response.getheader("X-RateLimit-Remaining")
    except (OSError, http.client.HTTPException, ValueError):
        raise FetchError(NETWORK) from None
    finally:
        connection.close()
    if status in (403, 429) and (status == 429 or remaining == "0"):
        raise FetchError(RATE_LIMITED)
    if status in (401, 403):
        raise FetchError(UNAUTHORIZED)
    if status != 200 or len(body) > MAX_SCRIPT:
        raise FetchError(BAD_RESPONSE)
    return body
