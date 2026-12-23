"""deploy.sh's output and exit codes, read as the platform documents them (platform:docs/DEPLOY_SCRIPT.md at
``65b510a``; WORKFLOWS.md §2.5). Pure functions: nothing here touches the database or the network.

Only the parsed status is kept: for each JSON step line its step name (from the fixed list below, else ``other``), its
status, its exit code and its duration. A step's ``output`` text, a non-JSON line and the raw lines are never stored or
returned (they may name paths on the server, and nothing guarantees what a future script prints). The dry-run digest
is the sha256 of the raw lines, computed here and kept as a hash only.

The map, by deploy.sh's exit status and its result line (``{"step":"result","status":…,"exit_code":…}``):

| exit | result | state | alert |
| --- | --- | --- | --- |
| 0 | ``deployed``, no ``warning`` step | ``succeeded`` | info |
| 0 | ``deployed``, a ``warning`` step (prune) | ``succeeded_with_warning`` | warning |
| 0 | ``unchanged`` | ``unchanged`` | info |
| 0 | ``updated_images`` with a non-empty ``changed_services`` | ``succeeded`` (result ``updated_images``) | info |
| 2 | (no result line: bad arguments) | ``failed_nothing_changed`` | warning |
| 3 | ``busy`` | ``failed_nothing_changed`` | warning |
| 4 | ``aborted`` | ``failed_nothing_changed`` | warning; critical when the output names ``in_progress`` |
| 10 | ``aborted`` (backup) | ``failed_nothing_changed`` | critical |
| 11, 12 | ``aborted`` (a failed ``same_version_check`` step: that code) | ``failed_nothing_changed`` | warning |
| 13 | ``aborted`` (migration gate) | ``blocked_by_migration_gate`` | warning |
| 14 | ``aborted`` (migrate) | ``failed_after_migrate`` | warning |
| 15 | ``aborted`` (features gate) | ``failed_nothing_changed`` | critical (design/phase-3.md §6.2) |
| 20 | ``rolled_back`` | ``rolled_back`` | warning |
| 21 | ``rollback_failed`` | ``needs_human`` | critical |
| 126 | (dispatcher refused, no result line) | ``failed_nothing_changed`` | critical |
| 130 | (no result line) before a ``switch`` step | ``failed_nothing_changed`` | warning |
| 130 after a switch; a lost session; no result line; a result that disagrees; other | | ``unknown`` | critical |

**Fresh** (GAP 11b; docs/design/first-gated-deploy.md §3 (4); platform PR 197): deploy.sh adds
``"fresh": true|false`` to every result line. A server is fresh in the server's own word only when a dry-run's result
line has ``dry_run: true``, ``exit_code: 0`` and ``fresh: true``, each a strict JSON value (``fresh_dry_run``): a
missing ``fresh`` (an older deploy.sh), a string, a number or null is **not** fresh (fail closed). ``previous`` is kept
as information only and is never a freshness signal.

**Same version, new signed images** (GAP 8b; platform PR #205, DEPLOY_SCRIPT.md "Same version, new signed images"):
``changed_services`` is kept only as a JSON array of ``"frontend"``/``"dashboard"`` (each at most once); anything else,
or no key, is None. A real run's ``updated_images`` (exit 0) needs a non-empty one, else ``unknown``; a
``rolled_back`` (20) that carries a non-empty one ran the same version again (the old web images restored), so the
version running afterwards is the result's ``version``, not ``previous``. A dry-run's images will change only when it
ends 0 with a non-empty ``changed_services`` (``[]``: only the signed backend is not local, the real run ends
``unchanged``).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
STEPS = frozenset(
    {
        "arguments", "dispatch", "preflight", "lock", "recover", "recover_verify", "images", "unchanged", "backup",
        "verify_images", "dependencies", "check_deploy", "migration_gate", "features_gate", "migrate", "switch",
        "verify", "rollback", "rollback_verify", "prune", "registry_logout", "same_version_check", "update_images",
    }
)  # fmt: skip
STATUSES = frozenset({"ok", "failed", "planned", "warning", "skipped", "rejected"})
MAX_STEPS = 64
SERVICES = ("frontend", "dashboard")  # what ``changed_services`` may name (GAP 8b)
INFO, WARNING, CRITICAL = "info", "warning", "critical"

# exit status -> (the result line's status, the state, the result code, the alert severity)
_ABORTED = {
    4: ("failed_nothing_changed", "preflight", WARNING),
    10: ("failed_nothing_changed", "backup", CRITICAL),
    11: ("failed_nothing_changed", "images", WARNING),
    12: ("failed_nothing_changed", "pre_switch_check", WARNING),
    13: ("blocked_by_migration_gate", "migration_gate", WARNING),
    14: ("failed_after_migrate", "migrate", WARNING),
    15: ("failed_nothing_changed", "features_gate", CRITICAL),
}


@dataclass(frozen=True)
class Step:
    step: str
    status: str
    exit_status: int | None
    duration_ms: int | None


@dataclass
class Parsed:
    steps: list[Step] = field(default_factory=list)
    result: dict | None = None  # status, exit_status, version, previous, dry_run, fresh, changed (validated only)
    in_progress: bool = False  # the result names a corrupt in_progress marker (exit 4: a human decides)
    # every preflight line ended ok and said release_signature "verified" (at least one did): the server has the
    # release key pinned and checked the signed release.json (P10; decision 55). Anything else is False.
    server_verified: bool = False
    digest: str = ""


@dataclass(frozen=True)
class Mapped:
    state: str
    result: str
    severity: str | None
    running: str = ""  # the version running afterwards, when the result line says so; "" = unknown or unchanged


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**31 else None


def _version(value) -> str:
    return value if isinstance(value, str) and len(value) <= 32 and VERSION.fullmatch(value) else ""


def _services(value) -> tuple[str, ...] | None:
    """``changed_services``: a JSON array of distinct known services, else None (absent, or not that shape)."""
    if not isinstance(value, list) or len(value) > len(SERVICES):
        return None
    if not all(isinstance(item, str) and item in SERVICES for item in value) or len(set(value)) != len(value):
        return None
    return tuple(value)


def parse(lines: list[str]) -> Parsed:
    """Reads deploy.sh's stdout lines. What is not a JSON object with a ``step`` is skipped (and never kept)."""
    parsed = Parsed(digest=hashlib.sha256("\n".join(lines).encode("utf-8", "replace")).hexdigest())
    preflights: list[bool] = []
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("step"), str):
            continue
        status = data.get("status") if isinstance(data.get("status"), str) else ""
        if data["step"] == "result":
            parsed.result = {
                "status": status[:32],
                "exit_status": _int(data.get("exit_code")),
                "version": _version(data.get("version")),
                "previous": _version(data.get("previous")),  # information only: never a freshness signal
                "dry_run": data.get("dry_run") is True,  # strict booleans: anything but JSON true is False
                "fresh": data.get("fresh") is True,
                "changed": _services(data.get("changed_services")),
            }
            output = data.get("output")
            parsed.in_progress = isinstance(output, str) and "in_progress" in output
            continue
        if data["step"] == "preflight":
            preflights.append(status == "ok" and data.get("release_signature") in ("verified",))
        if len(parsed.steps) < MAX_STEPS:
            parsed.steps.append(
                Step(
                    data["step"] if data["step"] in STEPS else "other",
                    status if status in STATUSES else "other",
                    _int(data.get("exit_code")),
                    _int(data.get("duration_ms")),
                )
            )
    parsed.server_verified = bool(preflights) and all(preflights)
    return parsed


