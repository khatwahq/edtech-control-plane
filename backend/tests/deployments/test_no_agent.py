"""A server without the monitoring agent (GAP 9): no ``ServerHealth`` row, or one whose ``first_report_at`` is null (the
agent never reported, so no ``BackupRun`` can exist). A first deploy or an update to it goes ahead with the warning
``backup_unverified_no_agent`` instead of the ``backup_stale`` refusal; the deploy dialog reads the warning from the
client's deployments answer, and the run's ``deployment.started`` event records it. A server with the agent and stale
backups is still refused, and so is a down one."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from deployments import prechecks, services
from deployments.models import Deployment
from fleet.models import Server
from monitoring.models import BackupRun, ServerHealth

from .conftest import RUN_OK, add_key, ask, confirm, dry, events, ready_server, result, run, to_queued
from .conftest import line as step

WARNING = "backup_unverified_no_agent"


def _no_backups():
    BackupRun.objects.all().delete()


def _no_health_row(world):
    ServerHealth.objects.filter(server=world.server).delete()


def _never_reported(world):
    ServerHealth.objects.filter(server=world.server).update(first_report_at=None)


def _first_deploy(world):
    Server.objects.filter(pk=world.server.pk).update(
        status=Server.Status.PROVISIONED, installed_release=None, installed_recorded_at=None
    )


def _warnings(deployer, world) -> dict:
    response = deployer.get(f"/api/clients/{world.client.pk}/deployments/")
    assert response.status_code == 200, response.content
    return response.json()["server_warnings"]


@pytest.mark.parametrize("without", [_no_health_row, _never_reported], ids=["no_health_row", "never_reported"])
@pytest.mark.parametrize("kind", ["update", "first"])
def test_a_server_without_the_agent_is_warned_not_refused(deployer, clock, world, without, kind):
    _no_backups()
    without(world)
    if kind == "first":
        _first_deploy(world)
    assert _warnings(deployer, world) == {str(world.server.pk): [WARNING]}
    assert prechecks.warnings(world.server) == [WARNING]
    response = ask(deployer, clock, world)
    assert response.status_code == 202, response.content
    assert response.json()["deployments"][0]["kind"] == kind


def test_the_warning_text_is_the_one_the_dialog_shows():
    assert prechecks.WARNINGS[WARNING] == (
        "This server has no monitoring agent yet, so the panel cannot see its nightly backups. deploy.sh takes its "
        "own backup before it changes anything."
    )


def test_a_server_with_the_agent_and_stale_backups_is_still_refused(deployer, clock, world):
    _no_backups()
    assert _warnings(deployer, world) == {}
    response = ask(deployer, clock, world)
    assert (response.status_code, response.json()["code"]) == (409, "backup_stale")
    assert Deployment.objects.count() == 0


def test_a_new_agent_is_exempt_as_before_and_not_warned(deployer, clock, world):
    _no_backups()
    ServerHealth.objects.filter(server=world.server).update(first_report_at=timezone.now() - timedelta(hours=2))
    assert _warnings(deployer, world) == {}
    assert ask(deployer, clock, world).status_code == 202


def test_a_down_server_without_the_agent_is_still_refused(deployer, clock, world):
    """The outside probe makes a health row of its own: down, and no agent report ever."""
    _no_backups()
    ServerHealth.objects.filter(server=world.server).update(first_report_at=None, down=True)
    response = ask(deployer, clock, world)
    assert (response.status_code, response.json()["code"]) == (409, "server_down")


def test_only_servers_in_service_without_the_agent_are_listed(deployer, world):
    ready_server(client=world.client, status=Server.Status.PLANNED, label="planned-1")  # not in service
    ready_server(client=world.client, label="archived-1", archived_at=timezone.now())
    probed = ready_server(client=world.client, label="probed-1")
    ServerHealth.objects.create(server=probed)  # the probe's row only: no agent
    assert _warnings(deployer, world) == {str(probed.pk): [WARNING]}


# --- the audit flag on the run's start event -------------------------------------------------------------------------


@pytest.mark.parametrize("agent", [False, True])
def test_the_start_event_records_whether_it_went_ahead_with_the_warning(deployer, clock, world, fake, agent):
    if not agent:
        _no_backups()
        _no_health_row(world)
    row = run(fake, to_queued(deployer, clock, fake, world))
    assert row.state == "verifying"
    assert row.backup_unverified_no_agent is (not agent)
    services.chain_events()
    (event,) = events("deployment.started")
    assert event.details["backup_unverified_no_agent"] is (not agent)


@pytest.mark.parametrize("agent", [False, True])
def test_the_deployment_stores_the_warning_for_its_page(deployer, clock, world, agent):
    if not agent:
        _no_backups()
        _no_health_row(world)
    response = ask(deployer, clock, world)
    assert response.status_code == 202, response.content
    (row,) = response.json()["deployments"]
    assert row["backup_unverified_no_agent"] is (not agent)
    assert deployer.get(f"/api/deployments/{row['id']}/").json()["backup_unverified_no_agent"] is (not agent)


def test_the_claim_refreshes_the_stored_warning(deployer, clock, world, fake):
    """The agent reported between the request and the run: the run did not go ahead with the warning."""
    _no_backups()
    _no_health_row(world)
    row = to_queued(deployer, clock, fake, world)
    assert row.backup_unverified_no_agent is True
    ServerHealth.objects.create(server=world.server, first_report_at=timezone.now() - timedelta(hours=1))
    services.claim_run(row.pk)
    row.refresh_from_db()
    assert (row.state, row.backup_unverified_no_agent) == ("running", False)
    services.chain_events()
    assert events("deployment.started")[0].details["backup_unverified_no_agent"] is False


def test_a_reconcile_keeps_its_rule_and_is_not_flagged(deployer, clock, world, fake):
    """A reconcile never checks the probe or the backup (``check_reconcile``), so it has no warning either."""
    _no_backups()
    _no_health_row(world)
    row = run(fake, to_queued(deployer, clock, fake, world), RUN_OK[:3], lost=True)
    assert row.state == "unknown"
    deployer.step_up(clock, "deploy.reconcile")
    response = deployer.send("post", f"/api/deployments/{row.pk}/reconcile/")
    assert response.status_code == 202, response.content
    again = dry(fake, Deployment.objects.get(pk=response.json()["id"]), [step("recover", "planned"),
                                                                         result("dry-run", 0)])  # fmt: skip
    assert confirm(deployer, clock, again).status_code == 200
    assert deployer.send("post", f"/api/deployments/{again.pk}/run/").status_code == 202
    run(fake, Deployment.objects.get(pk=again.pk))
    services.chain_events()
    flags = {e.target_id: e.details["backup_unverified_no_agent"] for e in events("deployment.started")}
    assert flags == {str(row.pk): True, str(again.pk): False}
    assert Deployment.objects.get(pk=again.pk).backup_unverified_no_agent is False


def test_a_server_of_another_client_is_not_in_the_warnings(deployer, world):
    other = ready_server(label="other-1")
    add_key(other)
    assert str(other.pk) not in _warnings(deployer, world)
