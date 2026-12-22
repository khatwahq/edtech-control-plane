"""GAP 4b: "Prepare a new server" runs the platform's ``server-baseline.sh --swap 4`` before the setup (platform #211;
INBOX_CP 16 Dec 10:50, 11:05, 11:55; EDTECH_OPS.md "Baseline before setup"). Every outcome: ok, failed with a reason,
a bad exit, a garbled or missing result line, a lost session, a timeout, a release without the baseline, and "Run
again" after a baseline failure. SSH and GitHub are faked (tests/remote's autouse ``fake``): no test opens a
connection. Neutral names and documentation addresses only."""

from __future__ import annotations

import io
import json
import tarfile
from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from deployments import provisioning
from deployments.models import ServerPrepare
from fleet import services as fleet
from fleet.models import Server, ServerCredential, SshEvent
from notifications.models import Alert
from remote import actions, prepare_jobs, transport
from remote import services as remote

from .conftest import events
from .test_prepare import (  # noqa: F401  (fixtures: boss, fetched, scan, world)
    BASELINE_OK,
    SCRIPTS,
    ask,
    baseline_line,
    boss,
    current,
    fetched,
    result_line,
    run_setup,
    scan,
    scanned,
    start,
    to_running,
    url,
    verified_release,
    world,
)

P = ServerPrepare.State


def outcome(lines, exit_status=0, lost=False) -> transport.Outcome:
    return transport.Outcome(None if lost else exit_status, lines, lost, 5)


def without_baseline(tag="v1.2.9"):
    """A verified release built before the platform's baseline: it lists the setup's scripts, not server-baseline.sh."""
    scripts = {name: content for name, content in SCRIPTS.items() if name != actions.BASELINE_SCRIPT}
    return verified_release(tag, scripts=scripts)


# --- ok --------------------------------------------------------------------------------------------------------------


def test_a_baseline_ok_runs_the_setup_and_keeps_its_summary(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world)
    assert row.state == P.OK and row.root_line_removed
    assert row.baseline == {
        "status": "ok", "exit_code": 0, "changed": 4, "installed": 3, "docker": "active", "compose": "2.27.1",
        "swap": "created", "ssh_include": "present", "timezone": "Africa/Cairo", "reason": "",
    }  # fmt: skip
    assert row.baseline_exit_status == 0 and "apt-get install" in row.baseline_log
    baseline = fake.calls[0]
    # the one literal argv: --swap 4, no stdin for the script; never --accept-dropins or --no-reload
    assert baseline["command"] == actions.prepare_baseline_command()
    assert 'bash "$d/server-baseline.sh" --swap 4 </dev/null ' in baseline["command"]
    for flag in ("--accept-dropins", "--no-reload", "--timezone"):
        assert flag not in baseline["command"]
    with tarfile.open(fileobj=io.BytesIO(baseline["stdin"])) as archive:
        sent = {member.name: archive.extractfile(member).read() for member in archive.getmembers()}
    assert sent[actions.BASELINE_SCRIPT] == SCRIPTS[actions.BASELINE_SCRIPT] and "SHA256SUMS" in sent
    data = boss.get(url(world)).json()["prepare"]
    assert data["baseline"]["installed"] == 3 and data["baseline"]["compose"] == "2.27.1"
    assert data["baseline_exit_status"] == 0 and "apt-get install" in data["baseline_log"]


def test_the_baseline_gets_at_least_fifteen_minutes():
    action = actions.RemoteAction
    baseline = remote.TIMEOUTS[action.PREPARE_BASELINE]
    assert baseline >= 15 * 60
    assert timedelta(seconds=baseline) < provisioning.BASELINE_LIMIT
    steps = (action.PREPARE_BASELINE, action.PREPARE, action.PREPARE_CLOSE)
    assert sum(remote.TIMEOUTS[step] for step in steps) < prepare_jobs.RUN_SOFT_LIMIT


def test_the_setups_result_line_may_carry_more_sha256_keys(boss, clock, world, scan, fetched, fake):  # noqa: F811
    """GAP 15's note: the setup's line gains ``sha256.panel_endpoints`` (additive); it still parses and decides."""
    to_running(boss, clock, world, scan, fetched)
    line = result_line(sha256={"setup": "a" * 64, "deploy": "b" * 64, "panel_endpoints": "c" * 64})
    assert run_setup(fake, world, lines=[line]).state == P.OK


