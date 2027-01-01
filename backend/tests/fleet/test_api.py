"""The fleet API (phase 2 PR 2a): permissions per endpoint, validation, archive and restore, status rules, the live
rule, versions, and what the audit log keeps (ids and changed field names only)."""

from __future__ import annotations

import pytest
from django.urls import get_resolver

from audit.models import AuditEvent
from fleet import views
from fleet.models import Client, Server

from .conftest import FINGERPRINT, make_client, make_contact, make_server, sign_in, version_of

pytestmark = pytest.mark.django_db

PERMS = ["clients.view", "clients.manage", "servers.view", "servers.manage", "servers.set_host_key"]


def _error(response) -> str:
    return response.json().get("code", "")


# --- permission matrix: every endpoint and method, for every single fleet permission and for none -------------------


def _routes(client, contact, server):
    c, k, sv = client.pk, contact.pk, server.pk
    v = {"version": 1}
    return [
        # (method, path, body, permission that opens it (None: any reader of the area), reader set)
        ("get", "/api/clients/", None, {"clients.view", "clients.manage"}),
        ("post", "/api/clients/", {"name": "Client New", "slug": "client-new"}, {"clients.manage"}),
        ("get", f"/api/clients/{c}/", None, {"clients.view", "clients.manage"}),
        ("patch", f"/api/clients/{c}/", {**v, "notes": "x"}, {"clients.manage"}),
        ("post", f"/api/clients/{c}/archive/", v, {"clients.manage"}),
        ("post", f"/api/clients/{c}/restore/", v, {"clients.manage"}),
        ("post", f"/api/clients/{c}/contacts/", {**v, "name": "Contact B"}, {"clients.manage"}),
        ("patch", f"/api/clients/{c}/contacts/{k}/", {**v, "role_label": "x"}, {"clients.manage"}),
        ("post", f"/api/clients/{c}/contacts/{k}/remove/", v, {"clients.manage"}),
        ("get", "/api/servers/", None, {"servers.view", "servers.manage", "servers.set_host_key"}),
        ("post", "/api/servers/", {"label": "server-new"}, {"servers.manage"}),
        ("get", f"/api/servers/{sv}/", None, {"servers.view", "servers.manage", "servers.set_host_key"}),
        ("patch", f"/api/servers/{sv}/", {**v, "notes": "x"}, {"servers.manage"}),
        ("post", f"/api/servers/{sv}/archive/", v, {"servers.manage"}),
        ("post", f"/api/servers/{sv}/restore/", v, {"servers.manage"}),
        (
            "post",
            f"/api/servers/{sv}/host-key/",
            {**v, "ssh_host_key_fingerprint": FINGERPRINT},
            {"servers.set_host_key"},
        ),
    ]


@pytest.mark.parametrize("held", [None, *PERMS])
def test_every_endpoint_answers_403_without_its_permission_and_passes_the_gate_with_it(clock, held):
    actor = sign_in(clock, f"m-{held or 'none'}@example.test", {held: "all"} if held else {})
    client = make_client()
    contact = make_contact(client)
    server = make_server()
    for method, path, body, opens in _routes(client, contact, server):
        response = actor.send(method, path, body) if method != "get" else actor.get(path)
        if held in opens:
            # past the gate: any answer but the permission refusal (a 409 'not_archived' or 428 is fine here)
            assert not (response.status_code == 403 and _error(response) == "permission_denied"), (method, path)
        else:
            assert response.status_code == 403, (held, method, path, response.status_code, response.content)


def test_anonymous_requests_are_refused(client):
    for path in ("/api/clients/", "/api/servers/"):
        assert client.get(path).status_code in (401, 403)


def test_no_route_deletes_a_client_or_a_server(manager):
    client, server = make_client(), make_server()
    for path in (f"/api/clients/{client.pk}/", f"/api/servers/{server.pk}/"):
        assert manager.send("delete", path).status_code == 405
    for name in dir(views):
        view = getattr(views, name)
        if isinstance(view, type) and issubclass(view, views.APIView):
            assert not hasattr(view, "delete"), name
    fleet_patterns = [p for p in get_resolver().reverse_dict if isinstance(p, str) and p.startswith("fleet-")]
    assert not [p for p in fleet_patterns if "delete" in p]
    assert Client.objects.filter(pk=client.pk).exists() and Server.objects.filter(pk=server.pk).exists()


# --- clients ---------------------------------------------------------------------------------------------------------


