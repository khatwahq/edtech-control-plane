"""What the management screen stands on: the append-only records and the strict reading of the service's reports."""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from django.db import DatabaseError, connection, transaction

from aireviewer import client as service
from aireviewer.models import AiPlan, AiProviderBudget, AiSettings, AppendOnlyError
from tests.aireviewer.conftest import API, make_client

pytestmark = pytest.mark.django_db


def _kind(raised) -> str:
    return raised.value.code


def _records(user, client):
    return [
        AiPlan.objects.create(
            client=client,
            version=1,
            kind="standard",
            price_micro=400_000_000,
            pool_ms=1_200_000_000,
            starts_on=date(2026, 1, 1),
            created_by=user,
        ),
        AiSettings.objects.create(version=1, break_even_ms=900_000_000, starts_on=date(2026, 1, 1), created_by=user),
        AiProviderBudget.objects.create(provider="anthropic", version=1, budget_micro=60_000_000, created_by=user),
    ]


def test_a_record_is_never_changed_or_deleted(owner):
    for row in _records(owner.user, make_client()):
        model = type(row)
        with pytest.raises(AppendOnlyError):
            row.save()
        with pytest.raises(AppendOnlyError):
            row.delete()
        # guard: unscoped-ok: the test tries what must be refused
        for change in (lambda m=model: m.objects.all().delete(), lambda m=model: m.objects.all().update(version=9)):
            with pytest.raises(AppendOnlyError):
                change()
        table = model._meta.db_table
        for statement in ("UPDATE {} SET version = 9", "DELETE FROM {}", "TRUNCATE {}"):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement.format(table))


def test_the_reports_are_read_into_whole_numbers(fake):
    tenant = fake.add_tenant("bluebird")
    fake.add_usage(tenant, extra_ms=60_000, grant_ms=30_000)
    fake.add_cost(tenant, speech=161, anthropic=10, deepseek=4)
    (cycle,) = service.usage_report(date(2026, 2, 1), date(2026, 3, 2))
    assert cycle.limit_ms == tenant["pool_ms"] + 90_000
    (cost,) = service.cost_report(None, date(2026, 3, 2))
    assert (cost.speech_micro_usd, cost.feedback, cost.cost_micro_usd) == (161, {"anthropic": 10, "deepseek": 4}, 175)
    assert fake.queries == [
        ("usage", {"from": "2026-02-01", "to": "2026-03-02"}),
        ("costs", {"to": "2026-03-02", "tz": "Africa/Cairo"}),
    ]


@pytest.mark.parametrize("change", [{"cost_micro_usd": 9}, {"speech_micro_usd": 1.0}, {"feedback": None}])
def test_a_cost_row_that_does_not_add_up_or_is_not_whole_is_refused(fake, change):
    fake.add_cost(fake.add_tenant("bluebird"), speech=161, **change)
    with pytest.raises(service.ServiceError) as raised:
        service.cost_report(None, date(2026, 3, 2))
    assert _kind(raised) == service.BAD_RESPONSE


def _provider(**fields):
    return {
        "id": "anthropic",
        "configured": True,
        "key_last4": "3f9a",
        "role": "primary",
        "region": None,
        "model": "sample-model",
        "prosody": None,
        "last_ok_at": "2026-03-02T10:00:00Z",
        "last_error_at": None,
        "last_error_code": None,
        **fields,
    }


def test_the_providers_are_read_and_more_than_four_characters_of_a_key_are_refused(fake):
    fake.providers = [_provider()]
    (row,) = service.list_providers()
    assert (row.id, row.key_last4, row.configured) == ("anthropic", "3f9a", True)
    fake.providers = [_provider(role="off")]
    assert service.list_providers()[0].role == "off"
    fake.providers = [_provider(key_last4="longer-than-four")]
    with pytest.raises(service.ServiceError) as raised:
        service.list_providers()
    assert _kind(raised) == service.BAD_RESPONSE
    assert "longer" not in str(raised.value)


def test_an_older_service_answers_not_found(fake):
    for call in (lambda: service.cost_report(None, date(2026, 3, 2)), service.list_providers):
        with pytest.raises(service.ServiceError) as raised:
            call()
        assert _kind(raised) == service.NOT_FOUND


def test_packs_are_replaced_as_a_list_at_the_version_read(fake):
    tenant = uuid.UUID(fake.add_tenant("bluebird")["id"])
    assert service.get_packs(tenant).version == 0
    packs = [{"id": "p1", "minutes": 1000, "price_minor": 3000}]
    assert service.put_packs(tenant, {"version": 0, "currency": "USD", "packs": packs}).packs[0].price_minor == 3000
    with pytest.raises(service.ServiceError) as raised:
        service.put_packs(tenant, {"version": 0, "currency": "USD", "packs": []})
    assert _kind(raised) == service.CONFLICT


def test_an_approval_names_the_person_and_the_cycle_it_was_read_in(fake, owner, clock):
    client = make_client()
    tenant = fake.add_tenant(client.slug)
    owner.step_up(clock, "aireviewer.tenant")
    assert owner.send("post", f"{API}clients/{client.pk}/", {}).status_code == 201
    asked = fake.add_request(tenant, pack_id="p1", price_minor=3000, currency="USD")
    owner.step_up(clock, "aireviewer.extra")
    assert owner.send("post", f"{API}extra-requests/{asked['id']}/approve/", {}).status_code == 200
    assert fake.writes()[-1][2] == {"decided_by": str(owner.user.pk), "expected_cycle_start": "2026-03-01"}


def test_an_approval_whose_cycle_moved_says_so(fake, owner, clock):
    client = make_client()
    tenant = fake.add_tenant(client.slug)
    owner.step_up(clock, "aireviewer.tenant")
    assert owner.send("post", f"{API}clients/{client.pk}/", {}).status_code == 201
    asked = fake.add_request(tenant)
    fake.fail[("POST", f"/admin/extra-requests/{asked['id']}/approve")] = (409, b"{}")
    owner.step_up(clock, "aireviewer.extra")
    answer = owner.send("post", f"{API}extra-requests/{asked['id']}/approve/", {})
    assert (answer.status_code, answer.json()["code"]) == (409, "cycle_moved")
