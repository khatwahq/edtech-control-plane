"""The deploy engine end to end with SSH faked: dry-run, confirmation, run, the pull password's revoke, the leak test,
serialization, verify, reconcile, the mute of the probe's down alert, and the audit trail."""

from __future__ import annotations

import inspect
import logging
from datetime import timedelta
from unittest import mock

import pytest
from billiard.exceptions import SoftTimeLimitExceeded
from django.apps import apps
from django.db import connection
from django.utils import timezone

from config.celery import app as celery_app
from deployments import services
from deployments.models import DeployEvent, DeployJob, Deployment, DeploymentStep
from fleet.models import Server
from monitoring import services as monitoring
from monitoring.models import ReportSample, ServerHealth
from notifications.models import Alert
from remote import deploy_jobs, registry
from remote import services as remote

from .conftest import (
    PERMS,
    RUN_OK,
    add_key,
    ask,
    confirm,
    dry,
    events,
    line,
    make_client,
    mirrored,
    ready_server,
    result,
    run,
    sign_in,
    to_queued,
)


def _job_row(response) -> Deployment:
    return Deployment.objects.get(pk=response.json()["deployments"][0]["id"])


def _alerts(kind=None):
    rows = Alert.objects.all()
    return list(rows.filter(kind=kind) if kind else rows)


# --- dry-run ---------------------------------------------------------------------------------------------------------


def test_the_dry_run_keeps_the_parsed_steps_and_waits_for_a_confirmation(deployer, clock, world, fake):
    row = dry(fake, _job_row(ask(deployer, clock, world)))
    assert (row.state, row.dry_run_result) == ("awaiting_confirmation", "dry_run_ok")
    assert len(row.dry_run_digest) in (64,)
    assert "--dry-run" in fake.calls[0]["command"] and fake.calls[0]["stdin"] == b""
    steps = DeploymentStep.objects.filter(deployment=row)
    assert [s.step for s in steps] == ["preflight", "images", "migrate"]
    services.chain_events()
    (event,) = events("deployment.dry_run_finished")
    assert event.details["state"] == "awaiting_confirmation" and event.actor_id is None
    detail = deployer.get(f"/api/deployments/{row.pk}/").json()
    assert detail["confirm_until"] and [s["step"] for s in detail["steps"]] == ["preflight", "images", "migrate"]
    assert "output" not in str(detail) and "/opt/edtech" not in str(detail)


@pytest.mark.parametrize(
    ("lines", "exit_status", "want"),
    [([result("busy", 3)], 3, "lock_busy"), ([result("aborted", 13)], 13, "migration_gate"),
     ([result("aborted", 15)], 15, "features_gate"), ([], 126, "dispatcher_refused")],
)  # fmt: skip
def test_a_failed_dry_run_ends_the_deployment(deployer, clock, world, fake, lines, exit_status, want):
    row = dry(fake, _job_row(ask(deployer, clock, world)), lines, exit_status)
    assert (row.state, row.dry_run_result) == ("dry_run_failed", want)
    assert DeployJob.objects.get(pk=row.job_id).state == "done"


def test_an_update_whose_dry_run_finds_an_unfinished_switch_stops(deployer, clock, world, fake):
    found = [line("recover", "planned"), result("dry-run", 0)]
    row = dry(fake, _job_row(ask(deployer, clock, world)), found)
    assert (row.state, row.dry_run_result) == ("dry_run_failed", "unfinished_switch")


def test_a_lost_dry_run_and_a_refusal_by_remote(deployer, clock, world, fake):
    row = dry(fake, _job_row(ask(deployer, clock, world)), lost=True)
    assert (row.state, row.dry_run_result) == ("dry_run_failed", "lost")
    Server.objects.filter(pk=world.server.pk).update(ssh_host_key_fingerprint="")
    Deployment.objects.filter(pk=row.pk).update(state="cancelled")
    Server.objects.filter(pk=world.server.pk).update(ssh_host_key_fingerprint=world.server.ssh_host_key_fingerprint)
    second = _job_row(ask(deployer, clock, world))
    with mock.patch.object(remote, "dry_run", side_effect=remote.RemoteRefused("host_key_not_pinned")):
        deploy_jobs.dry_run(str(second.pk))
    second.refresh_from_db()
    assert (second.state, second.refusal) == ("dry_run_failed", "host_key_not_pinned")


