"""The wizard's server setup step: the address and the instance in the provider snapshot."""

import pytest
from django.utils import timezone

from fleet.models import Server
from monitoring import server_identity
from monitoring.models import ProviderInstance, ProviderSync
from tests.fleet.conftest import make_client, make_server
from tests.onboarding.conftest import ONBOARDER, start
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db

ADDRESS = "93.184.216.34"
WITH_PROVIDER = {**ONBOARDER, "servers.provider": "all"}


@pytest.fixture(autouse=True)
def panel(settings):
    settings.CLOUDFLARE_PANEL_ADDRESSES = ["93.184.216.99"]
    settings.REMOTE_ALLOW_PRIVATE_ADDRESSES = False


@pytest.fixture
def user(clock):
    return sign_in(clock, "onboarder@example.test", WITH_PROVIDER).user


@pytest.fixture
def server(db):
    return make_server(label="one", address=ADDRESS, client=make_client())


def read(**instance):
    ProviderSync.objects.update_or_create(pk=1, defaults={"outcome": "ok", "succeeded_at": timezone.now()})
    values = {"instance_id": 1, "status": "running", "ipv4": ADDRESS, "fetched_at": timezone.now(), **instance}
    return ProviderInstance.objects.create(**values)


def answer(user, server):
    return server_identity.check(user, server.client_id)


def test_a_server_the_provider_has(user, server):
    read()
    assert answer(user, server) == ("provider_matched", "ok")


@pytest.mark.parametrize(
    ("address", "problem"),
    [("", "address_missing"), ("10.0.0.5", "address_not_public"), ("93.184.216.99", "address_is_panel")],
)
def test_an_address_that_cannot_be_the_client_s(user, server, address, problem):
    Server.objects.filter(pk=server.pk).update(address=address)  # guard: unscoped-ok: test
    assert answer(user, server) == (problem, "blocked")


def test_an_address_on_two_servers(user, server):
    make_server(label="other", address=ADDRESS, client=make_client(slug="other-co"))
    assert answer(user, server) == ("address_duplicate", "blocked")


@pytest.mark.parametrize(
    ("instance", "expected"),
    [
        ({"ipv4": "93.184.216.35"}, ("provider_not_found", "warn")),
        ({"cancel_date": "2027-01-01"}, ("provider_cancel_scheduled", "warn")),
        ({"status": "stopped"}, ("provider_not_running", "warn")),
        ({"status": "error"}, ("provider_not_running", "warn")),
        ({"os_type": "Windows"}, ("provider_os_not_linux", "warn")),
        ({"os_type": "Linux"}, ("provider_matched", "ok")),
    ],
)
def test_the_instance(user, server, instance, expected):
    read(**instance)
    assert answer(user, server) == expected


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [("not_configured", ("provider_not_configured", "off")), ("network", ("provider_never_read", "warn"))],
)
def test_no_snapshot(user, server, outcome, expected):
    ProviderSync.objects.create(pk=1, outcome=outcome)
    assert answer(user, server) == expected


def test_the_provider_s_part_needs_its_permission(clock, server):
    read()
    plain = sign_in(clock, "plain@example.test", ONBOARDER).user
    assert answer(plain, server) == ("hidden", "off")


def test_one_good_server_is_enough_and_none_is_blocked(user, server):
    read()
    make_server(label="bare", client=server.client)
    assert answer(user, server) == ("provider_matched", "ok")
    assert server_identity.check(user, make_client(slug="bare-co").pk) == ("server_missing", "blocked")


def test_the_reference_names_one_instance_and_the_address_another(user, server):
    Server.objects.filter(pk=server.pk).update(provider_ref="1")  # guard: unscoped-ok: test
    read(ipv4="93.184.216.35")  # instance 1: named by the reference
    read(instance_id=2)  # holds the server's address
    assert answer(user, server) == ("provider_ambiguous", "warn")


def test_another_client_s_server_holds_the_same_reference(user, server):
    other = make_server(label="other", address="93.184.216.35", client=make_client(slug="other-co"))
    Server.objects.filter(pk__in=(server.pk, other.pk)).update(provider_ref="1")  # guard: unscoped-ok: test
    read(ipv4="93.184.216.36")
    assert answer(user, server) == ("provider_ambiguous", "warn")


@pytest.mark.parametrize(
    ("status", "expected"),
    [("planned", ("host_key_duplicate", "blocked")), ("decommissioned", ("provider_matched", "ok"))],
)
def test_one_host_key_on_two_servers(user, server, status, expected):
    read()
    other = make_server(label="other", address="93.184.216.35", client=make_client(slug="other-co"), status=status)
    pin = "SHA256:" + "A" * 43
    Server.objects.filter(pk__in=(server.pk, other.pk)).update(ssh_host_key_fingerprint=pin)  # guard: unscoped-ok: test
    assert answer(user, server) == expected


def test_who_is_refused_the_checks(clock):
    onboarder = sign_in(clock, "onboarder@example.test", ONBOARDER)
    url = f"/api/onboarding/{start(onboarder)['id']}/checks/"
    others = sign_in(clock, "other@example.test", {"servers.view": "all", "servers.provider": "all"})
    assert others.client.get(url).status_code == 403
    assert onboarder.client.get("/api/onboarding/00000000-0000-0000-0000-000000000000/checks/").status_code == 404
