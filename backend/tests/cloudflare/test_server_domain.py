"""A server's own domain on Cloudflare: its records point at it and nothing else, and the client's never do."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from cloudflare import news, services, wizard_check
from cloudflare.models import DomainSetup
from fleet import services as fleet
from fleet.models import Client, Server
from tests.fleet.conftest import make_server

from .conftest import ADDRESS, DOMAIN, Site, report

pytestmark = pytest.mark.django_db
TEST, TEST_ADDRESS = "test.school.example.test", "203.0.113.20"


@pytest.fixture
def twin(site):
    """The same person and client, with a second server that has a domain of its own."""
    server = make_server(client=site.client, address=TEST_ADDRESS, status="provisioned", domain=TEST)
    report(server, "v2.0.0")
    own = Site(site.actor, site.clock, site.cf, site.sent, site.client, server)
    own.url = f"/api/servers/{server.pk}/cloudflare/"
    return own


def records(cf, domain) -> dict:
    return {r["name"]: r["content"] for r in cf.dns[cf.zones[domain]["id"]]}


def names(domain, address) -> dict:
    return {domain: address, f"www.{domain}": domain, f"dashboard.{domain}": address, f"api.{domain}": address}


def test_each_domain_points_at_its_own_server(site, twin):
    site.do("zone")
    site.do("records")
    state = twin.do("zone")
    assert state["domain"] == TEST and state["zone"]["added"]
    state = twin.do("records")
    assert state["step_state"] == "done" and {r["name"] for r in state["records"]} == set(names(TEST, ""))
    assert records(site.cf, DOMAIN) == names(DOMAIN, ADDRESS)
    assert records(site.cf, TEST) == names(TEST, TEST_ADDRESS)
    assert site.state()["domain"] == DOMAIN


@pytest.mark.parametrize("action", ["records", "proxy"])
def test_the_live_names_are_never_pointed_at_the_test_server_nor_the_reverse(site, twin, action):
    for one in (site, twin):
        one.do("zone")
        site.cf.activate(DOMAIN if one is site else TEST)
        one.do("check")
    writes = list(site.cf.writes)
    for one, other in ((site, twin), (twin, site)):
        response = one.post(action, {"server": str(other.server.pk)})
        assert (response.status_code, response.json()["code"]) == (400, "server_unknown")
        blocked = one.actor.get(f"{one.url}?server={other.server.pk}").json()["proxy_blockers"]
        assert [item["code"] for item in blocked] == ["server_unknown"]
    assert site.cf.writes == writes


def test_the_real_ip_statement_is_for_the_domains_own_server(site, twin, clock):
    from tests.rbac.conftest import sign_in

    owner = sign_in(clock, "owner@example.test", owner=True)
    owner.step_up(clock, services.PURPOSE)
    body = {"server": str(twin.server.pk), "label": twin.server.label}
    assert owner.send("post", f"{site.url}real-ip/", body).json()["code"] == "server_unknown"
    owner.step_up(clock, services.PURPOSE)
    assert owner.send("post", f"{twin.url}real-ip/", {"label": twin.server.label}).status_code == 200


def test_a_queued_step_does_nothing_once_the_server_has_a_domain_of_its_own(site):
    """Asked for before, run after (here past the hold's check): the worker looks again before it writes."""
    site.do("zone")
    second = make_server(client=site.client, address=TEST_ADDRESS, status="ready")
    assert site.post("records", {"server": str(second.pk)}).status_code == 202
    Server.objects.filter(pk=second.pk).update(domain=TEST)  # guard: unscoped-ok: test
    services.run(site.sent[-1], site.cf)
    assert (site.state()["error"], records(site.cf, DOMAIN)) == ("server_unknown", {})


def test_a_queued_step_of_an_own_domain_stops_when_the_domain_changed(site, twin):
    twin.do("zone")
    assert twin.post("records").status_code == 202
    Server.objects.filter(pk=twin.server.pk).update(domain="")  # guard: unscoped-ok: test
    services.run(site.sent[-1], site.cf)
    row = DomainSetup.objects.get(domain=TEST)
    assert (row.error, records(site.cf, TEST)) == ("domain_changed", {})


def test_a_changed_domain_starts_again_and_claims_none_of_the_old_records(site, twin):
    twin.do("zone")
    twin.do("records")
    Server.objects.filter(pk=twin.server.pk).update(domain="other.example.test")  # guard: unscoped-ok: test
    state = twin.state()
    assert (state["domain"], state["zone"]["added"], state["records"], state["plan"]) == (
        "other.example.test",
        False,
        [],
        [],
    )
    assert records(site.cf, TEST) == names(TEST, TEST_ADDRESS)  # the old zone is left as it is, as a client's is


def test_the_domain_may_not_change_while_a_step_runs(site, twin):
    assert fleet._DOMAIN_HOLDS and services.domain_hold(twin.server) is None
    twin.post("zone")
    assert services.domain_hold(twin.server)[1] == "busy"
    DomainSetup.objects.update(action_at=timezone.now() - services.STUCK)  # guard: unscoped-ok: test
    assert services.domain_hold(twin.server) is None
    site.do("zone")
    plain = make_server(client=site.client, address="203.0.113.30", status="ready")
    site.post("records", {"server": str(plain.pk)})  # the client's step, but it points at this server
    assert services.domain_hold(plain)[1] == "busy"


def test_a_server_without_its_own_domain_has_no_routes_of_its_own(site):
    url = f"/api/servers/{site.server.pk}/cloudflare/"
    for response in (site.actor.get(url), site.actor.send("post", f"{url}zone/", {})):
        assert (response.status_code, response.json()["code"]) == (409, "no_own_domain")


def test_the_server_routes_need_the_same_permission_and_step_up(twin, clock):
    from tests.rbac.conftest import sign_in

    assert twin.post("zone", step_up=False).json()["code"] == "step_up_required"
    other = sign_in(clock, "reader@example.test", {"clients.view": "all", "servers.manage": "all"})
    assert other.get(twin.url).status_code == 200
    assert other.send("post", f"{twin.url}zone/", {}).status_code == 403


# --- the worker's own reads, the wizard and the news ----------------------------------------------------------------


def live(site):
    site.do("zone")
    site.do("records")
    site.cf.activate(site.state()["domain"])
    site.do("check")


def test_the_daily_read_covers_an_own_domain_until_it_changes(site, twin):
    live(twin)
    old = timezone.now() - timedelta(days=2)
    row = DomainSetup.objects.filter(domain=TEST)
    row.update(records_checked_at=old, records_tried_at=None)
    services.tick(site.cf)
    assert row.get().records_checked_at > old and twin.state()["zone"]["next_check_at"]
    Server.objects.filter(pk=twin.server.pk).update(domain="")  # guard: unscoped-ok: test
    row.update(records_checked_at=old, records_tried_at=None)
    services.tick(site.cf)
    assert row.get().records_checked_at == old and services.next_check_at(row.get()) is None


def test_live_names_at_the_test_server_are_not_connected(site, twin):
    live(site)
    setup = DomainSetup.objects.select_related("client").get(domain=DOMAIN)
    assert wizard_check.connected([setup]) == [setup]
    setup.observed = {
        name: [{**r, "content": r["content"].replace(ADDRESS, TEST_ADDRESS)} for r in found]
        for name, found in setup.observed.items()
    }
    client = Client.objects.get(pk=site.client.pk)
    assert wizard_check._of(client, setup, wizard_check._servers()) == ("dns_points_to_other_server", "blocked")


def test_the_client_is_not_told_that_a_test_domain_is_connected(site, twin, monkeypatch):
    live(twin)
    told = []
    monkeypatch.setattr(news.notifications, "tell", lambda *a, **k: told.append(k))
    news.tell_connected(timezone.now())
    assert told == []
