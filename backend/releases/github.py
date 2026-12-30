"""The ONLY network code of the project (an import-linter contract and a guard test keep it so): reads the platform's
releases and tags from the GitHub REST API. Record only: the caller stores what it finds, nothing trusts it. And, since
W-2, ``PlatformRepo``: the brand-edit bot's client (its own token, the same host and limits; see its section below).

- One fixed host, ``api.github.com``, over HTTPS on port 443 with certificate and host-name verification
  (``ssl.create_default_context``). Redirects are never followed: a 3xx is ``bad_response``.
- Short timeouts, at most ``MAX_BODY`` bytes per response, at most ``MAX_PAGES`` pages per list, strict JSON.
- One attempt per poll: no retry. A failure is an ``FetchError`` whose only content is a fixed code.
- The repository (``RELEASES_GITHUB_REPO``, ``owner/name``) and the optional read-only token
  (``RELEASES_GITHUB_TOKEN``) are read from the environment at call time. The token goes into the Authorization header
  of requests to this host and nowhere else: never stored, logged, audited, returned or put in an error.
"""

from __future__ import annotations

import base64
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


MAX_SCRIPT = 1024 * 1024  # one server script or file (GAP 4); the files are a few KB to a few hundred KB
# A plain relative path of the repository, named by the signed release.json (server_scripts, server_files), never typed
_REPO_PATH = re.compile(r"(?=.{1,200}\Z)[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*")


def fetch_file(git_sha: str, path: str) -> bytes:
    """One file of the platform repository at commit ``git_sha`` (GAP 4: a server script or file listed in a verified
    release.json, docs/design/prepare-server.md §2), from the contents API with the raw media type, on the fixed host
    with the same read-only token. No redirect is followed, at most ``MAX_SCRIPT`` bytes. The caller checks the bytes
    against the signed sha256 before anything uses them; nothing here trusts them. ``FetchError`` with a fixed code."""
    repo = _repository()
    if not isinstance(git_sha, str) or not _SHA.fullmatch(git_sha):
        raise FetchError(BAD_RESPONSE)
    if not isinstance(path, str) or not _REPO_PATH.fullmatch(path) or ".." in path:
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


# --- W-2: the brand-edit bot on the platform repository ---------------------------------------------------------------
#
# The panel's bot edits ONE client's folder through pull requests (onboarding.brand_edits): it reads the folder, pushes
# one commit on a new branch of the repository itself, opens the PR, reads the guard's status, the checks, the PR's
# files and commits, and merges with the head sha the guard passed. Same fixed host, TLS, no redirect, size caps and
# fixed-code errors as above. Its token (BRAND_EDIT_GITHUB_TOKEN) is the bot's own, created and held by the owner: read
# from the environment when the client is made, used in the Authorization header of requests to this host only, never
# stored, logged, audited, returned or put in an error. Nothing here runs while CLIENT_BRAND_EDIT is off (the task
# returns before it makes a client).

BRAND_TOKEN_ENV = "BRAND_EDIT_GITHUB_TOKEN"  # noqa: S105 (the variable's name, not a token)
BASE_BRANCH = "main"
MAX_WRITE = 4 * 1024 * 1024  # bytes per request body (a picture is at most 1.5 MB before base64)
MAX_PR_PAGES = 30  # 3000 files: GitHub's own cap on a PR's file list
BRANCH_EXISTS = "branch_exists"
_BRANCH = re.compile(r"panel/brand-[a-z0-9][a-z0-9-]{1,38}[a-z0-9]-[0-9]{1,9}")
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,38}[a-z0-9]")
_PATH = re.compile(r"clients/[a-z0-9][a-z0-9-]{1,38}[a-z0-9]/[A-Za-z0-9._/-]{1,200}")


