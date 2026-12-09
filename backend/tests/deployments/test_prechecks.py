"""Every pre-check refusal (design/phase-3.md §5.1, WORKFLOWS.md §2.2): each with its stable code, nothing created, the
step-up not spent, and a refused ``deployment.requested`` event."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.utils import timezone

from deployments.models import Deployment
from features import catalog
from fleet.models import Client, Server
from monitoring.models import BackupRun, ServerHealth
from releases.models import ReleaseImage
from tests.remote.conftest import OTHER_PIN

from .conftest import ask, events, make_release, ready_server, sign_in


def _refused(response, want, status=409):
    assert response.status_code == status, response.content
    assert response.json()["code"] in (want,)
    assert Deployment.objects.count() == 0


def _update(model, row, **fields):
    model.objects.filter(pk=row.pk).update(**fields)


def test_a_request_passes_and_queues_one_dry_run_per_server(deployer, clock, world, django_capture_on_commit_callbacks,
                                                            sent):  # fmt: skip
    with django_capture_on_commit_callbacks(execute=True):
        response = ask(deployer, clock, world)
    assert response.status_code == 202, response.content
    body = response.json()
    assert body["state"] == "active" and body["tag"] == "v1.1.0"
    (row,) = body["deployments"]
    assert (row["state"], row["kind"], row["from_version"]) == ("dry_running", "update", "v1.0.0")
    assert sent == [("remote.deploy_jobs.dry_run", row["id"])]
    (event,) = events("deployment.requested")
    assert event.details["reason_given"] is True and "monthly" not in str(event.details)


CASES = {
    "client_archived": lambda w: _update(Client, w.client, status="archived"),
    "client_suspended": lambda w: _update(Client, w.client, status="suspended"),
    "support_ended_policy_stop": lambda w: _update(Client, w.client, support_until=date(2020, 1, 1)),
    "release_not_available": lambda w: _update(type(w.release), w.release, withdrawn=True),
    "release_not_mirrored": lambda w: _update(type(w.release), w.release, mirror_state="failed"),
    "release_not_built_for_client": lambda w: ReleaseImage.objects.filter(app="dashboard").delete(),
    "above_pin": lambda w: _update(Client, w.client, pinned_release=w.old),
    "server_archived": lambda w: _update(Server, w.server, archived_at=timezone.now()),
    "server_state": lambda w: _update(Server, w.server, status="planned"),
    "host_key_not_pinned": lambda w: _update(Server, w.server, ssh_host_key_fingerprint=""),
    "host_hold": lambda w: _update(Server, w.server, host_hold_until=timezone.now() + timedelta(hours=1),
                                   host_prior_fingerprint=OTHER_PIN),
    "version_unknown": lambda w: _update(Server, w.server, installed_release=None, installed_recorded_at=None),
    "same_version": lambda w: _update(Server, w.server, installed_release=w.release),
    "downgrade": lambda w: _update(Server, w.server, installed_release=make_release("v2.0.0")),
    "server_down": lambda w: _update(ServerHealth, w.server.health, down=True),
    "backup_stale": lambda w: BackupRun.objects.all().delete(),
}  # fmt: skip


@pytest.mark.parametrize("want", sorted(CASES))
def test_every_pre_check_refuses_with_its_code(deployer, clock, world, want):
    CASES[want](world)
    _refused(ask(deployer, clock, world), want)
    (event,) = events("deployment.requested")
    assert (event.outcome, event.details) == ("refused", {"refusal": want})
    # the refusal comes before the step-up: the proof was not spent, the same request is refused the same way
    assert ask(deployer, clock, world, step_up=False).json()["code"] in (want,)


def test_no_ssh_key(deployer, clock, world):
    from fleet import services as fleet

    fleet.destroy_ssh_key(fleet.active_ssh_key(world.server.pk, "ssh_edtech_ops").pk, reason="owner")
    _refused(ask(deployer, clock, world), "no_ssh_key")


def test_a_non_mirrored_release_is_refused(deployer, clock, world):
    for state in ("", "failed", "refused"):
        _update(type(world.release), world.release, mirror_state=state)
        _refused(ask(deployer, clock, world), "release_not_mirrored")


def test_a_server_of_another_client_is_refused(deployer, clock, world):
    other = ready_server()
    _refused(ask(deployer, clock, world, servers=[other]), "server_not_of_client")


def test_a_customer_is_deployed_to_with_no_internal_verified_deployment(deployer, clock, world):
    """No staging gate (decision 39): a customer client gets a release no internal client has verified."""
    _update(Client, world.client, kind="customer")
    assert not Deployment.objects.filter(release=world.release, client__kind="internal").exists()
    response = ask(deployer, clock, world)
    assert response.status_code == 202, response.content
    assert response.json()["deployments"][0]["state"] == "dry_running"


@pytest.mark.parametrize("want", sorted(CASES))
def test_a_customer_is_still_refused_by_every_other_pre_check(deployer, clock, world, want):
    _update(Client, world.client, kind="customer")
    CASES[want](world)
    _refused(ask(deployer, clock, world), want)


def test_a_live_client_is_refused_until_the_gate(clock, world):
    _update(Client, world.client, stage="live")
    uat_only = sign_in(clock, "uat.only@example.test", {"deploy.uat": "all", "clients.view": "all",
                                                         "servers.view": "all"})  # fmt: skip
    uat_only.step_up(clock, "deploy.request")
    response = ask(uat_only, clock, world, step_up=False)
    assert (response.status_code, response.json()["code"]) == (403, "permission_denied")
    live = sign_in(clock, "live@example.test", {"deploy.live": "all", "clients.view": "all", "servers.view": "all"})
    _refused(ask(live, clock, world), "live_gate_closed")


def test_a_release_that_gates_modules_needs_a_confirmed_file_with_ten_days(deployer, clock, world, monkeypatch):
    gated = catalog.FEATURES[0].__class__(**{**catalog.FEATURES[0].__dict__, "gated_since": "v1.1.0"})
    monkeypatch.setattr(catalog, "FEATURES", (gated, *catalog.FEATURES[1:]))
    _refused(ask(deployer, clock, world), "features_file_not_confirmed")
    from features import services as features

    monkeypatch.setattr(features, "confirmed_file_ok", lambda client_id, min_days: min_days == 10)
    assert ask(deployer, clock, world, step_up=False).status_code == 202


def test_a_new_agent_is_exempt_from_the_backup_check(deployer, clock, world):
    BackupRun.objects.all().delete()
    _update(ServerHealth, world.server.health, first_report_at=timezone.now() - timedelta(hours=2))
    assert ask(deployer, clock, world).status_code == 202


def test_a_first_deploy_skips_version_health_and_backup(deployer, clock, world):
    _update(Server, world.server, status="provisioned", installed_release=None, installed_recorded_at=None)
    BackupRun.objects.all().delete()
    _update(ServerHealth, world.server.health, down=True)
    response = ask(deployer, clock, world)
    assert response.status_code == 202
    assert response.json()["deployments"][0]["kind"] == "first"


def test_the_reported_version_counts_against_a_downgrade(deployer, clock, world):
    _update(ServerHealth, world.server.health, current={"detail": {"release": {"version": "v1.5.0"}}})
    _refused(ask(deployer, clock, world), "downgrade")


def test_needs_a_reader_of_clients_and_servers_and_a_step_up(clock, world):
    blind = sign_in(clock, "blind@example.test", {"deploy.uat": "all", "clients.view": "all"})
    blind.step_up(clock, "deploy.request")
    assert ask(blind, clock, world, step_up=False).json()["code"] == "reader_required"
    full = sign_in(clock, "full@example.test", {"deploy.uat": "all", "clients.view": "all", "servers.view": "all"})
    response = ask(full, clock, world, step_up=False)
    assert (response.status_code, response.json()["code"]) == (403, "step_up_required")


def test_business_roles_cannot_reach_the_api(clock, world):
    viewer = sign_in(clock, "viewer@example.test", {"clients.view": "all", "servers.view": "all"})
    assert viewer.get("/api/deployments/").status_code == 403
    assert ask(viewer, clock, world, step_up=False).status_code == 403
