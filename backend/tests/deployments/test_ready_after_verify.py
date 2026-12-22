"""Decision 54: a ``provisioned`` server's reports verify its first deploy, and the verified deployment moves it to
``ready``. The reports here go through the real ingest endpoint; nothing reaches a server."""

from __future__ import annotations

import copy
import json
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.cache import cache
from django.utils import timezone

from deployments import services
from deployments.models import Deployment
from fleet import services as fleet
from fleet.models import Client, Server
from monitoring import tokens
from monitoring.models import ServerHealth
from tests.fleet.conftest import make_client

from .conftest import events, run, to_queued

pytestmark = pytest.mark.django_db
VECTOR = json.loads((Path(__file__).parents[2] / "monitoring/schema/report-v1.json").read_text())


@pytest.fixture
def fresh(world):
    """The world's server as Prepare leaves it: provisioned, nothing installed, never reported."""
    cache.clear()
    Server.objects.filter(pk=world.server.pk).update(
        status="provisioned", installed_release=None, installed_recorded_at=None
    )
    ServerHealth.objects.filter(server=world.server).delete()  # guard: unscoped-ok: test
    world.server.refresh_from_db()
    return world


def _agent_reports(client, server, version):
    body = copy.deepcopy(VECTOR)
    sent = timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    body.update(server=str(server.pk), seq=1, stream="stream-aaaaaaaaaaaaaaaa", late=False, age_s=0, sent_at=sent)
    body["release"]["version"] = version
    bearer = tokens._new(server, None).bearer
    return client.generic(
        "POST", "/hooks/report/", json.dumps(body), "application/json", REMOTE_ADDR=server.address,
        HTTP_AUTHORIZATION=f"Bearer {bearer}",
    )  # fmt: skip


def _state(world) -> str:
    return Server.objects.get(pk=world.server.pk).status  # guard: unscoped-ok: test


def test_a_verified_first_deploy_moves_the_server_to_ready_once(client, deployer, clock, fresh, fake):
    row = run(fake, to_queued(deployer, clock, fake, fresh))
    assert (row.kind, row.state) == ("first", "verifying")
    assert _agent_reports(client, fresh.server, "v1.1.0").status_code == 204
    assert _state(fresh) == "provisioned"  # the report alone changes nothing
    services.tick()
    row.refresh_from_db()
    assert row.state == "verified" and _state(fresh) == "ready"
    assert Client.objects.get(pk=fresh.client.pk).business_source_id == fresh.server.pk  # guard: unscoped-ok: test
    (event,) = events("servers.ready_after_deploy")
    assert (event.actor_id, event.details) == (None, {"deployment_id": str(row.pk)})
    services.tick()
    assert len(events("servers.ready_after_deploy")) == 1


def test_a_deploy_that_is_not_verified_leaves_the_server_provisioned(client, deployer, clock, fresh, fake):
    row = run(fake, to_queued(deployer, clock, fake, fresh))
    assert _agent_reports(client, fresh.server, "v1.0.0").status_code == 204
    services.tick(now=timezone.now() + timedelta(minutes=11))
    row.refresh_from_db()
    assert row.state == "degraded" and _state(fresh) == "provisioned"


@pytest.mark.parametrize("change", ["rolled_back", "old", "no_address", "other_client", "archived", "client_archived"])
def test_what_never_moves_a_server_to_ready(deployer, clock, fresh, fake, change):
    row = run(fake, to_queued(deployer, clock, fake, fresh))
    now = timezone.now()
    Deployment.objects.filter(pk=row.pk).update(state="verified", settled_at=now)
    if change == "rolled_back":
        Deployment.objects.filter(pk=row.pk).update(state="verified_rolled_back")
    elif change == "old":
        Deployment.objects.filter(pk=row.pk).update(settled_at=now - services.READY_WINDOW - timedelta(minutes=1))
    elif change == "no_address":
        Server.objects.filter(pk=fresh.server.pk).update(address="")
    elif change == "other_client":
        Server.objects.filter(pk=fresh.server.pk).update(client=make_client(domain="other.example.com"))
    elif change == "archived":
        Server.objects.filter(pk=fresh.server.pk).update(archived_at=now)
    else:
        Client.objects.filter(pk=fresh.client.pk).update(status="archived")  # guard: unscoped-ok: test
    services.tick()
    assert _state(fresh) == "provisioned" and events("servers.ready_after_deploy") == []


@pytest.mark.parametrize("status", ["planned", "maintenance", "decommissioned", "ready"])
def test_only_a_provisioned_server_is_moved(fresh, status):
    Server.objects.filter(pk=fresh.server.pk).update(status=status)
    assert fleet.ready_after_verified_deploy(fresh.server.pk, fresh.client.pk, fresh.server.pk) is False
    assert _state(fresh) == status
