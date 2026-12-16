"""GAP 15, panel endpoints (deployments.endpoints): show and set from the panel, every refusal and every outcome of the
platform's result line (platform EDTECH_OPS.md "Panel endpoints", v1.3.0). SSH is faked (tests/remote's autouse
``fake`` replaces remote.transport): no test opens a connection. Made-up names and documentation addresses only."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from deployments import delivery, endpoints, prechecks, provisioning
from deployments.exceptions import CheckRefused
from deployments.models import DeployJob, Deployment, EndpointsJob
from fleet import services as fleet
from fleet.models import Client, Server
from notifications.models import Alert
from releases.models import ReleaseImage
from remote import actions, endpoint_jobs, transport
from remote import services as remote
from tests.fleet.conftest import make_client, make_release
from tests.remote.conftest import ADDRESS, PIN, add_key, ready_server

from .conftest import events

E = EndpointsJob.State
REGISTRY = "registry.cp.example.com/edtech"
HOOKS = "https://hooks.cp.example.com"
OLD_REGISTRY = "registry.old-panel.example.net/edtech"
OLD_HOOKS = "https://hooks.old-panel.example.net"
STDIN = b'{"registry_host":"registry.cp.example.com/edtech","hooks_base_url":"https://hooks.cp.example.com"}\n'


def line(action="show", status="ok", exit_code=0, registry=OLD_REGISTRY, hooks=OLD_HOOKS, **extra) -> str:
    body = {
        "step": "panel-endpoints", "action": action, "status": status, "registry_host": registry,
        "hooks_base_url": hooks, "report_url": None if hooks is None else f"{hooks}/hooks/report/",
        "monthly_url": None if hooks is None else f"{hooks}/hooks/monthly/", "retagged": 0, "untagged": 0,
        "agent": "not_run", "backup": None, "exit_code": exit_code,
    }  # fmt: skip
    body.update(extra)
    return json.dumps(body)


def updated(**extra) -> str:
    body = json.loads(line("set", "updated", 0, REGISTRY, HOOKS, retagged=3, untagged=3, agent="restarted",
                           backup="/etc/edtech/panel-endpoints.d/20261216T090000Z.env"))  # fmt: skip
    return json.dumps({**body, **extra})


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(endpoints, "_send", lambda name, pk: calls.append((name, str(pk))))
    return calls


def mirror(release, client):
    ReleaseImage.objects.get_or_create(release=release, app="backend", repository="edtech/edtech-backend",
                                       defaults={"digest": "sha256:" + "a" * 64})  # fmt: skip
    for app in ("frontend", "dashboard"):
        repository = f"edtech/edtech-{app}-{client.slug}"
        ReleaseImage.objects.create(release=release, app=app, client=client, repository=repository,
                                    digest="sha256:" + "b" * 64)  # fmt: skip


@pytest.fixture
def world(db, request, settings):
    request.getfixturevalue("ssh_kek")
    settings.PANEL_REGISTRY_HOST, settings.PANEL_HOOKS_BASE_URL = REGISTRY, HOOKS
    release = make_release("v1.3.0", mirror_state="mirrored")
    server = ready_server(label="box-one", installed_release=release, installed_recorded_at=timezone.now())
    mirror(release, server.client)
    add_key(server)
    return SimpleNamespace(server=server, client=server.client, release=release)


@pytest.fixture
def boss(db, clock):
    from tests.rbac.conftest import sign_in

    return sign_in(clock, "boss@example.test", owner=True)


def url(server, *rest) -> str:
    return "/".join([f"/api/servers/{server.pk}/endpoints", *rest]) + "/"


def look(actor, server):
    return actor.send("post", url(server, "show"), {})


def update(actor, clock, server, *, scope="server", confirm=None, step_up=True, **extra):
    if step_up:
        actor.step_up(clock, "servers.endpoints")
    body = {"scope": scope, "confirm": server.label if confirm is None else confirm, **extra}
    return actor.send("post", url(server, "set"), body)


def latest(server) -> EndpointsJob:
    return EndpointsJob.objects.filter(server=server).order_by("-created_at").first()  # guard: unscoped-ok: test


def run(fake, server, lines, exit_status=0, lost=False) -> EndpointsJob:
    row = latest(server)
    fake.outcome = transport.Outcome(None if lost else exit_status, lines, lost, 5)
    (endpoint_jobs.show if row.action == "show" else endpoint_jobs.update)(str(row.pk))
    return latest(server)


def known_old(fake, boss, world):
    assert look(boss, world.server).status_code == 202
    assert run(fake, world.server, ["reading", line()]).state == E.DONE


# --- show ------------------------------------------------------------------------------------------------------------


def test_show_reads_what_the_server_holds_and_the_sheet_warns_of_the_mismatch(
    boss, world, fake, queued, django_capture_on_commit_callbacks
):
    data = boss.get(url(world.server)).json()
    assert data["panel"] == {"registry_host": REGISTRY, "hooks_base_url": HOOKS, "problem": ""}
    assert data["current"] is None and data["mismatch"] == [] and data["latest"] is None
    assert data["upgrade_from"] == "v1.3.0" and data["confirm"]["all"] == "all servers"
    with django_capture_on_commit_callbacks(execute=True):
        response = look(boss, world.server)
    assert response.status_code == 202 and response.json()["latest"]["state"] == "queued"
    assert queued == [("remote.endpoint_jobs.show", str(latest(world.server).pk))]
    row = run(fake, world.server, [line()])
    assert row.state == E.DONE and row.result_registry_host == OLD_REGISTRY
    (call,) = fake.calls
    assert call["command"] == "panel-endpoints show" and call["stdin"] == b""
    assert call["username"] == "edtech-ops" and call["pinned"] == PIN and call["address"] == ADDRESS
    data = boss.get(url(world.server)).json()
    assert data["current"]["registry_host"] == OLD_REGISTRY and data["current"]["hooks_base_url"] == OLD_HOOKS
    assert data["current"]["report_url"] == f"{OLD_HOOKS}/hooks/report/"
    assert data["mismatch"] == ["registry_host", "hooks_base_url"]
    fleet.chain_ssh_events()
    assert events("server.endpoints_requested")[-1].details["action"] == "show"
    assert events("server.endpoints_finished")[-1].details["state"] == "done"
    assert events("remote.command_run")[-1].details["command"] == "endpoints_show"
    assert not Alert.objects.filter(kind="server.endpoints_failed").exists()  # a look never alerts


def test_a_never_set_hooks_url_is_a_mismatch(boss, world, fake):
    look(boss, world.server)
    run(fake, world.server, [line(registry=REGISTRY, hooks=None)])
    data = boss.get(url(world.server)).json()
    assert data["current"]["hooks_base_url"] is None and data["mismatch"] == ["hooks_base_url"]


def test_matching_values_show_no_mismatch(boss, world, fake):
    look(boss, world.server)
    run(fake, world.server, [line(registry=REGISTRY, hooks=HOOKS)])
    assert boss.get(url(world.server)).json()["mismatch"] == []


def test_only_an_owner(clock, world, db):
    from tests.rbac.conftest import sign_in

    staff = sign_in(clock, "staff@example.test", {"servers.manage": "all", "servers.view": "all",
                                                   "clients.view": "all", "deploy.uat": "all"})  # fmt: skip
    for response in (staff.get(url(world.server)), look(staff, world.server), update(staff, clock, world.server,
                                                                                      step_up=False)):  # fmt: skip
        assert response.status_code == 403 and response.json()["code"] in ("owner_required",)
    assert not EndpointsJob.objects.exists()  # guard: unscoped-ok: test


# --- set: the happy path ---------------------------------------------------------------------------------------------


def test_set_sends_the_panels_own_values_as_one_compact_line(
    boss, clock, world, fake, queued, django_capture_on_commit_callbacks
):
    known_old(fake, boss, world)
    with django_capture_on_commit_callbacks(execute=True):
        response = update(boss, clock, world.server)
    assert response.status_code == 202, response.content
    body = response.json()
    assert [item["server"]["label"] for item in body["queued"]] == ["box-one"] and body["skipped"] == []
    row = latest(world.server)
    assert (row.action, row.registry_host, row.hooks_base_url, row.batch) == ("set", REGISTRY, HOOKS, None)
    assert queued[-1] == ("remote.endpoint_jobs.update", str(row.pk))
    row = run(fake, world.server, ["re-tagged 3", updated()])
    assert row.state == E.DONE and (row.result_retagged, row.result_agent) == (3, "restarted")
    call = fake.calls[-1]
    assert call["command"] == "panel-endpoints set" and call["stdin"] == STDIN
    assert actions.ENDPOINTS_FORM.fullmatch(call["command"]) and call["username"] == "edtech-ops"
    assert boss.get(url(world.server)).json()["mismatch"] == []
    fleet.chain_ssh_events()
    requested = events("server.endpoints_requested")[-1]
    assert requested.details == {"job_id": str(row.pk), "action": "set", "batch_id": "", "scope": "server"}
    finished = events("server.endpoints_finished")[-1].details
    assert finished["state"] == "done" and finished["agent"] == "restarted"
    text = json.dumps([e.details for e in AuditEvent.objects.all()])
    assert "panel-endpoints.d" not in text and REGISTRY not in text and "hooks.cp" not in text


def test_the_same_values_again_end_unchanged(boss, clock, world, fake):
    update(boss, clock, world.server)
    row = run(fake, world.server, [line("set", "unchanged", 0, REGISTRY, HOOKS)])
    assert row.state == E.DONE and row.result_status == "unchanged"


def test_a_request_never_takes_a_value(boss, clock, world):
    response = update(boss, clock, world.server, registry_host="registry.attacker.example/edtech")
    assert response.status_code == 400 and not EndpointsJob.objects.exists()  # guard: unscoped-ok: test


# --- set: refusals at the request ------------------------------------------------------------------------------------


def test_no_step_up_no_update(boss, clock, world, queued):
    response = update(boss, clock, world.server, step_up=False)
    assert response.status_code == 403 and response.json()["code"] in ("step_up_required",)
    assert response.json()["purpose"] == "servers.endpoints"
    assert not EndpointsJob.objects.exists() and queued == []  # guard: unscoped-ok: test
    assert events("server.endpoints_requested")[-1].outcome == "refused"


@pytest.mark.parametrize(("scope", "typed"), [("server", "box-on"), ("client", "box-one"), ("all", "all")])
def test_the_typed_confirmation_must_match_the_scope(boss, clock, world, scope, typed):
    response = update(boss, clock, world.server, scope=scope, confirm=typed)
    assert response.status_code == 400 and response.json()["code"] in ("confirmation_mismatch",)


@pytest.mark.parametrize(
    ("registry", "hooks", "code"),
    [
        ("", HOOKS, "not_configured"),
        (REGISTRY, "", "not_configured"),
        ("registry.cp.example.com/edtech/", HOOKS, "invalid_registry_host"),
        ("Registry.cp.example.com", HOOKS, "invalid_registry_host"),
        (REGISTRY, "http://hooks.cp.example.com", "invalid_hooks_base_url"),
        (REGISTRY, "https://hooks.cp.example.com/", "invalid_hooks_base_url"),
    ],
)
def test_the_panels_own_values_must_be_set_and_valid(boss, clock, world, settings, registry, hooks, code):
    settings.PANEL_REGISTRY_HOST, settings.PANEL_HOOKS_BASE_URL = registry, hooks
    response = update(boss, clock, world.server)
    assert response.status_code == 409 and response.json()["code"] in (code,)
    assert boss.get(url(world.server)).json()["panel"]["problem"] in (code,)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"ssh_host_key_fingerprint": ""}, "host_key_not_pinned"),
        ({"status": "decommissioned"}, "server_archived"),
        ({"status": "planned"}, "server_state"),
        ({"host_hold_until": "future"}, "host_hold"),
    ],
)
def test_the_channel_must_be_usable(boss, clock, world, change, code):
    if change.get("host_hold_until") == "future":
        change = {"host_hold_until": timezone.now() + timedelta(hours=1)}
    Server.objects.filter(pk=world.server.pk).update(**change)
    for response in (look(boss, world.server), update(boss, clock, world.server)):
        assert response.status_code == 409 and response.json()["code"] in (code,)


def test_an_archived_client_is_refused(boss, clock, world):
    Client.objects.filter(pk=world.client.pk).update(status=Client.Status.ARCHIVED)
    assert update(boss, clock, world.server).json()["code"] in ("client_archived",)


def test_the_new_registry_must_hold_the_running_releases_images(boss, clock, world, fake):
    known_old(fake, boss, world)
    ReleaseImage.objects.filter(release=world.release, app="dashboard").delete()  # guard: unscoped-ok: test
    response = update(boss, clock, world.server)
    assert response.status_code == 409 and response.json()["code"] in ("registry_missing_images",)
    message = response.json()["detail"] if "detail" in response.json() else json.dumps(response.json())
    assert f"edtech-dashboard-{world.client.slug}:v1.3.0" in message and "edtech-backend" not in message


def test_a_release_not_mirrored_misses_every_image(boss, clock, world):
    world.release.mirror_state = ""
    world.release.save()
    response = update(boss, clock, world.server)
    assert response.json()["code"] in ("registry_missing_images",)
    for name in ("edtech-backend:v1.3.0", f"edtech-frontend-{world.client.slug}:v1.3.0"):
        assert name in json.dumps(response.json())


def test_a_server_already_on_the_panels_registry_needs_no_image_check(boss, clock, world, fake):
    look(boss, world.server)
    run(fake, world.server, [line(registry=REGISTRY, hooks=OLD_HOOKS)])
    ReleaseImage.objects.filter(release=world.release).exclude(app="backend").delete()  # guard: unscoped-ok: test
    assert update(boss, clock, world.server).status_code == 202  # only the hooks URL changes


def test_a_client_without_a_registry_account_is_refused(boss, clock, world):
    Client.objects.filter(pk=world.client.pk).update(slug="mirror")  # a reserved name: never a pull account
    assert update(boss, clock, world.server).json()["code"] in ("registry_no_pull_account",)


# --- one job per server, both ways -----------------------------------------------------------------------------------


def test_a_server_with_a_deployment_under_way_is_busy(boss, clock, world):
    job = DeployJob.objects.create(client=world.client, release=world.release, requested_by=boss.user, reason="x")
    Deployment.objects.create(job=job, client=world.client, server=world.server, release=world.release, kind="update",
                              stage="uat")  # fmt: skip
    for response in (look(boss, world.server), update(boss, clock, world.server)):
        assert response.status_code == 409 and response.json()["code"] in ("server_busy",)


def test_a_second_job_of_the_same_server_is_busy(boss, clock, world):
    assert look(boss, world.server).status_code == 202
    assert update(boss, clock, world.server).json()["code"] in ("server_busy",)


def test_deploys_deliveries_and_prepares_wait_for_an_endpoints_job(boss, world):
    look(boss, world.server)
    with pytest.raises(CheckRefused) as refused:
        prechecks._check_busy(world.client, world.server)
    assert refused.value.code in ("server_busy",)
    with pytest.raises(CheckRefused) as refused:
        delivery.check_delivery(world.client, world.server)
    assert refused.value.code in ("server_busy",)
    with pytest.raises(Exception) as refused:
        provisioning._busy(world.server)
    assert refused.value.code in ("server_busy",)
    EndpointsJob.objects.update(state=E.FAILED, failure_code="timeout")  # guard: unscoped-ok: test
    prechecks._check_busy(world.client, world.server)  # a finished job does not block


# --- the result line: every outcome ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lines", "exit_status", "code"),
    [
        ([line("set", "refused", 2)], 2, "refused_by_server"),
        ([line("set", "busy", 3)], 3, "deploy_lock_busy"),
        ([line("set", "failed", 4)], 4, "config_problem"),
        ([line("set", "refused", 4)], 4, "unexpected_result"),  # exit 4 carries "failed" only (the contract)
        ([line("set", "busy", 4)], 4, "unexpected_result"),
        ([line("set", "failed", 5)], 5, "write_failed"),
        ([updated(exit_code=6, agent="restart_failed")], 6, "agent_restart_failed"),
        ([line("set", "unchanged", 6, REGISTRY, HOOKS, agent="restart_failed")], 6, "agent_restart_failed"),
        ([line("set", "failed", 7)], 7, "retag_failed"),
        ([updated(exit_code=6, agent="restarted")], 6, "unexpected_result"),
        ([line("set", "ok", 0, REGISTRY, HOOKS)], 0, "unexpected_result"),
        ([line("set", "updated", 9)], 9, "unexpected_result"),
        ([line("set", "updated", 0)], 4, "result_mismatch"),
        (
            ['{"step":"dispatch","status":"rejected","exit_code":126,"output":"only: deploy ..."}'],
            126,
            "scripts_too_old",
        ),
        ([], 126, "scripts_too_old"),
        ([updated(), "trailing text"], 0, "no_result_line"),
        (["not json"], 0, "no_result_line"),
        ([line("show", "ok", 0)], 0, "no_result_line"),
        ([updated(step="result")], 0, "no_result_line"),
        ([updated(status="done")], 0, "no_result_line"),
        ([updated(exit_code="0")], 0, "no_result_line"),
        ([updated(exit_code=True)], 0, "no_result_line"),
        ([updated(registry_host="Registry.example.com")], 0, "no_result_line"),
        ([updated(hooks_base_url="http://hooks.example.com")], 0, "no_result_line"),
        ([updated(report_url="https://elsewhere.example.com/x")], 0, "no_result_line"),
        ([updated(retagged="3")], 0, "no_result_line"),
        ([updated(agent="maybe")], 0, "no_result_line"),
        ([updated(backup=7)], 0, "no_result_line"),
        ([updated().replace("0}", "NaN}")], 0, "no_result_line"),
    ],
)
def test_every_outcome_of_a_set(boss, clock, world, fake, lines, exit_status, code):
    update(boss, clock, world.server)
    row = run(fake, world.server, lines, exit_status)
    assert row.state == E.FAILED and row.failure_code in (code,)
    fleet.chain_ssh_events()
    alert = Alert.objects.get(kind="server.endpoints_failed", resolved_at__isnull=True)
    assert alert.severity == "warning" and code in alert.text


def test_a_lost_session_is_never_assumed_done(boss, clock, world, fake):
    update(boss, clock, world.server)
    assert run(fake, world.server, [], lost=True).failure_code in ("lost",)


def test_extra_keys_are_ignored(boss, clock, world, fake):
    update(boss, clock, world.server)
    row = run(fake, world.server, [updated(sha256={"panel_endpoints": "0" * 64})])
    assert row.state == E.DONE and row.result_known and row.result_registry_host == REGISTRY


@pytest.mark.parametrize(
    ("lines", "exit_status", "code"),
    [
        ([line("set", "busy", 3, REGISTRY, HOOKS)], 3, "deploy_lock_busy"),
        ([line("set", "refused", 2, REGISTRY, HOOKS)], 2, "refused_by_server"),
        ([line("set", "failed", 4, REGISTRY, HOOKS)], 4, "config_problem"),
        ([line("set", "updated", 0, REGISTRY, HOOKS)], 4, "result_mismatch"),
        ([line("set", "updated", 9, REGISTRY, HOOKS)], 9, "unexpected_result"),
        ([line("set", "refused", 4, REGISTRY, HOOKS)], 4, "unexpected_result"),
    ],
)
def test_only_a_clean_result_counts_as_known(boss, clock, world, fake, lines, exit_status, code):
    """A failure, a mismatch or an unexpected line names the panel's registry, yet is never what the server holds:
    nothing is kept, and the registry precheck still runs on the next update."""
    update(boss, clock, world.server)
    row = run(fake, world.server, lines, exit_status)
    assert row.failure_code in (code,) and not row.result_known and row.result_registry_host == ""
    assert endpoints.last_known(world.server.pk) is None
    ReleaseImage.objects.filter(release=world.release, app="dashboard").delete()  # guard: unscoped-ok: test
    assert update(boss, clock, world.server).json()["code"] in ("registry_missing_images",)


def test_a_restart_failure_keeps_the_written_values(boss, clock, world, fake):
    update(boss, clock, world.server)
    row = run(fake, world.server, [updated(exit_code=6, agent="restart_failed")], 6)
    assert row.failure_code in ("agent_restart_failed",) and row.result_known and row.result_registry_host == REGISTRY


def test_the_backup_path_never_decides(boss, clock, world, fake):
    update(boss, clock, world.server)
    row = run(fake, world.server, [updated(backup="failed; exit 7 \x1b[31m")])
    assert row.state == E.DONE and "\x1b" not in row.result_backup


def test_an_old_server_answers_with_the_dispatchers_rejection(boss, world, fake):
    look(boss, world.server)
    row = run(fake, world.server, ['{"step":"dispatch","status":"rejected","exit_code":126}'], 126)
    assert row.failure_code in ("scripts_too_old",)
    data = boss.get(url(world.server)).json()
    assert data["latest"]["failure_code"] in ("scripts_too_old",) and data["upgrade_from"] == "v1.3.0"
    assert data["current"] is None


def test_exit_6_says_to_send_the_same_values_again_and_a_later_done_resolves_the_alert(boss, clock, world, fake):
    update(boss, clock, world.server)
    run(fake, world.server, [updated(exit_code=6, agent="restart_failed")], 6)
    fleet.chain_ssh_events()
    assert Alert.objects.filter(kind="server.endpoints_failed", resolved_at__isnull=True).exists()
    assert boss.get(url(world.server)).json()["mismatch"] == []  # the values ARE written
    update(boss, clock, world.server)
    run(fake, world.server, [line("set", "unchanged", 0, REGISTRY, HOOKS, agent="restarted")])
    fleet.chain_ssh_events()
    assert not Alert.objects.filter(kind="server.endpoints_failed", resolved_at__isnull=True).exists()


def test_a_busy_server_is_not_retried_by_itself(boss, clock, world, fake, queued):
    update(boss, clock, world.server)
    before = len(queued)
    run(fake, world.server, [line("set", "busy", 3)], 3)
    assert len(queued) == before and len(fake.calls) == 1


# --- the ssh-worker checks again -------------------------------------------------------------------------------------


def test_values_changed_after_the_confirmation_are_not_sent(boss, clock, world, fake, settings):
    update(boss, clock, world.server)
    settings.PANEL_REGISTRY_HOST = "registry.other.example.com/edtech"
    row = run(fake, world.server, [updated()])
    assert row.failure_code in ("values_changed",) and fake.calls == []


def test_a_requester_no_longer_owner_is_not_run(boss, clock, world, fake, monkeypatch):
    update(boss, clock, world.server)
    monkeypatch.setattr(endpoints.rbac, "is_owner", lambda user: False)
    assert run(fake, world.server, [updated()]).failure_code in ("requester_not_owner",) and fake.calls == []


def test_the_ssh_worker_refuses_a_row_whose_values_are_not_the_panels(boss, clock, world, fake):
    update(boss, clock, world.server)
    row = latest(world.server)
    EndpointsJob.objects.filter(pk=row.pk).update(registry_host="registry.other.example.com/x")  # guard: unscoped-ok
    with pytest.raises(remote.RemoteRefused) as refused:
        remote.endpoints_update(world.server.pk, row.pk)
    assert refused.value.code in ("values_changed",) and fake.calls == []
    with pytest.raises(remote.RemoteRefused) as refused:
        remote.endpoints_show(world.server.pk, row.pk)  # a set job is not a show job
    assert refused.value.code in ("job_not_found",)


def test_a_refusal_at_the_connection_fails_the_job(boss, clock, world, fake):
    update(boss, clock, world.server)
    fake.raises = transport.ConnectFailed("unreachable")
    assert run(fake, world.server, []).failure_code in ("unreachable",)


def test_a_job_past_its_deadline_times_out(boss, world):
    look(boss, world.server)
    assert endpoints.tick(timezone.now() + endpoints.QUEUE_LIMIT + timedelta(seconds=1)) == 1
    assert latest(world.server).failure_code in ("timeout",)


# --- a batch ---------------------------------------------------------------------------------------------------------


def test_a_batch_of_the_clients_servers_skips_a_busy_one_and_says_why(boss, clock, world, fake):
    second = ready_server(
        label="box-two", client=world.client, installed_release=world.release, installed_recorded_at=timezone.now()
    )
    third = ready_server(
        label="box-three", client=world.client, installed_release=world.release, installed_recorded_at=timezone.now()
    )
    for server in (second, third):
        add_key(server)
    look(boss, third)  # busy
    response = update(boss, clock, world.server, scope="client", confirm=world.client.slug)
    assert response.status_code == 202, response.content
    body = response.json()
    assert sorted(item["server"]["label"] for item in body["queued"]) == ["box-one", "box-two"]
    assert [(item["server"]["label"], item["code"]) for item in body["skipped"]] == [("box-three", "server_busy")]
    rows = EndpointsJob.objects.filter(action="set")  # guard: unscoped-ok: test
    assert rows.count() == 2 and len({row.batch for row in rows}) == 1 and rows.first().batch is not None


def test_a_batch_audits_each_skipped_server_by_id_and_code(boss, clock, world, fake):
    third = ready_server(
        label="box-three", client=world.client, installed_release=world.release, installed_recorded_at=timezone.now()
    )
    add_key(third)
    look(boss, third)  # busy
    assert update(boss, clock, world.server, scope="client", confirm=world.client.slug).status_code == 202
    refused = [event for event in events("server.endpoints_requested") if event.outcome == "refused"]
    assert len(refused) == 1 and str(refused[0].target_id) == str(third.pk)
    batch = latest(world.server).batch
    assert refused[0].details == {"action": "set", "batch_id": str(batch), "scope": "client", "refusal": "server_busy"}


def test_a_batch_locks_its_servers_in_primary_key_order(boss, clock, world, monkeypatch):
    """Deploys and deliveries lock servers by primary key: a batch does too, so two requests never deadlock."""
    for label in ("box-zeta", "box-alpha", "box-mid"):
        add_key(ready_server(label=label, client=world.client, installed_release=world.release,
                             installed_recorded_at=timezone.now()))  # fmt: skip
    locked, real = [], endpoints._lock_server
    monkeypatch.setattr(endpoints, "_lock_server", lambda pk: locked.append(pk) or real(pk))
    assert update(boss, clock, world.server, scope="client", confirm=world.client.slug).status_code == 202
    assert len(locked) == 4 and locked == sorted(locked)


def test_a_batch_of_all_servers_covers_every_client(boss, clock, world):
    other = make_client(slug="client-two", domain="client-two.example.com")
    server = ready_server(label="box-four", client=other)
    add_key(server)
    response = update(boss, clock, world.server, scope="all", confirm="all servers")
    assert sorted(item["server"]["label"] for item in response.json()["queued"]) == ["box-four", "box-one"]


def test_a_batch_with_no_server_left_is_refused(boss, clock, world):
    look(boss, world.server)
    response = update(boss, clock, world.server, scope="client", confirm=world.client.slug)
    assert response.status_code == 409 and response.json()["code"] in ("no_server_to_update",)


# --- GAP 4's parser and the new setup key ----------------------------------------------------------------------------


def test_the_setup_result_line_with_sha256_panel_endpoints_still_parses():
    body = {"step": "result", "tool": "edtech-ops-setup", "status": "ok", "exit_code": 0, "changed": 1,
            "floor": "present", "release_key": "pinned", "app_dir": "/opt/edtech/x", "backup_dir": "/opt/edtech/x/b",
            "reason": None, "sha256": {"setup": "0" * 64, "panel_endpoints": "1" * 64}}  # fmt: skip
    result = provisioning.parse_result([json.dumps(body)])
    assert result is not None and result.ok


def test_every_failure_code_is_listed():
    assert len(set(endpoints.FAILURE_CODES)) == len(endpoints.FAILURE_CODES)
    for code in ("scripts_too_old", "agent_restart_failed", "registry_missing_images", "values_changed"):
        assert code in endpoints.FAILURE_CODES
