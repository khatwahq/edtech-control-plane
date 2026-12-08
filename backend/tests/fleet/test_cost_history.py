"""A server's cost history (design/finance.md §1.6, PR F3): the existing cost endpoint appends a change in the same
transaction as the server's three fields, the history is append-only in the model and in the database, and fleet
migration 0008 backfilled one change per server. Amounts are made up, in ``XXX`` (ISO 4217 "no currency")."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from audit.models import AuditEvent
from fleet import services
from fleet.models import CostHistoryAppendOnly, Server, ServerCostChange, cairo_day
from tests.rbac.conftest import sign_in

from .conftest import make_server

COST = {"cost_amount": "24.50", "cost_currency": "XXX", "cost_period": "month"}


def history(server) -> list[ServerCostChange]:
    return list(ServerCostChange.objects.filter(server=server).order_by("sequence"))  # guard: unscoped-ok: test


def stored(server) -> Server:
    return Server.objects.get(pk=server.pk)  # guard: unscoped-ok: test


@pytest.fixture
def books(db, clock):
    return sign_in(clock, "books@example.test", {"servers.view": "all", "servers.costs": "all"})


def post_cost(actor, server, version, **data):
    return actor.send("post", f"/api/servers/{server.pk}/cost/", {"version": version, **data})


# --- the endpoint writes the change ----------------------------------------------------------------------------------


def test_a_change_is_in_force_from_its_cairo_day():
    # 23:30 on 31 May in UTC is already 1 June in Cairo (UTC+3 in summer); 21:59 on 31 January is still 31 January
    assert cairo_day(datetime(2026, 5, 31, 23, 30, tzinfo=UTC)) == date(2026, 6, 1)
    assert cairo_day(datetime(2026, 1, 31, 21, 59, tzinfo=UTC)) == date(2026, 1, 31)
    assert cairo_day(datetime(2026, 1, 31, 22, 0, tzinfo=UTC)) == date(2026, 2, 1)


@pytest.mark.django_db
def test_each_cost_change_is_appended_with_the_server_fields(books):
    server = make_server(provider="provider-a", plan="plan-1")
    first = post_cost(books, server, 1, **COST)
    assert first.status_code == 200, first.content
    assert first.json()["cost_amount"] == "24.50"  # the answer is unchanged
    cleared = post_cost(books, server, 2, cost_amount=None, cost_currency="", cost_period="")
    assert cleared.status_code == 200
    today = cairo_day(timezone.now())
    rows = history(server)
    assert [(r.sequence, r.effective_on, r.amount, r.currency, r.period) for r in rows] == [
        (1, today, Decimal("24.50"), "XXX", "month"),
        (2, today, None, "", ""),
    ]
    assert {(r.provider, r.plan, r.changed_by_id) for r in rows} == {("provider-a", "plan-1", books.user.pk)}
    # the existing audit event is unchanged: field names only, one per change, and no new event
    cost_events = AuditEvent.objects.filter(action="servers.cost_updated").order_by("seq")  # guard: unscoped-ok: test
    assert [e.details for e in cost_events] == [{"fields": ["cost_amount", "cost_currency", "cost_period"]}] * 2


@pytest.mark.django_db
def test_no_change_and_refusals_append_nothing(books, clock):
    server = make_server()
    assert post_cost(books, server, 1, **COST).status_code == 200
    assert post_cost(books, server, 2, **COST).status_code == 200  # the same cost: nothing changed
    assert post_cost(books, server, 1, **{**COST, "cost_amount": "30.00"}).status_code == 409  # stale
    assert post_cost(books, server, 2, cost_amount="1.00").status_code == 400  # incomplete
    viewer = sign_in(clock, "viewer@example.test", {"servers.view": "all"})
    assert post_cost(viewer, server, 2, **{**COST, "cost_amount": "30.00"}).status_code == 403
    archived = make_server(archived_at=timezone.now())
    assert post_cost(books, archived, 1, **COST).status_code == 409
    assert len(history(server)) == 1 and history(archived) == []


@pytest.mark.django_db
def test_a_failed_history_write_rolls_the_server_back(books, monkeypatch):
    server = make_server()

    def broken(*args, **kwargs):
        raise DatabaseError("the history write failed")

    monkeypatch.setattr(services, "_append_cost_change", broken)
    with pytest.raises(DatabaseError):
        post_cost(books, server, 1, **COST)
    after = stored(server)
    assert (after.cost_amount, after.version) == (None, 1)
    assert not AuditEvent.objects.filter(action="servers.cost_updated").exists()  # guard: unscoped-ok: test


@pytest.mark.django_db
def test_a_failed_audit_rolls_the_history_back(books, monkeypatch):
    server = make_server()

    def broken(*args, **kwargs):
        raise DatabaseError("the audit write failed")

    monkeypatch.setattr(services, "_record", broken)
    with pytest.raises(DatabaseError):
        post_cost(books, server, 1, **COST)
    assert history(server) == [] and stored(server).cost_amount is None


# --- append-only -----------------------------------------------------------------------------------------------------


@pytest.fixture
def change(books):
    server = make_server()
    assert post_cost(books, server, 1, **COST).status_code == 200
    return history(server)[0]


def _snapshot():
    return list(ServerCostChange.objects.order_by("pk").values())  # guard: unscoped-ok: test


@pytest.mark.django_db
def test_the_model_refuses_every_change_and_delete(change):
    before = _snapshot()
    change.amount = Decimal("1.00")
    rows = ServerCostChange.objects.filter(pk=change.pk)  # guard: unscoped-ok: test
    for attempt in (
        change.save,
        change.delete,
        lambda: rows.update(amount=Decimal("1.00")),
        lambda: rows.delete(),
        lambda: ServerCostChange.objects.bulk_update([change], ["amount"]),
        lambda: ServerCostChange.objects.update_or_create(pk=change.pk, defaults={}),
    ):
        with pytest.raises(CostHistoryAppendOnly):
            attempt()
    assert _snapshot() == before


def _raw(sql: str, params=()) -> None:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(sql, params)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE fleet_servercostchange SET amount = 1",
        "UPDATE fleet_servercostchange SET effective_on = effective_on - 1",
        "DELETE FROM fleet_servercostchange",
        "TRUNCATE fleet_servercostchange",
    ],
)
def test_the_database_refuses_every_change_whatever_the_client(change, sql):
    before = _snapshot()
    with pytest.raises(DatabaseError, match="append-only"):
        _raw(sql)
    assert _snapshot() == before


INSERT = (
    "INSERT INTO fleet_servercostchange (id, created_at, updated_at, server_id, sequence, effective_on, amount, "
    "currency, period, provider, plan) VALUES (gen_random_uuid(), now(), now(), %s, %s, %s, NULL, '', '', '', '')"
)


@pytest.mark.django_db
@pytest.mark.parametrize(("sequence", "days_later"), [(1, 0), (3, 0), (2, -1)])  # taken, a gap, before the newest
def test_the_database_keeps_the_history_in_order(change, sequence, days_later):
    with pytest.raises(DatabaseError, match="cost change"):
        _raw(INSERT, [change.server_id, sequence, change.effective_on + timedelta(days=days_later)])
    assert len(_snapshot()) == 1
    _raw(INSERT, [change.server_id, 2, change.effective_on])  # the next one, the same day: accepted
    assert len(_snapshot()) == 2


@pytest.mark.django_db
def test_the_first_change_of_a_server_is_number_one(db):
    server = make_server()
    with pytest.raises(DatabaseError, match="number 1"):
        _raw(INSERT, [server.pk, 2, date(2026, 1, 1)])


# --- the backfill (fleet migration 0008) -----------------------------------------------------------------------------

BEFORE = [("fleet", "0007_server_cost_changes")]
AFTER = [("fleet", "0008_server_cost_history")]


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    executor.loader.build_graph()
    return executor.loader.project_state(targets).apps


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_backfill_records_each_server_from_its_creation_and_unapplies():
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    try:
        old = _migrate(BEFORE)
        servers = old.get_model("fleet", "Server").objects
        priced = servers.create(label="priced", provider="provider-a", plan="plan-1", cost_amount=Decimal("120.00"),
                                cost_currency="XXX", cost_period="year")  # fmt: skip
        unpriced = servers.create(label="unpriced")
        archived = servers.create(label="archived", cost_amount=Decimal("5.00"), cost_currency="XXX",
                                  cost_period="month", archived_at=datetime(2026, 3, 1, tzinfo=UTC))  # fmt: skip
        # created at 22:30 UTC on 14 March: 15 March in Cairo
        servers.filter(pk=priced.pk).update(created_at=datetime(2026, 3, 14, 22, 30, tzinfo=UTC))
        new = _migrate(AFTER)
        rows = {r.server_id: r for r in new.get_model("fleet", "ServerCostChange").objects.all()}
        assert set(rows) == {priced.pk, unpriced.pk, archived.pk}
        row = rows[priced.pk]
        assert (row.sequence, row.effective_on, row.amount, row.currency, row.period, row.provider, row.plan) == (
            1, date(2026, 3, 15), Decimal("120.00"), "XXX", "year", "provider-a", "plan-1"
        )  # fmt: skip
        assert row.changed_by_id is None
        assert (rows[unpriced.pk].amount, rows[unpriced.pk].currency, rows[unpriced.pk].period) == (None, "", "")
        assert rows[archived.pk].amount == Decimal("5.00")
        back = _migrate(BEFORE)  # reversible: the backfilled rows go, the servers stay
        assert not back.get_model("fleet", "ServerCostChange").objects.exists()
        assert back.get_model("fleet", "Server").objects.count() == 3
    finally:
        _migrate(latest)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_backfill_is_safe_on_an_empty_database():
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    try:
        _migrate(BEFORE)
        new = _migrate(AFTER)
        assert not new.get_model("fleet", "ServerCostChange").objects.exists()
        _migrate(BEFORE)
    finally:
        _migrate(latest)
