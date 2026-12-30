"""A release's server scripts (GAP 4, docs/design/prepare-server.md §2): what its signed ``release.json`` pins in
``server_scripts`` (platform RELEASES.md: ``{"scripts/server/<name>": "<sha256 hex>"}``, every file directly in
``scripts/server/`` at ``git_sha``; releases before v1.3.0 have none).

Pure: no network, no database write. Only a release whose stored pair VERIFIED with the pinned release key is read
(``release_signature == verified`` and the stored bytes still match their recorded sha256); anything else is refused
with a fixed code. The default worker fetches the files (``releases.github.fetch_file``) and checks them here; the
ssh-worker checks them here again before sending them.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from core.security import constant_time_equals

from .models import Release, SignatureState

PREFIX = "scripts/server/"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")
GIT_SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")  # the dispatcher's form: no pre-release
RESERVED = frozenset(
    {"edtech-ops.pub", "SHA256SUMS", "recovery.pub", "owner-keys.pub"}
)  # what the panel writes next to the scripts
REQUIRED = (
    "edtech-ops-setup.sh",
    "deploy.sh",
    "edtech-ops-dispatch",
    "report-token-install.sh",
    "features-install.sh",
    "features-trust-reset.sh",
    "panel-endpoints.sh",  # platform #210 (GAP 15): v1.3.0's setup stops without it
)
# GAP 4b (platform #211, INBOX_CP 16 Dec 10:50): the baseline the panel runs before the setup. A release that lists
# scripts but not this one (built before #211) is refused ``baseline_missing``: prepare needs v1.3.0 or later.
BASELINE = "server-baseline.sh"
MAX_FILES = 32
MAX_FILE = 1024 * 1024


class Refused(Exception):
    """The release cannot be prepared from. The text is a fixed code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Listed:
    git_sha: str
    files: dict[str, str]  # file name (no folder) -> sha256 hex, sorted by name


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def signed(release: Release) -> dict:
    """The verified ``release.json`` of a release a server may be prepared from, or ``Refused``:
    ``release_not_deployable`` (withdrawn, integrity alert), ``invalid_version`` (not vX.Y.Z), ``release_not_verified``
    (no verified pair, or the stored bytes changed)."""
    if release.withdrawn or release.integrity_alert:
        raise Refused("release_not_deployable")
    if not isinstance(release.tag, str) or len(release.tag) > 32 or not VERSION.fullmatch(release.tag):
        raise Refused("invalid_version")
    body = None if release.release_json is None else bytes(release.release_json)
    verified = release.release_signature in (SignatureState.VERIFIED,) and release.release_json_sig is not None
    if (
        not verified
        or body is None
        or not constant_time_equals(release.release_json_sha256 or None, hashlib.sha256(body).hexdigest())
    ):
        raise Refused("release_not_verified")
    try:
        data = json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError):
        raise Refused("release_not_verified") from None
    if not isinstance(data, dict):
        raise Refused("release_not_verified")
    return data


def listed(release: Release) -> Listed:
    """The release's pinned server scripts, or ``Refused``: whatever ``signed`` refuses,
    ``no_server_scripts`` (before v1.3.0), ``bad_server_scripts`` (a name or a sha256 out of form),
    ``server_scripts_incomplete`` (a file setup needs is missing), ``baseline_missing`` (no ``server-baseline.sh``:
    built before the platform's baseline, GAP 4b), ``git_sha_mismatch`` (release.json names another
    commit than the one the tag pointed at when the panel first saw it)."""
    data = signed(release)
    scripts = data.get("server_scripts")
    if scripts is None:
        raise Refused("no_server_scripts")
    if not isinstance(scripts, dict) or not 0 < len(scripts) <= MAX_FILES:
        raise Refused("bad_server_scripts")
    files: dict[str, str] = {}
    for path, digest in scripts.items():
        name = path[len(PREFIX) :] if isinstance(path, str) and path.startswith(PREFIX) else ""
        if not NAME.fullmatch(name) or name in RESERVED or ".." in name:
            raise Refused("bad_server_scripts")
        if not isinstance(digest, str) or not SHA256.fullmatch(digest):
            raise Refused("bad_server_scripts")
        files[name] = digest
    if any(name not in files for name in REQUIRED):
        raise Refused("server_scripts_incomplete")
    if BASELINE not in files:
        raise Refused("baseline_missing")
    git_sha = data.get("git_sha")
    if not isinstance(git_sha, str) or not GIT_SHA.fullmatch(git_sha) or git_sha not in (release.commit_sha,):
        raise Refused("git_sha_mismatch")
    return Listed(git_sha, dict(sorted(files.items())))


def check_file(listing: Listed, name: str, content: bytes) -> None:
    """One file against the signed list: a listed name, at most ``MAX_FILE`` bytes, exactly the listed sha256."""
    expected = listing.files.get(name)
    if expected is None:
        raise Refused("script_not_listed")
    if not isinstance(content, bytes) or len(content) > MAX_FILE:
        raise Refused("script_too_large")
    if not constant_time_equals(expected, hashlib.sha256(content).hexdigest()):
        raise Refused("script_sha256_mismatch")


def check_all(listing: Listed, files: dict[str, bytes]) -> None:
    """Exactly the listed files, each matching: one missing or one extra is refused too."""
    if set(files) != set(listing.files):
        raise Refused("script_set_mismatch")
    for name in sorted(files):
        check_file(listing, name, files[name])
