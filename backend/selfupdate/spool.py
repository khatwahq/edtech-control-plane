"""The host's request folders (deploy/host/cp-update-dispatch). Imported by ``selfupdate.worker`` only (import-linter):
only the default worker mounts them (deploy/compose.selfupdate.yml), never web.

The whole interface is one line per file. The answer in the outbox is written by root, but parts of it (merge titles,
log lines) are text from outside, so it is checked and bounded before it is stored."""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

MAX_ANSWER_BYTES = 256 * 1024
MAX_LOG_BYTES = 64 * 1024
MAX_ITEMS = 100
MAX_TEXT = 200
_ID = re.compile(r"[0-9a-f]{32}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_WORD = re.compile(r"[a-z][a-z0-9_]{0,39}")
_UNPRINTABLE = re.compile(r"[^\n\x20-\x7e]")


class BadAnswer(Exception):
    pass


@dataclass(frozen=True)
class Answer:
    state: str  # "finished" or "refused"
    result: str  # "ok", "dry_run_failed", "not_supported", ...
    from_commit: str
    detail: dict
    log: str


def _inbox() -> Path:
    return Path(settings.PANEL_SELF_UPDATE_DIR) / "inbox"


def _outbox() -> Path:
    return Path(settings.PANEL_SELF_UPDATE_DIR) / "outbox"


def write(update_id: str, mode: str, *commits: str) -> None:
    """Leaves ``v1 <id> <mode> <commits>``: written under a dot name (the host skips those), then renamed. Raises
    ``OSError`` when the folder is not there or not writable."""
    if not (_ID.fullmatch(update_id) and mode in ("preview", "run") and all(_COMMIT.fullmatch(c) for c in commits)):
        raise ValueError("not a request")
    partial, final = _inbox() / f".{update_id}", _inbox() / update_id
    handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(handle, f"v1 {update_id} {mode} {' '.join(commits)}\n".encode("ascii"))
    finally:
        os.close(handle)
    os.rename(partial, final)


def withdraw(update_id: str) -> None:
    """Removes a request the host never took, so an install or a restart later cannot run it."""
    if _ID.fullmatch(update_id):
        (_inbox() / update_id).unlink(missing_ok=True)


def _read(path: Path, limit: int) -> bytes:
    handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise BadAnswer
        return os.read(handle, limit)
    finally:
        os.close(handle)


def _text(value) -> str:
    return _UNPRINTABLE.sub("", str(value)).replace("\n", " ")[:MAX_TEXT]


def _detail(data: dict) -> dict:
    merges = [
        {"commit": _text(item.get("commit", "")), "subject": _text(item.get("subject", "")),
         "title": _text(item.get("title", ""))}
        for item in data.get("merges", [])[:MAX_ITEMS]
    ]  # fmt: skip
    sha = str(data.get("dispatcher_sha256", ""))
    return {
        "from_title": _text(data.get("from_title", "")),
        "main": _text(data.get("main", "")),
        "last_line": _text(data.get("last_line", "")),
        "dispatcher_sha256": sha if _SHA256.fullmatch(sha) else "",
        "merges": merges,
        "merges_truncated": data.get("merges_truncated") is True,
        "migrations": {_text(app): int(n) for app, n in list(data.get("migrations", {}).items())[:MAX_ITEMS]},
        "new_env_keys": [_text(name) for name in data.get("new_env_keys", [])[:MAX_ITEMS]],
        "host_files": [_text(name) for name in data.get("host_files", [])[:MAX_ITEMS]],
    }


def read_answer(update_id: str, mode: str, to_commit: str) -> Answer | None:
    """The host's answer to this request, or None while there is none. ``BadAnswer``: it is not one the dispatcher
    writes, or it answers something else."""
    if not _ID.fullmatch(update_id):
        raise BadAnswer
    try:
        raw = _read(_outbox() / f"{update_id}.result", MAX_ANSWER_BYTES)
    except FileNotFoundError:
        return None
    try:
        data = json.loads(raw)
        same = (data["version"], data["id"], data["mode"], data["to"]) == (1, update_id, mode, to_commit)
        state, result, running = str(data["state"]), str(data["code"]), str(data["from"])
        if not same or state not in ("finished", "refused") or not _WORD.fullmatch(result):
            raise BadAnswer
        if running and not _COMMIT.fullmatch(running):
            raise BadAnswer
        detail = _detail(data)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise BadAnswer from exc
    try:
        log = _read(_outbox() / f"{update_id}.log", MAX_LOG_BYTES + 1).decode("ascii", "replace")
    except (OSError, BadAnswer):
        log = ""
    return Answer(state, result, running, detail, _UNPRINTABLE.sub("", log)[-MAX_LOG_BYTES:])