def _has(parsed: Parsed, step: str, status: str | None = None) -> bool:
    return any(s.step == step and (status is None or s.status == status) for s in parsed.steps)


def _unknown(result: str) -> Mapped:
    return Mapped("unknown", result, CRITICAL)


def map_run(exit_status: int | None, lost: bool, parsed: Parsed) -> Mapped:
    """The state of a real run (WORKFLOWS.md §2.5). Never assumes success: anything unexpected is ``unknown``."""
    if lost or exit_status is None:
        return _unknown("lost")
    if exit_status in (126,):
        return Mapped("failed_nothing_changed", "dispatcher_refused", CRITICAL)
    if exit_status in (2,):
        return Mapped("failed_nothing_changed", "bad_arguments", WARNING)
    if exit_status in (130,):
        if _has(parsed, "switch"):
            return _unknown("interrupted_after_switch")
        return Mapped("failed_nothing_changed", "interrupted", WARNING)
    result = parsed.result
    if result is None:
        return _unknown("no_result")
    if result["exit_status"] != exit_status:
        return _unknown("result_disagrees")
    status = result["status"]
    if exit_status == 0 and status in ("deployed",):
        warned = _has(parsed, "prune", "warning") or any(s.status == "warning" for s in parsed.steps)
        state = "succeeded_with_warning" if warned else "succeeded"
        return Mapped(state, "deployed", WARNING if warned else INFO, result["version"])
    if exit_status == 0 and status in ("unchanged",):
        return Mapped("unchanged", "unchanged", INFO, result["version"])
    if exit_status == 0 and status in ("updated_images",):
        if not result["changed"]:
            return _unknown("result_disagrees")
        return Mapped("succeeded", "updated_images", INFO, result["version"])
    if exit_status == 3 and status in ("busy",):
        return Mapped("failed_nothing_changed", "lock_busy", WARNING)
    if exit_status in _ABORTED and status in ("aborted",):
        state, code, severity = _ABORTED[exit_status]
        if exit_status == 4 and parsed.in_progress:
            severity = CRITICAL
        if exit_status == 11 and _has(parsed, "same_version_check", "failed"):
            code = "same_version_check"
        return Mapped(state, code, severity)
    if exit_status == 20 and status in ("rolled_back",):
        running = result["version"] if result["changed"] else result["previous"]  # same version: old images back
        return Mapped("rolled_back", "rolled_back", WARNING, running)
    if exit_status == 21 and status in ("rollback_failed",):
        return Mapped("needs_human", "rollback_failed", CRITICAL)
    return _unknown("unexpected_exit")


