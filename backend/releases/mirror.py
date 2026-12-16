"""The GHCR mirror's network and process code (decision 34; SECURITY_AND_PERMISSIONS.md §4.3 "Mirror rules"): the only
module of the panel that runs a program (``skopeo``) and one of the network modules the guards allow
(tests/guards/scanners.py, the import-linter contracts in pyproject.toml). It runs in the default ``worker`` only: the
credentials it needs are in no other service's env (config/settings/prod.py refuses them elsewhere).

It does three things, and decides nothing (``releases.mirroring`` applies the mirror rules):

1. :func:`fetch_release_pair` reads one release of the platform repository from the GitHub API (``api.github.com``,
   the host the release poll already uses, with the same read-only token) and downloads its ``release.json`` asset
   and, from the same listing, its ``release.json.sig`` when it has one (P10). GitHub answers each download with a
   redirect; exactly one is followed, and only to ``release-assets.githubusercontent.com`` over HTTPS, with no
   Authorization header (the address it gives is signed). Each asset is bounded (1 MiB and 16 KiB, deploy.sh's own
   bounds) and must have exactly the size the listing gives.
2. :meth:`Skopeo.copy` copies one image **by digest** from ``ghcr.io`` to the panel's Zot on its internal address
   (``REGISTRY_INTERNAL_URL``, ``http://zot:5000`` on the ``registry`` network; never through the edge).
   ``--all --preserve-digests`` keep the manifest (an index included) byte for byte, so its digest cannot change.
   GHCR serves the layers from ``pkg-containers.githubusercontent.com``: skopeo's connections reach ``ghcr.io`` and
   that host, which are the worker's new outbound destinations (decision 34, D6).
3. :meth:`Skopeo.digest_of` reads back the digest of a tag in Zot (the sha256 of the manifest's bytes), or None when
   the tag does not exist.

**Credentials.** The GHCR credential (``GHCR_USERNAME`` and ``GHCR_TOKEN``, optional: without them GHCR is read
anonymously, which works for public packages only) and the ``mirror`` account's password (``REGISTRY_MIRROR_PASSWORD``)
are read from the env inside this process, written to an auth file of mode 0600 in a fresh directory of mode 0700 on
the worker's tmpfs (``/tmp``), passed to skopeo as ``--authfile <path>``, and deleted with the directory when the run
ends, whatever happened; a run the task's hard time limit kills (SIGKILL: no ``finally``) leaves it until the
release sweep removes it (:func:`remove_stale_directories`). They are never in an argv (``ps``), a log line, an
exception, an audit event, a Celery argument or result, or the database (tests/releases/test_mirror.py checks each).

**skopeo** is called with an argv list (never a shell), an env of its own (no proxy, ``HOME``, ``TMPDIR`` and
``XDG_RUNTIME_DIR`` in the run's directory, so it reads no auth file but ours), the panel's ``registries.conf`` (no
mirror or alias can send a pull elsewhere) and the panel's signature policy (``skopeo/policy.json``: images from
``ghcr.io`` only, anything else is rejected by skopeo itself; no signature is checked there, because the digest is the
integrity check of the copy and the signature is P10's, SECURITY_AND_PERMISSIONS.md §4.4). Its output is never logged:
a failure is a fixed code.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings

from . import github, release_signature

API_HOST = github.HOST
ASSET_HOST = "release-assets.githubusercontent.com"
GHCR_HOST = "ghcr.io"
GHCR_LAYER_HOST = "pkg-containers.githubusercontent.com"
# Every host this module (and the skopeo it runs) connects to outside the deployment: decision 34, D6, and the GitHub
# API of decision 18. A test keeps this list equal to the decision and to the guards.
OUTBOUND_HOSTS = (API_HOST, ASSET_HOST, GHCR_HOST, GHCR_LAYER_HOST)
RELEASE_JSON = "release.json"
RELEASE_SIG = "release.json.sig"
# deploy.sh's own bounds (platform docs/DEPLOY_SCRIPT.md "Stdin"): a pair the panel stores always fits the frame
MAX_RELEASE_JSON = release_signature.MAX_RELEASE_JSON  # 1 MiB
MAX_SIGNATURE = release_signature.MAX_SIGNATURE  # 16 KiB
MAX_RELEASE_BODY = 1024 * 1024  # the release's own JSON (its assets list)
TIMEOUT_SECONDS = 20
SKOPEO = "/usr/bin/skopeo"
COPY_TIMEOUT = 20 * 60  # one image; the backend image is about 260 MB
INSPECT_TIMEOUT = 2 * 60
RETRY_TIMES = "2"
HERE = Path(__file__).resolve().parent
POLICY = HERE / "skopeo" / "policy.json"
REGISTRIES_CONF = HERE / "skopeo" / "registries.conf"
GHCR_USERNAME_ENV = "GHCR_USERNAME"
GHCR_TOKEN_ENV = "GHCR_TOKEN"  # noqa: S105 (the variable's name)
MIRROR_PASSWORD_ENV = "REGISTRY_MIRROR_PASSWORD"  # noqa: S105 (the variable's name)
MIRROR_ACCOUNT = "mirror"
_GITHUB_USER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_GHCR_TOKEN = re.compile(r"[A-Za-z0-9_]{20,255}")
_MIRROR_PASSWORD = re.compile(r"[A-Za-z0-9_-]{32,128}")
_SERVICE = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")  # one DNS label: a compose service name
_REPOSITORY = re.compile(r"edtech/edtech-(backend|(frontend|dashboard)-[a-z0-9]+(-[a-z0-9]+)*)")
_SOURCE = re.compile(r"ghcr\.io/[a-z0-9]([a-z0-9-]{0,38})/[a-z0-9]+(-[a-z0-9]+)*@sha256:[0-9a-f]{64}")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
# skopeo 1.18 says "repository name not known to registry" for a repository Zot has never stored (rehearsal BUG-5).
_ABSENT = re.compile(rb"manifest unknown|name unknown|not found|repository name not known to registry", re.I)
# A run's own directory on the tmpfs: tempfile.mkdtemp's name, this prefix and 8 characters of its alphabet. The
# cleaner (remove_stale_directories) removes nothing else.
DIRECTORY_PREFIX = "edtech-mirror-"
_OWN_DIRECTORY = re.compile(r"edtech-mirror-[a-z0-9_]{8}")


class MirrorError(Exception):
    """A step that did not work, with a fixed code only: never a URL, a response, skopeo's output or a credential."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- configuration ----------------------------------------------------------------------------------------------------


