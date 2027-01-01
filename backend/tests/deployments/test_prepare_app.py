"""Prepare's steps after the setup (docs/design/prepare-server.md §9): ``server-app.sh`` with the files the signed
release pins in ``server_files``, then ``server-env.sh`` and ``server-sites.sh``. SSH and GitHub are faked, as in
test_prepare; neutral names and addresses only."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from deployments import prechecks, provisioning
from deployments.models import ServerPrepare, ServerPrepareFile, ServerPrepareStage
from envbackup import services as envbackup
from features.models import SigningKey
from fleet import services as fleet
from fleet.models import AccessKey, AccessKeyPlacement, Client, Server, ServerCredential
from releases import github
from releases import services as releases
from releases.models import Release
from remote import actions, prepare_jobs, transport
from tests.accounts.conftest import make_user
from tests.fleet.conftest import make_server

from .conftest import events
from .test_prepare import (  # noqa: F401  (fixtures: boss, fetched, scan, world)
    BASELINE_OK,
    SCRIPTS,
    SETUP_OK,
    SLUG,
    ask,
    boss,
    current,
    fetched,
    move,
    release_json,
    run_setup,
    scan,
    start,
    to_confirmed,
    to_running,
    url,
    verified_release,
    world,
)

P = ServerPrepare.State
# the platform's own table (scripts/release.py SERVER_FILES), with stand-in contents
PATHS = {
    "compose": "docker-compose.prod.yml",
    "backup": "deploy/backup.sh",
    "offsite_backup": "deploy/offsite-restic.sh",
    "restore": "deploy/restore.sh",
    "client_config_example": "deploy/client-config.example.json",
    "nginx_site_frontend": "deploy/nginx/frontend.conf",
    "nginx_site_dashboard": "deploy/nginx/dashboard.conf",
    "nginx_site_api": "deploy/nginx/api.conf",
    "nginx_rate_limit": "deploy/nginx/rate-limit.conf",
    "nginx_default_deny": "deploy/nginx/00-default-deny.conf",
}
FILES = {role: f"# {path}: a stand-in\n".encode() for role, path in PATHS.items()}
STEPS = {
    name: f"#!/bin/sh\n# {name}: a stand-in, never run\n".encode()
    for name in ("server-app.sh", "server-env.sh", "server-sites.sh", "server-harden.sh")
}
WITH_APP = {**SCRIPTS, **STEPS}
REGISTRY, HOOKS = "registry.example.com/edtech", "https://hooks.example.com"
FEATURES_PUBLIC = "Ab_-" * 10 + "abc"
CONTACT = "certs@company.example"
RECOVERY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43
PERSON = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "B" * 42 + "A"


def entry(role, **changed) -> dict:
    digest = hashlib.sha256(FILES[role]).hexdigest()
    return {"path": PATHS[role], "sha256": digest, "mode": "0644", "dest": role, **changed}


def entries() -> list[dict]:
    return [entry(role) for role in PATHS]


def app_release(tag="v1.3.1", *, files=None, scripts=WITH_APP):
    release = verified_release(tag, scripts=scripts)
    body = release_json(release.commit_sha, scripts, server_files=entries() if files is None else files)
    release.release_json, release.release_json_sha256 = body, hashlib.sha256(body).hexdigest()
    release.save()
    return release


def app_line(status="ok", exit_code=0, **extra) -> str:
    """The platform's result line (EDTECH_OPS.md "server-app.sh (Prepare stage S3)"), with made-up values."""
    return json.dumps(
        {"step": "result", "tool": "server-app", "status": status, "exit_code": exit_code, "changed": 21,
         "reason": None, "deploy_user": "created", "sudo": "group", "password": "locked", "owner_keys": None,
         "media_owner": "1000:1000", "files": 10, "kept": [], "added": ["backend", "compose"], "sha256": "a" * 64,
         **extra}
    )  # fmt: skip


