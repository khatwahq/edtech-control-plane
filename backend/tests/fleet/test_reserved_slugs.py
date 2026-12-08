"""A client's slug is its account in the image registry (decision 34; SECURITY_AND_PERMISSIONS.md §4.3): the registry's
service accounts (``mirror`` first) are refused as a client slug, and adding, archiving or restoring a client asks the
ssh-worker to rewrite the registry's access rules (remote.tasks.registry_sync, sent by name at commit)."""

from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError

from fleet import services
from fleet.models import Client
from fleet.validators import RESERVED_SLUGS, validate_client_slug
from tests.fleet.conftest import make_client


@pytest.mark.parametrize("slug", sorted(RESERVED_SLUGS))
def test_the_validator_refuses_every_reserved_name(slug):
    with pytest.raises(DjangoValidationError) as refused:
        validate_client_slug(slug)
    assert refused.value.code in ("reserved_slug",)


@pytest.mark.parametrize("slug", ["client-a", "mirror-1", "my-mirror", "registry-two"])
def test_the_validator_accepts_other_names(slug):
    validate_client_slug(slug)


def test_the_validator_still_checks_the_form():
    with pytest.raises(DjangoValidationError):
        validate_client_slug("Mirror")


def test_mirror_is_in_the_reserved_names():
    assert "mirror" in RESERVED_SLUGS


@pytest.mark.django_db
@pytest.mark.parametrize("slug", ["mirror", "admin", "anonymous"])
def test_the_api_refuses_a_reserved_slug_at_creation(manager, slug):
    response = manager.send("post", "/api/clients/", {"name": "Service Name", "slug": slug})
    assert response.status_code == 400 and "slug" in response.json()["fields"]
    assert not Client.objects.filter(slug=slug).exists()  # guard: unscoped-ok: test


@pytest.mark.django_db
def test_the_service_refuses_a_reserved_slug_for_any_caller(manager):
    with pytest.raises(ValidationError) as refused:
        services.create_client(None, data={"name": "Service Name", "slug": "mirror"})
    assert "reserved" in str(refused.value.detail["slug"][0])
    assert not Client.objects.filter(slug="mirror").exists()  # guard: unscoped-ok: test


@pytest.mark.django_db
def test_a_server_label_may_still_be_any_slug(manager):
    response = manager.send("post", "/api/servers/", {"label": "mirror"})
    assert response.status_code == 201, response.content


@pytest.fixture
def sent(monkeypatch):
    from celery import current_app

    calls = []
    task = current_app.tasks[services.REGISTRY_SYNC_TASK]
    monkeypatch.setattr(task, "delay", lambda *a, **k: calls.append((a, k)))
    return calls


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_adding_archiving_and_restoring_a_client_asks_for_a_registry_sync(manager, sent):
    created = manager.send("post", "/api/clients/", {"name": "Client A", "slug": "client-a"})
    assert created.status_code == 201 and sent == [((), {})]  # no argument: the task reads the clients itself
    client = Client.objects.get(slug="client-a")  # guard: unscoped-ok: test
    assert manager.send("post", f"/api/clients/{client.pk}/archive/", {"version": 1}).status_code == 200
    assert len(sent) == 2
    assert manager.send("post", f"/api/clients/{client.pk}/restore/", {"version": 2}).status_code == 200
    assert len(sent) == 3
    assert manager.send("patch", f"/api/clients/{client.pk}/", {"version": 3, "notes": "x"}).status_code == 200
    assert len(sent) == 3  # an edit changes nothing the registry uses


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_refused_creation_sends_nothing(manager, sent):
    make_client(slug="client-a")
    assert manager.send("post", "/api/clients/", {"name": "Dup", "slug": "client-a"}).status_code == 409
    assert sent == []


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_broker_failure_never_fails_the_change(manager, monkeypatch):
    from celery import current_app

    def down(*_a, **_k):
        raise ConnectionError("broker down")

    monkeypatch.setattr(current_app.tasks[services.REGISTRY_SYNC_TASK], "delay", down)
    assert manager.send("post", "/api/clients/", {"name": "Client A", "slug": "client-a"}).status_code == 201