def fresh_dry_run(exit_status: int | None, lost: bool, parsed: Parsed) -> bool:
    """The server's own word that it has never run a release (the 4th freshness signal): the process ended 0, not
    lost, and its result line says ``dry_run: true``, ``exit_code: 0`` and ``fresh: true``. Anything else is False."""
    result = parsed.result
    return (
        not lost
        and exit_status == 0
        and result is not None
        and result["dry_run"] is True
        and result["exit_status"] == 0
        and result["fresh"] is True
    )


@dataclass(frozen=True)
class DryRun:
    ok: bool
    result: str  # "dry_run_ok", or the code of the failure
    recover: bool  # an unfinished switch was found (a reconcile, never an update, may go on)
    unchanged: bool  # the target already runs
    changed: tuple[str, ...] | None = None  # GAP 8b: the services whose images will change (None: not said)


def map_dry_run(exit_status: int | None, lost: bool, parsed: Parsed) -> DryRun:
    recover, unchanged = _has(parsed, "recover", "planned"), _has(parsed, "unchanged", "planned")
    result = parsed.result
    if (
        not lost
        and exit_status == 0
        and result is not None
        and result["status"] in ("dry-run",)
        and result["exit_status"] == 0
    ):
        return DryRun(True, "dry_run_ok", recover, unchanged, result["changed"])
    if lost or exit_status is None:
        code = "lost"
    elif exit_status in (3,):
        code = "lock_busy"
    elif exit_status in (11,) and _has(parsed, "same_version_check", "failed"):
        code = "same_version_check"
    elif exit_status in _ABORTED or exit_status in (13, 15):
        code = _ABORTED[exit_status][1]
    else:
        code = {2: "bad_arguments", 126: "dispatcher_refused", 130: "interrupted", 0: "result_disagrees"}.get(
            exit_status, "unexpected_exit"
        )
    return DryRun(False, code, recover, unchanged)