def test_a_redelivered_dry_run_does_nothing(deployer, clock, world, fake):
    row = dry(fake, _job_row(ask(deployer, clock, world)))
    deploy_jobs.dry_run(str(row.pk))
    assert len(fake.calls) == 1


# --- confirmation and approval ---------------------------------------------------------------------------------------


def test_confirmation_needs_the_requester_the_slug_and_a_step_up(deployer, clock, world, fake):
    row = dry(fake, _job_row(ask(deployer, clock, world)))
    other = sign_in(clock, "other@example.test", PERMS)
    response = confirm(other, clock, row)
    assert (response.status_code, response.json()["code"]) == (403, "not_requester")
    response = deployer.send("post", f"/api/deployments/{row.pk}/confirm/", {"confirm": "client-a"})
    assert (response.status_code, response.json()["code"]) == (403, "step_up_required")
    deployer.step_up(clock, "deploy.request")  # a step-up for another purpose does not count
    response = deployer.send("post", f"/api/deployments/{row.pk}/confirm/", {"confirm": "client-a"})
    assert response.status_code == 403
    response = confirm(deployer, clock, row, slug="client-b")
    assert (response.status_code, response.json()["code"]) == (400, "confirmation_mismatch")
    response = confirm(deployer, clock, row)
    assert response.status_code == 200 and response.json()["approval_rule"] == "not_required"
    assert response.json()["state"] == "approved"
    assert {e.outcome for e in events("deployment.approved")} == {"refused", "success"}


def test_run_before_confirmation_and_after_the_window_is_refused(deployer, clock, world, fake):
    row = dry(fake, _job_row(ask(deployer, clock, world)))
    response = deployer.send("post", f"/api/deployments/{row.pk}/run/")
    assert (response.status_code, response.json()["code"]) == (409, "wrong_state")
    assert confirm(deployer, clock, row).status_code == 200
    Deployment.objects.filter(pk=row.pk).update(dry_run_at=timezone.now() - timedelta(minutes=31))
    response = deployer.send("post", f"/api/deployments/{row.pk}/run/")
    assert (response.status_code, response.json()["code"]) == (409, "expired")
    services.tick()
    row.refresh_from_db()
    assert row.state == "expired"


def test_the_pre_checks_run_again_at_confirmation(deployer, clock, world, fake):
    row = dry(fake, _job_row(ask(deployer, clock, world)))
    ServerHealth.objects.filter(server=world.server).update(down=True)
    response = confirm(deployer, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "server_down")


def test_cancel_before_the_run_only(deployer, clock, world, fake):
    row = to_queued(deployer, clock, fake, world)
    assert deployer.send("post", f"/api/deployments/{row.pk}/cancel/").json()["state"] == "cancelled"
    deploy_jobs.run(str(row.pk))  # the queued task finds it cancelled: nothing runs
    assert len(fake.calls) == 1  # the dry-run only
    response = deployer.send("post", f"/api/deployments/{row.pk}/cancel/")
    assert (response.status_code, response.json()["code"]) == (409, "wrong_state")


# --- the run and the pull password -----------------------------------------------------------------------------------


def _revoked(fake_zot, password_seen) -> bool:
    return all(not fake_zot.login("client-a", p) for p in password_seen)


@pytest.fixture
def seen(monkeypatch):
    """Records the passwords set_password hands out (to check revoke afterwards; the test's memory only)."""
    passwords = []
    original = registry.set_password

    def recording(slug):
        password = original(slug)
        passwords.append(password)
        return password

    monkeypatch.setattr(registry, "set_password", recording)
    return passwords


def test_a_successful_run_sends_the_password_on_stdin_and_revokes_it(deployer, clock, world, fake, fake_zot, seen):
    row = run(fake, to_queued(deployer, clock, fake, world))
    assert (row.state, row.result, row.expected_version, row.pull_access_revoked) == (
        "verifying", "deployed", "v1.1.0", True)  # fmt: skip
    (password,) = seen
    assert password in fake.calls[-1]["stdin"]
    assert _revoked(fake_zot, seen)
    services.chain_events()
    assert [e.details["confirmed"] for e in events("deployment.pull_password_revoked")] == [True]
    assert events("deployment.started") and events("deployment.finished")[0].details["state"] == "succeeded"


