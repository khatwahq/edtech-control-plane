"""The client finance page's Plan tab (PR F7b): ``GET /api/finance/clients/<id>/plan/``, read only. The versions of the
client's contracts, the one in force first; the commission numbers (rates, bands, tiers, minimum and cap) only with
``clients.business_metrics`` as well (design/finance.md §7.1, §9.4): without it the answer leaves them out and says
``"commission": "hidden"``. Read by a user lacking each permission in turn."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from finance.models import FinanceSettings
from finance.server_costs import cairo_today
from finance.views import COMMISSION_NUMBERS

from .conftest import PURPOSE, add_version, create, first_version, make_client, sign_in, terms

pytestmark = pytest.mark.django_db

READER = {"finance.view": "all", "clients.business_metrics": "all"}


def plan_path(client_id) -> str:
    return f"/api/finance/clients/{client_id}/plan/"


def _day(offset: int) -> str:
    return (cairo_today() + timedelta(days=offset)).isoformat()


@pytest.fixture
def planned(clock, manager):
    """A client with one contract of three versions: an old one, the one in force (no commission terms) and an
    upcoming one; and a second client with no contract."""
    client = make_client()
    contract = create(
        manager, clock, client, version=first_version(starts_on=_day(-400)), commission=terms(cap_minor=155_000)
    )
    response = add_version(manager, clock, contract, starts_on=_day(-30), plan="In force")
    assert response.status_code == 200, response.content
    contract = response.json()
    bands = terms(model="student_band", rate_bp=None, minimum_minor=None, bands=[{"from_students": 1, "rate_bp": 450}])
    response = add_version(manager, clock, contract, starts_on=_day(60), plan="Upcoming", commission_terms=bands)
    assert response.status_code == 200, response.content
    return client


def _commission_numbers(body: dict) -> set[str]:
    return {key for row in body["results"] if row["commission_terms"] for key in row["commission_terms"]} & set(
        COMMISSION_NUMBERS
    )


def test_a_reader_with_business_metrics_sees_every_version_in_force_first_with_its_terms(clock, planned):
    reader = sign_in(clock, "plan.reader@example.test", READER)
    response = reader.get(plan_path(planned.pk))
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["commission"] == "shown"
    assert [row["plan"] for row in body["results"]] == ["In force", "Upcoming", "Standard"]
    assert [row["in_force"] for row in body["results"]] == [True, False, False]
    current, upcoming, oldest = body["results"]
    assert current["payment_terms_days"] is None and current["commission_terms"] is None
    assert current["currency"] == "XXX" and current["billing_period"] == "month"
    assert current["contract"]["number"] == oldest["contract"]["number"]
    assert oldest["commission_terms"]["rate_bp"] == 777 and oldest["commission_terms"]["cap_minor"] == 155_000
    assert oldest["commission_terms"]["minimum_minor"] == 98_765
    assert upcoming["commission_terms"]["bands"] == [{"from_students": 1, "rate_bp": 450}]
    assert body["default_payment_terms_days"] == 14


def test_reading_the_plan_makes_no_settings_row(clock, planned):
    reader = sign_in(clock, "plan.reader@example.test", READER)
    assert reader.get(plan_path(planned.pk)).status_code == 200
    assert not FinanceSettings.objects.exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize(
    "perms",
    [
        {"finance.view": "all"},  # lacking clients.business_metrics
        {"finance.manage": "all"},  # the writer, lacking finance.view and clients.business_metrics
        {"finance.view": "all", "servers.costs": "all", "clients.manage": "all"},
    ],
)
def test_without_business_metrics_the_commission_numbers_are_left_out(clock, planned, perms):
    reader = sign_in(clock, "plan.hidden@example.test", perms)
    response = reader.get(plan_path(planned.pk))
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["commission"] == "hidden"
    assert _commission_numbers(body) == set()
    for key in COMMISSION_NUMBERS:
        assert f'"{key}"' not in response.content.decode()
    models = [row["commission_terms"]["model"] if row["commission_terms"] else None for row in body["results"]]
    assert models == [None, "student_band", "hybrid"]
    assert {row["base_fee_minor"] for row in body["results"]} == {123_456}  # the base fee is no sales figure (§7.1)


@pytest.mark.parametrize(
    "perms",
    [
        {"clients.business_metrics": "all"},  # lacking finance.view
        {"clients.business_metrics": "all", "clients.manage": "all", "servers.costs": "all"},
        {"finance.record_payment": "all", "clients.business_metrics": "all"},  # reads payments, not the plan
        {"finance.revenue": "all", "clients.business_metrics": "all"},
    ],
)
def test_without_a_finance_reader_permission_the_plan_is_refused(clock, planned, perms):
    reader = sign_in(clock, "plan.refused@example.test", perms)
    assert reader.get(plan_path(planned.pk)).status_code == 403


def test_signed_out_the_plan_is_refused(client, planned):
    assert client.get(plan_path(planned.pk)).status_code in (401, 403)


def test_an_unknown_client_is_404_and_a_client_without_a_contract_has_no_row(clock):
    reader = sign_in(clock, "plan.reader@example.test", READER)
    assert reader.get(plan_path(uuid.uuid4())).status_code == 404
    response = reader.get(plan_path(make_client().pk))
    assert response.status_code == 200 and response.json()["results"] == []


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_the_plan_is_read_only(clock, planned, manager, method):
    manager.step_up(clock, PURPOSE)
    response = manager.send(method, plan_path(planned.pk), {"plan": "Changed"})
    assert response.status_code == 405
