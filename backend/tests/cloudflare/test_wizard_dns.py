"""The wizard's domain step: the stored zone, DNS plan and records; no call to Cloudflare."""

from datetime import timedelta

import pytest
from django.utils import timezone

from cloudflare import dns, wizard_check
from cloudflare.models import DomainSetup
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


def record(content=ADDRESS, kind="A", proxied=False):
    return {"type": kind, "content": content, "proxied": proxied}


def right():
    """The four names as they should be."""
    return {name: [record(DOMAIN, "CNAME") if name == "www" else record()] for name in dns.NAMES}


def zone(client, observed=None, **fields):
    now = timezone.now()
    values = {"zone_id": "z" * 32, "zone_status": "active", "zone_checked_at": now, "records_checked_at": now}
    values |= {"observed": right() if observed is None else observed, **fields}
    return DomainSetup.objects.create(client=client, domain=DOMAIN, **values)  # guard: unscoped-ok: test


def answer(user, client):
    return wizard_check.check(user, client.pk)


def test_no_domain(user):
    assert answer(user, make_client(slug="bare-co")) == ("domain_missing", "blocked")


def test_a_domain_the_panel_has_no_zone_for(user, client_row, server):
    assert answer(user, client_row) == ("dns_external", "warn")
    zone(client_row, zone_id="", zone_status="")
    assert answer(user, client_row) == ("dns_external", "warn")


def test_all_four_names_at_the_server(user, client_row, server):
    zone(client_row)
    assert answer(user, client_row) == ("dns_pointed", "ok")


@pytest.mark.parametrize(
    "api",
    [[], [record("93.184.216.35")], [record(), record("2001:4860:4860::8888", "AAAA")]],
)
def test_a_name_that_is_missing_or_only_partly_at_the_server(user, client_row, server, api):
    zone(client_row, {**right(), "api": api})
    assert answer(user, client_row) == ("dns_records_incomplete", "blocked")


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"zone_status": "pending"}, ("zone_not_active", "warn")),
        ({"action_state": "queued"}, ("dns_step_running", "warn")),
        ({"action_state": "failed"}, ("dns_step_failed", "warn")),
        ({"records_checked_at": None}, ("dns_snapshot_stale", "warn")),
        ({"records_checked_at": timezone.now() - timedelta(hours=25)}, ("dns_snapshot_stale", "warn")),
    ],
)
def test_the_zone_s_state(user, client_row, server, fields, expected):
    zone(client_row, **fields)
    assert answer(user, client_row) == expected


def test_before_the_server_is_provisioned(user, client_row, server):
    planned = Server.objects.filter(pk=server.pk)  # guard: unscoped-ok: test
    planned.update(status="planned", ssh_host_key_fingerprint="")
    zone(client_row, {})
    assert answer(user, client_row) == ("dns_waiting_for_server", "warn")
    planned.update(ssh_host_key_fingerprint="SHA256:" + "A" * 43)  # confirmed: the records can be written now
    assert answer(user, client_row) == ("dns_records_incomplete", "blocked")


def test_the_zone_needs_a_domain_reader(clock, client_row, server):
    zone(client_row)
    plain = sign_in(clock, "plain@example.test", ONBOARDER).user
    assert answer(plain, client_row) == ("hidden", "off")


@pytest.mark.parametrize("target", ["93.184.216.50", "93.184.216.99"])
def test_a_record_at_another_client_s_server_or_the_panel(user, client_row, server, settings, target):
    settings.CLOUDFLARE_PANEL_ADDRESSES = ["93.184.216.99"]
    make_server(label="theirs", address="93.184.216.50", client=make_client(slug="other-co"))
    zone(client_row, {**right(), "api": [record(target)]})
    assert answer(user, client_row) == ("dns_points_to_other_server", "blocked")


@pytest.mark.parametrize(
    ("params", "expected"),
    [({}, ("dns_api_proxied", "warn")), ({"proxy_api": True}, ("dns_pointed", "ok"))],
)
def test_a_proxied_api_host(user, client_row, server, params, expected):
    zone(client_row, {**right(), "api": [record(proxied=True)]}, params=params)
    assert answer(user, client_row) == expected


def test_a_reader_of_own_clients_only_is_told_nothing(clock, client_row, server):
    zone(client_row)
    own = sign_in(clock, "own@example.test", {**ONBOARDER, "clients.view": "own"}).user
    assert answer(own, client_row) == ("hidden", "off")