def env_line(status="ok", exit_code=0, **extra) -> str:
    """The platform's result line (EDTECH_OPS.md "server-env.sh (Prepare stage S4)"), with made-up values."""
    return json.dumps(
        {"step": "result", "tool": "server-env", "status": status, "exit_code": exit_code, "changed": 2, "reason": None,
         "env": "created", "env_prod": "created", "added": [], "kept": [], "sealed_sha256": None, "nproc": 4,
         "compose_config": "ok", "sha256": "a" * 64, **extra}
    )  # fmt: skip


def sites_line(status="ok", exit_code=0, **extra) -> str:
    """The platform's result line (EDTECH_OPS.md "server-sites.sh (Prepare stage S5)"), with made-up values."""
    names = ["client-p.example.com", "dashboard.client-p.example.com", "api.client-p.example.com"]
    return json.dumps(
        {"step": "result", "tool": "server-sites", "status": status, "exit_code": exit_code, "changed": 9,
         "reason": None, "dns": "ok", "sites": names, "kept": [], "added": names, "cert": "issued",
         "cert_expiry": "2027-03-28", "renew_dry_run": "ok", "reload": "done", "sha256": "a" * 64, **extra}
    )  # fmt: skip


PING_OK = json.dumps(
    {"step": "result", "tool": "edtech-ops-dispatch", "status": "ok", "exit_code": 0, "changed": 0, "reason": None,
     "verb": "ping"}
)  # fmt: skip


def harden_line(status="ok", exit_code=0, **extra) -> str:
    return json.dumps(
        {"step": "result", "tool": "server-harden", "status": status, "exit_code": exit_code, "changed": 5,
         "reason": None, "ufw": "enabled", "sshd": "hardened", "owner_keys": 1, "reload": "done", "sha256": "a" * 64,
         **extra}
    )  # fmt: skip


def outcome(lines, exit_status=0, lost=False) -> transport.Outcome:
    return transport.Outcome(None if lost else exit_status, lines, lost, 5)


@pytest.fixture
def apps(world, fetched, settings):  # noqa: F811
    """The world with a release that brings the app files, all served by the faked GitHub, and what the env
    files need."""
    settings.PANEL_REGISTRY_HOST, settings.PANEL_HOOKS_BASE_URL = REGISTRY, HOOKS
    settings.ENV_BACKUP_RECIPIENT, settings.ACME_CONTACT_EMAIL = RECOVERY + " company recovery key", CONTACT
    AccessKey.objects.create(  # guard: unscoped-ok: test
        name="Sara", public_line=PERSON, fingerprint="SHA256:" + "p" * 43, added_by=make_user("adder@example.test")[0]
    )
    SigningKey.objects.create(  # guard: unscoped-ok: test
        state="active", public_key=FEATURES_PUBLIC, fingerprint="sha256:" + "a" * 64, private_nonce=b"n" * 12,
        private_ciphertext=b"c" * 48,
    )  # fmt: skip
    world.release = app_release()
    fetched.served.update(WITH_APP)
    fetched.served.update({path: FILES[role] for role, path in PATHS.items()})
    return world


def run(fake, world, app=None, env=None, sites=None, ping=None, harden=None):  # noqa: F811
    """The ssh-worker's whole job: baseline, setup, the four steps (ok by default), then the key."""
    app = app or outcome(["server-app: ok; changed: 21", app_line()])
    env = env or outcome([".env: DB_NAME DB_PASSWORD", env_line()])
    sites = sites or outcome(["server-sites: ok; changed: 9", sites_line()])
    ping, harden = ping or outcome([PING_OK]), harden or outcome(["server-harden: ok; changed: 5", harden_line()])
    fake.outcomes = [outcome(BASELINE_OK), outcome(SETUP_OK), app, env, sites, ping, harden]
    fake.outcome = outcome(["removed"])
    prepare_jobs.run(str(current(world).pk))
    return current(world)


def stage(world) -> ServerPrepareStage:  # noqa: F811
    return ServerPrepareStage.objects.get(prepare=current(world), name="app")  # guard: unscoped-ok: test


# --- ok --------------------------------------------------------------------------------------------------------------


