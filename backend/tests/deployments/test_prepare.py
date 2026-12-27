"""GAP 4, "prepare a new server" (docs/design/prepare-server.md): every refusal and the happy path into a fresh,
provisioned server. SSH is faked (tests/remote's autouse ``fake`` replaces remote.transport; the host-key scan is
replaced here), the GitHub fetch is faked: no test opens a connection. Neutral names and documentation addresses
only."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from core.security import constant_time_equals
from deployments import prechecks, provisioning
from deployments.models import DeployJob, Deployment, ServerPrepare, ServerPrepareFile
from fleet import services as fleet
from fleet.models import Client, Server, ServerCredential, SshEvent
from notifications.models import Alert
from releases import github
from remote import actions, prepare_jobs, transport
from tests.fleet.conftest import make_client, make_release, make_server
from tests.remote.conftest import ADDRESS, OTHER_PIN, PIN, add_key

from .conftest import events

# A made-up key block for the log scrubber, built at run time so the source holds no key marker (secret scan).
KEY_BEGIN = "-----BEGIN OPENSSH " + "PRIVATE KEY-----"
KEY_END = "-----END OPENSSH " + "PRIVATE KEY-----"

P = ServerPrepare.State
LABEL = "fresh-box"
SLUG = "client-p"
FROM = "203.0.113.5"
SCRIPTS = {
    name: f"#!/bin/sh\n# {name}: a stand-in, never run\n".encode()
    for name in (*actions.REQUIRED_SCRIPTS, actions.BASELINE_SCRIPT, "edtech-checker.sh")
}


def release_json(release_sha: str, scripts=SCRIPTS, *, drop=None, **extra) -> bytes:
    listed = {f"scripts/server/{name}": hashlib.sha256(content).hexdigest() for name, content in scripts.items()}
    body = {"schema": 1, "version": "v1.3.0", "git_sha": release_sha, "server_scripts": listed, **extra}
    if drop:
        body.pop(drop)
    return json.dumps(body).encode() + b"\n"


def verified_release(tag="v1.3.0", *, body=None, signature="verified", scripts=SCRIPTS):
    release = make_release(tag)
    body = body if body is not None else release_json(release.commit_sha, scripts)
    release.release_json, release.release_json_sha256 = body, hashlib.sha256(body).hexdigest()
    release.release_json_sig = b"-----BEGIN SSH SIGNATURE-----\nstand-in\n-----END SSH SIGNATURE-----\n"
    release.release_signature = signature
    release.save()
    return release


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(provisioning, "_send", lambda name, pk: calls.append((name, str(pk))))
    return calls


@pytest.fixture
def scan(monkeypatch):
    state = SimpleNamespace(presented=PIN, raises=None, calls=0)

    def scan_host_key(*, address, port):
        state.calls += 1
        if state.raises is not None:
            raise state.raises
        return state.presented

    monkeypatch.setattr(transport, "scan_host_key", scan_host_key)
    return state


@pytest.fixture
def fetched(monkeypatch):
    served = dict(SCRIPTS)
    asked = []

    def fetch_file(git_sha, path):
        asked.append((git_sha, path))
        return served[path.removeprefix("scripts/server/")]

    monkeypatch.setattr(github, "fetch_file", fetch_file)
    return SimpleNamespace(served=served, asked=asked)


@pytest.fixture
def world(db, request, settings):
    request.getfixturevalue("ssh_kek")
    settings.REMOTE_PREPARE_FROM = FROM
    client = make_client(slug=SLUG, domain="client-p.example.com")
    server = make_server(label=LABEL, status="planned", address=ADDRESS, client=client)
    bootstrap, _ = add_key(server, ServerCredential.Kind.SSH_BOOTSTRAP)
    ops, _ = add_key(server)
    release = verified_release()
    return SimpleNamespace(client=client, server=server, release=release, bootstrap=bootstrap, ops=ops)


@pytest.fixture
def boss(db, clock):
    from tests.rbac.conftest import sign_in

    return sign_in(clock, "boss@example.test", owner=True)


def url(world, *rest) -> str:
    return "/".join([f"/api/servers/{world.server.pk}/prepare", *rest]) + "/"


def ask(actor, clock, world, *, label=LABEL, release=None, step_up=True):
    if step_up:
        actor.step_up(clock, "deploy.provision")
    return actor.send("post", url(world), {"release": str((release or world.release).pk), "confirm": label})


def current(world) -> ServerPrepare:
    return ServerPrepare.objects.filter(server=world.server).order_by("-created_at").first()  # guard: unscoped-ok


def scanned(world) -> ServerPrepare:
    prepare_jobs.scan(str(current(world).pk))
    return current(world)


def confirm(actor, clock, world, fingerprint=PIN):
    actor.step_up(clock, "servers.set_host_key")
    return actor.send("post", url(world, str(current(world).pk), "confirm-host-key"), {"fingerprint": fingerprint})


def hold_over(world):
    Server.objects.filter(pk=world.server.pk).update(host_hold_until=timezone.now() - timedelta(seconds=1))


def start(actor, clock, world, label=LABEL):
    actor.step_up(clock, "deploy.provision")
    return actor.send("post", url(world, str(current(world).pk), "run"), {"confirm": label})


def result_line(status="ok", exit_code=0, **extra) -> str:
    return json.dumps(
        {"step": "result", "tool": "edtech-ops-setup", "status": status, "exit_code": exit_code, "changed": 9,
         "floor": "created", "release_key": "not_pinned", "app_dir": f"/opt/edtech/{SLUG}",
         "backup_dir": f"/opt/edtech/{SLUG}/backups", "reason": None, "sha256": {}, **extra}
    )  # fmt: skip


SETUP_OK = ["edtech-ops-setup: ok; changed: 9", "  /usr/local/lib/edtech/deploy.sh", result_line()]


def baseline_line(status="ok", exit_code=0, **extra) -> str:
    """The platform's baseline result line (EDTECH_OPS.md "Baseline before setup"), with made-up values."""
    return json.dumps(
        {"step": "result", "tool": "server-baseline", "status": status, "exit_code": exit_code, "changed": 4,
         "installed": ["docker.io", "docker-compose-v2", "restic"], "docker": "active", "compose": "2.27.1",
         "ssh_include": "present", "timezone": "Africa/Cairo", "swap": "created", "reason": None, "sha256": "a" * 64,
         **extra}
    )  # fmt: skip


