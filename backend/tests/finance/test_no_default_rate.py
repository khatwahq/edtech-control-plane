"""No default rate (design/finance.md §3.3): no rate, minimum or cap has a default in the model or the database, the
API stores what is not given as not set, and terms without a rate mean no commission line. The static guards
(tests/guards: no literal rate, no float in finance) cover every code path."""

from __future__ import annotations

from datetime import date

import pytest
from django.db import connection, models

from finance.models import (
    CommissionTerms,
    Contract,
    ContractVersion,
    commission_terms_in_force,
    version_end,
    version_in_force,
)

from .conftest import add_version, create, events, make_client, terms

pytestmark = pytest.mark.django_db

COMMISSION_NUMBERS = ("rate_bp", "tiers", "bands", "minimum_minor", "cap_minor", "per_order_minor")


def test_no_commission_number_has_a_default_in_the_model_or_the_database():
    for name in COMMISSION_NUMBERS:
        field = CommissionTerms._meta.get_field(name)
        assert not field.has_default() and field.null, name
        assert field.db_default is models.NOT_PROVIDED, name
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name, column_default FROM information_schema.columns WHERE table_name = %s",
            ["finance_commissionterms"],
        )
        defaults = dict(cursor.fetchall())
    assert {name: defaults[name] for name in COMMISSION_NUMBERS} == dict.fromkeys(COMMISSION_NUMBERS)
    assert not ContractVersion._meta.get_field("payment_terms_days").has_default()


def test_terms_given_without_a_rate_are_stored_without_one(manager, clock):
    given = {"model": "percent", "base": "paid_orders", "currency": "XXX"}
    contract = create(manager, clock, make_client(), commission=given)
    stored = contract["versions"][0]["commission_terms"]
    assert stored["rate_bp"] is None and stored["minimum_minor"] is None and stored["cap_minor"] is None
    assert stored["tiers"] is None and stored["has_rate"] is False
    assert events("finance.commission_terms_set")[-1].details["has_rate"] is False


def _version(contract_id) -> ContractVersion:
    # guard: unscoped-ok: test
    return ContractVersion.objects.select_related("contract").order_by("-version").filter(contract_id=contract_id)[0]


@pytest.mark.parametrize(
    ("commission", "line"),
    [
        (None, False),  # no terms: no commission
        ({"model": "percent", "base": "paid_orders", "currency": "XXX"}, False),
        ({"model": "hybrid", "minimum_minor": 50_000, "base": "paid_orders", "currency": "XXX"}, False),
        # flat: the minimum is the month's fee (PR F5a), so it is the number the model needs
        ({"model": "flat", "base": "paid_orders", "currency": "XXX"}, False),
        (
            {"model": "flat", "minimum_minor": 50_000, "cap_minor": 60_000, "base": "paid_orders", "currency": "XXX"},
            True,
        ),
        ({"model": "student_band", "bands": [], "base": "paid_orders", "currency": "XXX"}, False),
        ({"model": "student_band", "base": "paid_orders", "currency": "XXX"}, False),
        ({"model": "per_order", "base": "paid_orders", "currency": "XXX"}, False),
        ({"model": "per_order", "per_order_minor": 4_321, "base": "paid_orders", "currency": "XXX"}, True),
        (terms(), True),
        (
            {
                "model": "student_band",
                "bands": [{"from_students": 1, "rate_bp": None}],
                "base": "paid_orders",
                "currency": "XXX",
            },
            True,
        ),
        ({"model": "percent", "rate_bp": 0, "base": "paid_orders", "currency": "XXX"}, True),  # a rate of 0 is a rate
    ],
)
def test_no_rate_means_no_commission_line(manager, clock, commission, line):
    contract = create(manager, clock, make_client(), commission=commission)
    found = commission_terms_in_force(_version(contract["id"]))
    assert (found is not None) is line
    if line:
        assert found.rate_bp == commission.get("rate_bp") and found.tiers == commission.get("tiers")


def test_no_version_means_no_commission_line():
    assert commission_terms_in_force(None) is None


def test_the_version_in_force_on_a_day(manager, clock):
    contract = create(manager, clock, make_client(), commission=terms())
    add_version(manager, clock, contract)  # from 2026-06-01, without terms
    # guard: unscoped-ok: test
    row = Contract.objects.get(pk=contract["id"])
    versions = list(ContractVersion.objects.filter(contract=row).order_by("version"))  # guard: unscoped-ok: test
    assert version_in_force(versions, row, date(2025, 12, 31)) is None
    assert version_in_force(versions, row, date(2026, 5, 31)).version == 1
    assert version_in_force(versions, row, date(2026, 6, 1)).version == 2
    assert commission_terms_in_force(version_in_force(versions, row, date(2026, 5, 31))) is not None
    assert commission_terms_in_force(version_in_force(versions, row, date(2026, 6, 1))) is None  # terms do not carry
    assert version_end(versions[0], versions[1]) == date(2026, 5, 31) and version_end(versions[1], None) is None
    row.ends_on = date(2026, 12, 31)
    assert version_in_force(versions, row, date(2027, 1, 1)) is None
    assert version_in_force(versions, row, date(2026, 12, 31)).version == 2