def test_the_app_step_runs_after_the_setup_with_the_signed_files(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps)
    assert row.state == P.OK and row.root_line_removed
    baseline, setup, app, _env, _sites, _ping, _harden, close = fake.calls
    assert app["username"] == "root" and app["pinned"] == setup["pinned"]
    assert app["command"] == actions.prepare_app_command(SLUG) and actions.PREPARE_CLOSE_FORM.fullmatch(
        close["command"]
    )
    with tarfile.open(fileobj=io.BytesIO(app["stdin"])) as archive:
        sent = {member.name: archive.extractfile(member).read() for member in archive.getmembers()}
    assert {role: sent[f"files/{role}"] for role in FILES} == FILES
    assert sent["server-app.sh"] == WITH_APP["server-app.sh"]
    # the list server-app.sh reads itself, in its own form: a sha256, two spaces, a role
    lines = sent["files/SHA256SUMS"].decode().splitlines()
    assert all(re.fullmatch(r"[a-fA-F0-9]{64} [ *]([a-z_]+)", line) for line in lines)
    pinned = {role: hashlib.sha256(content).hexdigest() for role, content in FILES.items()}
    assert dict(line.split("  ")[::-1] for line in lines) == pinned
    # the panel's own list names every file, that one included
    outer = dict(line.split("  ")[::-1] for line in sent["SHA256SUMS"].decode().splitlines())
    assert set(outer) == set(sent) - {"SHA256SUMS"}
    # the baseline and the setup never see them
    with tarfile.open(fileobj=io.BytesIO(setup["stdin"])) as archive:
        assert not [name for name in archive.getnames() if name.startswith("files/")]
    assert baseline["stdin"] == setup["stdin"]


def test_the_owner_sees_what_the_step_did(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    before = boss.get(url(apps)).json()["prepare"]
    assert before["stages"] == [] and before["steps_after_setup"] is True  # told before the first of them starts
    run(fake, apps)
    (shown, _env, _sites, _harden) = boss.get(url(apps)).json()["prepare"]["stages"]
    assert shown["name"] == "app" and shown["exit_status"] == 0 and not shown["lost"]
    assert shown["started_at"] and shown["finished_at"] and "server-app: ok" in shown["log"]
    assert shown["summary"] == {
        "status": "ok", "exit_code": 0, "changed": 21, "deploy_user": "created", "sudo": "group", "password": "locked",
        "media_owner": "1000:1000", "owner_keys": None, "files": 10, "kept": 0, "added": 2, "reason": "",
    }  # fmt: skip
    fleet.chain_ssh_events()
    finished = events("server.prepare_finished")[-1].details
    assert (finished["app_status"], finished["app_exit"], finished["app_changed"]) == ("ok", 0, 21)
    assert [e.details["step"] for e in events("remote.prepare_run")] == [
        "prepare_scan", "prepare_baseline", "prepare", "prepare_app", "prepare_env", "prepare_sites", "prepare_ping",
        "prepare_harden", "prepare_close",
    ]  # fmt: skip


def test_an_older_release_ends_after_the_setup_as_before(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
    assert boss.get(url(world)).json()["prepare"]["steps_after_setup"] is False
    row = run_setup(fake, world)
    assert row.state == P.OK and len(fake.calls) == 3
    assert not ServerPrepareStage.objects.exists()  # guard: unscoped-ok: test
    assert boss.get(url(world)).json()["prepare"]["stages"] == []


def test_the_worker_runs_the_steps_the_panel_decides_in_the_same_order():
    assert list(prepare_jobs.STAGES) == list(provisioning.STAGES) == list(ServerPrepareStage.Name.values)


# --- failed, lost, garbled -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (outcome([app_line("failed", 1, reason="uid 1000 is taken by ubuntu")], 1), "app_failed"),
        (outcome([app_line()], 1), "app_failed"),
        (outcome([app_line("ok", 2)], 0), "app_failed"),
        (outcome([], lost=True), "app_lost"),
        (outcome([]), "app_no_result"),
        (outcome([app_line(), "more text"]), "app_no_result"),
        (outcome([app_line(exit_code="0")]), "app_no_result"),
        (outcome([SETUP_OK[-1]]), "app_no_result"),  # the setup's line is not this step's
    ],
)
def test_a_step_that_did_not_end_ok_stops_the_prepare(boss, clock, apps, scan, fetched, fake, answer, code):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps, app=answer)
    assert row.state == P.FAILED and row.failure_code in (code,)
    assert len(fake.calls) == 3 and fake.logins == []  # root's key stays: "Run again" needs it
    assert ServerCredential.objects.get(pk=apps.bootstrap.pk).destroyed_at is None
    assert Server.objects.get(pk=apps.server.pk).status == Server.Status.PROVISIONED  # the setup itself ended ok
    assert stage(apps).finished_at is not None


