"""Clients and servers linked to releases (phase 2 PR 2d): a client's pin, a server's installed release, the update
eligibility, the client choices list and a server's client name. Display only: nothing here deploys or enforces.
Test data uses neutral names only ("Client A")."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from audit.models import AuditEvent
from fleet import eligibility, views
from fleet.models import Client, Server

from .conftest import make_client, make_contact, make_release, make_server, sign_in, version_of

pytestmark = pytest.mark.django_db

FLEET = ["clients.view", "clients.manage", "servers.view", "servers.manage", "servers.set_host_key"]
RELEASES = ["releases.view", "releases.manage"]


def _error(response) -> str:
    return response.json().get("code", "")


def _pin(actor, client, release, version=1):
    body = {"release": str(release.pk) if release is not None else None, "version": version}
    return actor.send("post", f"/api/clients/{client.pk}/pin/", body)


def _install(actor, server, release, version=1):
    body = {"release": str(release.pk) if release is not None else None, "version": version}
    return actor.send("post", f"/api/servers/{server.pk}/installed/", body)


@pytest.fixture
def linker(db, clock):
    perms = {"clients.manage": "all", "servers.manage": "all", "releases.view": "all"}
    return sign_in(clock, "fleet.linker@example.test", perms)


# --- permission matrix ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("held", [None, *FLEET, *RELEASES])
def test_every_new_endpoint_answers_403_without_its_permission(clock, held):
    actor = sign_in(clock, f"l-{held or 'none'}@example.test", {held: "all"} if held else {})
    client, server, release = make_client(), make_server(), make_release()
    routes = [
        ("post", f"/api/clients/{client.pk}/pin/", {"release": str(release.pk), "version": 1}, {"clients.manage"}),
        ("post", f"/api/servers/{server.pk}/installed/", {"release": None, "version": 1}, {"servers.manage"}),
        ("get", "/api/clients/choices/", None, set(FLEET)),
    ]
    for method, path, body, opens in routes:
        response = actor.get(path) if method == "get" else actor.send(method, path, body)
        if held in opens:
            assert not (response.status_code == 403 and _error(response) == "permission_denied"), (held, path)
        else:
            assert response.status_code == 403, (held, path, response.status_code, response.content)


def test_setting_a_link_needs_a_release_reader_clearing_does_not(clock):
    actor = sign_in(clock, "no-releases@example.test", {"clients.manage": "all", "servers.manage": "all"})
    client, server, release = make_client(), make_server(), make_release()
    for response in (_pin(actor, client, release), _install(actor, server, release)):
        # without a release reader every id is "not found": a release id cannot be probed
        assert response.status_code == 404 and _error(response) == "release_not_found", response.content
    assert (version_of(client), version_of(server)) == (1, 1)
    Client.objects.filter(pk=client.pk).update(pinned_release=release)
    cleared = _pin(actor, client, None)
    assert cleared.status_code == 200 and cleared.json()["pinned_release"] is None


def test_an_unknown_release_is_not_found(linker):
    client = make_client()
    response = linker.send(
        "post", f"/api/clients/{client.pk}/pin/", {"release": "00000000-0000-4000-8000-000000000000", "version": 1}
    )
    assert response.status_code == 404 and _error(response) == "release_not_found"


def test_the_link_inputs_are_closed(linker):
    client = make_client()
    response = linker.send("post", f"/api/clients/{client.pk}/pin/", {"release": None, "version": 1, "tag": "v9.9.9"})
    assert response.status_code == 400 and "tag" in response.json()["fields"]


# --- the pin ----------------------------------------------------------------------------------------------------------


def test_a_pin_is_set_and_cleared_on_the_clients_version(linker):
    client, release = make_client(), make_release("v3.0.0")
    pinned = _pin(linker, client, release)
    assert pinned.status_code == 200, pinned.content
    body = pinned.json()
    assert (body["pinned_release"], body["pinned_release_tag"], body["pin_attention"], body["version"]) == (
        str(release.pk),
        "v3.0.0",
        None,
        2,
    )
    assert "contacts" in body  # the panel's detail answer, as every client write returns
    cleared = _pin(linker, client, None, version=2)
    assert cleared.status_code == 200 and cleared.json()["pinned_release"] is None and cleared.json()["version"] == 3
    again = _pin(linker, client, None, version=3)
    assert again.status_code == 200 and version_of(client) == 3  # nothing changed, version kept


@pytest.mark.parametrize(
    ("bad", "expected"),
    [({"withdrawn": True}, "release_withdrawn"), ({"integrity_alert": True}, "release_integrity_alert")],
)
def test_a_withdrawn_or_alerted_release_cannot_be_pinned(linker, bad, expected):
    client = make_client()
    good, release = make_release(), make_release(**bad)
    Client.objects.filter(pk=client.pk).update(pinned_release=good)
    refused = _pin(linker, client, release)
    assert refused.status_code == 400 and _error(refused) == expected, refused.content
    stored = Client.objects.get(pk=client.pk)
    assert (stored.pinned_release_id, stored.version) == (good.pk, 1)  # the pin it had is kept


@pytest.mark.parametrize(
    ("bad", "expected"), [({"withdrawn": True}, "withdrawn"), ({"integrity_alert": True}, "integrity_alert")]
)
def test_a_pin_whose_release_goes_bad_is_kept_and_flagged(linker, bad, expected):
    client, release = make_client(), make_release()
    assert _pin(linker, client, release).status_code == 200
    type(release).objects.filter(pk=release.pk).update(**bad)  # what a withdraw or a moved tag does later
    shown = linker.get(f"/api/clients/{client.pk}/").json()
    assert (shown["pinned_release"], shown["pin_attention"], shown["version"]) == (str(release.pk), expected, 2)
    listed = linker.get("/api/clients/").json()["results"][0]
    assert listed["pin_attention"] == expected


def test_an_alert_outranks_a_withdrawal(linker):
    client, release = make_client(), make_release()
    _pin(linker, client, release)
    type(release).objects.filter(pk=release.pk).update(withdrawn=True, integrity_alert=True)
    assert linker.get(f"/api/clients/{client.pk}/").json()["pin_attention"] == "integrity_alert"


def test_pin_versions_428_and_409_with_the_current_state(linker):
    client, one, other = make_client(), make_release(), make_release()
    missing = linker.send("post", f"/api/clients/{client.pk}/pin/", {"release": str(one.pk)})
    assert missing.status_code == 428 and _error(missing) == "version_required"
    assert _pin(linker, client, one).status_code == 200
    stale = _pin(linker, client, other, version=1)
    assert stale.status_code == 409 and _error(stale) == "stale_version"
    assert stale.json()["version"] == 2 and stale.json()["current"]["pinned_release"] == str(one.pk)
    assert Client.objects.get(pk=client.pk).pinned_release_id == one.pk


def test_an_archived_client_cannot_be_pinned(linker):
    client, release = make_client(status="archived"), make_release()
    refused = _pin(linker, client, release)
    assert refused.status_code == 409 and _error(refused) == "archived"


def test_a_pinned_release_is_protected(linker):
    client, release = make_client(), make_release()
    _pin(linker, client, release)
    with pytest.raises(IntegrityError), transaction.atomic():
        type(release).objects.filter(pk=release.pk).delete()


# --- the installed release --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [{}, {"withdrawn": True}, {"integrity_alert": True}])
def test_any_recorded_release_can_be_recorded_as_installed_and_a_bad_one_is_flagged(linker, bad):
    server, release = make_server(), make_release("v4.0.0", **bad)
    recorded = _install(linker, server, release)
    assert recorded.status_code == 200, recorded.content
    body = recorded.json()
    expected = "integrity_alert" if bad.get("integrity_alert") else "withdrawn" if bad else None
    assert (body["installed_release"], body["installed_release_tag"], body["installed_attention"]) == (
        str(release.pk),
        "v4.0.0",
        expected,
    )
    assert body["installed_recorded_at"] is not None and body["version"] == 2
    cleared = _install(linker, server, None, version=2)
    assert cleared.status_code == 200
    assert (cleared.json()["installed_release"], cleared.json()["installed_recorded_at"]) == (None, None)


def test_installed_versions_428_and_409_and_archived(linker):
    server, one, other = make_server(), make_release(), make_release()
    missing = linker.send("post", f"/api/servers/{server.pk}/installed/", {"release": str(one.pk)})
    assert missing.status_code == 428
    assert _install(linker, server, one).status_code == 200
    stale = _install(linker, server, other, version=1)
    assert stale.status_code == 409 and stale.json()["current"]["installed_release"] == str(one.pk)
    archived = make_server(archived_at="2026-01-01T00:00:00Z")
    assert _error(_install(linker, archived, one)) == "archived"


def test_the_release_and_its_time_are_recorded_together(db):
    server, release = make_server(), make_release()
    with pytest.raises(IntegrityError), transaction.atomic():
        Server.objects.filter(pk=server.pk).update(installed_release=release)


# --- audit: ids only --------------------------------------------------------------------------------------------------


def test_the_audit_keeps_ids_only(linker):
    client, server, release = make_client(), make_server(), make_release("v5.0.0")
    _pin(linker, client, release)
    _pin(linker, client, None, version=2)
    _install(linker, server, release)
    _install(linker, server, None, version=2)
    events = list(
        AuditEvent.objects.filter(
            action__in=["clients.pin_set", "clients.pin_cleared", "servers.installed_set", "servers.installed_cleared"]
        )
        .order_by("seq")
        .values_list("action", "target_id", "details")
    )
    r, c, s = str(release.pk), str(client.pk), str(server.pk)
    assert events == [
        ("clients.pin_set", c, {"release_id": r, "previous_release_id": None}),
        ("clients.pin_cleared", c, {"previous_release_id": r}),
        ("servers.installed_set", s, {"release_id": r, "previous_release_id": None}),
        ("servers.installed_cleared", s, {"previous_release_id": r}),
    ]
    assert "v5.0.0" not in str(events) and "github" not in str(events) and client.name not in str(events)


# --- update eligibility -----------------------------------------------------------------------------------------------

DAY = date(2026, 6, 30)


@pytest.mark.parametrize(
    ("fields", "today", "expected"),
    [
        ({"support_until": DAY}, DAY - timedelta(days=1), (True, "support_active")),
        ({"support_until": DAY}, DAY, (True, "support_active")),  # the last day of support is still support
        ({"support_until": DAY}, DAY + timedelta(days=1), (False, "support_ended_policy_stop")),
        ({"support_until": DAY, "support_policy": "continue"}, DAY, (True, "support_active")),
        ({"support_until": DAY, "support_policy": "continue"}, DAY + timedelta(days=1), (True, "policy_continue")),
        ({"support_until": None}, DAY, (True, "support_active")),
        ({"support_until": DAY, "status": "suspended"}, DAY, (False, "client_suspended")),
        ({"support_until": None, "status": "archived", "support_policy": "continue"}, DAY, (False, "client_archived")),
    ],
)
def test_update_eligibility_rules_and_date_boundaries(fields, today, expected):
    client = Client(**{"name": "Client A", "slug": "client-a", **fields})
    result = eligibility.update_eligibility(client, today=today)
    assert (result.allowed, result.reason) == expected
    assert result.reason in eligibility.REASONS


def test_eligibility_is_computed_at_request_time(linker, monkeypatch):
    client = make_client(support_until=DAY)
    monkeypatch.setattr(eligibility.timezone, "localdate", lambda: DAY)
    assert linker.get(f"/api/clients/{client.pk}/").json()["update_eligibility"] == {
        "allowed": True,
        "reason": "support_active",
    }
    monkeypatch.setattr(eligibility.timezone, "localdate", lambda: DAY + timedelta(days=1))
    assert linker.get(f"/api/clients/{client.pk}/").json()["update_eligibility"] == {
        "allowed": False,
        "reason": "support_ended_policy_stop",
    }
    assert version_of(client) == 1  # nothing was written: no job, no field


# --- the client choices list ------------------------------------------------------------------------------------------


def test_choices_hold_five_fields_hide_archived_and_search_by_name(clock):
    reader = sign_in(clock, "servers.reader@example.test", {"servers.view": "all"})
    a = make_client(name="Client A", slug="client-a-choice", notes="private note")
    make_contact(a)
    make_client(name="Client B", slug="client-b-choice", status="archived")
    body = reader.get("/api/clients/choices/").json()
    assert body["truncated"] is False
    assert body["results"] == [
        {"id": str(a.pk), "name": "Client A", "kind": "customer", "stage": "uat", "status": "active"}
    ]
    every = reader.get("/api/clients/choices/?include_archived=true").json()["results"]
    assert [row["name"] for row in every] == ["Client A", "Client B"]
    assert [
        row["name"] for row in reader.get("/api/clients/choices/?search=b&include_archived=true").json()["results"]
    ] == ["Client B"]
    assert reader.get("/api/clients/choices/?search=client-a-choice").json()["results"] == []  # the name, not the slug
    # a server reader still cannot read clients themselves, nor their contacts
    assert reader.get("/api/clients/").status_code == 403
    assert reader.get(f"/api/clients/{a.pk}/").status_code == 403


def test_choices_stop_at_the_cap_and_say_so(clock, monkeypatch):
    reader = sign_in(clock, "clients.reader@example.test", {"clients.view": "all"})
    for n in range(4):
        make_client(name=f"Client C{n}", slug=f"client-c{n}")
    monkeypatch.setattr(views, "CHOICES_CAP", 3)
    body = reader.get("/api/clients/choices/").json()
    assert (len(body["results"]), body["truncated"]) == (3, True)
    narrowed = reader.get("/api/clients/choices/?search=C3").json()
    assert (len(narrowed["results"]), narrowed["truncated"]) == (1, False)


def test_choices_with_a_bad_flag_answer_400(clock):
    reader = sign_in(clock, "clients.flag@example.test", {"clients.view": "all"})
    assert reader.get("/api/clients/choices/?include_archived=yes").status_code == 400


# --- a server's client name, and no N+1 -------------------------------------------------------------------------------


def test_a_server_shows_its_clients_name_and_nothing_else_of_the_client(clock):
    reader = sign_in(clock, "servers.only@example.test", {"servers.view": "all"})
    client = make_client(name="Client A", slug="client-a-name", notes="private note")
    make_contact(client)
    server = make_server(client=client)
    body = reader.get(f"/api/servers/{server.pk}/").json()
    assert (body["client"], body["client_name"]) == (str(client.pk), "Client A")
    text = str(body)
    assert "private note" not in text and "contact" not in text.lower() and "client-a-name" not in text
    assert make_server().pk and reader.get("/api/servers/").json()["results"][-1]["client_name"] is None


def _queries(actor, path) -> int:
    with CaptureQueriesContext(connection) as captured:
        assert actor.get(path).status_code == 200
    return len(captured)


def test_lists_take_a_fixed_number_of_queries(linker):
    release = make_release()

    def grow(n):
        for _ in range(n):
            client = make_client(pinned_release=release)
            make_server(client=client, installed_release=release, installed_recorded_at="2026-01-01T00:00:00Z")

    grow(2)
    small = {path: _queries(linker, path) for path in ("/api/servers/", "/api/clients/", "/api/clients/choices/")}
    grow(6)
    large = {path: _queries(linker, path) for path in ("/api/servers/", "/api/clients/", "/api/clients/choices/")}
    assert large == small, (small, large)


def test_details_take_a_fixed_number_of_queries(linker):
    release = make_release()
    client = make_client(pinned_release=release)
    server = make_server(client=client, installed_release=release, installed_recorded_at="2026-01-01T00:00:00Z")
    bare_client, bare_server = make_client(), make_server()
    assert _queries(linker, f"/api/clients/{client.pk}/") == _queries(linker, f"/api/clients/{bare_client.pk}/")
    assert _queries(linker, f"/api/servers/{server.pk}/") == _queries(linker, f"/api/servers/{bare_server.pk}/")
