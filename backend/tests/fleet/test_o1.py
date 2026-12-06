"""Observability O1 in fleet: the client's domain, a server's provider reference, plan and cost (``servers.costs``),
and maintenance: a status set only through its own actions, audited both ways, at most 24 h, re-entry within an hour
for an Owner only, and ended by the system when it runs out."""

from __future__ import annotations

from datetime import UTC, timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from fleet import services
from fleet.models import MaintenanceWindow, Server
from tests.rbac.conftest import sign_in

from .conftest import make_client, make_server, version_of

pytestmark = pytest.mark.django_db
COST = {"cost_amount": "24.50", "cost_currency": "EUR", "cost_period": "month"}


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def later(**delta) -> str:
    return (timezone.now() + timedelta(**delta)).isoformat()


def windows(server) -> list[MaintenanceWindow]:
    return list(MaintenanceWindow.objects.filter(server=server).order_by("started_at"))  # guard: unscoped-ok: test


# --- the domain ------------------------------------------------------------------------------------------------------


def test_a_client_domain_is_a_lower_case_name_and_unique(manager):
    created = manager.send(
        "post", "/api/clients/", {"name": "Client Q", "slug": "client-q", "domain": "q.example.test"}
    )
    assert created.status_code == 201 and created.json()["domain"] == "q.example.test"
    for bad in ("https://q.example.test", "q.example.test/x", "Q.Example.Test", "localhost", "-q.example.test",
                "q..example.test", "10.0.0.1", "q.example.test.", "q example.test"):  # fmt: skip
        response = manager.send("post", "/api/clients/", {"name": "Client R", "slug": "client-r", "domain": bad})
        assert response.status_code == 400, bad
    taken = manager.send("post", "/api/clients/", {"name": "Client R", "slug": "client-r", "domain": "q.example.test"})
    assert taken.status_code == 409 and taken.json()["code"] == "domain_taken"
    other = make_client()
    rename = manager.send("patch", f"/api/clients/{other.pk}/", {"version": 1, "domain": "q.example.test"})
    assert rename.status_code == 409 and rename.json()["code"] == "domain_taken"
    two_empty = manager.send("post", "/api/clients/", {"name": "Client S", "slug": "client-s", "domain": ""})
    assert two_empty.status_code == 201  # no domain yet is allowed for many clients


# --- provider reference, plan and cost -------------------------------------------------------------------------------


def test_provider_reference_and_plan_are_entered_with_servers_manage(manager):
    server = make_server()
    response = manager.send(
        "patch", f"/api/servers/{server.pk}/", {"version": 1, "provider_ref": "vm-1234", "plan": "cx22"}
    )
    assert response.status_code == 200
    assert (response.json()["provider_ref"], response.json()["plan"]) == ("vm-1234", "cx22")


def test_cost_needs_servers_costs_and_is_hidden_from_everyone_else(clock, manager):
    server = make_server()
    path = f"/api/servers/{server.pk}/cost/"
    refused = manager.send("post", path, {"version": 1, **COST})
    assert refused.status_code == 403
    assert "cost_amount" not in manager.send("get", f"/api/servers/{server.pk}/").json()
    books = sign_in(clock, "books@example.test", {"servers.view": "all", "servers.costs": "all"})
    done = books.send("post", path, {"version": 1, **COST})
    assert done.status_code == 200, done.content
    body = done.json()
    assert (body["cost_amount"], body["cost_currency"], body["cost_period"]) == ("24.50", "EUR", "month")
    assert books.send("get", "/api/servers/").json()["results"][0]["cost_amount"] == "24.50"
    assert "cost_amount" not in manager.send("get", "/api/servers/").json()["results"][0]
    (event,) = events("servers.cost_updated")
    assert event.details == {"fields": ["cost_amount", "cost_currency", "cost_period"]}
    assert "24.50" not in str(event.details) and "EUR" not in str(event.details)
    stale = books.send("post", path, {"version": 1, **COST, "cost_amount": "30.00"})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert stale.json()["current"]["cost_amount"] == "24.50"
    cleared = books.send("post", path, {"version": 2, "cost_amount": None, "cost_currency": "", "cost_period": ""})
    assert cleared.status_code == 200 and cleared.json()["cost_amount"] is None