def test_run_again_after_a_failed_step_does_every_step_again(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    reason = "uid 1000 is taken by ubuntu"
    run(fake, apps, app=outcome([app_line("failed", 1, reason=reason)], 1))
    (shown,) = boss.get(url(apps)).json()["prepare"]["stages"]
    assert shown["summary"]["reason"] == reason
    assert ask(boss, clock, apps).status_code == 202
    prepare_jobs.scan(str(current(apps).pk))
    assert current(apps).state == P.CONFIRMED  # the pin is known
    assert start(boss, clock, apps).status_code == 202
    provisioning.fetch(current(apps).pk)
    assert run(fake, apps).state == P.OK


def test_a_step_past_its_deadline_times_out_and_a_late_answer_changes_nothing(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    pk = current(apps).pk
    ServerPrepare.objects.filter(pk=pk).update(state=P.APP)  # guard: unscoped-ok: test
    assert provisioning.claim_stage(pk, "app") is not None
    assert provisioning.claim_stage(pk, "app") is None  # a repeated task
    assert provisioning.tick(now=timezone.now() + provisioning.APP_LIMIT + timedelta(seconds=1)) == 1
    assert current(apps).failure_code in ("timeout",)
    assert provisioning.record_stage(pk, "app", outcome([app_line()])) is False
    assert current(apps).state == P.FAILED


def test_a_repeated_task_never_runs_the_step_twice(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    run(fake, apps)
    calls = len(fake.calls)
    prepare_jobs.run(str(current(apps).pk))
    assert len(fake.calls) == calls


# --- the signed list -------------------------------------------------------------------------------------------------


def broken(case: str) -> list | dict:
    first, *rest = entries()
    return {
        "not_a_list": {"compose": first},
        "empty": [],
        "extra_key": [{**first, "run": "id"}, *rest],
        "missing_key": [{key: value for key, value in first.items() if key != "mode"}, *rest],
        "a_path_up": [{**first, "path": "deploy/../../etc/passwd"}, *rest],
        "an_absolute_path": [{**first, "path": "/etc/passwd"}, *rest],
        "a_role_with_a_path": [{**first, "dest": "../compose"}, *rest],
        "a_short_digest": [{**first, "sha256": "a" * 63}, *rest],
        "a_mode": [{**first, "mode": "4755"}, *rest],
        "a_role_twice": [first, first, *rest],
        "a_path_twice": [first, {**first, "dest": "other"}, *rest],
        "a_number": [{**first, "sha256": 1}, *rest],
    }[case]


@pytest.mark.parametrize(
    "case",
    ["not_a_list", "empty", "extra_key", "missing_key", "a_path_up", "an_absolute_path", "a_role_with_a_path",
     "a_short_digest", "a_mode", "a_role_twice", "a_path_twice", "a_number"],
)  # fmt: skip
def test_a_malformed_list_is_refused_and_the_release_is_not_offered(boss, clock, world, scan, case):  # noqa: F811
    release = app_release("v1.3.2", files=broken(case))
    response = ask(boss, clock, world, release=release)
    assert response.status_code == 409 and response.json()["code"] == "bad_server_files"
    shown = boss.get(url(world)).json()
    assert {"tag": "v1.3.2", "code": "bad_server_files"} in shown["refused_releases"]
    assert "v1.3.2" not in [row["tag"] for row in shown["releases"]]


@pytest.mark.parametrize("missing", ["server-app.sh", "server-env.sh", "server-sites.sh", "server-harden.sh"])
def test_files_without_a_steps_script_are_refused(boss, clock, world, missing):  # noqa: F811
    scripts = {name: content for name, content in WITH_APP.items() if name != missing}
    release = app_release("v1.3.2", scripts=scripts)
    assert ask(boss, clock, world, release=release).json()["code"] == "bad_server_files"


def test_a_fetched_file_that_differs_stops_before_any_ssh(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    fetched.served[PATHS["compose"]] = b"changed"
    to_confirmed(boss, clock, apps, scan)
    assert start(boss, clock, apps).status_code == 202
    provisioning.fetch(current(apps).pk)
    row = current(apps)
    assert row.state == P.FAILED and row.failure_code in ("script_sha256_mismatch",) and fake.calls == []


@pytest.mark.parametrize("change", ["content", "missing"])
def test_the_ssh_worker_checks_the_stored_files_again(boss, clock, apps, scan, fetched, fake, change):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    kept = ServerPrepareFile.objects.filter(prepare=current(apps), name="files/compose")  # guard: unscoped-ok: test
    if change == "content":
        kept.update(content=b"changed")
    else:
        kept.delete()
    row = run(fake, apps)
    assert row.state == P.FAILED and len(fake.calls) == 2  # the step was refused before its connection
    assert row.failure_code in ("script_sha256_mismatch", "script_set_mismatch")


def test_the_real_paths_pass_the_github_fetch(monkeypatch, settings):
    """The fetch itself, with only the connection faked: a path it refuses would fail every prepare."""
    asked = []

    class Connection:
        def __init__(self, *args, **kwargs): ...

        def request(self, method, path, headers):
            asked.append(path)

        def getresponse(self):
            return SimpleNamespace(status=200, read=lambda size: b"x", getheader=lambda name: None)

        def close(self): ...

    monkeypatch.setattr(github, "_repository", lambda: "owner/platform")
    monkeypatch.setattr(github, "_headers", dict)
    monkeypatch.setattr(github.http.client, "HTTPSConnection", Connection)
    for path in (*PATHS.values(), releases.SCRIPTS_PREFIX + "server-app.sh"):
        assert github.fetch_file("a" * 40, path) == b"x"
    assert len(asked) == len(PATHS) + 1
    for path in (
        "../x",
        "deploy/../x",
        "/etc/passwd",
        "deploy//x",
        "a b",
        "x?ref=main",
        "",
        "x" * 201,
        "deploy/",
        None,
    ):
        with pytest.raises(github.FetchError):
            github.fetch_file("a" * 40, path)
    assert len(asked) == len(PATHS) + 1


# --- the client's short name -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("slug", ["ab", "a" * 41])
def test_a_name_the_platform_cannot_use_is_refused_at_the_request(boss, clock, world, slug):  # noqa: F811
    Client.objects.filter(pk=world.client.pk).update(slug=slug)
    assert ask(boss, clock, world).json()["code"] == "slug_length"
    assert "slug_length" in boss.get(url(world)).json()["blockers"]


# --- the people who can log in ---------------------------------------------------------------------------------------


def test_the_app_step_installs_every_listed_key_and_records_where(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    key = AccessKey.objects.get()  # guard: unscoped-ok: test
    gone = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "C" * 42 + "A"
    AccessKey.objects.create(  # guard: unscoped-ok: test
        name="Left",
        public_line=gone,
        fingerprint="SHA256:" + "g" * 43,
        added_by=key.added_by,
        removed_at=timezone.now(),
    )
    to_running(boss, clock, apps, scan, fetched)
    run(fake, apps)
    assert members(fake.calls[2])["owner-keys.pub"] == f"{PERSON} panel-access-{key.pk}\n".encode()
    assert not any("owner-keys.pub" in members(call) for call in (fake.calls[1], fake.calls[3], fake.calls[4]))
    placed = AccessKeyPlacement.objects.values_list("entry_id", "server_id")  # guard: unscoped-ok: test
    assert list(placed) == [(key.pk, apps.server.pk)]


def test_the_list_emptied_meanwhile_stops_the_app_step_before_its_connection(boss, clock, apps, scan, fetched,  # noqa: F811
                                                                             fake):  # fmt: skip
    to_running(boss, clock, apps, scan, fetched)
    AccessKey.objects.update(removed_at=timezone.now())  # guard: unscoped-ok: test
    row = run(fake, apps)
    assert row.state == P.FAILED and row.failure_code in ("invalid_access_keys",) and len(fake.calls) == 2


def test_a_lost_app_step_still_records_the_keys_it_sent(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    run(fake, apps, app=outcome([], lost=True))
    assert AccessKeyPlacement.objects.count() == 1  # guard: unscoped-ok: test


# --- the env files ---------------------------------------------------------------------------------------------------


def members(call) -> dict[str, bytes]:
    with tarfile.open(fileobj=io.BytesIO(call["stdin"])) as archive:
        return {member.name: archive.extractfile(member).read() for member in archive.getmembers()}


def test_the_env_step_sends_public_values_only(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps)
    assert row.state == P.OK
    call = fake.calls[3]
    assert call["command"] == actions.prepare_env_command(SLUG, "client-p.example.com", FEATURES_PUBLIC, REGISTRY)
    sent = members(call)
    assert not [name for name in sent if name.startswith("files/") or name == "owner-keys.pub"]
    shown = boss.get(url(apps)).json()["prepare"]["stages"][1]
    assert shown["name"] == "env" and shown["summary"] == {
        "status": "ok", "exit_code": 0, "changed": 2, "env": "created", "env_prod": "created", "compose_config": "ok",
        "kept": 0, "nproc": 4, "sealed_sha256": "", "reason": "",
    }  # fmt: skip
    fleet.chain_ssh_events()
    finished = events("server.prepare_finished")[-1].details
    assert (finished["env_status"], finished["env_exit"], finished["env_changed"]) == ("ok", 0, 2)


def test_the_env_files_are_sealed_to_the_recovery_key(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    run(fake, apps, env=outcome([env_line(sealed_sha256="b" * 64)]))
    assert ' --seal-to "$d/recovery.pub" ' in fake.calls[3]["command"]
    sent = members(fake.calls[3])
    assert sent["recovery.pub"] == RECOVERY.encode() + b"\n" and b"  recovery.pub\n" in sent["SHA256SUMS"]
    assert "recovery.pub" not in members(fake.calls[2])
    shown = boss.get(url(apps)).json()["prepare"]["stages"][1]["summary"]
    assert shown["sealed_sha256"] == "b" * 64 and shown["sealed_to"] == envbackup.configured_tag()


def test_a_recovery_key_out_of_form_stops_the_step_before_its_connection(boss, clock, apps, scan, fetched, fake,  # noqa: F811
                                                                         settings):  # fmt: skip
    to_running(boss, clock, apps, scan, fetched)
    settings.ENV_BACKUP_RECIPIENT = "ssh-rsa AAAA"  # changed after the start
    row = run(fake, apps)
    assert row.state == P.FAILED and row.failure_code in ("invalid_recipient",) and len(fake.calls) == 3


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (outcome([env_line("failed", 1, reason="compose config failed", compose_config="failed")], 1), "env_failed"),
        (outcome([], lost=True), "env_lost"),
        (outcome([app_line()]), "env_no_result"),
    ],
)
def test_env_files_that_did_not_end_ok_stop_the_prepare(boss, clock, apps, scan, fetched, fake, answer, code):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps, env=answer)
    assert row.state == P.FAILED and row.failure_code in (code,)
    assert len(fake.calls) == 4 and fake.logins == []  # root's key stays for "Run again"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("no_domain", "no_domain"),
        ("www", "domain_not_apex"),
        ("no_registry", "endpoints_not_configured"),
        ("no_key", "no_features_key"),
        ("ipv6", "address_not_ipv4"),
        ("no_contact", "no_contact_email"),
        ("no_person", "no_access_key"),
        ("no_recovery", "no_recovery_key"),
        ("second", "second_server"),
    ],
)
def test_what_the_env_files_need_is_asked_for_before_anything_runs(boss, clock, apps, settings, change, code):  # noqa: F811
    if change in ("no_domain", "www"):
        domain = "" if change == "no_domain" else "www.client-p.example.com"
        Client.objects.filter(pk=apps.client.pk).update(domain=domain)
    elif change == "ipv6":
        Server.objects.filter(pk=apps.server.pk).update(address="2001:db8::9")  # guard: unscoped-ok: test
    elif change == "no_person":
        AccessKey.objects.update(removed_at=timezone.now())  # guard: unscoped-ok: test
    elif change == "no_recovery":
        settings.ENV_BACKUP_RECIPIENT = ""
    elif change == "second":
        make_server(label="first-one", status="ready", client=apps.client)
    elif change == "no_contact":
        settings.ACME_CONTACT_EMAIL = "not an address"
    elif change == "no_registry":
        settings.PANEL_REGISTRY_HOST = ""
    else:
        SigningKey.objects.all().delete()  # guard: unscoped-ok: test
    now = timezone.now()
    Release.objects.exclude(pk=apps.release.pk).update(published_at=now - timedelta(days=1))
    Release.objects.filter(pk=apps.release.pk).update(published_at=now)  # the newest: the one the dialog offers
    assert code in boss.get(url(apps)).json()["blockers"]
    response = ask(boss, clock, apps)
    assert response.status_code == 409 and response.json()["code"] in (code,)


def test_an_older_release_asks_for_none_of_it(boss, clock, world, settings):  # noqa: F811
    settings.PANEL_REGISTRY_HOST = ""
    assert boss.get(url(world)).json()["blockers"] == []
    assert ask(boss, clock, world).status_code == 202


def test_a_signing_key_gone_meanwhile_stops_the_step_before_its_connection(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    SigningKey.objects.all().delete()  # guard: unscoped-ok: test
    row = run(fake, apps)
    assert row.state == P.FAILED and row.failure_code in ("invalid_features_key",) and len(fake.calls) == 3


# --- the sites and the certificate ------------------------------------------------------------------------------------


def test_the_sites_step(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps)
    assert row.state == P.OK
    call = fake.calls[4]
    assert call["command"] == actions.prepare_sites_command(SLUG, "client-p.example.com", CONTACT, apps.server.address)
    assert not [name for name in members(call) if name.startswith("files/") or name == "recovery.pub"]
    shown = boss.get(url(apps)).json()["prepare"]["stages"][2]
    assert shown["name"] == "sites" and shown["summary"] == {
        "status": "ok", "exit_code": 0, "changed": 9, "dns": "ok", "cert": "issued", "cert_expiry": "2027-03-28",
        "renew_dry_run": "ok", "reload": "done", "sites": 3, "kept": 0, "added": 3, "reason": "",
    }  # fmt: skip
    fleet.chain_ssh_events()
    finished = events("server.prepare_finished")[-1].details
    assert (finished["sites_status"], finished["sites_exit"], finished["sites_changed"]) == ("ok", 0, 9)


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (
            outcome([sites_line("failed", 3, reason="dns_not_ready: api.client-p.example.com")], 3),
            "sites_dns_not_ready",
        ),
        (outcome([sites_line("failed", 4, reason="acme_retry: rate_limited")], 4), "sites_certificate_later"),
        (outcome([sites_line("failed", 1, reason="nginx -t failed")], 1), "sites_failed"),
        (outcome([sites_line("failed", 3)], 1), "sites_failed"),  # the line and the session disagree
        (outcome([sites_line("ok", 3)], 3), "sites_failed"),
        (outcome([], lost=True), "sites_lost"),
        (outcome([env_line()]), "sites_no_result"),
    ],
)
def test_sites_that_did_not_end_ok_can_be_run_again(boss, clock, apps, scan, fetched, fake, answer, code):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps, sites=answer)
    assert row.state == P.FAILED and row.failure_code in (code,)
    assert len(fake.calls) == 5 and fake.logins == []  # root's key stays for "Run again"
    assert ask(boss, clock, apps).status_code == 202