def test_create_list_filter_and_search_clients(manager):
    created = manager.send("post", "/api/clients/", {"name": "Client A", "slug": "client-a"})
    assert created.status_code == 201, created.content
    body = created.json()
    assert (body["stage"], body["status"], body["support_policy"], body["version"]) == ("uat", "active", "stop", 1)
    make_client(name="Client B", slug="client-b", support_policy="continue")
    make_client(name="Client C", slug="client-c", status="archived")
    names = lambda query="": [c["name"] for c in manager.get(f"/api/clients/{query}").json()["results"]]  # noqa: E731
    assert names() == ["Client A", "Client B"]  # archived hidden by default
    assert names("?include_archived=true") == ["Client A", "Client B", "Client C"]
    assert names("?status=archived") == ["Client C"]
    assert names("?support_policy=continue") == ["Client B"]
    assert names("?search=client-a") == ["Client A"]
    assert manager.get("/api/clients/?stage=nope").status_code == 400
    assert manager.send("post", "/api/clients/", {"name": "Dup", "slug": "client-a"}).status_code == 409
    assert manager.send("post", "/api/clients/", {"name": "Bad", "slug": "Bad Slug"}).status_code == 400
    for field in ("stage", "id", "version", "status"):
        assert manager.send("post", "/api/clients/", {"name": "X", "slug": "x-1", field: "live"}).status_code == 400


def test_support_until_cannot_precede_the_contract_start(manager):
    bad = {"name": "Client D", "slug": "client-d", "contract_start": "2026-06-01", "support_until": "2026-05-31"}
    response = manager.send("post", "/api/clients/", bad)
    assert response.status_code == 400 and "support_until" in response.json()["fields"]
    client = make_client(contract_start="2026-06-01")
    patch = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "support_until": "2026-01-01"})
    assert patch.status_code == 400 and version_of(client) == 1


def test_stage_is_read_only_and_archived_only_through_the_action(manager):
    client = make_client()
    assert manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "stage": "live"}).status_code == 400
    assert manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "status": "archived"}).status_code == 400
    assert Client.objects.get(pk=client.pk).stage == "uat"


def test_archive_and_restore_a_client(manager):
    client = make_client()
    archived = manager.send("post", f"/api/clients/{client.pk}/archive/", {"version": 1})
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    assert (
        manager.send("patch", f"/api/clients/{client.pk}/", {"version": 2, "notes": "x"}).json()["code"] == "archived"
    )
    assert manager.send("post", f"/api/clients/{client.pk}/archive/", {"version": 2}).status_code == 409
    restored = manager.send("post", f"/api/clients/{client.pk}/restore/", {"version": 2})
    assert restored.status_code == 200 and restored.json()["status"] == "active" and restored.json()["version"] == 3


def test_versions_428_and_409_with_the_current_state(manager):
    client = make_client()
    missing = manager.send("patch", f"/api/clients/{client.pk}/", {"notes": "x"})
    assert missing.status_code == 428 and _error(missing) == "version_required"
    assert manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "notes": "first"}).status_code == 200
    stale = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "notes": "second"})
    assert stale.status_code == 409 and _error(stale) == "stale_version"
    assert stale.json()["version"] == 2 and stale.json()["current"]["notes"] == "first"
    assert Client.objects.get(pk=client.pk).notes == "first"
    noop = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 2, "notes": "first"})
    assert noop.status_code == 200 and version_of(client) == 2  # nothing changed, version kept


def test_contacts_are_versioned_by_their_client(manager):
    client = make_client()
    added = manager.send(
        "post",
        f"/api/clients/{client.pk}/contacts/",
        {"version": 1, "name": "Contact A", "email": "a.person@example.test"},
    )
    assert added.status_code == 201, added.content
    [contact] = added.json()["contacts"]
    assert added.json()["version"] == 2
    stale = manager.send("patch", f"/api/clients/{client.pk}/contacts/{contact['id']}/", {"version": 1, "phone": "1"})
    assert stale.status_code == 409
    updated = manager.send(
        "patch", f"/api/clients/{client.pk}/contacts/{contact['id']}/", {"version": 2, "phone": "+10000000001"}
    )
    assert updated.json()["contacts"][0]["phone"] == "+10000000001"
    removed = manager.send("post", f"/api/clients/{client.pk}/contacts/{contact['id']}/remove/", {"version": 3})
    assert removed.status_code == 200 and removed.json()["contacts"] == []


def test_a_reader_sees_contacts_and_cannot_write(clock):
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    client = make_client()
    make_contact(client)
    assert len(reader.get(f"/api/clients/{client.pk}/").json()["contacts"]) == 1
    assert reader.send("post", f"/api/clients/{client.pk}/contacts/", {"version": 1, "name": "X"}).status_code == 403


# --- servers ---------------------------------------------------------------------------------------------------------