def test_cost_alone_reads_no_server(clock):
    server = make_server()
    books = sign_in(clock, "books-only@example.test", {"servers.costs": "all"})
    assert books.send("post", f"/api/servers/{server.pk}/cost/", {"version": 1, **COST}).status_code in (403, 404)
    assert Server.objects.filter(pk=server.pk, cost_amount__isnull=True).exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize(
    "data",
    [
        {"cost_amount": "10.00"},
        {"cost_amount": "10.00", "cost_currency": "EUR"},
        {"cost_amount": "-1.00", "cost_currency": "EUR", "cost_period": "month"},
        {"cost_amount": "10.00", "cost_currency": "euro", "cost_period": "month"},
        {"cost_amount": "10.00", "cost_currency": "EUR", "cost_period": "week"},
    ],
)
def test_a_cost_is_all_three_fields_or_none(clock, data):
    server = make_server()
    books = sign_in(
        clock, f"books-{len(data)}-{data['cost_amount']}@example.test", {"servers.view": "all", "servers.costs": "all"}
    )
    assert books.send("post", f"/api/servers/{server.pk}/cost/", {"version": 1, **data}).status_code == 400


# --- maintenance -------------------------------------------------------------------------------------------------


def start(actor, server, version=None, **data):
    body = {"version": version or version_of(server), "reason": "disk resize", "until": later(hours=2), **data}
    return actor.send("post", f"/api/servers/{server.pk}/maintenance/start/", body)


def end(actor, server, version=None):
    return actor.send("post", f"/api/servers/{server.pk}/maintenance/end/", {"version": version or version_of(server)})


def test_maintenance_starts_and_ends_through_its_actions_and_both_are_audited(manager):
    server = make_server(status="ready")
    started = start(manager, server)
    assert started.status_code == 200, started.content
    body = started.json()
    assert body["status"] == "maintenance" and body["maintenance"]["reason"] == "disk resize"
    (window,) = windows(server)
    (event,) = events("servers.maintenance_started")
    assert event.details == {
        "window_id": str(window.pk),
        "planned_end": window.planned_end.astimezone(UTC).isoformat(),
        "owner_reentry": False,
    }
    assert "disk" not in str(event.details)  # the reason is kept on the window, not in the audit log
    ended = end(manager, server)
    assert ended.status_code == 200 and ended.json()["status"] == "ready" and ended.json()["maintenance"] is None
    (event,) = events("servers.maintenance_ended")
    assert event.details == {"window_id": str(window.pk), "expired": False}
    window.refresh_from_db()
    assert window.ended_at is not None and window.ended_by_id is not None


def test_maintenance_cannot_be_set_or_left_through_an_edit(manager):
    server = make_server(status="ready")
    response = manager.send("patch", f"/api/servers/{server.pk}/", {"version": 1, "status": "maintenance"})
    assert response.status_code == 400
    assert start(manager, server).status_code == 200
    response = manager.send("patch", f"/api/servers/{server.pk}/", {"version": version_of(server), "status": "ready"})
    assert response.status_code == 409 and response.json()["code"] == "maintenance_action_required"
    archive = manager.send("post", f"/api/servers/{server.pk}/archive/", {"version": version_of(server)})
    assert archive.status_code == 409 and archive.json()["code"] == "in_maintenance"


@pytest.mark.parametrize(("until", "ok"), [({"minutes": 2}, False), ({"hours": 24, "minutes": 1}, False),
                                           ({"hours": 23, "minutes": 59}, True), ({"minutes": -5}, False)])  # fmt: skip
def test_a_window_is_between_five_minutes_and_twenty_four_hours(manager, until, ok):
    server = make_server(status="ready")
    response = start(manager, server, until=later(**until))
    assert (response.status_code == 200) is ok, response.content


