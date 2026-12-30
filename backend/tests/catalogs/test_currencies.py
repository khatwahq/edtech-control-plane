"""The currencies list: seeded, read by any signed-in staff member, written by ``servers.manage``. It says what a form
offers and nothing else: money in a hidden currency is recorded and reversed as before."""

from __future__ import annotations

from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.db import IntegrityError, connection, migrations, transaction

from audit.models import AuditEvent
from catalogs.currencies import OTHER_DECIMALS, TWO_DECIMALS
from catalogs.models import Currency
from finance.server_costs import THREE_DECIMALS, ZERO_DECIMALS, exponent
from tests.finance.conftest import make_client
from tests.finance.test_payments import paid, reverse

from .conftest import URL, add, edit, listed, refused, sign_in

pytestmark = pytest.mark.django_db

SEEDED = ["EGP", "USD", "EUR", "SAR", "AED", "GBP"]
READ = f"{URL}currencies/"
migration = import_module("catalogs.migrations.0004_seed_currencies")


def rows():
    return Currency.objects.all()  # guard: unscoped-ok: test


def seed_again():
    migration.seed(apps, SimpleNamespace(connection=connection))


def by_name(actor) -> dict:
    return {row["name"]: row for row in listed(actor, "currencies")}


# --- the seed ---------------------------------------------------------------------------------------------------------


def test_the_seed_and_a_second_run_of_it(manager):
    now = listed(manager, "currencies")
    assert [row["name"] for row in now] == SEEDED
    assert [row["order"] for row in now] == [10, 20, 30, 40, 50, 60]
    assert [row["name"] for row in now if row["is_default"]] == ["EGP"]
    seed_again()
    assert listed(manager, "currencies") == now


def test_the_seed_leaves_the_rows_it_finds(db):
    rows().delete()
    Currency.objects.create(name="CHF", order=70, is_default=True)
    Currency.objects.create(name="USD", order=5, is_active=False, version=4)
    seed_again()
    found = list(rows().values_list("name", "order", "is_active", "is_default", "version"))
    assert found[:2] == [("USD", 5, False, False, 4), ("CHF", 70, True, True, 1)]
    assert [row[0] for row in found[2:]] == ["EGP", "EUR", "SAR", "AED", "GBP"]
    assert not any(row[3] for row in found[2:])


def test_undoing_the_seed_keeps_the_rows():
    (operation,) = migration.Migration.operations
    assert operation.reverse_code is migrations.RunPython.noop


# --- who reads it -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("held", [None, "finance.record_payment", "servers.view"])
def test_any_signed_in_staff_member_reads_it_without_use_counts(clock, manager, held):
    edit(manager, "currencies", by_name(manager)["GBP"], is_active=False)
    actor = sign_in(clock, "reader@example.test", {held: "all"} if held else {})
    response = actor.get(READ)
    assert response.status_code == 200
    found = response.json()["results"]
    assert [row["name"] for row in found] == SEEDED
    assert set(found[0]) == {"id", "name", "order", "is_active", "is_default", "version"}
    assert [row["name"] for row in found if not row["is_active"]] == ["GBP"]


def test_signed_out_gets_nothing(client, db):
    assert client.get(READ).status_code in (401, 403)


# --- the codes --------------------------------------------------------------------------------------------------------


def test_add_edit_order_default_and_audit(manager):
    added = add(manager, "currencies", name=" CHF ", is_default=True)
    assert (added["name"], added["order"], added["servers"]) == ("CHF", 70, None)
    now = by_name(manager)
    assert [name for name, row in now.items() if row["is_default"]] == ["CHF"]
    refused(edit(manager, "currencies", now["CHF"], is_active=False), 409, "default_hidden")
    refused(manager.send("post", READ, {"name": "USD"}), 409, "name_taken")
    refused(edit(manager, "currencies", {**now["USD"], "version": 9}, is_active=False), 409, "stale_version")
    order = [{"id": row["id"], "version": row["version"]} for row in reversed(now.values())]
    answer = manager.send("post", f"{READ}order/", {"items": order})
    assert [row["name"] for row in answer.json()["results"]] == ["CHF", *reversed(SEEDED)]
    found = AuditEvent.objects.filter(action="catalogs.entry_saved", outcome="success")
    assert found and {event.details["list"] for event in found} == {"currencies"}
    assert not any(code in str([event.details for event in found]) for code in (*SEEDED, "CHF"))


@pytest.mark.parametrize("code", ["ZZZ", "XXX", "CLF", "XDR", "usd", "US", "EURO", "\uff35\uff33\uff24"])
def test_an_unknown_code_is_refused(manager, code):
    refused(manager.send("post", READ, {"name": code}), 400, "invalid_currency")
    refused(edit(manager, "currencies", by_name(manager)["GBP"], name=code), 400, "invalid_currency")


@pytest.mark.parametrize("code", ["KWD", "BHD", "JOD", "JPY"])
def test_a_currency_without_two_decimals_is_refused_and_told_why(manager, code):
    body = refused(manager.send("post", READ, {"name": code}), 400, "currency_not_two_decimals")
    assert code in str(body) and "two decimals" in str(body)
    refused(edit(manager, "currencies", by_name(manager)["GBP"], name=code), 400, "currency_not_two_decimals")


def test_the_codes_agree_with_finances_decimals():
    assert {exponent(name) for name in TWO_DECIMALS} == {2}
    assert not TWO_DECIMALS & OTHER_DECIMALS
    assert (ZERO_DECIMALS | THREE_DECIMALS) - {"UYI"} == OTHER_DECIMALS  # UYI: a unit of account, not money
    assert all(len(name) == 3 and name.isascii() and name.isupper() for name in TWO_DECIMALS)
    assert set(SEEDED) <= TWO_DECIMALS


@pytest.mark.parametrize("name", ["", "usd", "US", "USDT", "U1D"])
def test_the_database_refuses_what_is_not_a_code(db, name):
    with pytest.raises(IntegrityError), transaction.atomic():
        Currency.objects.create(name=name, order=100)


# --- it only offers ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", ["USD", "KWD"])  # hidden in the list; never in it
def test_money_in_a_currency_not_offered_is_still_recorded_refunded_and_reversed(clock, manager, code):
    if code in SEEDED:
        assert edit(manager, "currencies", by_name(manager)[code], is_active=False).status_code == 200
    offered = [row["name"] for row in manager.get(READ).json()["results"] if row["is_active"]]
    assert code not in offered
    recorder = sign_in(clock, "recorder@example.test", {"finance.record_payment": "all"})
    client = make_client()
    payment = paid(recorder, clock, client, currency=code)
    refund = paid(recorder, clock, client, currency=code, kind="refund", amount_minor=1_000)
    for row in (payment, refund):
        reversal = reverse(recorder, clock, row["id"])
        assert reversal.status_code == 201, reversal.content
        # guard: not-a-secret: an ISO 4217 currency code
        assert {key: reversal.json()[key] for key in ("currency", "amount_minor")} == {
            "currency": code,
            "amount_minor": row["amount_minor"],
        }