@pytest.mark.parametrize(
    "how",
    ["failure", "exception", "timeout", "lost"],
)
def test_revoke_runs_whatever_the_result(deployer, clock, world, fake, fake_zot, seen, how):
    row = to_queued(deployer, clock, fake, world)
    if how == "failure":
        row = run(fake, row, [line("backup", "failed", 10), result("aborted", 10)], 10)
        expected = "failed_nothing_changed"
    elif how == "lost":
        row = run(fake, row, [line("switch")], lost=True)
        expected = "unknown"
    else:
        fake.raises = RuntimeError("boom") if how == "exception" else SoftTimeLimitExceeded()
        deploy_jobs.run(str(row.pk))
        row.refresh_from_db()
        expected = "unknown"
    assert row.state == expected
    assert len(seen) == 1 and _revoked(fake_zot, seen)
    assert row.pull_access_revoked is True
    services.chain_events()
    assert _alerts("deploy.failed")  # a failure or an unknown result opens an alert


def test_a_revoke_that_is_not_confirmed_is_critical(deployer, clock, world, fake, fake_zot, seen, monkeypatch):
    row = to_queued(deployer, clock, fake, world)

    def stuck(slug, password=None):
        raise registry.RegistryRefused("revoke_not_confirmed")

    monkeypatch.setattr(registry, "revoke", stuck)
    row = run(fake, row)
    assert row.pull_access_revoked is False
    services.chain_events()
    (alert,) = _alerts("deploy.pull_password_not_revoked")
    assert alert.severity == "critical"
    assert [e.details["confirmed"] for e in events("deployment.pull_password_revoked")] == [False]


def test_a_registry_refusal_runs_nothing_and_revokes_nothing(deployer, clock, world, fake, monkeypatch):
    row = to_queued(deployer, clock, fake, world)
    monkeypatch.setattr(registry, "set_password", mock.Mock(side_effect=registry.RegistryRefused("login_not_ready")))
    revoke = mock.Mock()
    monkeypatch.setattr(registry, "revoke", revoke)
    row = run(fake, row)
    assert (row.state, row.refusal, row.pull_access_revoked) == ("failed_nothing_changed", "registry_login_not_ready",
                                                                 None)  # fmt: skip
    assert len(fake.calls) == 1 and not revoke.called


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_password_never_leaks(deployer, clock, world, fake, fake_zot, seen, caplog):
    caplog.set_level(logging.DEBUG)
    row = run(fake, to_queued(deployer, clock, fake, world))
    services.chain_events()
    services.tick()
    (password,) = seen
    text = password.decode()
    assert row.pull_access_revoked is True
    assert all(text not in r.getMessage() and text not in str(r.args) for r in caplog.records)
    with connection.cursor() as cursor:  # every table of every app
        for model in apps.get_models():
            cursor.execute(f"SELECT * FROM {connection.ops.quote_name(model._meta.db_table)}")  # noqa: S608
            assert all(text not in repr(r) for r in cursor.fetchall()), model._meta.label
    for path in fake_zot.directory.iterdir():
        assert text not in path.read_text(errors="replace")
    body = str(deployer.get(f"/api/deployments/{row.pk}/").json())
    assert text not in body


def test_the_deploy_tasks_take_an_id_and_return_nothing():
    for name in ("remote.deploy_jobs.dry_run", "remote.deploy_jobs.run"):
        task = celery_app.tasks[name]
        assert list(inspect.signature(task.run).parameters) in (["deployment_id"],)
        assert task.ignore_result is True
    assert celery_app.conf.task_routes["remote.deploy_jobs.*"] == {"queue": "ssh"}
    source = inspect.getsource(deploy_jobs.run)
    assert source.index("registry.set_password") < source.index("services.deploy") < source.index("finally:")


# --- serialization ---------------------------------------------------------------------------------------------------


def test_one_active_job_per_client(deployer, clock, world, fake):
    second_server = ready_server(client=world.client, installed_release=world.old, installed_recorded_at=timezone.now())
    add_key(second_server)
    ServerHealth.objects.create(server=second_server, first_report_at=timezone.now() - timedelta(hours=1))
    assert ask(deployer, clock, world).status_code == 202
    response = ask(deployer, clock, world, servers=[second_server])
    assert (response.status_code, response.json()["code"]) == (409, "client_busy")


