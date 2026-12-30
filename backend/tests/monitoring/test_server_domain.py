"""The outside probe and the server's pages use the domain of THIS server (``fleet.Server.site_domain``)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fleet.models import Server
from monitoring import server_page, services, status
from monitoring.models import ServerHealth

from .conftest import DOMAIN, IP, make_client, make_server

pytestmark = pytest.mark.django_db
NOW = datetime(2027, 3, 1, 10, 0, tzinfo=UTC)
TEST = f"test.{DOMAIN}"
OTHER_IP = "11.0.0.2"


def names(domain) -> set:
    return {domain, f"api.{domain}", f"dashboard.{domain}"}


def reached(net) -> dict:
    """{ip: every name asked for there}, from the fake network."""
    found: dict = {}
    for call in net.connections:
        found.setdefault(call["ip"], set()).add(call["host"])
    return found


@pytest.fixture
def server(db):
    return make_server(client=make_client(domain=DOMAIN), status="ready", address=IP)


def test_a_client_with_one_server_is_probed_exactly_as_before(net, server):
    net.now = NOW
    net.healthy()
    assert services.targets() == [services.Target(server.pk, IP, DOMAIN)]
    assert services.run_cycle(NOW) == 1
    assert reached(net) == {IP: names(DOMAIN)}
    assert sorted(net.hosts()) == sorted([DOMAIN, f"dashboard.{DOMAIN}", f"api.{DOMAIN}", f"api.{DOMAIN}"])
    assert all(TEST.encode() not in call["sent"] for call in net.connections)


def test_each_server_is_asked_for_its_own_names_only(net, server):
    net.now = NOW
    net.healthy()
    net.healthy(TEST)
    second = make_server(client=server.client, status="ready", address=OTHER_IP, domain=TEST)
    assert services.run_cycle(NOW) == 2
    assert reached(net) == {IP: names(DOMAIN), OTHER_IP: names(TEST)}
    for call in net.connections:
        if call["sent"]:  # the certificate check sends no request
            assert (TEST.encode() in call["sent"]) == (call["ip"] == OTHER_IP)
    health = ServerHealth.objects.get(server=second)  # guard: unscoped-ok: test
    assert health.state == "ok" and health.tls_missing == []  # its certificate is checked for its four names


def test_an_own_domain_is_enough_without_the_clients(net):
    own = make_server(client=make_client(), status="ready", address=IP, domain=TEST)
    none = make_server(client=make_client(), status="ready", address=OTHER_IP)
    lost = make_server(status="ready", address=OTHER_IP, domain="lost.example.net")
    found = {target.server_id: (target.domain, target.error) for target in services.targets()}
    assert found[own.pk] == (TEST, "")
    assert found[none.pk] == ("", "no_domain") and found[lost.pk][1] == "no_client"


def test_the_pages_show_the_servers_own_domain(owner, server):
    second = make_server(client=server.client, status="ready", address=OTHER_IP, domain=TEST)
    for row, domain in ((server, DOMAIN), (second, TEST)):
        row = Server.objects.select_related("client", "installed_release").get(pk=row.pk)  # guard: unscoped-ok: test
        assert status._inventory(row, None, False)["domain"] == domain
        page = server_page.overview(owner.user, "servers.view", row, NOW)
        assert page["server"]["domains"] == [domain] and page["certificate"]["domain"] == domain