def zot_address() -> str:
    """``host:port`` of Zot from ``REGISTRY_INTERNAL_URL``: plain http to a compose service name or loopback only (an
    internal service of the deployment, as remote.zot requires for the ssh-worker). ``not_configured`` otherwise."""
    url = getattr(settings, "REGISTRY_INTERNAL_URL", "") or ""
    try:
        parts = urlsplit(url)
        port = parts.port or 80
    except ValueError:
        raise MirrorError("not_configured") from None
    host = parts.hostname or ""
    internal = bool(_SERVICE.fullmatch(host))
    if not internal:
        with contextlib.suppress(ValueError):
            internal = ipaddress.ip_address(host).is_loopback
    if (
        not url
        or parts.scheme != "http"
        or parts.username is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or not internal
    ):
        raise MirrorError("not_configured")
    return f"{host}:{port}"


def ghcr_owner() -> str:
    """The platform's GHCR namespace: the owner of ``RELEASES_GITHUB_REPO`` (worker env, never the database), in lower
    case as GHCR names it."""
    try:
        return github.repository().split("/", 1)[0].lower()
    except github.FetchError:
        raise MirrorError("not_configured") from None


def _credentials() -> tuple[tuple[str, str] | None, str]:
    """(the GHCR username and token, or None for anonymous reads; the mirror password), checked, from the env."""
    password = os.environ.get(MIRROR_PASSWORD_ENV, "")
    if not _MIRROR_PASSWORD.fullmatch(password):
        raise MirrorError("not_configured")
    username, token = os.environ.get(GHCR_USERNAME_ENV, ""), os.environ.get(GHCR_TOKEN_ENV, "")
    if not username and not token:
        return None, password
    if not _GITHUB_USER.fullmatch(username) or not _GHCR_TOKEN.fullmatch(token):
        raise MirrorError("not_configured")
    return (username, token), password