class PlatformRepo:
    """The brand-edit bot's client for the platform repository (``RELEASES_GITHUB_REPO``)."""

    def __init__(self):
        self.name = _repository()
        token = os.environ.get(BRAND_TOKEN_ENV, "")
        if not _TOKEN.fullmatch(token):
            raise FetchError(NOT_CONFIGURED)  # never echoed
        self._auth = f"Bearer {token}"

    def __repr__(self) -> str:  # never the token
        return f"PlatformRepo({self.name})"

    def _call(self, method: str, path: str, body=None, *, expect=(200,)):
        """One request on the fixed host; (status, JSON) when the status is one of ``expect``, else FetchError."""
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "control-plane-brand-edit",
            "Authorization": self._auth,
        }
        payload = None
        if body is not None:
            payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
            if len(payload) > MAX_WRITE:
                raise FetchError(BAD_RESPONSE)
            headers["Content-Type"] = "application/json"
        connection = http.client.HTTPSConnection(
            HOST, PORT, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context()
        )
        try:
            connection.request(method, f"/repos/{self.name}{path}", body=payload, headers=headers)
            response = connection.getresponse()
            raw = response.read(MAX_BODY * 4 + 1)
            status = response.status
            remaining = response.getheader("X-RateLimit-Remaining")
        except (OSError, http.client.HTTPException, ValueError):
            raise FetchError(NETWORK) from None
        finally:
            connection.close()
        if status not in expect:
            if status in (403, 429) and (status == 429 or remaining == "0"):
                raise FetchError(RATE_LIMITED)
            if status in (401, 403):
                raise FetchError(UNAUTHORIZED)
            raise FetchError(BAD_RESPONSE)  # a redirect included: it is never followed
        if len(raw) > MAX_BODY * 4:
            raise FetchError(BAD_RESPONSE)
        if not raw:
            return status, None
        try:
            return status, json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
        except (UnicodeDecodeError, ValueError):
            raise FetchError(BAD_RESPONSE) from None

    def _object(self, method: str, path: str, body=None, *, expect=(200,)) -> dict:
        _, data = self._call(method, path, body, expect=expect)
        if not isinstance(data, dict):
            raise FetchError(BAD_RESPONSE)
        return data

    def _list(self, path: str, *, key: str | None = None, pages: int = MAX_PAGES) -> list[dict]:
        items: list[dict] = []
        for page in range(1, pages + 1):
            sep = "&" if "?" in path else "?"
            _, data = self._call("GET", f"{path}{sep}per_page={PER_PAGE}&page={page}")
            chunk = data.get(key) if key and isinstance(data, dict) else data
            if not isinstance(chunk, list) or not all(isinstance(item, dict) for item in chunk):
                raise FetchError(BAD_RESPONSE)
            items += chunk
            if len(chunk) < PER_PAGE:
                return items
        raise FetchError(BAD_RESPONSE)  # more than the pages allowed: never decided on a partial list

    @staticmethod
    def _sha(value) -> str:
        if not isinstance(value, str) or not _SHA.fullmatch(value):
            raise FetchError(BAD_RESPONSE)
        return value

    # reads

    def main_tip(self) -> str:
        return self._sha((self._object("GET", f"/git/ref/heads/{BASE_BRANCH}").get("object") or {}).get("sha"))

    def commit_tree(self, sha: str) -> str:
        return self._sha((self._object("GET", f"/git/commits/{self._sha(sha)}").get("tree") or {}).get("sha"))

    def _tree(self, sha: str, recursive: bool = False) -> list[dict]:
        data = self._object("GET", f"/git/trees/{self._sha(sha)}" + ("?recursive=1" if recursive else ""))
        entries = data.get("tree")
        if data.get("truncated") is not False or not isinstance(entries, list):
            raise FetchError(BAD_RESPONSE)
        return [entry for entry in entries if isinstance(entry, dict)]

    def folder(self, commit: str, slug: str) -> tuple[str | None, dict[str, tuple[str, str]]]:
        """clients/<slug>/ at ``commit``: its tree sha and path -> (mode, blob sha) of every entry below it (a tree
        entry of another kind is kept with its mode, so the caller refuses it); (None, {}) when there is none."""
        if not _SLUG.fullmatch(slug):
            raise FetchError(BAD_RESPONSE)
        tree = self.commit_tree(commit)
        for name in ("clients", slug):
            found = [e for e in self._tree(tree) if e.get("path") == name and e.get("type") == "tree"]
            if not found:
                return None, {}
            tree = self._sha(found[0].get("sha"))
        files = {}
        for entry in self._tree(tree, recursive=True):
            if entry.get("type") == "tree":
                continue
            path, mode = entry.get("path"), entry.get("mode")
            if not isinstance(path, str) or not isinstance(mode, str):
                raise FetchError(BAD_RESPONSE)
            files[path] = (mode, self._sha(entry.get("sha")))
        return tree, files

    def blob(self, sha: str) -> bytes:
        data = self._object("GET", f"/git/blobs/{self._sha(sha)}")
        if data.get("encoding") != "base64" or not isinstance(data.get("content"), str):
            raise FetchError(BAD_RESPONSE)
        try:
            return base64.b64decode(data["content"])
        except ValueError:
            raise FetchError(BAD_RESPONSE) from None

    def pull(self, number: int) -> dict:
        return self._object("GET", f"/pulls/{int(number)}")

    def pull_files(self, number: int) -> list[dict]:
        return self._list(f"/pulls/{int(number)}/files", pages=MAX_PR_PAGES)

    def pull_commits(self, number: int) -> list[dict]:
        return self._list(f"/pulls/{int(number)}/commits")

    def statuses(self, sha: str) -> list[dict]:
        return self._list(f"/commits/{self._sha(sha)}/statuses")

    def check_runs(self, sha: str) -> list[dict]:
        return self._list(f"/commits/{self._sha(sha)}/check-runs", key="check_runs")

    def merge_method(self) -> str | None:
        """squash if the repository allows it, else a merge commit; never rebase (guard rule 6)."""
        _, data = self._call("GET", "")
        if not isinstance(data, dict):
            raise FetchError(BAD_RESPONSE)
        if data.get("allow_squash_merge") is True:
            return "squash"
        if data.get("allow_merge_commit") is True:
            return "merge"
        return None

    # writes

    def create_blob(self, data: bytes) -> str:
        body = {"content": base64.b64encode(data).decode("ascii"), "encoding": "base64"}
        return self._sha(self._object("POST", "/git/blobs", body, expect=(201,)).get("sha"))

    def create_tree(self, base_tree: str, entries: dict[str, str | None]) -> str:
        tree = []
        for path, sha in sorted(entries.items()):
            if not _PATH.fullmatch(path) or ".." in path.split("/"):
                raise FetchError(BAD_RESPONSE)
            tree.append(
                {"path": path, "mode": "100644", "type": "blob", "sha": None if sha is None else self._sha(sha)}
            )
        body = {"base_tree": self._sha(base_tree), "tree": tree}
        return self._sha(self._object("POST", "/git/trees", body, expect=(201,)).get("sha"))

    def create_commit(self, message: str, tree: str, parent: str) -> str:
        body = {"message": message, "tree": self._sha(tree), "parents": [self._sha(parent)]}
        return self._sha(self._object("POST", "/git/commits", body, expect=(201,)).get("sha"))

    def create_branch(self, name: str, sha: str) -> None:
        """A NEW branch only: an existing one is never moved (no force push)."""
        if not _BRANCH.fullmatch(name):
            raise FetchError(BAD_RESPONSE)
        status, _ = self._call(
            "POST", "/git/refs", {"ref": f"refs/heads/{name}", "sha": self._sha(sha)}, expect=(201, 422)
        )
        if status == 422:
            raise FetchError(BRANCH_EXISTS)

    def open_pull(self, branch: str, title: str, body: str) -> tuple[int, str]:
        if not _BRANCH.fullmatch(branch):
            raise FetchError(BAD_RESPONSE)
        payload = {"title": title, "head": branch, "base": BASE_BRANCH, "body": body, "maintainer_can_modify": False}
        data = self._object("POST", "/pulls", payload, expect=(201,))
        number, url = data.get("number"), data.get("html_url")
        if not isinstance(number, int) or isinstance(number, bool) or not isinstance(url, str):
            raise FetchError(BAD_RESPONSE)
        if not url.startswith(f"https://github.com/{self.name}/pull/"):
            raise FetchError(BAD_RESPONSE)
        return number, url

    def merge(self, number: int, sha: str, method: str) -> tuple[bool, str | None]:
        """Merges only if the PR's head is still ``sha`` (GitHub refuses otherwise): (merged, merge commit sha)."""
        if method not in ("squash", "merge"):
            raise FetchError(BAD_RESPONSE)
        body = {"sha": self._sha(sha), "merge_method": method}
        status, data = self._call("PUT", f"/pulls/{int(number)}/merge", body, expect=(200, 405, 409, 422))
        if status != 200 or not isinstance(data, dict) or data.get("merged") is not True:
            return False, None
        return True, self._sha(data.get("sha"))

    def open_pulls_for(self, branch: str) -> list[int]:
        """The open pull requests whose head is ``branch`` of this repository (never a fork's branch of that name)."""
        if not _BRANCH.fullmatch(branch):
            raise FetchError(BAD_RESPONSE)
        owner = self.name.split("/", 1)[0]
        numbers = []
        for pull in self._list(f"/pulls?state=open&head={owner}:{branch}", pages=1):
            head = pull.get("head") if isinstance(pull.get("head"), dict) else {}
            repo = head.get("repo") if isinstance(head.get("repo"), dict) else {}
            number = pull.get("number")
            if head.get("ref") == branch and repo.get("full_name") == self.name and type(number) is int:
                numbers.append(number)
        return numbers

    def close_pull(self, number: int) -> None:
        self._call("PATCH", f"/pulls/{int(number)}", {"state": "closed"})