# --- failed, bad exit, garbled ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reason",
    ["refused: Ubuntu 24.04 x86_64 only", "another server-baseline run is in progress",
     "apt-get: a package conflict; nothing was removed",
     "sshd Include would change root's login settings; reverted (pass --accept-dropins after checking the drop-ins)"],
)  # fmt: skip
def test_a_failed_baseline_shows_its_reason_and_nothing_else_runs(boss, clock, world, scan, fetched, fake, reason):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    failed = outcome(["server-baseline: stopped", baseline_line("failed", 1, reason=reason, changed=0)], exit_status=1)
    row = run_setup(fake, world, baseline=failed)
    assert row.state == P.FAILED and row.failure_code in ("baseline_failed",)
    assert row.baseline["reason"] == reason and row.baseline["status"] == "failed"
    assert len(fake.calls) == 1 and fake.logins == []  # no setup, no key removal: "Run again" needs the key
    assert row.result_status == "" and row.log == ""
    server = Server.objects.get(pk=world.server.pk)
    assert server.status == Server.Status.PLANNED
    assert ServerCredential.objects.get(pk=world.bootstrap.pk).destroyed_at is None
    fleet.chain_ssh_events()
    assert Alert.objects.filter(kind="server.prepare_failed", resolved_at__isnull=True).exists()
    finished = events("server.prepare_finished")[-1]
    assert finished.details["failure"] == "baseline_failed" and finished.details["baseline_status"] == "failed"
    data = boss.get(url(world)).json()["prepare"]
    assert data["failure_code"] == "baseline_failed" and data["baseline"]["reason"] == reason


@pytest.mark.parametrize(
    ("lines", "exit_status", "code"),
    [
        ([baseline_line("ok", 1)], 1, "baseline_failed"),
        ([baseline_line()], 1, "baseline_failed"),  # the line says ok, the session's exit status does not
        ([baseline_line("failed", 2, reason="bad argument")], 2, "baseline_failed"),
        ([baseline_line("failed", 0)], 0, "baseline_failed"),
        ([baseline_line(reason="status ok exit_code 0", status="failed", exit_code=1)], 1, "baseline_failed"),
        ([], 0, "baseline_no_result"),
        (["server-baseline: ok"], 0, "baseline_no_result"),
        ([baseline_line(), "trailing text"], 0, "baseline_no_result"),  # not the last line
        (["{not json"], 1, "baseline_no_result"),
        ([baseline_line()[:-5]], 0, "baseline_no_result"),  # cut short
        ([baseline_line(exit_code="0")], 0, "baseline_no_result"),  # a string is not an exit code
        ([baseline_line(exit_code=True)], 0, "baseline_no_result"),
        ([baseline_line(exit_code=0.0)], 0, "baseline_no_result"),
        ([baseline_line(status="OK")], 0, "baseline_no_result"),
        ([baseline_line(status=None)], 0, "baseline_no_result"),
        ([baseline_line(tool="edtech-ops-setup")], 0, "baseline_no_result"),  # the setup's line is not the baseline's
        ([result_line()], 0, "baseline_no_result"),
        ([baseline_line(step="progress")], 0, "baseline_no_result"),
        (['["step", "result"]'], 0, "baseline_no_result"),
        (['{"step":"result","tool":"server-baseline","status":"ok","exit_code":NaN}'], 0, "baseline_no_result"),
    ],
)
def test_only_the_baselines_status_and_exit_code_decide(boss, clock, world, scan, fetched, fake, lines, exit_status,  # noqa: F811
                                                       code):  # fmt: skip
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world, baseline=outcome(lines, exit_status))
    assert row.state == P.FAILED and row.failure_code in (code,)
    assert len(fake.calls) == 1  # the setup never ran
    assert Server.objects.get(pk=world.server.pk).status == Server.Status.PLANNED


def test_odd_summary_fields_are_dropped_not_trusted(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    line = baseline_line(changed="4", installed="docker.io", docker={"x": 1}, compose=2, swap=None,
                         timezone="Africa/Cairo-" * 8, reason="TOKEN=abc123 \x1b[31mred")  # fmt: skip
    row = run_setup(fake, world, baseline=outcome([line]))
    assert row.state == P.OK  # status and exit_code decide; the rest is display only
    assert row.baseline["changed"] is None and row.baseline["installed"] is None and row.baseline["docker"] == ""
    assert row.baseline["compose"] == "" and row.baseline["swap"] == "" and len(row.baseline["timezone"]) == 64
    assert "abc123" not in row.baseline["reason"] and "\x1b" not in row.baseline["reason"]


# --- lost, timeout ---------------------------------------------------------------------------------------------------


def test_a_lost_baseline_session_fails(boss, clock, world, scan, fetched, fake):  # noqa: F811
    """The transport's own limit (20 minutes) ends the session without an exit status: lost."""
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world, baseline=outcome([], lost=True))
    assert row.state == P.FAILED and row.failure_code in ("baseline_lost",) and len(fake.calls) == 1


def test_a_baseline_past_its_deadline_times_out(boss, clock, world, scan, fetched, fake):  # noqa: F811
    row = to_running(boss, clock, world, scan, fetched)
    assert provisioning.claim_baseline(row.pk) is not None
    deadline = ServerPrepare.objects.get(pk=row.pk).deadline  # guard: unscoped-ok: test
    assert deadline <= timezone.now() + provisioning.BASELINE_LIMIT
    assert provisioning.tick(now=timezone.now() + provisioning.BASELINE_LIMIT + timedelta(seconds=1)) == 1
    row = current(world)
    assert row.state == P.FAILED and row.failure_code in ("timeout",)
    # the late answer of the session changes nothing
    assert provisioning.record_baseline(row.pk, outcome(BASELINE_OK)) is False
    assert current(world).failure_code in ("timeout",)


