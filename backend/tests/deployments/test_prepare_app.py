"""Prepare's step after the setup (docs/design/prepare-server.md §9): ``server-app.sh`` with the files the signed
release pins in ``server_files``. SSH and GitHub are faked, as in test_prepare; neutral names and addresses only."""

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

from deployments import provisioning
from deployments.models import ServerPrepare, ServerPrepareFile, ServerPrepareStage
from fleet import services as fleet
from fleet.models import Client, Server, ServerCredential
from releases import github
from releases import services as releases
from remote import actions, prepare_jobs, transport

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
WITH_APP = {**SCRIPTS, "server-app.sh": b"#!/bin/sh\n# server-app.sh: a stand-in, never run\n"}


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


def outcome(lines, exit_status=0, lost=False) -> transport.Outcome:
    return transport.Outcome(None if lost else exit_status, lines, lost, 5)


@pytest.fixture
def apps(world, fetched):  # noqa: F811
    """The world with a release that brings the app files, all served by the faked GitHub."""
    world.release = app_release()
    fetched.served.update(WITH_APP)
    fetched.served.update({path: FILES[role] for role, path in PATHS.items()})
    return world


def run(fake, world, app=None):  # noqa: F811
    """The ssh-worker's whole job: baseline, setup, app (``app``, ok by default), then the key."""
    fake.outcomes = [
        outcome(BASELINE_OK),
        outcome(SETUP_OK),
        app or outcome(["server-app: ok; changed: 21", app_line()]),
    ]
    fake.outcome = outcome(["removed"])
    prepare_jobs.run(str(current(world).pk))
    return current(world)


def stage(world) -> ServerPrepareStage:  # noqa: F811
    return ServerPrepareStage.objects.get(prepare=current(world))  # guard: unscoped-ok: test


# --- ok --------------------------------------------------------------------------------------------------------------


def test_the_app_step_runs_after_the_setup_with_the_signed_files(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    row = run(fake, apps)
    assert row.state == P.OK and row.root_line_removed
    baseline, setup, app, close = fake.calls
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
    assert boss.get(url(apps)).json()["prepare"]["stages"] == []
    run(fake, apps)
    (shown,) = boss.get(url(apps)).json()["prepare"]["stages"]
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
        "prepare_scan", "prepare_baseline", "prepare", "prepare_app", "prepare_close",
    ]  # fmt: skip


def test_an_older_release_ends_after_the_setup_as_before(boss, clock, world, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, world, scan, fetched)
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


def test_files_without_the_script_that_installs_them_are_refused(boss, clock, world):  # noqa: F811
    release = app_release("v1.3.2", scripts=SCRIPTS)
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
