"""The wizard's checks and the Prepare GET reach nothing outside the panel, and give an Owner no stored value."""

import inspect
import json
import socket

import pytest
from django.utils import timezone

from deployments import provisioning
from monitoring.models import ProviderInstance, ProviderSync
from releases import github
from remote import transport
from tests.onboarding.conftest import start

from .test_prepare import FROM, boss, url, world  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def refuse(*args, **kwargs):
    raise AssertionError("an outside call")


def test_no_outside_call_and_no_value(boss, world, monkeypatch, settings):  # noqa: F811
    settings.CLOUDFLARE_PANEL_ADDRESSES = ["93.184.216.99"]
    now = timezone.now()
    ProviderSync.objects.create(pk=1, outcome="ok", succeeded_at=now)
    ProviderInstance.objects.create(
        instance_id=987654, name="vmi-secretname", status="running", ipv4=world.server.address, fetched_at=now
    )
    draft = start(boss, world.client)  # before the patches: only the reads are on trial

    for name, value in inspect.getmembers(transport, inspect.isfunction):
        if value.__module__ == transport.__name__:
            monkeypatch.setattr(transport, name, refuse)
    monkeypatch.setattr(github, "fetch_file", refuse)
    monkeypatch.setattr(provisioning, "_send", refuse)
    monkeypatch.setattr("celery.app.base.Celery.send_task", refuse)
    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refuse)

    answers = [
        boss.client.get(f"/api/onboarding/{draft['id']}/checks/"),
        boss.client.get("/api/onboarding/panel-checks/"),
        boss.get(url(world)),
    ]
    assert [response.status_code for response in answers] == [200, 200, 200]
    # the two checks answer codes only; the Prepare GET shows an Owner the server's own facts, as before
    checks = "".join(json.dumps(response.json()) for response in answers[:2])
    server = world.server
    for value in (FROM, server.address, server.label, world.release.tag, "vmi-secretname", "987654", "example.com"):
        assert value not in checks
