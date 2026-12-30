"""``GET /api/clients/<id>/last-deploy/``: the client hub's last deploy. A deploy reader and a client reader, through
``for_user``; the newest run that reached the server; codes only."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from deployments.models import DeployJob, Deployment
from rbac import catalog
from tests.fleet.conftest import make_client, make_release, make_server
from tests.rbac.conftest import make_user, sign_in

pytestmark = pytest.mark.django_db
READS = {"deploy.uat": "all", "clients.view": "all"}


def path(client_id) -> str:
    return f"/api/clients/{client_id}/last-deploy/"


@pytest.fixture
def requester():
    return make_user("last.requester@example.test")[0]


def deployment(requester, client, tag, *, ago, **fields) -> Deployment:
    release = make_release(tag)
    server = make_server(client=client)
    job = DeployJob.objects.create(
        client=client, release=release, requested_by=requester, reason="Private reason.", state="done"
    )
    started = None if ago is None else timezone.now() - timedelta(hours=ago)
    return Deployment.objects.create(
        job=job, client=client, server=server, release=release, kind="update", stage="uat", started_at=started,
        **{"state": "verified", "result": "deployed", **fields},
    )  # fmt: skip


def test_the_newest_run_that_reached_a_server(clock, requester):
    client, other = make_client(), make_client()
    deployment(requester, client, "v1.0.0", ago=5)
    newest = deployment(
        requester, client, "v1.1.0", ago=2, state="failed_after_migrate", result="health_failed",
        running_version="v1.0.0", finished_at=timezone.now(),
    )  # fmt: skip
    deployment(requester, client, "v1.2.0", ago=None, state="cancelled", result="")  # never ran
    deployment(requester, other, "v9.0.0", ago=1)
    response = sign_in(clock, "last.reader@example.test", READS).get(path(client.pk))
    assert response.status_code == 200, response.content
    row = response.json()["last_deploy"]
    assert row["id"] == str(newest.pk) and row["finished_at"] and row["started_at"]
    assert (row["version"], row["running_version"], row["state"], row["result"]) == (
        "v1.1.0", "v1.0.0", "failed_after_migrate", "health_failed",
    )  # fmt: skip
    text = response.content.decode()
    assert "Private reason" not in text and "last.requester" not in text


def test_a_client_never_deployed_reads_null_and_an_unknown_client_is_404(clock):
    reader = sign_in(clock, "last.reader@example.test", READS)
    assert reader.get(path(make_client().pk)).json() == {"last_deploy": None}
    assert reader.get(path(uuid.uuid4())).status_code == 404


@pytest.mark.parametrize(
    "perms",
    [
        {"clients.view": "all", "servers.view": "all"},  # no deploy reader
        {"deploy.uat": "all", "deploy.live": "all", "servers.view": "all"},  # no client reader
        {"crm.view": "own", "audit.view": "own"},  # own-scoped keys open nothing here, on anyone's client
    ],
)
def test_without_both_readers_it_is_refused(clock, requester, perms):
    client = make_client()
    deployment(requester, client, "v1.0.0", ago=1)
    assert sign_in(clock, "last.refused@example.test", perms).get(path(client.pk)).status_code == 403


def test_no_reader_of_it_can_be_granted_at_own_scope():
    for key in ("deploy.uat", "deploy.live", "deploy.approve", "clients.view", "clients.manage"):
        assert tuple(catalog.get(key).scopes) == ("all",)
