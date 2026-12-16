"""``GET /api/clients/<id>/running/`` (PR F7b, the client finance page's Releases tab): the release each of a client's
servers in service runs. Read only; a server reader or a release reader (``releases.view`` alone may see it, design
/finance.md §8), and only each server's label and its release. Read by a user lacking each permission in turn."""

from __future__ import annotations

import uuid

import pytest
from django.utils import timezone

from fleet.models import Server

from .conftest import make_client, make_release, make_server, sign_in

pytestmark = pytest.mark.django_db


def running_path(client_id) -> str:
    return f"/api/clients/{client_id}/running/"


@pytest.fixture
def fleet_rows():
    """A client with a server running a release, a server with none recorded, an archived and a decommissioned one;
    and another client's server."""
    client, other = make_client(), make_client()
    release = make_release("v2.3.0")
    make_server(
        label="a-runs", client=client, address="192.0.2.10", notes="Private note.", installed_release=release,
        installed_recorded_at=timezone.now(), cost_amount=12, cost_currency="EUR", cost_period="month",
    )  # fmt: skip
    make_server(label="b-none", client=client)
    now = timezone.now()
    ran = {"installed_release": release, "installed_recorded_at": now}
    make_server(label="c-archived", client=client, archived_at=now, **ran)
    make_server(label="d-gone", client=client, status=Server.Status.DECOMMISSIONED, **ran)
    make_server(label="e-other", client=other, **ran)
    return client, release


@pytest.mark.parametrize(
    "perms",
    [
        {"releases.view": "all"},  # lacking every server, client and finance permission
        {"releases.manage": "all"},
        {"servers.view": "all"},  # lacking a release permission
        {"servers.set_host_key": "all"},
    ],
)
def test_a_server_or_release_reader_reads_the_label_and_release_of_each_server_in_service(clock, fleet_rows, perms):
    client, release = fleet_rows
    reader = sign_in(clock, "running.reader@example.test", perms)
    response = reader.get(running_path(client.pk))
    assert response.status_code == 200, response.content
    rows = response.json()["results"]
    assert [row["server"]["label"] for row in rows] == ["a-runs", "b-none"]
    assert rows[0]["release"] == {"id": str(release.pk), "tag": "v2.3.0"} and rows[0]["recorded_at"]
    assert rows[1]["release"] is None and rows[1]["attention"] is None
    assert set(rows[0]) == {"server", "release", "recorded_at", "attention"}
    assert set(rows[0]["server"]) == {"id", "label"}
    text = response.content.decode()
    for leaked in ("192.0.2.10", "Private note", "EUR", client.name):
        assert leaked not in text


@pytest.mark.parametrize(
    "perms",
    [
        {"clients.view": "all", "clients.business_metrics": "all"},  # lacking a server and a release reader
        {"finance.view": "all", "finance.manage": "all"},
        {"deploy.live": "all", "deploy.uat": "all", "clients.manage": "all"},
        {"servers.costs": "all"},  # the cost permission reads no server
    ],
)
def test_without_a_server_or_release_reader_it_is_refused(clock, fleet_rows, perms):
    client, _release = fleet_rows
    assert sign_in(clock, "running.refused@example.test", perms).get(running_path(client.pk)).status_code == 403


def test_signed_out_it_is_refused(client, fleet_rows):
    assert client.get(running_path(fleet_rows[0].pk)).status_code in (401, 403)


def test_an_unknown_client_is_404(clock):
    reader = sign_in(clock, "running.reader@example.test", {"releases.view": "all"})
    assert reader.get(running_path(uuid.uuid4())).status_code == 404


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_it_is_read_only(clock, fleet_rows, method):
    reader = sign_in(clock, "running.manager@example.test", {"servers.manage": "all", "releases.manage": "all"})
    assert reader.send(method, running_path(fleet_rows[0].pk), {"release": None}).status_code == 405
