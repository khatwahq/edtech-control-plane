"""The wizard's domain step: the stored zone, DNS plan and records; no call to Cloudflare."""

from datetime import timedelta

import pytest
from django.utils import timezone

from cloudflare import dns, wizard_check
from cloudflare.models import DomainRecord, DomainSetup
from fleet.models import Server
from tests.fleet.conftest import make_client, make_server
from tests.onboarding.conftest import ONBOARDER
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db

DOMAIN = "learn.example.com"
ADDRESS = "93.184.216.34"


@pytest.fixture
def user(clock):
    return sign_in(clock, "onboarder@example.test", {**ONBOARDER, "clients.view": "all"}).user


@pytest.fixture
def client_row(db):
    return make_client(domain=DOMAIN)


@pytest.fixture
def server(client_row):
    return make_server(label="one", status="provisioned", address=ADDRESS, client=client_row)


def zone(client, **fields):
    values = {"zone_id": "z" * 32, "zone_status": "active", "zone_checked_at": timezone.now(), **fields}
    return DomainSetup.objects.create(client=client, domain=DOMAIN, **values)  # guard: unscoped-ok: test


def write(setup, name, content=ADDRESS, kind="A"):
    return DomainRecord.objects.create(  # guard: unscoped-ok: test
        setup=setup, record_id=f"r-{name}", name=dns.fqdn(name, DOMAIN), type=kind, content=content
    )


def write_all(setup):
    for name in dns.NAMES:
        write(setup, name, DOMAIN if name == "www" else ADDRESS, "CNAME" if name == "www" else "A")


def item(name, action, content=ADDRESS, ref=""):
    return {"key": name, "action": action, "content": content, "ref": ref}


def answer(user, client):
    return wizard_check.check(user, client.pk)


def test_no_domain(user):
    assert answer(user, make_client(slug="bare-co")) == ("domain_missing", "blocked")


def test_a_domain_the_panel_has_no_zone_for(user, client_row, server):
    assert answer(user, client_row) == ("dns_external", "warn")
    zone(client_row, zone_id="", zone_status="")
    assert answer(user, client_row) == ("dns_external", "warn")


def test_all_four_names_written(user, client_row, server):
    write_all(zone(client_row))
    assert answer(user, client_row) == ("dns_pointed", "ok")


def test_records_that_were_already_right_count_from_the_plan(user, client_row, server):
    plan = [item(name, dns.KEEP, DOMAIN if name == "www" else ADDRESS) for name in dns.NAMES]
    zone(client_row, plan=plan)
    assert answer(user, client_row) == ("dns_pointed", "ok")


def test_a_missing_name_or_another_address(user, client_row, server):
    setup = zone(client_row)
    assert answer(user, client_row) == ("dns_records_incomplete", "blocked")
    write_all(setup)
    Server.objects.filter(pk=server.pk).update(address="93.184.216.35")  # guard: unscoped-ok: test
    assert answer(user, client_row) == ("dns_records_incomplete", "blocked")


@pytest.mark.parametrize("action", [dns.CONFIRM, dns.MANUAL])
def test_a_record_somebody_else_changed_since(user, client_row, server, action):
    """The panel's own row still says the server, but the newer plan found something else there."""
    write_all(zone(client_row, plan=[item("api", action, ref="abc")]))
    assert answer(user, client_row) == ("dns_records_incomplete", "blocked")


def test_a_confirmed_record_counts_once_written(user, client_row, server):
    write_all(zone(client_row, plan=[item("api", dns.CONFIRM, ref="abc")], params={"confirm": ["abc"]}))
    assert answer(user, client_row) == ("dns_pointed", "ok")


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"zone_status": "pending"}, ("zone_not_active", "warn")),
        ({"action_state": "queued"}, ("dns_step_running", "warn")),
        ({"action_state": "failed"}, ("dns_step_failed", "warn")),
        ({"zone_checked_at": None}, ("dns_snapshot_stale", "warn")),
        ({"zone_checked_at": timezone.now() - timedelta(hours=25)}, ("dns_snapshot_stale", "warn")),
    ],
)
def test_the_zone_s_state(user, client_row, server, fields, expected):
    write_all(zone(client_row, **fields))
    assert answer(user, client_row) == expected


def test_before_the_server_is_provisioned(user, client_row, server):
    Server.objects.filter(pk=server.pk).update(status="planned")  # guard: unscoped-ok: test
    zone(client_row)
    assert answer(user, client_row) == ("dns_waiting_for_server", "warn")


def test_the_zone_needs_a_domain_reader(clock, client_row, server):
    write_all(zone(client_row))
    plain = sign_in(clock, "plain@example.test", ONBOARDER).user
    assert answer(plain, client_row) == ("hidden", "off")


@pytest.mark.parametrize("target", ["93.184.216.50", "93.184.216.99"])
def test_a_record_at_another_client_s_server_or_the_panel(user, client_row, server, settings, target):
    settings.CLOUDFLARE_PANEL_ADDRESSES = ["93.184.216.99"]
    make_server(label="theirs", address="93.184.216.50", client=make_client(slug="other-co"))
    setup = zone(client_row)
    write_all(setup)
    DomainRecord.objects.filter(setup=setup, name=dns.fqdn("api", DOMAIN)).update(
        content=target
    )  # guard: unscoped-ok: t
    assert answer(user, client_row) == ("dns_points_to_other_server", "blocked")


def test_somebody_else_s_record_at_another_client_s_server(user, client_row, server):
    make_server(label="theirs", address="93.184.216.50", client=make_client(slug="other-co"))
    found = [{"type": "A", "content": "93.184.216.50", "proxied": False}]
    zone(client_row, plan=[{**item("api", dns.CONFIRM, ref="abc"), "current": found}])
    assert answer(user, client_row) == ("dns_points_to_other_server", "blocked")


@pytest.mark.parametrize(
    ("params", "expected"),
    [({}, ("dns_api_proxied", "warn")), ({"proxy_api": True}, ("dns_pointed", "ok"))],
)
def test_a_proxied_api_host(user, client_row, server, params, expected):
    setup = zone(client_row, params=params)
    write_all(setup)
    DomainRecord.objects.filter(setup=setup, name=dns.fqdn("api", DOMAIN)).update(proxied=True)  # guard: unscoped-ok: t
    assert answer(user, client_row) == expected


def test_a_reader_of_own_clients_only_is_told_nothing(clock, client_row, server):
    write_all(zone(client_row))
    own = sign_in(clock, "own@example.test", {**ONBOARDER, "clients.view": "own"}).user
    assert answer(own, client_row) == ("hidden", "off")