def test_the_panel_and_the_ssh_worker_share_the_contact_address_rule():
    assert provisioning.CONTACT_EMAIL.pattern.endswith(actions.EMAIL.pattern)
    for value in (CONTACT, "a+b@c.example", "", "a@b", "a b@c.example", "x" * 250 + "@c.example"):
        assert bool(provisioning.CONTACT_EMAIL.fullmatch(value)) == actions.contact_email_ok(value)


# --- the last step: firewall and logins -------------------------------------------------------------------------------


def test_the_last_step_proves_the_panels_login_then_closes_roots(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps)
    assert row.state == P.OK
    ping, harden = fake.calls[5:7]
    assert (ping["username"], ping["command"], ping["stdin"]) == ("edtech-ops", "ping", b"")
    assert harden["username"] == "root" and "server-harden.sh" in harden["command"]
    assert harden["command"] == actions.prepare_harden_command(apps.bootstrap.public_key)
    shown = boss.get(url(apps)).json()["prepare"]["stages"][3]
    assert shown["name"] == "harden" and shown["summary"] == {
        "status": "ok", "exit_code": 0, "changed": 5, "ufw": "enabled", "sshd": "hardened", "reload": "done",
        "owner_keys": 1, "reason": "",
    }  # fmt: skip


def test_root_refusing_the_key_after_the_last_step_is_the_expected_end(boss, clock, apps, scan, fetched, fake,  # noqa: F811
                                                                       monkeypatch):  # fmt: skip
    to_running(boss, clock, apps, scan, fetched)
    real = transport.run

    def locked(**call):
        if "server-harden.sh" not in call["command"] and call["username"] == "root" and len(fake.calls) >= 7:
            raise transport.ConnectFailed("auth_refused")
        return real(**call)

    monkeypatch.setattr(transport, "run", locked)
    row = run(fake, apps)
    assert row.state == P.OK and row.root_line_removed
    assert ServerCredential.objects.get(pk=apps.bootstrap.pk).destroyed_at is not None


