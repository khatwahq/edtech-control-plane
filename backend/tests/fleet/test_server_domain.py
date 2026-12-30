"""A server's own domain (docs/DATA_MODEL.md, "A server's own domain"): who may set it, what refuses it, and that a
domain has one owner over the clients and the servers, in the database too."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from django.core import mail
from django.db import IntegrityError, connection, connections, transaction
from django.utils import timezone

from audit.models import AuditEvent
from fleet import services
from fleet.models import SITE_DOMAIN, Client, Server
from tests.rbac.conftest import commit_per_request  # noqa: F401  (a fixture)

from .conftest import make_client, make_release, make_server, sign_in, version_of

pytestmark = pytest.mark.django_db
PURPOSE = "servers.set_host_key"
LIVE, TEST = "school.example.com", "test.school.example.com"


@pytest.fixture
def pair(db):
    """A live client with its live server, and a second server."""
    client = make_client(domain=LIVE, stage="live", went_live_at=timezone.now())
    live = make_server(client=client, status="ready", address="203.0.113.10")
    test = make_server(client=client, status="planned", address="203.0.113.20")
    return client, live, test


def put(actor, clock, server, domain, *, step_up=True, **more):
    if step_up:
        actor.step_up(clock, PURPOSE)
    body = {"version": version_of(server), "domain": domain, **more}
    return actor.send("post", f"/api/servers/{server.pk}/host-key/", body)


def refused(response, status, code):
    assert response.status_code == status and response.json()["code"] in (code,), response.content


def own(server) -> str:
    return Server.objects.get(pk=server.pk).domain  # guard: unscoped-ok: test


# --- the one answer --------------------------------------------------------------------------------------------------


def test_a_server_without_a_domain_of_its_own_uses_its_clients(pair):
    _client, live, test = pair
    alone = make_server()
    Server.objects.filter(pk=test.pk).update(domain=TEST)  # guard: unscoped-ok: test
    expected = {live.pk: LIVE, test.pk: TEST, alone.pk: None}
    rows = Server.objects.select_related("client")  # guard: unscoped-ok: test
    assert {row.pk: row.site_domain or None for row in rows} == expected
    assert dict(Server.objects.values_list("pk", SITE_DOMAIN)) == expected  # guard: unscoped-ok: test


# --- the write -------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("commit_per_request")
def test_setting_it_is_held_audited_and_told_like_a_change_of_the_address(owner, clock, pair):
    _client, _live, test = pair
    response = put(owner, clock, test, TEST)
    assert response.status_code == 200, response.content
    body = response.json()
    assert (body["domain"], body["host_prior_domain"], body["version"]) == (TEST, "", 2)
    assert owner.get(f"/api/servers/{test.pk}/").json()["domain"] == TEST
    assert services.host_hold_active(Server.objects.get(pk=test.pk))  # guard: unscoped-ok: test
    event = AuditEvent.objects.get(action="server.host_key_set", outcome="success")
    assert event.details["fields"] == ["domain"] and TEST not in str(event.details)
    message = next(m for m in mail.outbox if m.subject.endswith("domain changed"))
    assert f"(none) -> {TEST}" in message.body


def test_only_the_address_permission_with_a_step_up_and_the_version(owner, manager, clock, pair):
    _client, _live, test = pair
    assert put(manager, clock, test, TEST).status_code == 403  # clients.manage and servers.manage are not enough
    refused(put(owner, clock, test, TEST, step_up=False), 403, "step_up_required")
    owner.step_up(clock, PURPOSE)
    route = f"/api/servers/{test.pk}/host-key/"
    refused(owner.send("post", route, {"domain": TEST}), 428, "version_required")
    refused(owner.send("post", route, {"domain": TEST, "version": 9}), 409, "stale_version")
    # no other route takes it
    edit = {"version": version_of(test), "domain": TEST}
    assert owner.send("patch", f"/api/servers/{test.pk}/", edit).status_code == 400
    assert owner.send("post", "/api/servers/", {"label": "new-one", "domain": TEST}).status_code == 400
    assert own(test) == ""


@pytest.mark.parametrize("value", ["Test.example.com", "https://test.example.com", "localhost", "test.example.com.",
                                   "www.test.example.com", "api.example.com", "dashboard.example.com"])  # fmt: skip
def test_a_domain_out_of_form_is_refused(owner, clock, pair, value):
    response = put(owner, clock, pair[2], value)
    assert response.status_code == 400 and own(pair[2]) == ""


@pytest.mark.parametrize("value", [LIVE, "example.com", "other.example.net", "example.net", "x.example.org",
                                   "example.org", "y.x.example.org"])  # fmt: skip
def test_a_domain_of_another_client_or_server_or_above_one_is_refused(owner, clock, pair, value):
    make_client(domain="other.example.net")
    make_server(domain="x.example.org")
    refused(put(owner, clock, pair[2], value), 409, "domain_taken")


def test_a_client_cannot_take_a_servers_domain_or_a_name_under_it(manager, pair):
    make_server(domain="x.example.org")
    client = pair[0]
    for value in ("x.example.org", "api.x.example.org"):
        body = {"version": version_of(client), "domain": value}
        refused(manager.send("patch", f"/api/clients/{client.pk}/", body), 409, "domain_taken")
        refused(
            manager.send("post", "/api/clients/", {"name": "N", "slug": "new-n", "domain": value}), 409, "domain_taken"
        )
    body = {"version": version_of(client), "domain": "example.org"}  # above it is fine: the test server is under it
    assert manager.send("patch", f"/api/clients/{client.pk}/", body).status_code == 200


# --- the live server keeps the client's domain ----------------------------------------------------------------------


def test_the_server_that_serves_the_clients_domain_gets_none_of_its_own(owner, clock, pair):
    client, live, test = pair
    refused(put(owner, clock, live, TEST), 409, "serves_client_domain")  # the only one in service
    Server.objects.filter(pk=test.pk).update(status="ready")  # guard: unscoped-ok: test
    Client.objects.filter(pk=client.pk).update(business_source=live)
    refused(put(owner, clock, live, TEST), 409, "serves_client_domain")  # the one whose numbers count
    assert put(owner, clock, test, TEST).status_code == 200


def test_before_go_live_a_server_that_runs_a_release_keeps_the_clients_domain(owner, clock):
    client = make_client(domain=LIVE)
    release = make_release()
    server = make_server(client=client, status="provisioned", installed_release=release,
                         installed_recorded_at=timezone.now())  # fmt: skip
    refused(put(owner, clock, server, TEST), 409, "serves_client_domain")


def test_it_is_not_cleared_while_another_server_uses_the_clients_domain(owner, clock, pair):
    _client, _live, test = pair
    Server.objects.filter(pk=test.pk).update(status="ready", domain=TEST)  # guard: unscoped-ok: test
    refused(put(owner, clock, test, ""), 409, "second_server")
    assert own(test) == TEST


def test_a_retired_server_can_only_give_its_domain_up(owner, clock, pair):
    _client, _live, test = pair
    Server.objects.filter(pk=test.pk).update(status="decommissioned", domain=TEST)  # guard: unscoped-ok: test
    refused(put(owner, clock, test, "other.example.net"), 409, "archived")
    refused(put(owner, clock, test, "", address="203.0.113.99"), 409, "archived")
    assert put(owner, clock, test, "").status_code == 200
    replacement = make_server(client=pair[0], status="planned")
    assert put(owner, clock, replacement, TEST).status_code == 200


# --- the revert ------------------------------------------------------------------------------------------------------


def revert(owner, clock, server):
    owner.step_up(clock, PURPOSE)
    return owner.send("post", f"/api/servers/{server.pk}/host-key/revert/", {"version": version_of(server)})


def test_an_owner_reverts_it_during_the_hold(owner, clock, pair):
    _client, _live, test = pair
    assert put(owner, clock, test, TEST, address="203.0.113.21").status_code == 200
    response = revert(owner, clock, test)
    assert response.status_code == 200, response.content
    assert (response.json()["domain"], response.json()["address"]) == ("", "203.0.113.20")


def test_a_revert_to_a_domain_taken_meanwhile_changes_nothing(owner, clock, pair):
    _client, _live, test = pair
    Server.objects.filter(pk=test.pk).update(domain=TEST)  # guard: unscoped-ok: test
    assert put(owner, clock, test, "second.example.net", address="203.0.113.21").status_code == 200
    make_client(domain=TEST)
    refused(revert(owner, clock, test), 409, "domain_taken")
    row = Server.objects.get(pk=test.pk)  # guard: unscoped-ok: test
    assert (row.domain, row.address) == ("second.example.net", "203.0.113.21") and services.host_hold_active(row)


@pytest.mark.usefixtures("commit_per_request")
def test_a_change_of_the_address_alone_says_what_it_did_before(owner, clock, pair):
    """The path of every server today: no domain in the request, no domain rule, the same words to the Owners."""
    _client, live, _test = pair
    owner.step_up(clock, PURPOSE)
    body = {"version": version_of(live), "address": "203.0.113.30"}
    assert owner.send("post", f"/api/servers/{live.pk}/host-key/", body).status_code == 200
    (message,) = [m for m in mail.outbox if live.label in m.subject]
    assert message.subject.endswith(f"Server {live.label}: address or host key changed")
    assert "domain" not in message.body


# --- the holds of other apps ----------------------------------------------------------------------------------------


def test_both_apps_that_use_the_domain_say_when_it_may_not_change():
    assert {check.__module__ for check in services._DOMAIN_HOLDS} == {"deployments.provisioning", "cloudflare.services"}


# --- the database ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [LIVE, "example.com", "x.example.org", "y.x.example.org", "example.org"])
def test_the_database_refuses_a_taken_domain_whoever_writes_it(pair, value):
    make_server(domain="x.example.org")
    with pytest.raises(IntegrityError), transaction.atomic():
        Server.objects.filter(pk=pair[2].pk).update(domain=value)  # guard: unscoped-ok: test
    with pytest.raises(IntegrityError), transaction.atomic():
        make_client(domain="api.x.example.org")


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_of_a_client_and_a_server_that_claim_a_domain_at_once_one_wins():
    """Neither sees the other's uncommitted row: the second waits for the first, then is refused."""
    client, server = make_client(), make_server()
    answers = []

    def other():
        try:
            with transaction.atomic():
                Server.objects.filter(pk=server.pk).update(domain=TEST)  # guard: unscoped-ok: test
            answers.append("taken by the server")
        except IntegrityError:
            answers.append("refused")
        finally:
            connections.close_all()

    thread = threading.Thread(target=other)
    with transaction.atomic():
        Client.objects.filter(pk=client.pk).update(domain=TEST)
        thread.start()
        deadline = timezone.now() + timedelta(seconds=20)
        waiting = False
        while not waiting and timezone.now() < deadline:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
                waiting = cursor.fetchone()[0] > 0
        assert waiting and answers == []
    thread.join(timeout=20)
    assert answers == ["refused"]


def test_a_host_key_holder_without_the_owner_role_may_set_it(clock, pair):
    holder = sign_in(clock, "hostkey-holder@example.test", {"servers.set_host_key": "all"})
    assert put(holder, clock, pair[2], TEST).status_code == 200