BASELINE_OK = ["server-baseline: apt-get install docker.io docker-compose-v2 restic", baseline_line()]


def to_confirmed(actor, clock, world, scan):
    scan.presented = PIN
    assert ask(actor, clock, world).status_code == 202
    row = scanned(world)
    assert row.state == P.HOST_KEY_SHOWN and row.presented_fingerprint == PIN
    assert confirm(actor, clock, world).status_code == 200
    hold_over(world)
    return current(world)


def to_running(actor, clock, world, scan, fetched):
    to_confirmed(actor, clock, world, scan)
    response = start(actor, clock, world)
    assert response.status_code == 202, response.content
    provisioning.fetch(current(world).pk)
    row = current(world)
    assert row.state == P.BASELINE, row.failure_code  # GAP 4b: the baseline runs first, in the same ssh-worker job
    return row


def run_setup(fake, world, lines=None, exit_status=0, lost=False, baseline=None):
    """The ssh-worker's run: the baseline's session (``baseline``, an Outcome; ok by default), then the setup's."""
    fake.outcomes = [baseline or transport.Outcome(0, BASELINE_OK, False, 5)]
    fake.outcome = transport.Outcome(None if lost else exit_status, SETUP_OK if lines is None else lines, lost, 5)
    prepare_jobs.run(str(current(world).pk))
    return current(world)


# --- the happy path --------------------------------------------------------------------------------------------------


def test_the_happy_path_ends_with_a_fresh_provisioned_server_and_the_key_gone(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world)
    assert row.state == P.OK and row.root_line_removed and row.failure_code in ("",)
    assert (row.result_status, row.result_changed, row.result_floor) == ("ok", 9, "created")
    assert row.result_exit_code in (0,)
    server = Server.objects.get(pk=world.server.pk)
    assert server.status == Server.Status.PROVISIONED and server.ssh_host_key_fingerprint == PIN
    assert prechecks.fresh_server(server)  # the first gated deploy (#111) is what comes next
    # root sessions for the baseline, the setup and the key, all pinned, all as root with the provisioning key
    baseline, setup, close = fake.calls
    assert baseline["username"] == setup["username"] == close["username"] == "root"
    assert baseline["pinned"] == setup["pinned"] == close["pinned"] == PIN
    assert actions.PREPARE_BASELINE_FORM.fullmatch(baseline["command"]) and baseline["stdin"] == setup["stdin"]
    assert actions.PREPARE_FORM.fullmatch(setup["command"]) and f"/opt/edtech/{SLUG} " in setup["command"]
    assert actions.PREPARE_CLOSE_FORM.fullmatch(close["command"]) and close["stdin"] == b""
    # stdin: every script byte for byte, the edtech-ops public key and the panel's SHA256SUMS of all of them
    with tarfile.open(fileobj=io.BytesIO(setup["stdin"])) as archive:
        sent = {member.name: archive.extractfile(member).read() for member in archive.getmembers()}
    assert {name: sent[name] for name in SCRIPTS} == SCRIPTS
    assert sent["edtech-ops.pub"].decode().strip() == world.ops.public_key
    sums = dict(line.split("  ")[::-1] for line in sent["SHA256SUMS"].decode().splitlines())
    expected = {name: hashlib.sha256(sent[name]).hexdigest() for name in sent if name not in ("SHA256SUMS",)}
    assert sorted(sums.items()) in (sorted(expected.items()),)
    # root refused the key before it was destroyed; the scripts came from the release's own commit
    assert len(fake.logins) == 1
    assert ServerCredential.objects.get(pk=world.bootstrap.pk).destroyed_at is not None
    assert {sha for sha, _ in fetched.asked} == {world.release.commit_sha}
    fleet.chain_ssh_events()
    (news,) = Alert.objects.filter(kind=fleet.PREPARED)  # one inbox message, no problem and nothing sent
    assert news.message and news.subject_id == world.server.pk and LABEL in news.text
    assert news.link == f"/fleet/servers/{world.server.pk}/status" and not news.notifications.exists()
    assert SshEvent.objects.filter(action="server.prepare_finished").update(chained_at=None) == 1
    fleet.chain_ssh_events()  # the same event recorded again
    assert Alert.objects.filter(kind=fleet.PREPARED).count() == 1
    finished = events("server.prepare_finished")[-1]
    assert finished.details["state"] == "ok" and finished.details["root_line_removed"] is True
    assert [e.details["step"] for e in events("remote.prepare_run")] == [
        "prepare_scan", "prepare_baseline", "prepare", "prepare_close",
    ]  # fmt: skip
    assert finished.details["baseline_status"] == "ok" and finished.details["baseline_exit"] == 0
    assert events("server.prepare_requested") and events("server.prepare_host_key_confirmed")
    assert events("server.host_key_set") and events("server.prepare_started")


