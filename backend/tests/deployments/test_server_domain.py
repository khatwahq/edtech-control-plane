"""A client's second server with a domain of its own: Prepare gives it its own addresses only, and the client's web
apps, which are built for the client's domain, are never deployed to it. SSH and GitHub are faked."""

from __future__ import annotations

import pytest
from django.utils import timezone

from deployments import deploy_check, prechecks, prepare_check, provisioning
from deployments.models import ServerPrepare
from fleet.models import Server
from remote import actions
from remote import services as remote
from tests.fleet.conftest import make_server
from tests.remote.conftest import add_key

from .conftest import ask as ask_deploy
from .conftest import deployer  # noqa: F401  (a fixture)
from .conftest import world as deploy_world  # noqa: F401  (a fixture)
from .test_prepare import ADDRESS, SLUG, ask, boss, current, fetched, scan, start, to_confirmed, to_running, url, world  # noqa: F401
from .test_prepare_app import CONTACT, FEATURES_PUBLIC, REGISTRY, apps, members, run  # noqa: F401  (apps: a fixture)

pytestmark = pytest.mark.django_db
P = ServerPrepare.State
LIVE, TEST = "client-p.example.com", "test.client-p.example.com"


def set_domain(server, domain) -> None:
    Server.objects.filter(pk=server.pk).update(domain=domain)  # guard: unscoped-ok: test


def sent(fake) -> str:
    """Every byte that went to the server: the commands and what was on their stdin."""
    files = b"\n".join(body for call in fake.calls if call["stdin"] for body in members(call).values())
    return "\n".join(call["command"] for call in fake.calls) + files.decode()


@pytest.fixture
def second(apps):  # noqa: F811
    """``apps.server`` is the client's second server: another one is in service on the client's domain."""
    make_server(label="first-one", status="ready", client=apps.client, address="203.0.113.77")
    return apps


# --- one server: byte for byte as before -----------------------------------------------------------------------------


