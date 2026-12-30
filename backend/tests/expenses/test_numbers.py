"""The ledger's numbers: one gapless series in the order rows are recorded, a refused write gives its number back, and
the migration that numbered the existing rows changed nothing else and left the protection on."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from accounts.models import StaffUser
from expenses import ledger
from expenses.models import Expense, ExpenseCounter

from .conftest import add_vendor, category
from .test_ledger import EXPENSES, body, reverse, spend, stored, write


@pytest.fixture
def vendor(manager, clock):
    return add_vendor(manager, clock, category=str(category("tools").pk))


def refused(sql: str) -> None:
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql)


@pytest.mark.django_db
def test_each_row_takes_the_next_number_and_a_reversal_its_own(clock, manager, viewer, vendor):
    first = spend(manager, clock, vendor)
    undone = reverse(manager, clock, first["id"]).json()
    last = spend(manager, clock, vendor)
    assert [row["number"] for row in (first, undone, last)] == ["EXP-0001", "EXP-0002", "EXP-0003"]
    assert viewer.send("get", f"{EXPENSES}{undone['id']}/").json()["number"] == "EXP-0002"
    listed = viewer.send("get", EXPENSES).json()["results"]
    assert {row["id"]: row["number"] for row in listed} == {row["id"]: row["number"] for row in (first, undone, last)}


@pytest.mark.django_db
def test_a_refused_write_gives_its_number_back(clock, manager, vendor, monkeypatch):
    first = spend(manager, clock, vendor)
    assert write(manager, clock, "post", EXPENSES, body(vendor, amount_minor=0)).status_code == 400
    assert reverse(manager, clock, first["id"], reason="").status_code == 400

    def fail(row):
        raise ledger.Conflict("Refused after the row was written.", "refused")

    with monkeypatch.context() as patch:
        patch.setattr(ledger, "_audit_details", fail)
        assert write(manager, clock, "post", EXPENSES, body(vendor)).status_code == 409
        assert reverse(manager, clock, first["id"]).status_code == 409
    assert stored() == 1
    assert spend(manager, clock, vendor)["number"] == "EXP-0002"


@pytest.mark.django_db
def test_the_database_refuses_a_counter_that_jumps_or_goes_back(clock, manager, vendor):
    spend(manager, clock, vendor)
    for sql in (
        "UPDATE expenses_expensecounter SET last = last + 2",
        "UPDATE expenses_expensecounter SET last = last - 1",
        "DELETE FROM expenses_expensecounter",
        "TRUNCATE expenses_expensecounter",
        "INSERT INTO expenses_expensecounter (id, last) VALUES (2, 0)",
        "UPDATE expenses_expense SET number = 'EXP-9999'",
    ):
        refused(sql)


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    executor.loader.build_graph()
    return executor.loader.project_state(targets).apps


def _rows() -> dict:
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM expenses_expense")
        names = [column.name for column in cursor.description]
        return {row["id"]: row for row in (dict(zip(names, values, strict=True)) for values in cursor.fetchall())}


def _triggers() -> dict:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname, tgenabled FROM pg_trigger WHERE tgrelid = 'expenses_expense'::regclass AND NOT tgisinternal"
        )
        return dict(cursor.fetchall())


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_migration_numbers_the_existing_rows_and_changes_nothing_else():
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    old = _migrate([("expenses", "0009_vendor_billing")])
    try:
        user = StaffUser.objects.create(email="recorder@example.test", name="r")
        group = old.get_model("expenses", "ExpenseCategory").objects.create(name="Old rows")
        vendor = old.get_model("expenses", "Vendor").objects.create(name="Vendor A", created_by_id=user.pk)
        ledger_rows = old.get_model("expenses", "Expense").objects

        def record(minute: int, **extra):
            return ledger_rows.create(
                spent_on=date(2026, 1, 5), vendor=vendor, category=group, currency="XXX", recorded_by_id=user.pk,
                recorded_at=datetime(2026, 1, 9, 8, minute, tzinfo=UTC), **extra,
            )  # fmt: skip

        # written out of order, so the order can only come from recorded_at
        third = record(30, kind="expense", amount_minor=700, fx_rate="12.5", fx_currency="XTS")
        first = record(10, kind="expense", amount_minor=500, note="A note")
        second = record(20, kind="reversal", amount_minor=500, reverses=first, reason="Entered twice")
        before, protection = _rows(), _triggers()

        _migrate(latest)
        after = _rows()
        assert {pk: row.pop("number") for pk, row in after.items()} == {
            first.pk: "EXP-0001",
            second.pk: "EXP-0002",
            third.pk: "EXP-0003",
        }
        assert after == before
        assert _triggers() == protection and set(protection.values()) == {"O"}  # each one on, as before
        assert ExpenseCounter.objects.get().last == 3  # guard: unscoped-ok: test
        for sql in (
            "UPDATE expenses_expense SET number = 'EXP-0009'",
            "UPDATE expenses_expense SET amount_minor = 1",
            "DELETE FROM expenses_expense",
            "TRUNCATE expenses_expense CASCADE",
        ):
            refused(sql)
        assert Expense.objects.count() == 3  # guard: unscoped-ok: test
    finally:
        _migrate(latest)
