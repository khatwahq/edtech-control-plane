from __future__ import annotations

import ipaddress

import pytest
from django.utils import timezone

from cloudflare import gate, services
from fleet.models import Server
from monitoring.models import ServerHealth
from tests.fleet.conftest import make_client, make_server
from tests.rbac.conftest import clock, commit_per_request, sign_in

from .fake_cloudflare import FakeCloudflare

__all__ = ["clock", "commit_per_request"]

DOMAIN = "school.example.test"
ADDRESS = "203.0.113.10"
MANAGER = {"clients.domain.manage": "all"}


@pytest.fixture(autouse=True)
def documentation_addresses_are_public(monkeypatch):
    """Tests use documentation addresses only (the repository is public), which are not "global" to Python."""
    real = gate.address_of
    nets = [ipaddress.ip_network(n) for n in ("203.0.113.0/24", "198.51.100.0/24", "2001:db8::/32")]

    def address_of(server):
        try:
            address = ipaddress.ip_address(server.address)
        except ValueError:
            return None
        return address if any(address in n for n in nets) else real(server)

    monkeypatch.setattr(gate, "address_of", address_of)


@pytest.fixture
def cf(settings):
    settings.CLOUDFLARE_ACCOUNT_ID = "a" * 32
    settings.CLOUDFLARE_PANEL_ADDRESSES = ["198.51.100.1"]
    settings.CLOUDFLARE_MIN_RELEASE = "v2.0.0"
    return FakeCloudflare()


@pytest.fixture
def sent(monkeypatch):
    messages = []
    monkeypatch.setattr(services, "_send", messages.append)
    return messages


def report(server, version, *, at=None):
    ServerHealth.objects.update_or_create(
        server=server,
        defaults={"last_report_at": at or timezone.now(), "current": {"detail": {"release": {"version": version}}}},
    )


def make_site(address=ADDRESS, version="v2.0.0"):
    client = make_client(domain=DOMAIN)
    server = make_server(client=client, address=address, status=Server.Status.READY)
    if version:
        report(server, version)
    return client, server


class Site:
    """A signed-in manager, one client with one server, and the worker run by hand."""

    def __init__(self, actor, clock, cf, sent, client, server):
        self.actor, self.clock, self.cf, self.sent, self.client, self.server = actor, clock, cf, sent, client, server
        self.url = f"/api/clients/{client.pk}/cloudflare/"

    def state(self):
        return self.actor.get(self.url).json()

    def post(self, action, data=None, *, step_up=True):
        if step_up and action != "check":
            self.actor.step_up(self.clock, services.PURPOSE)
        return self.actor.send("post", f"{self.url}{action}/", data or {})

    def do(self, action, **data):
        """Asks for a step and runs it as the worker would; the state afterwards."""
        if action in ("records", "proxy"):
            data.setdefault("server", str(self.server.pk))
        response = self.post(action, data)
        assert response.status_code == 202, response.content
        services.run(self.sent[-1], self.cf)
        return self.state()


@pytest.fixture
def site(db, clock, cf, sent, commit_per_request):
    actor = sign_in(clock, "manager@example.test", MANAGER)
    return Site(actor, clock, cf, sent, *make_site())