def test_a_refused_connection_at_the_baseline_fails_with_its_code(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    fake.raises = transport.ConnectFailed("timeout")
    row = run_setup(fake, world)
    assert row.state == P.FAILED and row.failure_code in ("timeout",)


def test_a_repeated_run_task_after_the_baseline_does_nothing(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    run_setup(fake, world, baseline=outcome([baseline_line("failed", 1, reason="x")], 1))
    calls = len(fake.calls)
    prepare_jobs.run(str(current(world).pk))
    assert len(fake.calls) == calls


def test_the_baseline_checks_the_requester_and_the_pin_first(boss, clock, world, scan, fetched, fake, monkeypatch):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    monkeypatch.setattr(provisioning.rbac, "is_owner", lambda user: False)
    assert run_setup(fake, world).failure_code in ("requester_not_owner",) and fake.calls == []


# --- the release -----------------------------------------------------------------------------------------------------


def test_a_release_without_the_baseline_is_refused(boss, clock, world):  # noqa: F811
    older = without_baseline()
    response = ask(boss, clock, world, release=older)
    assert response.status_code == 409 and response.json()["code"] == "baseline_missing"
    assert "server-baseline.sh" in response.json()["message"] and "v1.3.0 or later" in response.json()["message"]
    assert not ServerPrepare.objects.exists()  # guard: unscoped-ok: test
    data = boss.get(url(world)).json()
    assert data["releases"] == [{"id": str(world.release.pk), "tag": "v1.3.0"}]
    assert {"tag": "v1.2.9", "code": "baseline_missing"} in data["refused_releases"]


def test_a_release_without_the_baseline_never_reaches_the_server(boss, clock, world, scan, fetched, fake):  # noqa: F811
    """A row asked for before this check (or a release.json changed under it) is refused again by the ssh-worker."""
    row = to_running(boss, clock, world, scan, fetched)
    older = without_baseline()
    ServerPrepare.objects.filter(pk=row.pk).update(release=older)  # guard: unscoped-ok: test
    row = run_setup(fake, world)
    assert row.state == P.FAILED and row.failure_code in ("baseline_missing",) and fake.calls == []


# --- run again -------------------------------------------------------------------------------------------------------


def test_run_again_after_a_baseline_failure_reuses_the_valid_key(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    failed = outcome([baseline_line("failed", 1, reason="another server-baseline run is in progress")], 1)
    assert run_setup(fake, world, baseline=failed).failure_code in ("baseline_failed",)
    # Run again: a new attempt with the same provisioning key; the pin is known, so it goes straight to confirmed
    assert ask(boss, clock, world).status_code == 202
    assert scanned(world).state == P.CONFIRMED
    assert start(boss, clock, world).status_code == 202
    provisioning.fetch(current(world).pk)
    again = outcome([baseline_line(changed=0, installed=[], swap="present")])  # idempotent: nothing changed
    row = run_setup(fake, world, baseline=again)
    assert row.state == P.OK and row.baseline["changed"] == 0 and row.baseline["installed"] == 0
    keys = [call["private_key"] for call in fake.calls]
    assert len(set(keys)) == 1  # one provisioning key for both attempts
    fleet.chain_ssh_events()
    assert not Alert.objects.filter(kind="server.prepare_failed", resolved_at__isnull=True).exists()


def test_run_again_with_an_expired_key_needs_a_new_one(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    run_setup(fake, world, baseline=outcome([baseline_line("failed", 1, reason="x")], 1))
    ServerCredential.objects.filter(pk=world.bootstrap.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    response = ask(boss, clock, world)
    assert response.status_code == 409 and response.json()["code"] == "provisioning_key_expired"


# --- what is kept and told -------------------------------------------------------------------------------------------


def test_no_event_carries_the_baselines_log_or_reason(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    failed = outcome(["baseline-only output line", baseline_line("failed", 1, reason="why-not")], 1)
    run_setup(fake, world, baseline=failed)
    fleet.chain_ssh_events()
    text = json.dumps([e.details for e in AuditEvent.objects.all()]) + json.dumps(
        list(SshEvent.objects.values_list("details", flat=True))  # guard: unscoped-ok: test
    )
    assert "baseline-only" not in text and "why-not" not in text
    steps = [e.details["step"] for e in events("remote.prepare_run")]
    assert steps == ["prepare_scan", "prepare_baseline"]


def test_the_baseline_failure_codes_are_listed_for_the_screen():
    for code in ("baseline_missing", "baseline_failed", "baseline_no_result", "baseline_lost"):
        assert code in provisioning.FAILURE_CODES