def test_server_status_moves_forward_only_and_decommissioned_is_terminal(manager):
    server = make_server()
    patch = lambda status, version: manager.send(  # noqa: E731
        "patch", f"/api/servers/{server.pk}/", {"version": version, "status": status}
    )
    assert patch("ready", 1).status_code == 400  # planned cannot skip provisioned
    assert patch("provisioned", 1).status_code == 200
    assert patch("planned", 2).status_code == 400  # never backwards
    assert patch("ready", 2).status_code == 200
    assert patch("decommissioned", 3).status_code == 200
    for status in ("planned", "provisioned", "ready"):
        assert patch(status, 4).status_code == 400
    assert manager.send("post", "/api/servers/", {"label": "server-x", "status": "ready"}).status_code == 400


def test_validation_of_label_address_and_fingerprint(manager):
    assert manager.send("post", "/api/servers/", {"label": "server-a"}).status_code == 201
    assert manager.send("post", "/api/servers/", {"label": "server-a"}).status_code == 409
    for address in ("203.0.113.10", "2001:db8::1"):  # well formed, but only servers.set_host_key sets one (PR 3e)
        response = manager.send("post", "/api/servers/", {"label": f"s-{len(address)}", "address": address})
        assert response.status_code == 403 and response.json()["code"] == "host_key_permission_required", address
    # an IP address only: the probe connects to it with no DNS lookup (design/observability.md §1)
    for address in ("not an address", "localhost", "host-1.example.test", "999.1.1.1", "a..example.test"):
        assert manager.send("post", "/api/servers/", {"label": "s-bad", "address": address}).status_code == 400
    for fingerprint in ("SHA256:short", "MD5:" + "a" * 43, "ssh-ed25519 AAAA", "SHA256:" + "!" * 43):
        response = manager.send("post", "/api/servers/", {"label": "s-fp", "ssh_host_key_fingerprint": fingerprint})
        assert response.status_code == 400, fingerprint
    ok = manager.send("post", "/api/servers/", {"label": "s-fp"})
    assert ok.status_code == 201 and ok.json()["status"] == "planned"


def test_a_taken_label_on_rename_and_oversized_numbers_are_refused_not_500(manager):
    make_server(label="server-taken")
    server = make_server()
    renamed = manager.send("patch", f"/api/servers/{server.pk}/", {"version": 1, "label": "server-taken"})
    assert renamed.status_code == 409 and _error(renamed) == "label_taken"
    assert version_of(server) == 1
    for field in ("ram_mb", "disk_gb"):
        assert manager.send("post", "/api/servers/", {"label": f"big-{field[0]}", field: 2**31}).status_code == 400
    assert (
        manager.send("patch", f"/api/servers/{server.pk}/", {"version": 1, "label": "server-free"}).status_code == 200
    )


def test_assign_and_unassign_and_the_archived_client_rule(manager):
    client, archived = make_client(), make_client(status="archived")
    server = make_server()
    path = f"/api/servers/{server.pk}/"
    refused = manager.send("patch", path, {"version": 1, "client": str(archived.pk)})
    assert refused.status_code == 409 and _error(refused) == "client_archived"
    assert manager.send("patch", path, {"version": 1, "client": str(client.pk)}).json()["client"] == str(client.pk)
    second = make_server(client=client)  # a client may have more than one server
    assert set(Server.objects.filter(client=client).values_list("pk", flat=True)) == {server.pk, second.pk}
    assert manager.send("patch", path, {"version": 2, "client": None}).json()["client"] is None
    listed = manager.get(f"/api/servers/?assigned=true&client={client.pk}").json()["results"]
    assert [s["id"] for s in listed] == [str(second.pk)]


def test_the_list_of_one_client_holds_only_its_servers(manager):
    one, other = make_client(), make_client()
    mine = {str(make_server(client=one).pk), str(make_server(client=one).pk)}
    make_server(client=other)
    make_server()
    answer = manager.get(f"/api/servers/?client={one.pk}").json()
    assert {row["id"] for row in answer["results"]} == mine
    assert answer["count"] == 2


def test_assigning_needs_a_visible_client(clock):
    servers_only = sign_in(clock, "servers-only@example.test", {"servers.manage": "all"})
    client, server = make_client(), make_server()
    response = servers_only.send("patch", f"/api/servers/{server.pk}/", {"version": 1, "client": str(client.pk)})
    assert response.status_code == 404 and Server.objects.get(pk=server.pk).client_id is None


