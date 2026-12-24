"""``GET /api/clients/<id>/health/``: the client hub's health and certificate summary. Server readers only, through
``for_user``; codes and times, no alert text or report value; a fixed number of queries."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from fleet.models import Server
from monitoring.models import ServerHealth
from notifications.models import Alert, Subject
from rbac import catalog

from .conftest import make_client, make_server, sign_in

pytestmark = pytest.mark.django_db


def path(client_id) -> str:
    return f"/api/clients/{client_id}/health/"


@pytest.fixture
def reader(clock):
    return sign_in(clock, "health.reader@example.test", {"servers.view": "all"})


def watched(client, *, state="ok", days=60, probed_ago=timedelta(), tls=None, **server):
    now = timezone.now()
    row = make_server(client=client, **{"status": Server.Status.READY, **server})
    fields = {"tls_checked_at": now, "tls_not_after": now + timedelta(days=days, hours=1), **(tls or {})}
    ServerHealth.objects.create(server=row, state=state, last_probe_at=now - probed_ago, last_report_at=now, **fields)
    return row


def test_a_healthy_client_reads_its_report_time_and_certificate(reader):
    client = make_client()
    watched(client, label="a", address="192.0.2.10", notes="Private note.")
    data = reader.get(path(client.pk)).json()
    assert data["status"] == "healthy" and data["last_report_at"] and data["last_checked_at"]
    certificate = data["certificate"]
    assert (certificate["status"], certificate["days_left"], certificate["error"]) == ("healthy", 60, None)
    assert certificate["expires_at"] and set(data["servers"][0]["server"]) == {"id", "label"}


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"state": "down"}, "down"),
        ({"state": "degraded"}, "warn"),
        ({"state": "silent"}, "warn"),
        ({"state": "unknown"}, "unknown"),
        ({"probed_ago": timedelta(minutes=10)}, "unknown"),
        ({"status": Server.Status.MAINTENANCE}, "maintenance"),
    ],
)
def test_the_server_status(reader, kwargs, expected):
    client = make_client()
    watched(client, **kwargs)
    assert reader.get(path(client.pk)).json()["status"] == expected


def test_the_client_takes_its_worst_server_and_an_open_alert_warns_without_its_text(reader):
    client = make_client()
    watched(client, label="a")
    alerted = watched(client, label="b")
    Alert.objects.create(
        kind="tls.expiry", severity="warning", subject_type=Subject.SERVER, subject_id=alerted.pk,
        dedupe="test", text="Alert words.",
    )  # fmt: skip
    response = reader.get(path(client.pk))
    assert response.json()["status"] == "warn"
    assert response.json()["servers"][1]["alerts"] == {"critical": 0, "warning": 1}
    assert "Alert words" not in response.content.decode()


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"days": 10}, "warning"),
        ({"days": 1}, "critical"),
        ({"tls": {"tls_missing": ["www.client-a.example.test"]}}, "warning"),
        ({"tls": {"tls_error": "tls_verify"}}, "unreadable"),
        ({"tls": {"tls_checked_at": None}}, "not_checked"),
        ({"tls": {"tls_checked_at": timezone.now() - timedelta(days=5)}}, "stale"),
    ],
)
def test_the_certificate_status(reader, kwargs, expected):
    client = make_client()
    watched(client, **kwargs)
    assert reader.get(path(client.pk)).json()["certificate"]["status"] == expected


def test_only_the_clients_own_servers_in_service_count(reader):
    client, other = make_client(), make_client()
    watched(other, state="down")
    watched(client, state="down", status=Server.Status.DECOMMISSIONED)
    watched(client, state="down", archived_at=timezone.now())
    data = reader.get(path(client.pk)).json()
    assert data == {
        "status": None, "last_report_at": None, "last_checked_at": None, "certificate": None, "servers": []
    }  # fmt: skip


def test_the_queries_do_not_grow_with_the_servers(reader):
    one, many = make_client(), make_client()
    watched(one)
    for _ in range(4):
        watched(many)
    reader.get(path(one.pk))
    with CaptureQueriesContext(connection) as first:
        reader.get(path(one.pk))
    with CaptureQueriesContext(connection) as second:
        reader.get(path(many.pk))
    assert len(first) == len(second)


@pytest.mark.parametrize(
    "perms",
    [
        {"clients.view": "all", "clients.manage": "all"},
        {"deploy.live": "all", "deploy.uat": "all"},
        {"servers.costs": "all"},
        {"crm.view": "own", "audit.view": "own"},  # own-scoped keys open nothing here, on anyone's client
    ],
)
def test_without_a_server_reader_it_is_refused(clock, perms):
    client = make_client()
    watched(client)
    assert sign_in(clock, "health.refused@example.test", perms).get(path(client.pk)).status_code == 403


def test_no_server_reader_can_be_granted_at_own_scope_and_an_unknown_client_is_404(reader):
    for key in ("servers.view", "servers.manage", "servers.set_host_key"):
        assert tuple(catalog.get(key).scopes) == ("all",)
    assert reader.get(path(uuid.uuid4())).status_code == 404
    assert reader.send("post", path(uuid.uuid4()), {}).status_code in (403, 405)