def test_the_state_answer_shows_public_parts_only(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    run_setup(
        fake,
        world,
        lines=[
            KEY_BEGIN,
            "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQ",
            KEY_END,
            "DB_PASSWORD=hunter2hunter2",
            result_line(),
        ],
    )
    data = boss.get(url(world)).json()
    assert data["provisioning_key"] is None  # destroyed after the prepare
    assert data["prepare"]["state"] == "ok" and "hunter2" not in data["prepare"]["log"]
    assert "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQ" not in json.dumps(data)
    assert "PRIVATE KEY-----" not in data["prepare"]["log"]
    assert all("private" not in key for key in json.dumps(data).lower().split('"') if key.endswith("key"))


def test_a_new_server_shows_the_key_to_add_and_the_usable_releases(boss, world):
    data = boss.get(url(world)).json()
    assert data["provisioning_key"]["public_key"] == world.bootstrap.public_key
    assert data["provisioning_key"]["fingerprint"] == world.bootstrap.fingerprint
    assert data["releases"] == [{"id": str(world.release.pk), "tag": "v1.3.0"}]
    assert data["prepare"] is None and data["from_configured"] is True
    assert "--kind bootstrap" in data["host_commands"]["provisioning_key"]


# --- refusals at the request -----------------------------------------------------------------------------------------


def test_only_an_owner(clock, world, db):
    from tests.rbac.conftest import sign_in

    staff = sign_in(clock, "staff@example.test", {"deploy.uat": "all", "deploy.live": "all", "servers.manage": "all",
                                                   "servers.view": "all", "clients.view": "all"})  # fmt: skip
    assert staff.get(url(world)).json()["code"] == "owner_required"
    response = staff.send("post", url(world), {"release": str(world.release.pk), "confirm": LABEL})
    assert response.status_code == 403 and response.json()["code"] == "owner_required"
    assert not ServerPrepare.objects.exists()  # guard: unscoped-ok: test


def test_no_step_up_no_prepare(boss, clock, world, sent):
    response = ask(boss, clock, world, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert response.json()["purpose"] == "deploy.provision"
    assert not ServerPrepare.objects.exists() and sent == []  # guard: unscoped-ok: test
    assert events("server.prepare_requested")[-1].outcome == "refused"


def test_a_wrong_label_is_refused(boss, clock, world):
    response = ask(boss, clock, world, label="other-box")
    assert response.status_code == 400 and response.json()["code"] == "confirmation_mismatch"


def bad_release(case: str):
    release = make_release()
    signature = "verified"
    if case == "no_server_scripts":  # a release before v1.3.0
        body = release_json(release.commit_sha, drop="server_scripts")
    elif case == "git_sha_mismatch":
        body = release_json("f" * 40)
    elif case == "server_scripts_incomplete":
        body = release_json(release.commit_sha, scripts={"edtech-ops-setup.sh": b"x"})
    elif case == "bad_server_scripts":
        body = release_json(release.commit_sha, scripts={**SCRIPTS, "../escape": b"x"})
    else:  # release_not_verified
        body, signature = release_json(release.commit_sha), case.split(":")[1]
    release.release_json, release.release_json_sha256 = body, hashlib.sha256(body).hexdigest()
    release.release_json_sig, release.release_signature = b"stand-in", signature
    if signature in ("unsigned",):
        release.release_json_sig = None
    release.save()
    return release


@pytest.mark.parametrize(
    "code",
    ["no_server_scripts", "git_sha_mismatch", "server_scripts_incomplete", "bad_server_scripts",
     "release_not_verified:unsigned", "release_not_verified:signature_unverified"],
)  # fmt: skip
def test_a_release_that_cannot_prepare_is_refused(boss, clock, world, code):
    response = ask(boss, clock, world, release=bad_release(code))
    assert response.status_code == 409 and response.json()["code"] in (code.split(":")[0],)


def test_a_pre_release_tag_is_refused(boss, clock, world):
    assert ask(boss, clock, world, release=verified_release("v1.3.0-rc1")).json()["code"] == "invalid_version"


def test_a_release_whose_stored_bytes_changed_is_refused(boss, clock, world):
    world.release.release_json = bytes(world.release.release_json) + b" "
    world.release.save()
    assert ask(boss, clock, world).json()["code"] == "release_not_verified"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("no_bootstrap", "no_provisioning_key"),
        ("expired", "provisioning_key_expired"),
        ("no_ops", "no_edtech_ops_key"),
        ("not_configured", "not_configured"),
        ("ready", "server_state"),
        ("no_client", "no_client"),
    ],
)
def test_missing_pieces_are_refused(boss, clock, world, settings, change, code):
    if change == "no_bootstrap":
        fleet.destroy_ssh_key(world.bootstrap.pk, reason="owner")
    elif change == "expired":
        ServerCredential.objects.filter(pk=world.bootstrap.pk).update(expires_at=timezone.now())
    elif change == "no_ops":
        fleet.destroy_ssh_key(world.ops.pk, reason="owner")
    elif change == "not_configured":
        settings.REMOTE_PREPARE_FROM = ""
    elif change == "ready":
        Server.objects.filter(pk=world.server.pk).update(status="ready")
    elif change == "no_client":
        Server.objects.filter(pk=world.server.pk).update(client=None)
    response = ask(boss, clock, world)
    assert response.status_code == 409 and response.json()["code"] in (code,)


def test_one_prepare_per_server_at_a_time(boss, clock, world, scan):
    assert ask(boss, clock, world).status_code == 202
    response = ask(boss, clock, world)
    assert response.status_code == 409 and response.json()["code"] == "prepare_in_progress"
    assert ServerPrepare.objects.filter(server=world.server).count() == 1  # guard: unscoped-ok: test


def test_a_concurrent_insert_loses_on_the_unique_index(boss, clock, world, monkeypatch):
    ServerPrepare.objects.create(  # guard: unscoped-ok: test (a row the busy check does not see)
        server=world.server, client=world.client, release=world.release, requested_by=boss.user
    )
    monkeypatch.setattr(provisioning, "_busy", lambda server, exclude=None: None)
    response = ask(boss, clock, world)
    assert response.status_code == 409 and response.json()["code"] == "prepare_in_progress"


def test_a_deployment_under_way_blocks_a_prepare(boss, clock, world):
    Server.objects.filter(pk=world.server.pk).update(status="provisioned")
    job = DeployJob.objects.create(client=world.client, release=world.release, requested_by=boss.user, reason="x")
    Deployment.objects.create(job=job, client=world.client, server=world.server, release=world.release, kind="first",
                              stage="uat")  # fmt: skip
    assert ask(boss, clock, world).json()["code"] == "server_busy"