def test_a_live_clients_server_stays_until_the_client_is_suspended_or_archived(manager):
    client = make_client(stage="live")
    server = make_server(client=client, status="ready")
    path = f"/api/servers/{server.pk}/"
    for body in ({"client": None}, {"status": "decommissioned"}):
        response = manager.send("patch", path, {"version": 1, **body})
        assert response.status_code == 409 and _error(response) == "client_live", body
    archive = manager.send("post", f"/api/servers/{server.pk}/archive/", {"version": 1})
    assert archive.status_code == 409 and _error(archive) == "client_live"
    # the status is never a plain edit: suspending signs a features file (PR 3i, tests/features/test_suspension.py)
    response = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "status": "suspended"})
    assert response.status_code == 409 and _error(response) == "use_suspend_action"
    assert Client.objects.get(pk=client.pk).status == "active"
    Client.objects.filter(pk=client.pk).update(status="suspended")  # as the suspend action leaves it
    assert manager.send("patch", path, {"version": 1, "client": None}).status_code == 200


def test_archive_and_restore_a_server(manager):
    server = make_server()
    assert manager.send("post", f"/api/servers/{server.pk}/archive/", {"version": 1}).status_code == 200
    assert manager.get("/api/servers/").json()["results"] == []
    assert len(manager.get("/api/servers/?archived=true").json()["results"]) == 1
    assert (
        manager.send("patch", f"/api/servers/{server.pk}/", {"version": 2, "notes": "x"}).json()["code"] == "archived"
    )
    assert manager.send("post", f"/api/servers/{server.pk}/restore/", {"version": 2}).status_code == 200
    assert len(manager.get("/api/servers/").json()["results"]) == 1


# --- audit: events present, no personal data, no values --------------------------------------------------------------


def test_every_write_is_audited_with_ids_and_field_names_only(manager):
    secret_values = [
        "Client Zed",
        "client-zed",
        "zed.person@example.test",
        "+19995550100",
        "Zed Person",
        "host-zed.example.test",
        "203.0.113.77",
        FINGERPRINT,
        "private note",
    ]
    client = manager.send(
        "post", "/api/clients/", {"name": "Client Zed", "slug": "client-zed", "notes": "private note"}
    ).json()
    cid = client["id"]
    contact = manager.send(
        "post",
        f"/api/clients/{cid}/contacts/",
        {"version": 1, "name": "Zed Person", "email": "zed.person@example.test", "phone": "+19995550100"},
    ).json()["contacts"][0]
    manager.send("patch", f"/api/clients/{cid}/contacts/{contact['id']}/", {"version": 2, "role_label": "Head"})
    manager.send("post", f"/api/clients/{cid}/contacts/{contact['id']}/remove/", {"version": 3})
    manager.send("patch", f"/api/clients/{cid}/", {"version": 4, "notes": "another private note"})
    server = manager.send(
        "post",
        "/api/servers/",
        {"label": "server-zed", "provider": "a provider"},
    ).json()
    sid = server["id"]
    manager.send("patch", f"/api/servers/{sid}/", {"version": 1, "region": "eu-zed", "client": cid})
    manager.send("patch", f"/api/servers/{sid}/", {"version": 2, "client": None})
    manager.send("post", f"/api/servers/{sid}/archive/", {"version": 3})
    manager.send("post", f"/api/servers/{sid}/restore/", {"version": 4})
    manager.send("post", f"/api/clients/{cid}/archive/", {"version": 5})
    manager.send("post", f"/api/clients/{cid}/restore/", {"version": 6})
    events = list(AuditEvent.objects.order_by("seq").values_list("action", "target_id", "details"))
    actions = [a for a, *_ in events if a.startswith(("clients.", "servers."))]
    assert actions == [
        "clients.created",
        "clients.contact_added",
        "clients.contact_updated",
        "clients.contact_removed",
        "clients.updated",
        "servers.created",
        "servers.updated",
        "servers.assigned",
        "servers.unassigned",
        "servers.archived",
        "servers.restored",
        "clients.archived",
        "clients.restored",
    ]
    details = {a: d for a, _, d in events}
    assert details["clients.updated"] == {"fields": ["notes"]}
    assert details["servers.updated"] == {"fields": ["region"]}
    assert details["clients.contact_updated"] == {"contact_id": contact["id"], "fields": ["role_label"]}
    assert details["servers.assigned"] == {"client_id": cid, "previous_client_id": None}
    stored = str(list(AuditEvent.objects.values_list("details", "target_id", "actor_label", "target_type")))
    for value in secret_values:
        assert value not in stored, value


def test_a_refused_write_is_recorded_as_refused(clock):
    reader = sign_in(clock, "refused@example.test", {"clients.view": "all", "clients.manage": "all"})
    client = make_client()
    reader.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "notes": "a"})
    reader.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "notes": "b"})
    refused = AuditEvent.objects.get(action="clients.updated", outcome="refused")
    assert refused.details == {"refusal": "stale_version"} and refused.target_id == str(client.pk)
