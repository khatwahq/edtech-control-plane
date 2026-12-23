"""The wizard's checks and the Prepare GET reach nothing outside the panel, and give an Owner no stored value."""

import inspect
import json
import socket

import pytest
from django.utils import timezone

from cloudflare import dns
from cloudflare.api import Cloudflare
from cloudflare.models import DomainRecord, DomainSetup
from deployments import provisioning, services
from deployments.models import DeployJob, Deployment
from monitoring.models import ProviderInstance, ProviderSync
from onboarding.models import Onboarding
from releases import github
from remote import transport
from tests.onboarding.conftest import start

from .test_first_gated import fresh, gated  # noqa: F401  (fixtures)
from .test_prepare import FROM, boss, url, world  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def refuse(*args, **kwargs):
    raise AssertionError("an outside call")


def forbid_outside_calls(monkeypatch):
    for name, value in inspect.getmembers(transport, inspect.isfunction):
        if value.__module__ == transport.__name__:
            monkeypatch.setattr(transport, name, refuse)
    monkeypatch.setattr(github, "fetch_file", refuse)
    monkeypatch.setattr(Cloudflare, "__init__", refuse)
    monkeypatch.setattr(provisioning, "_send", refuse)
    monkeypatch.setattr(services, "_send", refuse)
    monkeypatch.setattr("celery.app.base.Celery.send_task", refuse)
    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refuse)


def test_no_outside_call_and_no_value(boss, world, monkeypatch, settings):  # noqa: F811
    settings.CLOUDFLARE_PANEL_ADDRESSES = ["93.184.216.99"]
    now = timezone.now()
    ProviderSync.objects.create(pk=1, outcome="ok", succeeded_at=now)
    ProviderInstance.objects.create(
        instance_id=987654, name="vmi-secretname", status="running", ipv4=world.server.address, fetched_at=now
    )
    draft = start(boss, world.client)  # before the patches: only the reads are on trial

    zone_id = "c" * 32
    setup = DomainSetup.objects.create(  # guard: unscoped-ok: test
        client=world.client, domain=world.client.domain, zone_id=zone_id, zone_status="active", zone_checked_at=now
    )
    for name in dns.NAMES:
        DomainRecord.objects.create(  # guard: unscoped-ok: test
            setup=setup, record_id=f"r-{name}", name=dns.fqdn(name, setup.domain), type="A",
            content=world.server.address,
        )  # fmt: skip
    forbid_outside_calls(monkeypatch)

    answers = [
        boss.client.get(f"/api/onboarding/{draft['id']}/checks/"),
        boss.client.get("/api/onboarding/panel-checks/"),
        boss.get(url(world)),
    ]
    assert [response.status_code for response in answers] == [200, 200, 200]
    # the two checks answer codes only; the Prepare GET shows an Owner the server's own facts, as before
    checks = "".join(json.dumps(response.json()) for response in answers[:2])
    server = world.server
    hidden = (FROM, server.address, server.label, world.release.tag, "vmi-secretname", "987654", zone_id)
    for value in (*hidden, world.client.domain, "example.com"):
        assert value not in checks
    domain_step = next(item for item in answers[0].json()["results"] if item["step"] == "domain")
    assert domain_step["code"] == "dns_pointed"  # the zone's path ran under the patches


def test_a_deployable_server_is_judged_with_no_outside_call(boss, fresh, monkeypatch):  # noqa: F811
    # the fixture's client is internal, which the wizard's start refuses: the row is made directly
    draft = {"id": str(Onboarding.objects.create(client=fresh.client, created_by=boss.user).pk)}
    forbid_outside_calls(monkeypatch)
    response = boss.client.get(f"/api/onboarding/{draft['id']}/checks/")
    assert response.status_code == 200
    found = next(item for item in response.json()["results"] if item["step"] == "deploy")
    assert (found["code"], found["status"]) == ("ready_with_features_file", "warn")
    assert not Deployment.objects.exists() and not DeployJob.objects.exists()  # guard: unscoped-ok: test
    body = json.dumps(response.json())
    assert fresh.release.tag not in body and fresh.server.address not in body