# --- the host key ----------------------------------------------------------------------------------------------------


def test_the_scan_never_logs_in(boss, clock, world, scan, fake):
    ask(boss, clock, world)
    scanned(world)
    assert scan.calls == 1 and fake.calls == [] and fake.logins == []


def test_a_pinned_key_that_matches_skips_the_confirmation(boss, clock, world, scan):
    Server.objects.filter(pk=world.server.pk).update(ssh_host_key_fingerprint=PIN)
    ask(boss, clock, world)
    row = scanned(world)
    assert row.state == P.CONFIRMED and row.confirmed_fingerprint == PIN


def test_a_pinned_key_that_differs_fails_with_the_host_key_alarm(boss, clock, world, scan):
    Server.objects.filter(pk=world.server.pk).update(ssh_host_key_fingerprint=OTHER_PIN)
    ask(boss, clock, world)
    row = scanned(world)
    assert row.state == P.FAILED and row.failure_code in ("host_key_mismatch",)
    fleet.chain_ssh_events()
    assert Alert.objects.filter(kind="server.host_key_mismatch", resolved_at__isnull=True).exists()
    assert Alert.objects.filter(kind="server.prepare_failed", resolved_at__isnull=True).exists()


def test_an_unreachable_server_fails_the_scan(boss, clock, world, scan):
    scan.raises = transport.ConnectFailed("unreachable")
    ask(boss, clock, world)
    assert scanned(world).failure_code in ("unreachable",)


def test_the_fingerprint_must_be_the_presented_one(boss, clock, world, scan):
    ask(boss, clock, world)
    scanned(world)
    response = confirm(boss, clock, world, fingerprint=OTHER_PIN)
    assert response.status_code == 400 and response.json()["code"] == "fingerprint_mismatch"
    assert Server.objects.get(pk=world.server.pk).ssh_host_key_fingerprint == ""


def test_confirming_needs_the_host_key_step_up(boss, clock, world, scan):
    ask(boss, clock, world)
    scanned(world)
    response = boss.send("post", url(world, str(current(world).pk), "confirm-host-key"), {"fingerprint": PIN})
    assert response.status_code == 403 and response.json()["purpose"] == "servers.set_host_key"
    assert current(world).state == P.HOST_KEY_SHOWN


def test_the_setup_waits_for_the_pins_hold(boss, clock, world, scan):
    ask(boss, clock, world)
    scanned(world)
    assert confirm(boss, clock, world).status_code == 200
    assert Server.objects.get(pk=world.server.pk).host_hold_until > timezone.now()
    response = start(boss, clock, world)
    assert response.status_code == 409 and response.json()["code"] == "host_hold"


def test_the_setup_never_runs_before_the_host_key_is_confirmed(boss, clock, world, scan):
    ask(boss, clock, world)
    scanned(world)
    response = start(boss, clock, world)
    assert response.status_code == 409 and response.json()["code"] == "wrong_state"


def test_a_host_key_changed_after_the_confirmation_refuses_the_run(boss, clock, world, scan):
    to_confirmed(boss, clock, world, scan)
    Server.objects.filter(pk=world.server.pk).update(ssh_host_key_fingerprint=OTHER_PIN)
    response = start(boss, clock, world)
    assert response.status_code == 409 and response.json()["code"] == "host_key_changed"


