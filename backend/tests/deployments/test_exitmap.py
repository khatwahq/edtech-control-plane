"""deploy.sh's output and exit codes, mapped as platform:docs/DEPLOY_SCRIPT.md and WORKFLOWS.md §2.5 say. Pure."""

from __future__ import annotations

import json

import pytest

from deployments import exitmap

from .conftest import RUN_OK, line, result


def _map(lines, exit_status, lost=False):
    return exitmap.map_run(exit_status, lost, exitmap.parse(lines))


@pytest.mark.parametrize(
    ("lines", "exit_status", "state", "want", "severity"),
    [
        (RUN_OK, 0, "succeeded", "deployed", "info"),
        ([*RUN_OK[:-2], line("prune", "warning", 1), result("deployed", 0)], 0, "succeeded_with_warning",
         "deployed", "warning"),
        ([line("verify"), result("unchanged", 0)], 0, "unchanged", "unchanged", "info"),
        ([line("arguments", "failed", 2)], 2, "failed_nothing_changed", "bad_arguments", "warning"),
        ([line("lock", "failed", 3), result("busy", 3)], 3, "failed_nothing_changed", "lock_busy", "warning"),
        ([line("preflight", "failed", 4), result("aborted", 4)], 4, "failed_nothing_changed", "preflight", "warning"),
        ([line("backup", "failed", 10), result("aborted", 10)], 10, "failed_nothing_changed", "backup", "critical"),
        ([line("images", "failed", 11), result("aborted", 11)], 11, "failed_nothing_changed", "images", "warning"),
        ([result("aborted", 12)], 12, "failed_nothing_changed", "pre_switch_check", "warning"),
        ([result("aborted", 13)], 13, "blocked_by_migration_gate", "migration_gate", "warning"),
        ([result("aborted", 14)], 14, "failed_after_migrate", "migrate", "warning"),
        ([result("aborted", 15)], 15, "failed_nothing_changed", "features_gate", "critical"),
        ([line("switch"), result("rolled_back", 20)], 20, "rolled_back", "rolled_back", "warning"),
        ([line("switch"), result("rollback_failed", 21)], 21, "needs_human", "rollback_failed", "critical"),
        ([json.dumps({"step": "dispatch", "status": "rejected", "exit_code": 126})], 126, "failed_nothing_changed",
         "dispatcher_refused", "critical"),
        ([line("preflight"), line("backup")], 130, "failed_nothing_changed", "interrupted", "warning"),
        ([line("preflight"), line("switch")], 130, "unknown", "interrupted_after_switch", "critical"),
        ([line("preflight"), line("switch")], 255, "unknown", "no_result", "critical"),
        (RUN_OK, 1, "unknown", "result_disagrees", "critical"),
        ([result("deployed", 7)], 7, "unknown", "unexpected_exit", "critical"),
        ([result("busy", 0)], 0, "unknown", "unexpected_exit", "critical"),  # a result line that contradicts its code
    ],
)  # fmt: skip
def test_every_exit_code_maps_as_the_platform_documents(lines, exit_status, state, want, severity):
    mapped = _map(lines, exit_status)
    assert (mapped.state, mapped.result, mapped.severity) == (state, want, severity)


def test_a_lost_session_is_unknown_never_a_success():
    assert _map(RUN_OK, None, lost=True).state == "unknown"
    assert _map(RUN_OK, 0, lost=True).state == "unknown"


def test_a_corrupt_in_progress_marker_is_critical():
    mapped = _map([result("aborted", 4, output="state file in_progress is corrupt: a human decides")], 4)
    assert (mapped.state, mapped.severity) == ("failed_nothing_changed", "critical")


def test_the_running_version_comes_from_the_result_line():
    assert _map(RUN_OK, 0).running == "v1.1.0"
    assert _map([line("switch"), result("rolled_back", 20)], 20).running == "v1.0.0"
    assert _map([result("rolled_back", 20, previous="none")], 20).running == ""  # not a version: unknown


@pytest.mark.parametrize(
    ("exit_status", "want"),
    [(2, "bad_arguments"), (3, "lock_busy"), (4, "preflight"), (12, "pre_switch_check"), (13, "migration_gate"),
     (15, "features_gate"), (126, "dispatcher_refused"), (130, "interrupted"), (99, "unexpected_exit")],
)  # fmt: skip
def test_every_dry_run_exit_code(exit_status, want):
    dry = exitmap.map_dry_run(exit_status, False, exitmap.parse([result("dry-run", exit_status)]))
    assert (dry.ok, dry.result) == (False, want)


def test_a_dry_run_is_ok_only_with_its_own_result_line_and_exit_0():
    ok = exitmap.map_dry_run(0, False, exitmap.parse([line("preflight"), result("dry-run", 0)]))
    assert (ok.ok, ok.result, ok.recover, ok.unchanged) == (True, "dry_run_ok", False, False)
    assert not exitmap.map_dry_run(0, False, exitmap.parse([line("preflight")])).ok  # no result line
    assert not exitmap.map_dry_run(0, False, exitmap.parse([result("deployed", 0)])).ok  # not a dry-run's result
    assert exitmap.map_dry_run(None, True, exitmap.parse([])).result == "lost"
    found = exitmap.parse([line("recover", "planned"), line("unchanged", "planned"), result("dry-run", 0)])
    seen = exitmap.map_dry_run(0, False, found)
    assert (seen.recover, seen.unchanged) == (True, True)


def test_only_the_parsed_status_is_kept_never_the_output_or_a_raw_line():
    secret_like = "registry password abc123"
    parsed = exitmap.parse(["not json " + secret_like, line("backup", output=secret_like), line("hacked-step", "evil"),
                            result("deployed", 0, output=secret_like)])  # fmt: skip
    assert secret_like not in repr(parsed)
    assert [(s.step, s.status) for s in parsed.steps] == [("backup", "ok"), ("other", "other")]
    assert len(parsed.digest) == 64
