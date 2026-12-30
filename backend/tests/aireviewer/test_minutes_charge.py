"""An approved request for extra minutes becomes one charge on the client's next invoice (decision 57): at the price the
client saw, once however often it is approved, and a charge that failed is visible and can be added."""

from __future__ import annotations

import pytest
from django.utils import timezone

from aireviewer import clients_tab
from finance import charges
from finance import services as finance
from finance.models import Contract, ContractVersion, ServiceCharge, ServiceChargeReversal
from tests.aireviewer.conftest import API, NOW, make_client

pytestmark = pytest.mark.django_db
PRICED = {"pack_id": "p1", "price_minor": 15_000, "currency": "USD", "ms": 5_000 * 60_000}


@pytest.fixture
def linked(fake, operator, clock):
    client = make_client()
    tenant = fake.add_tenant(client.slug)
    operator.step_up(clock, "aireviewer.tenant")
    assert operator.send("post", f"{API}clients/{client.pk}/", {}).status_code == 201
    _contract(client, operator.user)
    return client, tenant


def _contract(client, user) -> None:
    contract = Contract.objects.create(client=client, number="C-1", created_by=user)
    ContractVersion.objects.create(
        contract=contract,
        version=1,
        starts_on=timezone.localdate().replace(day=1),
        plan="Sample",
        base_fee_minor=100,
        currency="XXX",
        billing_period="month",
        created_by=user,
    )


def _approve(operator, asked):
    return operator.send("post", f"{API}extra-requests/{asked['id']}/approve/")


def _held() -> list[ServiceCharge]:
    # guard: unscoped-ok: the test reads every charge
    return list(ServiceCharge.objects.all())


def _listed(operator, asked) -> str | None:
    rows = operator.get(f"{API}extra-requests/").json()["results"]
    return next(row["invoice_item"] for row in rows if row["id"] == asked["id"])


def test_an_approval_is_one_charge_at_the_price_the_client_saw(fake, operator, clock, linked):
    client, tenant = linked
    asked = fake.add_request(tenant, **PRICED)
    assert _listed(operator, asked) is None
    operator.step_up(clock, "aireviewer.extra")
    assert _approve(operator, asked).json()["invoice_item"] == "added"
    again = _approve(operator, asked).json()  # no step-up: nothing is left to do
    assert (again["already_decided"], again["invoice_item"]) == (True, "added")
    (charge,) = _held()
    assert (charge.client_id, charge.service, charge.kind, charge.quantity) == (
        client.pk,
        "khatwa_ai",
        "extra_minutes",
        5_000,
    )
    assert (charge.amount_minor, charge.currency, charge.source_ref) == (15_000, "USD", asked["id"])
    assert _listed(operator, asked) == "added"


@pytest.mark.parametrize("fields", [{}, {**PRICED, "price_minor": 0}])
def test_a_request_without_a_price_charges_nothing(fake, operator, clock, linked, fields):
    asked = fake.add_request(linked[1], **fields)
    operator.step_up(clock, "aireviewer.extra")
    assert _approve(operator, asked).json()["invoice_item"] == "no_price"
    assert _held() == [] and _listed(operator, asked) == "no_price"


def test_a_rejection_charges_nothing(fake, operator, clock, linked):
    asked = fake.add_request(linked[1], **PRICED)
    operator.step_up(clock, "aireviewer.extra")
    answer = operator.send("post", f"{API}extra-requests/{asked['id']}/reject/")
    assert (answer.json()["invoice_item"], _held(), _listed(operator, asked)) == (None, [], None)


def test_a_refused_approval_on_the_service_charges_nothing(fake, operator, clock, linked):
    asked = fake.add_request(linked[1], **PRICED)
    fake.fail[("POST", f"/admin/extra-requests/{asked['id']}/approve")] = (409, b"{}")
    operator.step_up(clock, "aireviewer.extra")
    assert _approve(operator, asked).status_code == 409
    assert _held() == []


def test_a_charge_that_failed_shows_as_missing_and_a_repeat_adds_it_with_a_new_step_up(
    fake, operator, clock, linked, monkeypatch
):
    asked = fake.add_request(linked[1], **PRICED)
    operator.step_up(clock, "aireviewer.extra")
    with monkeypatch.context() as broken:

        def fail(*args, **kwargs):
            raise RuntimeError("made up")

        broken.setattr(finance, "record_charge", fail)
        answer = _approve(operator, asked)
    assert (answer.status_code, answer.json()["invoice_item"]) == (200, "failed")  # the minutes are given
    assert _listed(operator, asked) == "missing" and _held() == []
    assert _approve(operator, asked).json()["code"] == "step_up_required"
    assert _held() == []
    operator.step_up(clock, "aireviewer.extra")
    assert _approve(operator, asked).json()["invoice_item"] == "added"
    assert len(_held()) == 1 and _listed(operator, asked) == "added"


def test_only_the_fixed_source_name_is_used():
    assert charges.SOURCE.fullmatch(clients_tab.CHARGE_SOURCE)


def test_without_a_contract_the_price_is_kept_and_not_promised_on_an_invoice(fake, operator, clock):
    client = make_client()
    tenant = fake.add_tenant(client.slug)
    operator.step_up(clock, "aireviewer.tenant")
    assert operator.send("post", f"{API}clients/{client.pk}/", {}).status_code == 201
    asked = fake.add_request(tenant, **PRICED)
    operator.step_up(clock, "aireviewer.extra")
    assert _approve(operator, asked).json()["invoice_item"] == "waiting_contract"
    assert len(_held()) == 1 and _listed(operator, asked) == "waiting_contract"
    _contract(client, operator.user)
    assert _listed(operator, asked) == "added"


def test_a_reversed_charge_says_so_and_a_repeat_does_not_charge_again(fake, operator, clock, linked):
    asked = fake.add_request(linked[1], **PRICED)
    operator.step_up(clock, "aireviewer.extra")
    assert _approve(operator, asked).json()["invoice_item"] == "added"
    ServiceChargeReversal.objects.create(charge=_held()[0], reason="Made up", reversed_by=operator.user)
    assert _listed(operator, asked) == "reversed"
    assert _approve(operator, asked).json()["invoice_item"] == "reversed"
    assert len(_held()) == 1


def test_a_price_without_a_currency_is_refused_before_the_minutes_are_given(fake, operator, clock, linked):
    asked = fake.add_request(linked[1], **{**PRICED, "currency": None})
    fake.calls.clear()
    operator.step_up(clock, "aireviewer.extra")
    answer = _approve(operator, asked)
    assert (answer.status_code, answer.json()["code"]) == (409, "price_unclear")
    assert fake.writes() == [] and _held() == []
    # one approved elsewhere: never charged in a guessed currency, and it says that the charge is not there
    decided = fake.add_request(linked[1], **{**PRICED, "currency": None, "status": "approved", "decided_at": NOW})
    operator.step_up(clock, "aireviewer.extra")
    assert _approve(operator, decided).status_code == 400
    assert _held() == [] and _listed(operator, decided) == "missing"


@pytest.mark.parametrize(("ms", "minutes"), [(30_000, 1), (60_000, 1), (60_001, 2)])
def test_a_part_of_a_minute_is_rounded_up(fake, operator, clock, linked, ms, minutes):
    asked = fake.add_request(linked[1], **{**PRICED, "ms": ms})
    operator.step_up(clock, "aireviewer.extra")
    assert _approve(operator, asked).json()["invoice_item"] == "added"
    assert _held()[0].quantity == minutes
