"""Prosody per client (the owner's choice per client, never a fixed rule): off unless the service says it is on, and
never shown as saved when the service does not know it."""

from __future__ import annotations

import pytest

from audit.models import AuditEvent
from tests.aireviewer.conftest import API, make_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def linked(fake, owner, clock):
    client = make_client()
    tenant = fake.add_tenant(client.slug, prosody_enabled=False)
    owner.step_up(clock, "aireviewer.tenant")
    assert owner.send("post", f"{API}clients/{client.pk}/", {}).status_code == 201
    fake.calls.clear()
    return client, tenant


def _row(owner, client) -> dict:
    return next(r for r in owner.get(f"{API}overview/").json()["clients"] if r["client"]["id"] == str(client.pk))


def test_it_is_switched_on_for_one_client_with_a_step_up_and_audited(fake, owner, clock, linked):
    client, tenant = linked
    path = f"{API}clients/{client.pk}/"
    assert _row(owner, client)["prosody_enabled"] is False
    assert owner.send("patch", path, {"prosody_enabled": True}).json()["code"] == "step_up_required"
    assert fake.writes() == [] and tenant["prosody_enabled"] is False
    owner.step_up(clock, "aireviewer.tenant")
    answer = owner.send("patch", path, {"prosody_enabled": True})
    assert (answer.status_code, answer.json()["tenant"]["prosody_enabled"]) == (200, True)
    assert fake.writes()[-1][2] == {"prosody_enabled": True, "changed_by": str(owner.user.pk)}
    assert _row(owner, client)["prosody_enabled"] is True
    # guard: unscoped-ok: the test reads the event just written
    event = AuditEvent.objects.filter(action="aireviewer.tenant_updated").order_by("-seq").first()
    assert (event.details["prosody_enabled"], event.details["previous_prosody"]) == (True, False)


def test_a_service_without_the_option_is_never_shown_as_saved(fake, owner, clock, linked):
    client, tenant = linked
    del tenant["prosody_enabled"]
    owner.step_up(clock, "aireviewer.tenant")
    answer = owner.send("patch", f"{API}clients/{client.pk}/", {"prosody_enabled": True})
    assert (answer.status_code, answer.json()["code"]) == (409, "prosody_not_supported")
    assert fake.writes() == [] and _row(owner, client)["prosody_enabled"] is None


@pytest.mark.parametrize("value", ["true", 1, None])
def test_only_a_json_boolean_is_taken(fake, owner, clock, linked, value):
    client, _ = linked
    owner.step_up(clock, "aireviewer.tenant")
    assert owner.send("patch", f"{API}clients/{client.pk}/", {"prosody_enabled": value}).status_code == 400
    assert fake.writes() == []


def test_a_reader_cannot_switch_it(fake, viewer, linked):
    client, _ = linked
    assert viewer.send("patch", f"{API}clients/{client.pk}/", {"prosody_enabled": True}).status_code == 403
    assert fake.writes() == []


def test_the_extra_cost_comes_from_the_service_and_is_not_for_a_plain_reader(fake, owner, viewer):
    fake.providers = [
        {
            "id": "azure_speech",
            "configured": True,
            "key_last4": None,
            "role": "primary",
            "region": "sample-region",
            "model": None,
            "prosody": None,
            "last_ok_at": None,
            "last_error_at": None,
            "last_error_code": None,
            "price_micro_usd_per_hour": 1_000_000,
            "prosody_extra_micro_usd_per_hour": 300_000,
            "prosody_locales": ["en-US"],
        }
    ]
    seen = owner.get(f"{API}providers/").json()["providers"][0]
    assert (seen["price_micro_per_hour"], seen["prosody_extra_micro_per_hour"]) == (1_000_000, 300_000)
    plain = viewer.get(f"{API}providers/").json()["providers"][0]
    assert (plain["price_micro_per_hour"], plain["prosody_extra_micro_per_hour"]) == (None, None)
    assert seen["prosody_locales"] == plain["prosody_locales"] == ["en-US"]


def test_an_answer_that_did_not_switch_is_not_taken_as_done(fake, owner, clock, linked, monkeypatch):
    client, tenant = linked
    original = fake.route

    def ignores_the_change(method, p, query, body):
        return (200, tenant) if method == "PATCH" else original(method, p, query, body)

    monkeypatch.setattr(fake, "route", ignores_the_change)
    owner.step_up(clock, "aireviewer.tenant")
    answer = owner.send("patch", f"{API}clients/{client.pk}/", {"prosody_enabled": True})
    assert (answer.status_code, answer.json()["code"]) == (502, "outcome_unknown")
    # guard: unscoped-ok: the test reads the event just written
    event = AuditEvent.objects.filter(action="aireviewer.tenant_updated").order_by("-seq").first()
    assert (event.outcome, event.details["phase"]) == ("refused", "failed")