@pytest.mark.parametrize("answer", [outcome([], 126), outcome([PING_OK], 1), outcome([], lost=True), outcome(["{}"])])
def test_without_the_panels_own_login_root_stays_open(boss, clock, apps, scan, fetched, fake, answer):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps, ping=answer)
    assert row.state == P.FAILED and row.failure_code in ("ops_login_failed",)
    assert len(fake.calls) == 6 and fake.logins == []


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (outcome([harden_line("failed", 5, reason="no_owner_key")], 5), "harden_lockout"),
        (outcome([harden_line("failed", 1, reason="missing ufw")], 1), "harden_failed"),
        (outcome([], lost=True), "harden_lost"),
        (outcome(["done"]), "harden_no_result"),
    ],
)
def test_a_last_step_that_did_not_end_ok(boss, clock, apps, scan, fetched, fake, answer, code):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps, harden=answer)
    assert row.state == P.FAILED and row.failure_code in (code,)
    assert len(fake.calls) == 7 and fake.logins == []


# --- a first deploy after an unfinished prepare (QA on #417) ---------------------------------------------------------


def test_a_first_deploy_is_warned_of_an_unfinished_prepare_until_one_ends_well(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    def warned() -> bool:
        server = Server.objects.get(pk=apps.server.pk)
        listed = prechecks.server_warnings(apps.client).get(str(server.pk), [])
        assert (prechecks.PREPARE_UNFINISHED in listed) == (prechecks.PREPARE_UNFINISHED in prechecks.warnings(server))
        return prechecks.PREPARE_UNFINISHED in listed

    to_running(boss, clock, apps, scan, fetched)
    assert not warned()
    run(fake, apps, app=outcome([app_line("failed", 1)], 1))
    assert warned()
    assert ask(boss, clock, apps).status_code == 202
    prepare_jobs.scan(str(current(apps).pk))
    assert start(boss, clock, apps).status_code == 202
    provisioning.fetch(current(apps).pk)
    run(fake, apps)
    assert not warned()


def test_a_moved_server_is_not_even_pinged(boss, clock, apps, scan, fetched, fake, monkeypatch):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    claim = provisioning.claim_stage

    def then_moved(prepare_id, name):
        claimed = claim(prepare_id, name)
        if name == "harden":
            move(boss, apps.server)
        return claimed

    monkeypatch.setattr(provisioning, "claim_stage", then_moved)
    row = run(fake, apps)
    assert row.state == P.FAILED and row.failure_code == "client_changed"  # guard: not-a-secret: a fixed code
    assert len(fake.calls) == 5  # the baseline, the setup, the app folder, the env files and the web addresses