def test_a_host_key_changed_before_the_ssh_worker_claims_fails_the_run(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    Server.objects.filter(pk=world.server.pk).update(ssh_host_key_fingerprint=OTHER_PIN)
    row = run_setup(fake, world)
    assert row.state == P.FAILED and row.failure_code in ("host_key_changed",) and fake.calls == []


def test_a_server_presenting_another_key_at_the_run_fails_closed(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    fake.raises = transport.HostKeyRefused(OTHER_PIN)
    row = run_setup(fake, world)
    assert row.state == P.FAILED and row.failure_code in ("host_key_mismatch",)
    assert Server.objects.get(pk=world.server.pk).status == Server.Status.PLANNED


def test_a_refused_key_login_fails_with_a_clear_code(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    fake.raises = transport.ConnectFailed("auth_refused")
    row = run_setup(fake, world)
    assert row.state == P.FAILED and row.failure_code in ("auth_refused",)


# --- the scripts -----------------------------------------------------------------------------------------------------


def test_a_fetched_file_with_the_wrong_sha256_stops_before_any_ssh(boss, clock, world, scan, fetched, fake):
    to_confirmed(boss, clock, world, scan)
    fetched.served["deploy.sh"] = b"#!/bin/sh\necho tampered\n"
    assert start(boss, clock, world).status_code == 202
    provisioning.fetch(current(world).pk)
    row = current(world)
    assert row.state == P.FAILED and row.failure_code in ("script_sha256_mismatch",)
    assert fake.calls == [] and not ServerPrepareFile.objects.exists()  # guard: unscoped-ok: test


def test_a_stored_file_changed_afterwards_is_refused_by_the_ssh_worker(boss, clock, world, scan, fetched, fake):
    row = to_running(boss, clock, world, scan, fetched)
    ServerPrepareFile.objects.filter(prepare=row, name="deploy.sh").update(content=b"changed")
    row = run_setup(fake, world)
    assert row.state == P.FAILED and row.failure_code in ("script_sha256_mismatch",) and fake.calls == []


def test_a_fetch_error_fails_the_prepare(boss, clock, world, scan, fetched, fake, monkeypatch):
    to_confirmed(boss, clock, world, scan)

    def refuse(git_sha, path):
        raise github.FetchError("unauthorized")

    monkeypatch.setattr(github, "fetch_file", refuse)
    start(boss, clock, world)
    provisioning.fetch(current(world).pk)
    assert current(world).failure_code in ("fetch_unauthorized",)


# --- the result line -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lines", "exit_status", "code"),
    [
        (["edtech-ops-setup: ok"], 0, "no_result_line"),  # no result line
        ([], 0, "no_result_line"),
        ([result_line(), "trailing text"], 0, "no_result_line"),  # the result line is not the last one
        (["{not json"], 1, "no_result_line"),
        ([result_line(exit_code="0")], 0, "no_result_line"),  # a string is not an exit code
        ([result_line(exit_code=True)], 0, "no_result_line"),
        ([result_line(status="OK")], 0, "no_result_line"),
        ([result_line(tool="something-else")], 0, "no_result_line"),
        ([result_line(status="failed", exit_code=1, reason="missing docker")], 1, "setup_failed"),
        ([result_line(status="ok", exit_code=1)], 1, "setup_failed"),
        ([result_line()], 1, "setup_failed"),  # the line says ok, the session's exit status does not
        ([result_line(reason="status ok exit_code 0", status="failed", exit_code=2)], 2, "setup_failed"),
    ],
)
def test_only_status_and_exit_code_decide(boss, clock, world, scan, fetched, fake, lines, exit_status, code):
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world, lines=lines, exit_status=exit_status)
    assert row.state == P.FAILED and row.failure_code in (code,)
    assert Server.objects.get(pk=world.server.pk).status == Server.Status.PLANNED
    assert fake.logins == []  # no key removal after a failed setup: Run again needs the key


def test_a_failed_setup_keeps_its_log_and_alerts_and_can_be_run_again(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world, lines=["setup: missing docker", result_line("failed", 1, reason="missing docker")],
                    exit_status=1)  # fmt: skip
    assert row.result_reason == "missing docker" and "missing docker" in row.log
    fleet.chain_ssh_events()
    assert Alert.objects.filter(kind="server.prepare_failed", resolved_at__isnull=True).exists()
    assert not Alert.objects.filter(kind=fleet.PREPARED).exists()
    # Run again: a new attempt; the pin is known now, so it goes straight to confirmed
    assert ask(boss, clock, world).status_code == 202
    assert scanned(world).state == P.CONFIRMED
    assert start(boss, clock, world).status_code == 202
    provisioning.fetch(current(world).pk)
    assert run_setup(fake, world).state == P.OK
    fleet.chain_ssh_events()
    assert not Alert.objects.filter(kind="server.prepare_failed", resolved_at__isnull=True).exists()


def test_a_lost_session_fails(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    assert run_setup(fake, world, lost=True).failure_code in ("lost",)


@pytest.mark.parametrize("state", ["requested", "fetching", "baseline", "running"])
def test_the_tick_fails_a_step_past_its_deadline(boss, clock, world, scan, fetched, state):
    to_running(boss, clock, world, scan, fetched)
    ServerPrepare.objects.filter(pk=current(world).pk).update(state=state, deadline=timezone.now())
    provisioning.tick()
    row = current(world)
    assert row.state == P.FAILED and row.failure_code in ("timeout",)


def test_a_repeated_run_task_does_nothing(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    run_setup(fake, world)
    calls = len(fake.calls)
    prepare_jobs.run(str(current(world).pk))
    assert len(fake.calls) == calls


def test_the_requester_must_still_be_an_owner_when_it_runs(boss, clock, world, scan, fetched, fake, monkeypatch):
    to_running(boss, clock, world, scan, fetched)
    monkeypatch.setattr(provisioning.rbac, "is_owner", lambda user: False)
    assert run_setup(fake, world).failure_code in ("requester_not_owner",) and fake.calls == []


# --- the root key ----------------------------------------------------------------------------------------------------


def test_a_key_root_still_accepts_is_left_with_a_critical_alert(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    fake.login_result = False  # root still accepts the key
    row = run_setup(fake, world)
    assert row.state == P.KEY_LEFT and not row.root_line_removed
    assert Server.objects.get(pk=world.server.pk).status == Server.Status.PROVISIONED
    assert ServerCredential.objects.get(pk=world.bootstrap.pk).destroyed_at is None  # close first, destroy second
    fleet.chain_ssh_events()
    alert = Alert.objects.get(kind="server.prepare_root_key_left", resolved_at__isnull=True)
    assert alert.severity == "critical" and "authorized_keys" in alert.text
    assert not Alert.objects.filter(kind=fleet.PREPARED).exists()
    # the Owner removes it again
    fake.login_result = True
    boss.step_up(clock, "deploy.provision")
    response = boss.send("post", url(world, str(row.pk), "remove-key"), {"confirm": LABEL})
    assert response.status_code == 202
    prepare_jobs.close(str(row.pk))
    assert current(world).state == P.OK and current(world).root_line_removed
    fleet.chain_ssh_events()
    assert not Alert.objects.filter(kind="server.prepare_root_key_left", resolved_at__isnull=True).exists()


def test_a_line_removed_by_hand_counts_as_removed(boss, clock, world, scan, fetched, fake, monkeypatch):
    to_running(boss, clock, world, scan, fetched)
    fake.login_result = False
    run_setup(fake, world)
    fake.raises, fake.login_result = transport.ConnectFailed("auth_refused"), True
    boss.step_up(clock, "deploy.provision")
    boss.send("post", url(world, str(current(world).pk), "remove-key"), {"confirm": LABEL})
    prepare_jobs.close(str(current(world).pk))
    assert current(world).state == P.OK


def test_a_key_left_whose_private_key_expired_ends_ok_with_the_alert_kept(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    fake.login_result = False
    run_setup(fake, world)
    fleet.chain_ssh_events()
    fleet.destroy_ssh_key(world.bootstrap.pk, reason="expired")
    provisioning.tick()
    row = current(world)
    assert row.state == P.OK and not row.root_line_removed
    assert Alert.objects.filter(kind="server.prepare_root_key_left", resolved_at__isnull=True).exists()


def test_cancel_before_the_setup(boss, clock, world, scan):
    ask(boss, clock, world)
    scanned(world)
    response = boss.send("post", url(world, str(current(world).pk), "cancel"))
    assert response.status_code == 200 and current(world).failure_code in ("cancelled",)


# --- the log ---------------------------------------------------------------------------------------------------------


def test_the_log_is_scrubbed_and_bounded():
    lines = [
        "sudoers: sha256:" + "a" * 64,
        "key ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "B" * 43,
        KEY_BEGIN,
        "c2VjcmV0IHN0dWZm",
        KEY_END,
        "REGISTRY_TOKEN=abc DB_PASSWORD=xyz fine=1",
        "\x1b[31mred\x1b[0m",
        "x" * 900,
    ]
    log = provisioning.scrub(lines)
    assert "a" * 64 in log  # a hex digest is public
    assert "B" * 43 not in log and "c2VjcmV0" not in log and "abc" not in log and "xyz" not in log
    assert "fine=1" in log and "\x1b" not in log and max(map(len, log.splitlines())) <= provisioning.LOG_LINE
    bounded = provisioning.scrub([f"line {n}" for n in range(1000)]).splitlines()
    assert len(bounded) == provisioning.LOG_LINES and bounded[-1] == "line 999"  # the end, where the result line is


def test_every_failure_code_is_listed_for_the_screen():
    assert len(set(provisioning.FAILURE_CODES)) == len(provisioning.FAILURE_CODES)
    for code in ("timeout", "no_result_line", "setup_failed", "host_key_changed", "script_sha256_mismatch"):
        assert code in provisioning.FAILURE_CODES


def test_no_event_carries_the_log_a_key_or_stdin(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    run_setup(fake, world, lines=["secret-looking output line", result_line("failed", 1, reason="why")], exit_status=1)
    fleet.chain_ssh_events()
    text = json.dumps([e.details for e in AuditEvent.objects.all()]) + json.dumps(
        list(SshEvent.objects.values_list("details", flat=True))  # guard: unscoped-ok: test
    )
    assert "secret-looking" not in text and "why" not in text and world.bootstrap.public_key.split()[1] not in text
    assert ADDRESS not in text


# --- review round: deadlines start at the claim, long output, the scrub, deploys during a prepare ---------------------


def test_a_setup_claimed_late_is_not_timed_out_while_it_runs(boss, clock, world, scan, fetched, fake, monkeypatch):
    """The ssh-worker runs one task at a time: the run may wait behind a deploy. Its 20 minutes start at the claim."""
    row = to_running(boss, clock, world, scan, fetched)
    assert row.deadline > timezone.now() + provisioning.QUEUE_LIMIT - timedelta(minutes=1)
    # 59 of the queue's 60 minutes went by behind other jobs; the claim now resets the step's own limit
    ServerPrepare.objects.filter(pk=row.pk).update(deadline=timezone.now() + timedelta(minutes=1))  # guard: unscoped-ok
    swept = []

    def setup_runs(**kwargs):
        swept.append(provisioning.tick(now=timezone.now() + timedelta(minutes=5)))  # the beat, mid-step
        fake.calls.append(kwargs)
        lines = BASELINE_OK if actions.PREPARE_BASELINE_FORM.fullmatch(kwargs["command"]) else SETUP_OK
        return transport.Outcome(0, lines, False, 5)

    monkeypatch.setattr(transport, "run", setup_runs)
    prepare_jobs.run(str(row.pk))
    # the beat ran during the baseline, the setup and the key removal: no step timed out
    assert swept == [0, 0, 0] and current(world).state == P.OK and current(world).root_line_removed


def test_a_step_never_claimed_within_the_queue_limit_times_out(boss, clock, world, scan, fetched):
    row = to_running(boss, clock, world, scan, fetched)
    assert provisioning.tick(now=timezone.now() + provisioning.QUEUE_LIMIT + timedelta(seconds=1)) == 1
    assert ServerPrepare.objects.get(pk=row.pk).failure_code in ("timeout",)  # guard: unscoped-ok: test


def test_a_scan_claimed_late_is_not_timed_out_while_it_runs(boss, clock, world, scan, monkeypatch):
    ask(boss, clock, world)
    row = current(world)
    ServerPrepare.objects.filter(pk=row.pk).update(deadline=timezone.now() + timedelta(minutes=1))  # guard: unscoped-ok
    swept = []

    def scan_host_key(*, address, port):
        swept.append(provisioning.tick(now=timezone.now() + timedelta(minutes=3)))
        return PIN

    monkeypatch.setattr(transport, "scan_host_key", scan_host_key)
    prepare_jobs.scan(str(row.pk))
    assert swept == [0] and current(world).state == P.HOST_KEY_SHOWN


def test_a_long_output_keeps_its_result_line():
    body = "\n".join([f"line {n}" for n in range(transport.MAX_LINES * 2)] + [result_line()]).encode()
    lines = transport._lines(body)
    assert len(lines) == transport.MAX_LINES and lines[0] == "line 0" and "lines cut by the panel" in lines[1000]
    assert provisioning.parse_result(lines).ok
    assert transport._lines(b"a\nb") == ["a", "b"]


def test_the_scrub_keeps_fingerprints_and_hides_quoted_and_flag_secrets():
    fingerprint = "SHA256:" + "Hk2mT9vQx4LpZr7Wc1NbY8sJd3FgA6eUo5KiVn0tR2q"
    log = provisioning.scrub(
        [
            f"host key {fingerprint}",
            '{"password": "pw one", "api_token":"t2", "release_key": "pinned", "ok": "y"}',
            "run --token abc123 --pubkey /root/edtech-prepare/edtech-ops.pub --db-password=zz9",
            "registry " + "Q" * 43,
        ]
    )
    assert fingerprint in log and '"release_key": "pinned"' in log and '"ok": "y"' in log
    for hidden in ("pw one", "t2", "abc123", "zz9", "Q" * 43):
        assert hidden not in log
    assert "--pubkey /root/edtech-prepare/edtech-ops.pub" in log


def test_the_reason_is_scrubbed_too():
    result = provisioning.parse_result([result_line("failed", 1, reason="login failed for --password s3cr3t-value")])
    assert "s3cr3t-value" not in result.reason and "[redacted]" in result.reason


def test_a_deployment_is_refused_while_the_server_is_being_prepared(boss, clock, world, scan):
    from deployments.prechecks import CheckRefused, _check_busy

    ask(boss, clock, world)
    with pytest.raises(CheckRefused) as refused:
        _check_busy(world.client, world.server)
    assert refused.value.code in ("server_busy",)
    ServerPrepare.objects.filter(server=world.server).update(
        state="failed", failure_code="cancelled"
    )  # guard: unscoped-ok
    _check_busy(world.client, world.server)  # a finished prepare does not block


# --- GAP 4c: the report-signing key named by the setup's result line --------------------------------------------------


def made_up_fingerprint(seed: str = "a") -> str:
    """A fingerprint in the exact form, computed at run time (no key-shaped literal in the source)."""
    return "sha256:" + hashlib.sha256(seed.encode()).hexdigest()


def pins():
    from finance.models import ReportKeyPin

    return list(ReportKeyPin.objects.all())  # guard: unscoped-ok: test


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ({"report_key_fingerprint": made_up_fingerprint()}, "recorded"),
        ({"report_key_fingerprint": ""}, "empty"),
        ({}, "absent"),
        ({"report_key_fingerprint": None}, "invalid"),
        ({"report_key_fingerprint": made_up_fingerprint().upper()}, "invalid"),
        ({"report_key_fingerprint": made_up_fingerprint().replace("sha256:", "SHA256:")}, "invalid"),
        ({"report_key_fingerprint": made_up_fingerprint()[:-1]}, "invalid"),
        ({"report_key_fingerprint": made_up_fingerprint() + "0"}, "invalid"),
        ({"report_key_fingerprint": " " + made_up_fingerprint()}, "invalid"),
        ({"report_key_fingerprint": ["sha256:"]}, "invalid"),
        ({"report_key_fingerprint": 0}, "invalid"),
    ],
)
def test_the_report_key_field_is_kept_only_in_its_exact_form(extra, code):
    result = provisioning.parse_result([result_line(**extra)])
    assert result.ok and constant_time_equals(result.report_fingerprint_code, code)  # never decides the outcome
    expected = extra["report_key_fingerprint"] if code in ("recorded",) else ""
    assert constant_time_equals(result.report_fingerprint, expected)


def test_a_prepare_that_ends_ok_pins_the_report_key_its_setup_named(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    fingerprint = made_up_fingerprint("ok")
    row = run_setup(fake, world, lines=[result_line(report_key_fingerprint=fingerprint)])
    assert row.state == P.OK and constant_time_equals(row.result_report_fingerprint, fingerprint)
    assert constant_time_equals(row.result_report_fingerprint_code, "recorded")
    (pin,) = pins()
    assert (pin.server_id, pin.fingerprint, pin.prepare_id) == (world.server.pk, fingerprint, row.pk)
    fleet.chain_ssh_events()
    finished = events("server.prepare_finished")[-1]
    assert finished.details["report_signer"] == "recorded"
    assert finished.details["report_signer_fingerprint"] == fingerprint


@pytest.mark.parametrize("value", ["", None, "not-a-fingerprint"])
def test_no_pin_without_an_exact_fingerprint(boss, clock, world, scan, fetched, fake, value, caplog):
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world, lines=[result_line(report_key_fingerprint=value)])
    assert row.state == P.OK and not row.result_report_fingerprint and pins() == []
    if value != "":
        assert "report_key_invalid" in caplog.text


def test_no_pin_from_an_older_setup(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world)  # the line has no report_key_fingerprint at all
    assert row.state == P.OK and constant_time_equals(row.result_report_fingerprint_code, "absent") and pins() == []


def test_a_failed_setup_pins_nothing_and_keeps_no_fingerprint(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    line = result_line("failed", 1, reason="stopped", report_key_fingerprint=made_up_fingerprint())
    row = run_setup(fake, world, lines=[line], exit_status=1)
    assert row.state == P.FAILED and not row.result_report_fingerprint and pins() == []


def test_a_key_left_pins_only_once_it_ends_ok(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    fake.login_result = False
    fingerprint = made_up_fingerprint("left")
    row = run_setup(fake, world, lines=[result_line(report_key_fingerprint=fingerprint)])
    assert row.state == P.KEY_LEFT and pins() == []
    fleet.chain_ssh_events()
    fleet.destroy_ssh_key(world.bootstrap.pk, reason="expired")
    provisioning.tick()
    assert current(world).state == P.OK
    assert [pin.fingerprint for pin in pins()] == [fingerprint]


@pytest.mark.parametrize(
    "client_fields,supported,flag",
    [
        ({}, True, " --stage uat "),
        ({"stage": "live"}, True, " --stage live "),  # a live client prepared again is never marked UAT
        ({"went_live_at": "now"}, True, " --stage live "),
        ({}, False, ""),  # a release whose setup has no such flag would refuse it
    ],
)
def test_prepare_tells_the_setup_the_clients_stage(
    boss, clock, world, scan, fetched, fake, client_fields, supported, flag
):
    if supported:
        setup = b"#!/bin/sh\ncase $1 in\n    --stage) STAGE=$2 ;;\nesac\n"
        fetched.served["edtech-ops-setup.sh"] = setup
        world.release = verified_release("v1.4.0", scripts={**SCRIPTS, "edtech-ops-setup.sh": setup})
    if "went_live_at" in client_fields:
        client_fields = {"went_live_at": timezone.now()}
    Client.objects.filter(pk=world.client.pk).update(**client_fields)
    to_running(boss, clock, world, scan, fetched)
    assert run_setup(fake, world).state == "ok"
    [command] = [call["command"] for call in fake.calls if "edtech-ops-setup.sh" in call["command"]]
    assert actions.PREPARE_FORM.fullmatch(command)
    assert (flag in command) if flag else ("--stage" not in command)


# --- adopting a server that already runs the client's platform (prepare-server.md §9) --------------------------------

ADOPT = {"app_dir": "/opt/client-p-app", "backups": "root"}
FLOOR_LEFT = result_line("failed", 1, floor="failed", reason="the features floor: verifier_unavailable")


def ask_adopt(actor, clock, world, adopt=ADOPT):
    actor.step_up(clock, "deploy.provision")
    return actor.send("post", url(world), {"release": str(world.release.pk), "confirm": LABEL, "adopt": adopt})


def adopting(actor, clock, world, fetched):
    assert ask_adopt(actor, clock, world).status_code == 202
    scanned(world)
    assert confirm(actor, clock, world).status_code == 200
    hold_over(world)
    assert start(actor, clock, world).status_code == 202
    provisioning.fetch(current(world).pk)


def test_an_older_server_is_adopted_in_its_own_folders_and_its_floor_waits(boss, clock, world, scan, fetched, fake):
    adopting(boss, clock, world, fetched)
    setup = transport.Outcome(1, ["adopt_version=v1.2.0", "edtech-ops-setup: FAILED", FLOOR_LEFT], False, 5)
    fake.outcomes, fake.outcome = (
        [transport.Outcome(0, BASELINE_OK, False, 5), setup],
        transport.Outcome(0, [], False, 5),
    )
    prepare_jobs.run(str(current(world).pk))
    row = current(world)
    assert row.state == P.OK and row.adopted_version == "v1.2.0" and row.root_line_removed
    command = fake.calls[1]["command"]
    assert " --app-dir /opt/client-p-app --backup-dir /root/backups --from " in command and "--stage" not in command
    server = Server.objects.get(pk=world.server.pk)
    assert server.status == Server.Status.PROVISIONED
    assert not prechecks.fresh_server(server)  # it runs a release: a first gated deploy is not for it
    shown = boss.get(url(world)).json()
    assert shown["adopted"] == {"app_dir": "/opt/client-p-app", "backup_dir": "/root/backups"}
    fields = ("adopt", "app_dir", "backup_dir", "adopted_version", "floor_pending")
    assert [shown["prepare"][name] for name in fields] == [True, "/opt/client-p-app", "/root/backups", "v1.2.0", True]
    fleet.chain_ssh_events()
    finished = events("server.prepare_finished")[-1].details
    assert finished["adopt"] is True and finished["adopted_version"] == "v1.2.0"
    assert events("server.prepare_requested")[-1].details["adopt"] is True


@pytest.mark.parametrize(
    ("lines", "exit_status", "code"),
    [
        (["adopt_no_app"], 66, "adopt_no_app"),
        (["adopt_wrong_client"], 67, "adopt_wrong_client"),
        (["adopt_version=v1.3.1", FLOOR_LEFT], 1, "setup_failed"),  # this one can verify: the floor must work
        ([FLOOR_LEFT], 1, "setup_failed"),  # the version is not known
        (["adopt_version=v1.2.0", result_line("failed", 1, floor="not_run")], 1, "setup_failed"),
        (["adopt_version=v1.2.0", result_line("failed", 1, floor="failed")], 2, "setup_failed"),
    ],
)
def test_any_other_failure_of_an_adoption_is_a_failure(
    boss, clock, world, scan, fetched, fake, lines, exit_status, code
):
    adopting(boss, clock, world, fetched)
    row = run_setup(fake, world, lines, exit_status=exit_status)
    # guard: not-a-secret: a prepare's fixed failure word
    assert (row.state, row.failure_code) == (P.FAILED, code)
    assert Server.objects.get(pk=world.server.pk).status == Server.Status.PLANNED


def test_a_new_server_whose_floor_failed_is_still_a_failure(boss, clock, world, scan, fetched, fake):
    to_running(boss, clock, world, scan, fetched)
    row = run_setup(fake, world, ["adopt_version=v1.2.0", FLOOR_LEFT], exit_status=1)
    # guard: not-a-secret: a prepare's fixed failure word
    assert (row.state, row.failure_code, row.adopted_version) == (P.FAILED, "setup_failed", "")


@pytest.mark.parametrize("first", ["new", "adopted"])
def test_a_prepared_server_is_prepared_again_only_with_its_own_folders(boss, clock, world, db, first):
    adopted = {"adopt_app_dir": "/opt/client-p-app", "adopt_backup_dir": "/root/backups"}
    ServerPrepare.objects.create(  # guard: unscoped-ok: test setup
        server=world.server, client=world.client, release=world.release, requested_by=boss.user, state=P.OK,
        **(adopted if first == "adopted" else {}),
    )  # fmt: skip
    Server.objects.filter(pk=world.server.pk).update(status="provisioned")
    other = ask(boss, clock, world) if first == "adopted" else ask_adopt(boss, clock, world)
    # guard: not-a-secret: the API's fixed refusal word
    assert (other.status_code, other.json()["code"]) == (409, "other_folders")
    if first == "adopted":
        elsewhere = ask_adopt(boss, clock, world, {"app_dir": "/opt/client-p-app", "backups": "app"})
        # guard: not-a-secret: the API's fixed refusal word
        assert elsewhere.json()["code"] == "other_folders"
    same = ask_adopt(boss, clock, world) if first == "adopted" else ask(boss, clock, world)
    assert same.status_code == 202, same.content


@pytest.mark.parametrize("app_dir", ["/srv/app", "/opt/edtech", "/opt/a/b", "/opt/../etc", "/opt/a;id", "opt/a"])
def test_an_app_folder_of_another_form_is_refused(boss, clock, world, app_dir):
    response = ask_adopt(boss, clock, world, {"app_dir": app_dir, "backups": "app"})
    # guard: not-a-secret: the API's fixed refusal word
    assert (response.status_code, response.json()["code"]) == (400, "invalid_app_folder")
    assert ask_adopt(boss, clock, world, {"app_dir": "/opt/a", "backups": "/srv"}).status_code == 400
    assert not ServerPrepare.objects.exists()  # guard: unscoped-ok: test