def configured() -> bool:
    try:
        zot_address()
        ghcr_owner()
        _credentials()
    except MirrorError:
        return False
    return True


# --- release.json from GitHub --------------------------------------------------------------------------------------


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _request(host: str, path: str, headers: dict[str, str], limit: int) -> tuple[int, bytes, str | None]:
    """One GET over HTTPS (certificate and host name verified), no redirect followed: (status, body, Location)."""
    connection = http.client.HTTPSConnection(host, 443, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        body = response.read(limit + 1)
        return response.status, body, response.getheader("Location")
    except (OSError, http.client.HTTPException, ValueError):  # a ValueError's text may quote a header: dropped
        raise MirrorError("network") from None
    finally:
        connection.close()


def _status(status: int) -> None:
    if status in (401, 403):
        raise MirrorError("unauthorized")
    if status == 404:
        raise MirrorError("not_found")
    if status != 200:
        raise MirrorError("bad_response")


@dataclass(frozen=True)
class Pair:
    """The ``release.json`` asset of a release and its ``release.json.sig`` (None: the release has none), byte for
    byte as GitHub served them in one run. Neither is ever shown in a repr, a log line or an error."""

    release_json: bytes = field(repr=False)
    signature: bytes | None = field(repr=False)


def _one_asset(
    assets: list, name: str, limit: int, *, missing: str, bad: str, too_large: str
) -> tuple[int, int] | None:
    """(id, size) of the one asset called ``name`` in the release's listing; None when there is none and ``missing``
    is empty. Two of the same name, a bad id or an empty asset is ``bad``; larger than ``limit`` is ``too_large``."""
    found = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
    if not found:
        if missing:
            raise MirrorError(missing)
        return None
    if len(found) != 1:
        raise MirrorError(bad)
    asset_id, size = found[0].get("id"), found[0].get("size")
    if type(asset_id) is not int or asset_id <= 0 or type(size) is not int or size <= 0:
        raise MirrorError(bad)
    if size > limit:
        raise MirrorError(too_large)
    return asset_id, size


def _download(repo: str, headers: dict[str, str], asset_id: int, size: int, limit: int) -> bytes:
    """One asset's bytes: the API answers with a redirect, followed once, to the release-asset host only, without the
    token. The bytes must be exactly the size the listing gave (and never more than ``limit``)."""
    download = {**headers, "Accept": "application/octet-stream"}
    status, body, location = _request(API_HOST, f"/repos/{repo}/releases/assets/{asset_id}", download, limit)
    if status in (301, 302, 303, 307, 308):
        host, path = _asset_redirect(location)
        # the signed address needs no token, and the token goes to api.github.com only
        plain = {"Accept": "application/octet-stream", "User-Agent": headers["User-Agent"]}
        status, body, _ = _request(host, path, plain, limit)
        if status in (301, 302, 303, 307, 308):
            raise MirrorError("redirect")  # one hop only
    _status(status)
    if len(body) > limit or len(body) != size:
        raise MirrorError("bad_response")
    return body


def _release_assets(repo: str, headers: dict[str, str], tag: str) -> list:
    """The asset listing of the published release ``tag`` (one read of GitHub's release record)."""
    if not isinstance(tag, str) or len(tag) > github.MAX_TAG or not github._TAG.fullmatch(tag):
        raise MirrorError("bad_tag")
    status, body, _ = _request(API_HOST, f"/repos/{repo}/releases/tags/{tag}", headers, MAX_RELEASE_BODY)
    _status(status)
    try:
        release = json.loads(body[:MAX_RELEASE_BODY].decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError):
        raise MirrorError("bad_response") from None
    if len(body) > MAX_RELEASE_BODY or not isinstance(release, dict) or not isinstance(release.get("assets"), list):
        raise MirrorError("bad_response")
    if release.get("tag_name") != tag or release.get("draft") is not False:
        raise MirrorError("bad_response")
    return release["assets"]


def fetch_release_pair(tag: str) -> Pair:
    """The ``release.json`` asset of the release ``tag`` (at most :data:`MAX_RELEASE_JSON` bytes) and its
    ``release.json.sig`` (at most :data:`MAX_SIGNATURE` bytes, or None when the release has none: an unsigned or older
    release), both from ONE read of the release's asset listing, as GitHub serves them now."""
    try:
        repo, headers = github.repository(), github.request_headers()
    except github.FetchError:
        raise MirrorError("not_configured") from None
    assets = _release_assets(repo, headers, tag)
    manifest = _one_asset(
        assets,
        RELEASE_JSON,
        MAX_RELEASE_JSON,
        missing="no_release_json",
        bad="no_release_json",
        too_large="release_json_too_large",
    )
    signed = _one_asset(
        assets, RELEASE_SIG, MAX_SIGNATURE, missing="", bad="bad_signature_asset", too_large="signature_too_large"
    )
    release_json = _download(repo, headers, *manifest, MAX_RELEASE_JSON)
    signature = _download(repo, headers, *signed, MAX_SIGNATURE) if signed is not None else None
    return Pair(release_json, signature)


def fetch_release_asset(tag: str, name: str, limit: int) -> bytes:
    """One named asset of the release ``tag`` (W-1b: the brand preview's tarball), by the same path as the
    ``release.json``: the listing, then the one redirect to the release-asset host. At most ``limit`` bytes; the
    caller checks them against the signed size and sha256. ``MirrorError`` with a fixed code otherwise
    (``asset_missing`` when the release has no such asset, ``asset_too_large`` when the listing says it is over)."""
    try:
        repo, headers = github.repository(), github.request_headers()
    except github.FetchError:
        raise MirrorError("not_configured") from None
    assets = _release_assets(repo, headers, tag)
    found = _one_asset(assets, name, limit, missing="asset_missing", bad="bad_response", too_large="asset_too_large")
    if found is None:
        raise MirrorError("asset_missing")
    return _download(repo, headers, *found, limit)


def _asset_redirect(location: str | None) -> tuple[str, str]:
    """The one redirect a download may take: HTTPS to the release-asset host (decision 34, V8), nothing else."""
    try:
        parts = urlsplit(location or "")
        port = parts.port
    except ValueError:
        raise MirrorError("redirect") from None
    if parts.scheme != "https" or parts.hostname != ASSET_HOST or port not in (None, 443) or parts.username:
        raise MirrorError("redirect")
    return ASSET_HOST, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


# --- skopeo -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Ran:
    returncode: int
    stdout: bytes
    stderr: bytes


def run(argv: list[str], *, env: dict[str, str], timeout: int) -> Ran:
    """Runs skopeo: an argv list, no shell, stdin closed, its own env. A timeout is a failure (exit 124)."""
    try:
        done = subprocess.run(  # noqa: S603 (a fixed program and an argv built here; no shell)
            argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return Ran(124, b"", b"")
    except OSError:
        raise MirrorError("skopeo_missing") from None
    return Ran(done.returncode, done.stdout, done.stderr)


def _auth(username: str, secret: str) -> dict[str, str]:
    return {"auth": base64.b64encode(f"{username}:{secret}".encode()).decode("ascii")}


class Skopeo:
    """One mirror run's skopeo: its directory, its auth file, Zot's address. Made by :func:`session` only."""

    def __init__(self, directory: Path, authfile: Path, zot: str):
        self.directory, self.authfile, self.zot = directory, authfile, zot

    def _env(self) -> dict[str, str]:
        home = str(self.directory)
        return {
            "PATH": "/usr/bin:/bin",
            "HOME": home,
            "TMPDIR": home,
            "XDG_RUNTIME_DIR": home,
            "CONTAINERS_REGISTRIES_CONF": str(REGISTRIES_CONF),
            "LC_ALL": "C",
        }

    def _argv(self, *args: str) -> list[str]:
        return [SKOPEO, "--policy", str(POLICY), *args]

    def _target(self, repository: str, tag: str) -> str:
        if not _REPOSITORY.fullmatch(repository) or not github._TAG.fullmatch(tag):
            raise MirrorError("bad_target")
        return f"docker://{self.zot}/{repository}:{tag}"

    def digest_of(self, repository: str, tag: str) -> str | None:
        """The digest of ``repository:tag`` in Zot (sha256 of the manifest's bytes, read with the mirror account), or
        None when the tag or the repository does not exist."""
        argv = self._argv(
            "inspect", "--raw", "--authfile", str(self.authfile), "--tls-verify=false", self._target(repository, tag)
        )
        ran = run(argv, env=self._env(), timeout=INSPECT_TIMEOUT)
        if ran.returncode != 0:
            if _ABSENT.search(ran.stderr):
                return None
            raise MirrorError("registry_unreadable")
        if not ran.stdout:
            raise MirrorError("registry_unreadable")
        return "sha256:" + hashlib.sha256(ran.stdout).hexdigest()

    def copy(self, source: str, repository: str, tag: str) -> str:
        """Copies ``source`` (``ghcr.io/<owner>/<repo>@sha256:<digest>``) to ``repository:tag`` in Zot, every platform
        of an index and the manifest unchanged. Returns the digest skopeo wrote; ``copy_failed`` otherwise."""
        if not _SOURCE.fullmatch(source):
            raise MirrorError("bad_source")
        digest_file = self.directory / "digest"
        with contextlib.suppress(FileNotFoundError):
            digest_file.unlink()
        argv = self._argv(
            "copy",
            "--all",
            "--preserve-digests",
            "--retry-times",
            RETRY_TIMES,
            "--authfile",
            str(self.authfile),
            "--src-tls-verify=true",
            "--dest-tls-verify=false",  # Zot on the internal network: plain http, no route out
            "--digestfile",
            str(digest_file),
            f"docker://{source}",
            self._target(repository, tag),
        )
        ran = run(argv, env=self._env(), timeout=COPY_TIMEOUT)
        if ran.returncode != 0:
            raise MirrorError("copy_failed")
        try:
            written = digest_file.read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            raise MirrorError("copy_failed") from None
        if not _DIGEST.fullmatch(written):
            raise MirrorError("copy_failed")
        return written


@contextlib.contextmanager
def session() -> Iterator[Skopeo]:
    """A mirror run: checks the configuration, writes the auth file (0600, in a fresh 0700 directory on the tmpfs),
    yields the :class:`Skopeo` that uses it, and deletes the directory at the end, whatever happened."""
    zot = zot_address()
    ghcr, password = _credentials()
    directory = Path(tempfile.mkdtemp(prefix=DIRECTORY_PREFIX))  # mode 0700
    try:
        auths = {zot: _auth(MIRROR_ACCOUNT, password)}
        if ghcr is not None:
            auths[GHCR_HOST] = _auth(*ghcr)
        authfile = directory / "auth.json"
        fd = os.open(authfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            json.dump({"auths": auths}, handle)
        del auths, password, ghcr
        yield Skopeo(directory, authfile, zot)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def remove_stale_directories(older_than: float, *, base: str | None = None) -> int:
    """Removes the run directories (and the auth file in each) that a run killed without its ``finally`` (the task's
    hard time limit: SIGKILL) left on the tmpfs: only this module's own ``mkdtemp`` names, real directories (never a
    link) owned by this user, untouched for ``older_than`` seconds, so a live run's directory is never one of them.
    Returns how many were removed."""
    base_path = Path(base or tempfile.gettempdir())
    now, removed = time.time(), 0
    try:
        entries = list(os.scandir(base_path))
    except OSError:
        return 0
    for entry in entries:
        if not _OWN_DIRECTORY.fullmatch(entry.name):
            continue
        try:
            if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                continue
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if info.st_uid != os.getuid() or now - info.st_mtime < older_than:
            continue
        shutil.rmtree(entry.path, ignore_errors=True)
        removed += 1
    return removed