def test_one_active_deployment_per_server(deployer, clock, world, fake):
    assert ask(deployer, clock, world).status_code == 202
    other_client = make_client(kind="internal", slug="client-b")
    mirrored(world.release, other_client)
    Server.objects.filter(pk=world.server.pk).update(client=other_client)
    response = ask(deployer, clock, type(world)(**{**world.__dict__, "client": other_client}))
    assert (response.status_code, response.json()["code"]) == (409, "server_busy")


def test_the_database_refuses_a_second_active_deployment_on_a_server(deployer, clock, world, fake):
    from django.db import IntegrityError, transaction

    row = _job_row(ask(deployer, clock, world))
    job = DeployJob.objects.create(client=make_client(), release=world.release, requested_by=deployer.user, reason="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        Deployment.objects.create(job=job, client=row.client, server=row.server, release=row.release,
                                  kind="update", stage="uat")  # fmt: skip


def test_the_worker_runs_one_deployment_per_client_at_a_time(deployer, clock, world, fake):
    row = to_queued(deployer, clock, fake, world)
    second_server = ready_server(client=world.client, installed_release=world.old, installed_recorded_at=timezone.now())
    job = DeployJob.objects.create(client=world.client, release=world.release, requested_by=deployer.user,
                                   reason="x", state="done")  # fmt: skip
    Deployment.objects.create(job=job, client=world.client, server=second_server, release=world.release,
                              kind="update", stage="uat", state="running")  # fmt: skip
    row = run(fake, row)
    assert (row.state, row.refusal) == ("failed_nothing_changed", "client_busy")
    assert len(fake.calls) == 1  # the dry-run only


def test_the_worker_re_validates_the_requester(deployer, clock, world, fake):
    row = to_queued(deployer, clock, fake, world)
    type(deployer.user).objects.filter(pk=deployer.user.pk).update(is_active=False)
    row = run(fake, row)
    assert (row.state, row.refusal) == ("failed_nothing_changed", "requester_inactive")
    assert len(fake.calls) == 1


# --- verify ----------------------------------------------------------------------------------------------------------


def _report(server, version, when=None):
    when = when or timezone.now() + timedelta(seconds=1)
    ServerHealth.objects.filter(server=server).update(
        last_report_at=when, current={"detail": {"release": {"version": version}}}
    )
    seq = int(when.timestamp() * 1000)
    ReportSample.objects.create(server=server, sampled_at=when, received_at=when, stream="s", seq=seq,
                                detail={"release": {"version": version}})  # fmt: skip


def test_verify_success_records_the_installed_release(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world))
    _report(world.server, "v1.1.0")
    services.tick()
    row.refresh_from_db()
    assert row.state == "verified"
    world.server.refresh_from_db()
    assert world.server.installed_release_id == world.release.pk
    assert events("deployment.verified")[0].details["reported"] == "v1.1.0"
    assert DeployJob.objects.get(pk=row.job_id).state == "done"


def test_verify_mismatch_is_degraded_with_a_warning(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world))
    _report(world.server, "v1.0.0")
    services.tick()
    row.refresh_from_db()
    assert row.state == "verifying"  # inside the window it waits
    services.tick(now=timezone.now() + timedelta(minutes=11))
    row.refresh_from_db()
    assert row.state == "degraded"
    (alert,) = _alerts("deploy.verify_failed")
    assert alert.severity == "warning"
    world.server.refresh_from_db()
    assert world.server.installed_release_id == world.old.pk


def test_a_rolled_back_run_verifies_the_previous_version(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world), [line("switch"), result("rolled_back", 20)], 20)
    assert (row.state, row.expected_version) == ("verifying", "v1.0.0")
    _report(world.server, "v1.0.0")
    services.tick()
    row.refresh_from_db()
    assert row.state == "verified_rolled_back"


# --- unknown and reconcile -------------------------------------------------------------------------------------------