def test_a_reason_and_a_ready_server_are_needed(manager):
    assert start(manager, make_server(status="ready"), reason="   ").status_code == 400
    response = start(manager, make_server(status="provisioned"))
    assert response.status_code == 409 and response.json()["code"] == "not_ready"
    server = make_server(status="ready")
    assert start(manager, server).status_code == 200
    again = start(manager, server)
    assert again.status_code == 409 and again.json()["code"] == "not_ready"
    other = make_server(status="ready")
    response = end(manager, other)
    assert response.status_code == 409 and response.json()["code"] == "not_in_maintenance"


def test_starting_on_a_stale_version_is_refused_with_the_current_server(manager):
    server = make_server(status="ready")
    manager.send("patch", f"/api/servers/{server.pk}/", {"version": 1, "notes": "moved"})
    response = start(manager, server, version=1)
    assert response.status_code == 409 and response.json()["code"] == "stale_version"
    assert response.json()["current"]["version"] == 2
    assert Server.objects.get(pk=server.pk).status == "ready" and windows(server) == []  # guard: unscoped-ok: test
    assert start(manager, server, version=None).status_code == 200
    response = end(manager, server, version=2)
    assert response.status_code == 409 and response.json()["code"] == "stale_version"
    missing = manager.send("post", f"/api/servers/{server.pk}/maintenance/end/", {})
    assert missing.status_code == 428


def test_maintenance_needs_servers_manage(clock):
    server = make_server(status="ready")
    viewer = sign_in(clock, "viewer@example.test", {"servers.view": "all"})
    assert start(viewer, server).status_code == 403
    assert windows(server) == []


def test_restarting_within_an_hour_of_the_end_is_for_an_owner_only(manager, clock):
    server = make_server(status="ready")
    assert start(manager, server).status_code == 200
    assert end(manager, server).status_code == 200
    refused = start(manager, server)
    assert refused.status_code == 403 and refused.json()["code"] == "owner_required"
    boss = sign_in(clock, "boss@example.test", owner=True)
    allowed = start(boss, server)
    assert allowed.status_code == 200
    assert events("servers.maintenance_started")[-1].details["owner_reentry"] is True
    assert end(boss, server).status_code == 200
    MaintenanceWindow.objects.filter(server=server).update(  # guard: unscoped-ok: test
        ended_at=timezone.now() - timedelta(hours=1, minutes=1)
    )
    assert start(manager, server).status_code == 200


def test_an_expired_window_is_ended_by_the_system_and_audited(manager):
    server = make_server(status="ready")
    assert start(manager, server, until=later(minutes=10)).status_code == 200
    (window,) = windows(server)
    assert services.end_expired_maintenance(now=window.planned_end - timedelta(seconds=1)) == 0
    assert services.end_expired_maintenance(now=window.planned_end) == 1
    server.refresh_from_db()
    window.refresh_from_db()
    assert server.status == "ready" and window.ended_at == window.planned_end and window.ended_by is None
    (event,) = events("servers.maintenance_ended")
    assert event.details == {"window_id": str(window.pk), "expired": True}
    assert event.actor_id is None
    assert services.end_expired_maintenance(now=window.planned_end + timedelta(hours=1)) == 0  # once only


def test_the_week_counts_maintenance_hours(manager):
    server = make_server(status="ready")
    now = timezone.now()
    MaintenanceWindow.objects.create(  # guard: unscoped-ok: test
        server=server, started_at=now - timedelta(days=8), planned_end=now - timedelta(days=7, hours=20),
        ended_at=now - timedelta(days=7, hours=20), reason="x",
    )  # fmt: skip
    MaintenanceWindow.objects.create(  # guard: unscoped-ok: test
        server=server, started_at=now - timedelta(hours=10), planned_end=now - timedelta(hours=4),
        ended_at=now - timedelta(hours=4), reason="y",
    )  # fmt: skip
    assert round(services.maintenance_hours(server.pk, now=now)) == 6
