"""A release's server files (docs/design/prepare-server.md §9): what its signed ``release.json`` pins in
``server_files`` (platform RELEASES.md: ``[{"path", "sha256", "mode", "dest"}]``: the compose file, the backup scripts,
the nginx templates; releases before v1.3.1 have none). ``dest`` is a fixed role, never a path: the platform's own
``server-app.sh`` maps each role to its place on the server.

Pure, as ``server_scripts``: the same signed release, the same check of every file's sha256 at both ends.
"""

from __future__ import annotations

import re

from . import server_scripts
from .models import Release

# The scripts of the steps after the setup: a release with files and without one of them is refused
STEP_SCRIPTS = ("server-app.sh", "server-env.sh", "server-sites.sh", "server-harden.sh")
ROLE = re.compile(r"[a-z][a-z_]{0,39}")  # server-app.sh's own form of a role in SHA256SUMS
PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*")
MODES = frozenset({"0644", "0755"})
KEYS = frozenset({"path", "sha256", "mode", "dest"})
PATH_MAX = 200
MAX_FILES = 32


def _entry(entry) -> tuple[str, str, str]:
    """One entry as (role, path, sha256), every value a string of its own fixed form."""
    if not isinstance(entry, dict) or set(entry) != KEYS or not all(isinstance(value, str) for value in entry.values()):
        raise server_scripts.Refused("bad_server_files")
    role, path, digest = entry["dest"], entry["path"], entry["sha256"]
    fits = (
        ROLE.fullmatch(role)
        and len(path) <= PATH_MAX
        and PATH.fullmatch(path)
        and ".." not in path
        and server_scripts.SHA256.fullmatch(digest)
        and entry["mode"] in MODES
    )
    if not fits:
        raise server_scripts.Refused("bad_server_files")
    return role, path, digest


def listed(release: Release) -> tuple[server_scripts.Listed, dict[str, str]] | None:
    """The release's pinned files as ``({role: sha256}, {role: path})``; ``None`` for a release that lists none (before
    v1.3.1: its prepare ends after the setup, as it always did). ``Refused``: whatever ``server_scripts.listed``
    refuses, or ``bad_server_files`` (an entry out of form, a role or a path twice, or a step's script missing)."""
    scripts = server_scripts.listed(release)
    entries = server_scripts.signed(release).get("server_files")
    if entries is None:
        return None
    if not isinstance(entries, list) or not 0 < len(entries) <= MAX_FILES:
        raise server_scripts.Refused("bad_server_files")
    if any(name not in scripts.files for name in STEP_SCRIPTS):
        raise server_scripts.Refused("bad_server_files")
    found = [_entry(entry) for entry in entries]
    digests = {role: digest for role, _path, digest in found}
    paths = {role: path for role, path, _digest in found}
    if len(digests) != len(found) or len(set(paths.values())) != len(found):
        raise server_scripts.Refused("bad_server_files")
    return server_scripts.Listed(scripts.git_sha, dict(sorted(digests.items()))), paths


def usable(release: Release) -> bool:
    """Whether a server may be prepared from the release: its scripts, and its files when it lists any."""
    try:
        listed(release)
    except server_scripts.Refused:
        return False
    return True