def test_a_lost_session_is_settled_only_by_stable_reports(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world), RUN_OK[:3], lost=True)
    assert row.state == "unknown"
    services.tick()
    row.refresh_from_db()
    assert row.state == "unknown"  # nothing reported: never assumed
    base = timezone.now()
    _report(world.server, "v1.1.0", base + timedelta(seconds=1))
    _report(world.server, "v1.1.0", base + timedelta(seconds=2))
    services.tick()
    row.refresh_from_db()
    assert row.state == "unknown"  # two reports are not enough
    _report(world.server, "v1.1.0", base + timedelta(seconds=3))
    services.tick()
    row.refresh_from_db()
    assert (row.state, row.result) == ("reconciled", "succeeded_unrecorded")
    assert events("deployment.reconciled")[0].details["reported"] == "v1.1.0"


def test_unknown_past_the_window_needs_a_human_then_a_reconcile_re_run(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world), RUN_OK[:3], lost=True)
    services.tick(now=timezone.now() + timedelta(minutes=16))
    row.refresh_from_db()
    assert row.state == "needs_human"
    assert [a.severity for a in _alerts("deploy.unknown")] == ["critical"]
    deployer.step_up(clock, "deploy.reconcile")
    response = deployer.send("post", f"/api/deployments/{row.pk}/reconcile/")
    assert response.status_code == 202, response.content
    again = Deployment.objects.get(pk=response.json()["id"])
    assert (again.kind, again.reconciles_id) == ("reconcile", row.pk)
    again = dry(fake, again, [line("recover", "planned"), result("dry-run", 0)])
    assert again.state == "awaiting_confirmation"
    assert confirm(deployer, clock, again).status_code == 200
    assert deployer.send("post", f"/api/deployments/{again.pk}/run/").status_code == 202
    again = run(fake, Deployment.objects.get(pk=again.pk))
    assert again.state == "verifying"
    row.refresh_from_db()
    assert row.state == "reconciled"


def test_a_reconcile_whose_dry_run_finds_nothing_closes(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world), RUN_OK[:3], lost=True)
    deployer.step_up(clock, "deploy.reconcile")
    again = Deployment.objects.get(pk=deployer.send("post", f"/api/deployments/{row.pk}/reconcile/").json()["id"])
    assert dry(fake, again).state == "closed"


def test_a_worker_that_died_mid_run_is_unknown(deployer, clock, world, fake):
    row = to_queued(deployer, clock, fake, world)
    services.claim_run(row.pk)  # the worker claims it, then dies
    services.tick(now=timezone.now() + timedelta(minutes=31))
    row.refresh_from_db()
    assert (row.state, row.result) == ("unknown", "no_result")


# --- the probe's down alert is muted during the deploy window --------------------------------------------------------


def test_the_down_alert_is_muted_during_the_window_and_not_after(deployer, clock, world, fake):
    row = to_queued(deployer, clock, fake, world)
    services.claim_run(row.pk)
    now = timezone.now()
    assert monitoring.deploying(world.server.pk, now)
    services.record_run(row.pk, remote_outcome(RUN_OK))
    row.refresh_from_db()
    assert monitoring.deploying(world.server.pk, now + timedelta(minutes=4))
    assert not monitoring.deploying(world.server.pk, now + timedelta(minutes=6))
    with mock.patch.object(monitoring, "_open") as opened:
        health = ServerHealth.objects.get(server=world.server)
        health.down = True
        monitoring._alerts(health, world.server, now)
        muted_during = [c for c in opened.call_args_list if c.args[0] == monitoring.DOWN]
        opened.reset_mock()
        monitoring._alerts(health, world.server, now + timedelta(minutes=6))
        muted_after = [c for c in opened.call_args_list if c.args[0] == monitoring.DOWN]
    assert muted_during and muted_during[0].args[-1] is True
    assert muted_after and muted_after[0].args[-1] is False


def remote_outcome(lines, exit_status=0):
    from remote.transport import Outcome

    return Outcome(exit_status, lines, False, 5)


def test_no_event_row_or_step_carries_output(deployer, clock, world, fake):
    run(fake, to_queued(deployer, clock, fake, world))
    for event in DeployEvent.objects.all():
        assert "/opt/edtech" not in str(event.details)
    for name in [f.name for f in DeploymentStep._meta.fields] + [f.name for f in Deployment._meta.fields]:
        assert "output" not in name and "stdin" not in name
