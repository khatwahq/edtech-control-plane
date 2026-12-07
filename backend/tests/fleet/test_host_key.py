"""servers.set_host_key: the only way to set or change a server's address or SSH host-key fingerprint, in every status
(the first pin of a planned server included: design/phase-3.md §2.1, PR 3e review). It is a
dangerous permission: granting it needs a step-up and waits 24 h; losing it ends the holder's sessions; using it
needs a fresh step-up."""

from __future__ import annotations

from datetime import UTC, timedelta

import pytest
from django.utils import timezone

from accounts.models import UserSession
from audit.models import AuditEvent
from fleet.models import Server
from rbac import catalog
from rbac.models import RolePermission
from tests.rbac.conftest import DANGEROUS, give, make_role, past

from .conftest import FINGERPRINT, OTHER_FINGERPRINT, make_server, sign_in

pytestmark = pytest.mark.django_db
PURPOSE = "servers.set_host_key"


def test_the_catalog_marks_only_set_host_key_dangerous():
    assert catalog.get("servers.set_host_key").dangerous
    assert catalog.get("servers.set_host_key").scopes == ("all",)
    for key in ("clients.view", "clients.manage", "servers.view", "servers.manage"):
        assert not catalog.get(key).dangerous and catalog.get(key).scopes == ("all",)


@pytest.mark.parametrize("status", ["planned", "provisioned", "ready"])
def test_servers_manage_never_sets_an_address_or_a_host_key(clock, status):
    manager = sign_in(clock, f"manage-only-{status}@example.test", {"servers.manage": "all"})
    server = make_server(status=status, address="203.0.113.1")
    path = f"/api/servers/{server.pk}/"
    for body in (
        {"address": "203.0.113.3"},
        {"ssh_host_key_fingerprint": FINGERPRINT},
        {"ssh_host_key_fingerprint": FINGERPRINT, "address": "203.0.113.2"},
        {"address": ""},
    ):
        response = manager.send("patch", path, {"version": 1, **body})
        assert response.status_code == 403 and response.json()["code"] == "host_key_permission_required", body
    same = manager.send("patch", path, {"version": 1, "address": "203.0.113.1", "notes": "unchanged host"})
    assert same.status_code == 200  # sending the current value is not a change
    assert manager.send("post", f"{path}host-key/", {"version": 2, "address": "203.0.113.9"}).status_code == 403
    stored = Server.objects.get(pk=server.pk)
    assert (stored.address, stored.ssh_host_key_fingerprint, stored.host_hold_until) == ("203.0.113.1", "", None)


def test_a_new_server_gets_no_address_or_host_key_from_servers_manage(clock):
    manager = sign_in(clock, "manage-create@example.test", {"servers.manage": "all"})
    for body in ({"address": "203.0.113.20"}, {"ssh_host_key_fingerprint": FINGERPRINT}):
        response = manager.send("post", "/api/servers/", {"label": "server-new", **body})
        assert response.status_code == 403 and response.json()["code"] == "host_key_permission_required", body
    empty = manager.send(
        "post", "/api/servers/", {"label": "server-new", "address": "", "ssh_host_key_fingerprint": ""}
    )
    assert empty.status_code == 201 and empty.json()["address"] == ""
    assert not Server.objects.filter(label="server-new").exclude(address="").exists()


def test_set_host_key_needs_a_fresh_step_up_each_time(clock):
    holder = sign_in(clock, "hostkey@example.test", {"servers.set_host_key": "all"})
    server = make_server(status="ready", address="203.0.113.1", ssh_host_key_fingerprint=FINGERPRINT)
    path = f"/api/servers/{server.pk}/host-key/"
    body = {"version": 1, "ssh_host_key_fingerprint": OTHER_FINGERPRINT}
    first = holder.send("post", path, body)
    assert first.status_code == 403 and first.json()["code"] == "step_up_required"
    assert first.json()["purpose"] == PURPOSE and Server.objects.get(pk=server.pk).version == 1
    holder.step_up(clock, PURPOSE)
    done = holder.send("post", path, body)
    assert done.status_code == 200 and done.json()["ssh_host_key_fingerprint"] == OTHER_FINGERPRINT
    again = holder.send("post", path, {"version": 2, "address": "203.0.113.5"})
    assert again.status_code == 403 and again.json()["code"] == "step_up_required"  # the proof was spent
    event = AuditEvent.objects.get(action="server.host_key_set", outcome="success")
    hold_until = Server.objects.get(pk=server.pk).host_hold_until
    assert event.details == {
        "fields": ["ssh_host_key_fingerprint"],
        "old_fingerprint": FINGERPRINT,  # public (design/phase-3.md §2.4: old and new fingerprint)
        "new_fingerprint": OTHER_FINGERPRINT,
        "hold_until": hold_until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "reverted": False,
    }
    assert "203.0.113" not in str(event.details)  # never an address


def test_holding_set_host_key_alone_cannot_edit_anything_else(clock):
    holder = sign_in(clock, "hostkey-only@example.test", {"servers.set_host_key": "all"})
    server = make_server()
    assert holder.get(f"/api/servers/{server.pk}/").status_code == 200
    assert holder.send("patch", f"/api/servers/{server.pk}/", {"version": 1, "notes": "x"}).status_code == 403
    assert holder.send("post", "/api/servers/", {"label": "server-y"}).status_code == 403


def test_granting_set_host_key_needs_a_step_up_and_waits_24_hours_for_the_holder(owner, clock):
    holder = sign_in(clock, "gains-hostkey@example.test", {"servers.view": "all"})
    server = make_server(status="ready")
    body = {"version": 1, "permissions": {"servers.view": "all", "servers.set_host_key": "all"}}
    refused = owner.send("patch", f"/api/roles/{holder.role.pk}/", body)
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"
    owner.step_up(clock, DANGEROUS)
    granted = owner.send("patch", f"/api/roles/{holder.role.pk}/", body)
    assert granted.status_code == 200, granted.content
    row = RolePermission.objects.get(role=holder.role, permission="servers.set_host_key")
    assert row.dangerous and row.effective_at - timezone.now() > timedelta(hours=23, minutes=59)
    assert "servers.set_host_key" not in holder.get("/api/me/").json()["permissions"]
    attempt = holder.send("post", f"/api/servers/{server.pk}/host-key/", {"version": 1, "address": "203.0.113.4"})
    assert attempt.status_code == 403 and attempt.json()["code"] == "permission_denied"
    RolePermission.objects.filter(pk=row.pk).update(effective_at=past())
    assert holder.get("/api/me/").json()["permissions"]["servers.set_host_key"] == "all"


def test_losing_set_host_key_ends_the_holders_sessions(owner, clock):
    holder = sign_in(clock, "loses-hostkey@example.test", {"servers.view": "all"})
    role = make_role({"servers.set_host_key": "all"}, name="Host keys B")
    give(holder.user, role)
    assert holder.get("/api/servers/").status_code == 200
    response = owner.send("patch", f"/api/roles/{role.pk}/", {"version": 1, "permissions": {}})
    assert response.status_code == 200, response.content
    assert not UserSession.objects.filter(user=holder.user, revoked_at__isnull=True).exists()
    assert holder.get("/api/servers/").status_code == 401
