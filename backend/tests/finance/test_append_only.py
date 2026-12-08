"""Contract versions and commission terms are append-only in the model and in the database, and a contract keeps its
client, number and end (design/finance.md §1.1; finance migration 0002), like the audit log."""

from __future__ import annotations

from datetime import date

import pytest
from django.db import DatabaseError, connection, transaction

from finance.models import AppendOnlyError, CommissionTerms, Contract, ContractVersion

from .conftest import create, make_client, terms

pytestmark = pytest.mark.django_db


@pytest.fixture
def stored(manager, clock):
    contract = create(manager, clock, make_client(), commission=terms())
    # guard: unscoped-ok: test
    version = ContractVersion.objects.select_related("contract").get(contract_id=contract["id"])
    return version.contract, version, CommissionTerms.objects.get(contract_version=version)  # guard: unscoped-ok: test


def _snapshot():
    # guard: unscoped-ok: test
    return (
        list(ContractVersion.objects.order_by("pk").values()),
        list(CommissionTerms.objects.order_by("pk").values()),
        list(Contract.objects.order_by("pk").values("pk", "client_id", "number", "ends_on")),
    )


def test_the_model_refuses_every_change_and_delete(stored):
    _contract, version, commission = stored
    before = _snapshot()
    version.plan = "Changed"
    commission.rate_bp = 1
    for row in (version, commission):
        model = type(row)
        rows = model.objects.filter(pk=row.pk)  # guard: unscoped-ok: test
        for attempt in (
            row.save,
            row.delete,
            lambda rows=rows, row=row: rows.update(created_at=row.created_at),
            lambda rows=rows: rows.delete(),
            lambda model=model, row=row: model.objects.bulk_update([row], ["created_at"]),
            lambda model=model, row=row: model.objects.update_or_create(pk=row.pk, defaults={}),
        ):
            with pytest.raises(AppendOnlyError):
                attempt()
    assert _snapshot() == before


def _raw(sql: str, params=()) -> None:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # fire the deferred FK checks of the inserts first
        cursor.execute(sql, params)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE finance_contractversion SET plan = 'Changed'",
        "UPDATE finance_contractversion SET base_fee_minor = 1",
        "DELETE FROM finance_contractversion",
        "TRUNCATE finance_contractversion CASCADE",
        "UPDATE finance_commissionterms SET rate_bp = 1",
        "UPDATE finance_commissionterms SET rate_bp = NULL",
        "DELETE FROM finance_commissionterms",
        "TRUNCATE finance_commissionterms",
        "DELETE FROM finance_contract",
        "TRUNCATE finance_contract CASCADE",
        "UPDATE finance_contract SET number = 'Other'",
    ],
)
def test_the_database_refuses_every_change_whatever_the_client(stored, sql):
    before = _snapshot()
    with pytest.raises(DatabaseError, match=r"append-only|keeps its client"):
        _raw(sql)
    assert _snapshot() == before


def test_the_database_keeps_a_contracts_client_and_its_end_once_set(stored):
    contract, _version, _terms = stored
    other = make_client()
    with pytest.raises(DatabaseError, match="keeps its client"):
        _raw("UPDATE finance_contract SET client_id = %s", [other.pk])
    _raw("UPDATE finance_contract SET ends_on = '2026-12-31', ended_at = now(), version = version + 1")  # set once
    for value in ("'2027-12-31'", "NULL"):
        with pytest.raises(DatabaseError, match="keeps its client"):
            _raw(f"UPDATE finance_contract SET ends_on = {value}")  # noqa: S608  (a fixed test literal)
    contract.refresh_from_db()
    assert contract.ends_on == date(2026, 12, 31) and contract.client_id != other.pk


@pytest.mark.parametrize(
    ("version", "starts_on"),
    [(2, date(2026, 1, 1)), (2, date(2025, 6, 1)), (3, date(2026, 6, 1)), (1, date(2026, 6, 1))],
)
def test_the_database_inserts_only_the_next_version_starting_after_the_newest(stored, manager, version, starts_on):
    contract, newest, _terms = stored
    row = ContractVersion(
        contract=contract,
        version=version,
        starts_on=starts_on,
        plan="Out of order",
        currency="XXX",
        billing_period="month",
        created_by=manager.user,
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        row.save()
    assert ContractVersion.objects.filter(contract=contract).count() == 1  # guard: unscoped-ok: test
    ok = ContractVersion(
        contract=contract,
        version=2,
        starts_on=date(2026, 1, 2),
        plan="Next",
        currency="XXX",
        billing_period="month",
        created_by=manager.user,
        supersedes=newest,
    )
    ok.save()  # the next number, the next day: allowed


def test_the_first_version_of_a_contract_is_version_one(manager):
    # guard: unscoped-ok: test
    contract = Contract.objects.create(client=make_client(), number="C-raw", created_by=manager.user)
    row = ContractVersion(
        contract=contract,
        version=2,
        starts_on=date(2026, 1, 1),
        plan="Raw",
        currency="XXX",
        billing_period="month",
        created_by=manager.user,
    )
    with pytest.raises(DatabaseError, match="version 1"), transaction.atomic():
        row.save()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)  # as every transactional test here
def test_a_transactional_test_can_still_flush_the_protected_tables(manager):
    """tests/conftest.py disables the triggers around the test database's flush only; this test's own flush (at its
    end) would fail on the TRUNCATE trigger otherwise."""
    contract = Contract.objects.create(client=make_client(), number="C-flush", created_by=manager.user)
    ContractVersion(
        contract=contract,
        version=1,
        starts_on=date(2026, 1, 1),
        plan="Flush",
        currency="XXX",
        billing_period="month",
        created_by=manager.user,
    ).save()
    assert Contract.objects.count() == 1  # guard: unscoped-ok: test