def test_the_only_server_of_a_client_gets_exactly_the_commands_it_got_before(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    to_running(boss, clock, apps, scan, fetched)
    assert run(fake, apps).state == P.OK
    env, sites = fake.calls[3], fake.calls[4]
    assert env["command"] == actions.prepare_env_command(SLUG, LIVE, FEATURES_PUBLIC, REGISTRY)
    assert sites["command"] == actions.prepare_sites_command(SLUG, LIVE, CONTACT, ADDRESS)
    assert f" --domain {LIVE} " in env["command"] and f" --domain {LIVE} " in sites["command"]
    assert TEST not in sent(fake)


# --- a second server -------------------------------------------------------------------------------------------------


def test_a_second_server_without_a_domain_is_refused_before_anything_runs(boss, clock, second, scan, fake):  # noqa: F811
    assert "second_server" in boss.get(url(second)).json()["blockers"]
    response = ask(boss, clock, second)
    assert (response.status_code, response.json()["code"]) == (409, "second_server")
    assert fake.calls == [] and scan.calls == 0


def test_with_its_own_domain_it_gets_its_own_addresses_only(boss, clock, second, scan, fetched, fake):  # noqa: F811
    set_domain(second.server, TEST)
    assert boss.get(url(second)).json()["blockers"] == []
    to_running(boss, clock, second, scan, fetched)
    assert run(fake, second).state == P.OK
    assert fake.calls[3]["command"] == actions.prepare_env_command(SLUG, TEST, FEATURES_PUBLIC, REGISTRY)
    assert fake.calls[4]["command"] == actions.prepare_sites_command(SLUG, TEST, CONTACT, ADDRESS)
    assert LIVE not in sent(fake).replace(TEST, "")
    assert {call["address"] for call in fake.calls} == {ADDRESS}


def test_the_live_server_keeps_the_clients_domain_beside_it(boss, clock, apps, scan, fetched, fake):  # noqa: F811
    make_server(label="test-one", status="provisioned", client=apps.client, domain=TEST)
    to_running(boss, clock, apps, scan, fetched)
    assert run(fake, apps).state == P.OK
    assert f" --domain {LIVE} " in fake.calls[3]["command"] and TEST not in sent(fake)


def test_a_domain_lost_before_the_run_is_refused_again(boss, clock, second, scan, fake):  # noqa: F811
    set_domain(second.server, TEST)
    to_confirmed(boss, clock, second, scan)
    set_domain(second.server, "")
    response = start(boss, clock, second)
    assert (response.status_code, response.json()["code"]) == (409, "second_server") and fake.calls == []


@pytest.mark.parametrize("step", ["env", "sites"])
def test_the_ssh_worker_never_sends_the_live_addresses_to_a_second_server(boss, clock, apps, scan, fetched, fake,  # noqa: F811
                                                                          monkeypatch, step):  # fmt: skip
    """Another server took the client's domain after the start: the last check is just before the connection."""
    to_running(boss, clock, apps, scan, fetched)
    before = {"env": actions.prepare_app_command, "sites": actions.prepare_env_command}[step]

    def then_another(*args):
        make_server(label="first-one", status="ready", client=apps.client)
        return before(*args)

    monkeypatch.setattr(actions, before.__name__, then_another)
    row = run(fake, apps)
    assert row.state == P.FAILED and row.failure_code in ("second_server",)
    assert "second_server" in provisioning.FAILURE_CODES
    assert len(fake.calls) == {"env": 3, "sites": 4}[step]


def test_the_bootstrap_carries_the_servers_own_domain_or_nothing(second, fake):
    Server.objects.filter(pk=second.server.pk).update(  # guard: unscoped-ok: test
        status="provisioned", ssh_host_key_fingerprint="SHA256:" + "A" * 43
    )
    with pytest.raises(remote.RemoteRefused, match="second_server"):
        remote.bootstrap(second.server.pk, actions.BootstrapMode.RUN)
    assert fake.calls == []
    set_domain(second.server, TEST)
    remote.bootstrap(second.server.pk, actions.BootstrapMode.RUN)
    assert fake.calls[-1]["command"].endswith(f" {SLUG} {TEST}")


# --- no change while a prepare or a deployment is under way ----------------------------------------------------------


def change(actor, clock, server, domain):
    actor.step_up(clock, "servers.set_host_key")
    version = Server.objects.get(pk=server.pk).version  # guard: unscoped-ok: test
    return actor.send("post", f"/api/servers/{server.pk}/host-key/", {"version": version, "domain": domain})


def test_the_domain_may_not_change_during_a_prepare(boss, clock, second, scan):  # noqa: F811
    set_domain(second.server, TEST)
    assert ask(boss, clock, second).status_code == 202
    response = change(boss, clock, second.server, "other.example.net")
    assert (response.status_code, response.json()["code"]) == (409, "prepare_in_progress")
    assert boss.send("post", url(second, str(current(second).pk), "cancel")).status_code == 200
    assert change(boss, clock, second.server, "other.example.net").status_code == 200


def test_the_domain_may_not_change_during_a_deployment(clock, boss, deployer, deploy_world):  # noqa: F811
    beside = make_server(label="beside", status="ready", client=deploy_world.client)
    assert ask_deploy(deployer, clock, deploy_world).status_code == 202
    response = change(boss, clock, deploy_world.server, "test.client-a.example.com")
    assert (response.status_code, response.json()["code"]) == (409, "server_busy")
    assert change(boss, clock, beside, "test.client-a.example.com").status_code == 200


# --- the client's web apps ------------------------------------------------------------------------------------------


def test_a_server_with_its_own_domain_is_not_deployed_to(clock, deployer, deploy_world):  # noqa: F811
    """The platform's web images hold the address of the client's live API: on another domain they would call it."""
    server = make_server(
        label="beside", status="provisioned", client=deploy_world.client, address="8.8.4.4",
        ssh_host_key_fingerprint="SHA256:" + "A" * 43, domain="test.client-a.example.com",
    )  # fmt: skip
    add_key(server)
    response = ask_deploy(deployer, clock, deploy_world, servers=[server])
    assert (response.status_code, response.json()["code"]) == (409, "server_own_domain")
    prechecks.check_channel(deploy_world.client, server)  # what carries no address is not refused
    assert ask_deploy(deployer, clock, deploy_world).status_code == 202


def test_the_wizard_looks_at_the_clients_live_server_only(boss, apps):  # noqa: F811
    Server.objects.filter(pk=apps.server.pk).update(  # guard: unscoped-ok: test
        status="ready", domain=TEST, installed_recorded_at=timezone.now(), installed_release=apps.release
    )
    assert prepare_check.check(boss.user, apps.client.pk) == ("server_missing", "blocked")
    assert deploy_check.check(boss.user, apps.client.pk) == ("server_missing", "blocked")
