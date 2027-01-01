"""Server cost per month (design/finance.md §1.6, §9.5; PR F3): the month maths at its edges, the one rounding per
row, the closed-month rule, idempotent re-runs, the host command, the beat job and its audit event. Every amount is
made up, in ``XXX``/``XTS`` (ISO 4217's "no currency" and "testing" codes) unless a currency's exponent is the point."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import DatabaseError

from audit.models import AuditEvent
from finance import server_costs, tasks
from finance.models import ServerCostMonth
from finance.server_costs import Change, MonthNotClosed, MonthRow, month_rows, round_once
from fleet.models import Server, ServerCostChange
from tests.fleet.conftest import make_client, make_server

from .noise import without_random_values

JUNE = date(2025, 6, 1)  # 30 days
JULY = date(2025, 7, 1)  # 31 days


def change(sequence: int, day: date, amount: str | None, currency: str = "XXX", period: str = "month", **extra):
    if amount is None:
        return Change(sequence, day, None, "", "", **extra)
    return Change(sequence, day, Decimal(amount), currency, period, **extra)


def rows(month, changes, first_day=date(2020, 1, 1), last_day=None) -> list[tuple]:
    return [
        (r.currency, r.amount_minor, r.days_counted)
        for r in month_rows(month, changes, first_day=first_day, last_day=last_day)
    ]


# --- the maths (a pure function) -------------------------------------------------------------------------------------


def test_a_whole_month_at_a_monthly_cost():
    assert rows(JUNE, [change(1, date(2025, 1, 1), "30.00")]) == [("XXX", 3000, 30)]


def test_a_change_on_the_first_day_counts_for_the_whole_month():
    history = [change(1, date(2025, 5, 10), "30.00"), change(2, date(2025, 6, 1), "60.00")]
    assert rows(JUNE, history) == [("XXX", 6000, 30)]
    assert rows(date(2025, 5, 1), history) == [("XXX", 2129, 22)]  # 10-31 May: 22/31 of 30.00 = 21.290…


def test_a_change_on_the_last_day_counts_for_that_day_only():
    history = [change(1, date(2025, 5, 10), "30.00"), change(2, date(2025, 6, 30), "60.00")]
    assert rows(JUNE, history) == [("XXX", 3100, 30)]  # 29 days of 30.00 and one of 60.00, over 30 days


def test_a_change_after_the_month_does_not_count():
    history = [change(1, date(2025, 5, 10), "30.00"), change(2, date(2025, 7, 1), "60.00")]
    assert rows(JUNE, history) == [("XXX", 3000, 30)]


def test_a_yearly_cost_counts_as_one_twelfth_a_month():
    assert rows(JUNE, [change(1, date(2025, 1, 1), "120.00", period="year")]) == [("XXX", 1000, 30)]
    assert rows(JULY, [change(1, date(2025, 1, 1), "100.00", period="year")]) == [("XXX", 833, 31)]  # 8.333…
    # a yearly cost for 15 of 30 days: 120 / 12 x 15 / 30 = 5.00
    assert rows(JUNE, [change(1, date(2025, 6, 16), "120.00", period="year")]) == [("XXX", 500, 15)]


def test_a_null_cost_counts_nothing_from_its_day():
    history = [change(1, date(2025, 1, 1), "30.00"), change(2, date(2025, 6, 16), None)]
    assert rows(JUNE, history) == [("XXX", 1500, 15)]
    assert rows(JUNE, [change(1, date(2025, 1, 1), None)]) == []  # no cost the whole month: no row
    back = [*history, change(3, date(2025, 6, 26), "30.00")]
    assert rows(JUNE, back) == [("XXX", 2000, 20)]  # 1-15 and 26-30


def test_a_server_created_mid_month_counts_from_its_creation():
    history = [change(1, date(2025, 6, 16), "30.00")]
    assert rows(JUNE, history, first_day=date(2025, 6, 16)) == [("XXX", 1500, 15)]
    # a change dated before the creation (the backfill dates it at the creation; this guards the edge anyway)
    assert rows(JUNE, [change(1, date(2025, 1, 1), "30.00")], first_day=date(2025, 6, 21)) == [("XXX", 1000, 10)]
    assert rows(JUNE, history, first_day=date(2025, 7, 2)) == []


def test_a_server_archived_mid_month_counts_through_its_archive_day():
    history = [change(1, date(2025, 1, 1), "30.00")]
    assert rows(JUNE, history, last_day=date(2025, 6, 10)) == [("XXX", 1000, 10)]
    assert rows(JUNE, history, last_day=date(2025, 5, 31)) == []
    assert rows(JUNE, history, first_day=date(2025, 6, 10), last_day=date(2025, 6, 10)) == [("XXX", 100, 1)]


def test_february_has_its_own_number_of_days():
    history = [change(1, date(2025, 1, 1), "28.00")]
    assert rows(date(2026, 2, 1), history) == [("XXX", 2800, 28)]
    assert rows(date(2026, 2, 1), history, first_day=date(2026, 2, 15)) == [("XXX", 1400, 14)]
    leap = [change(1, date(2025, 1, 1), "29.00")]
    assert rows(date(2028, 2, 1), leap, first_day=date(2028, 2, 29)) == [("XXX", 100, 1)]
    assert rows(date(2028, 2, 1), leap) == [("XXX", 2900, 29)]


def test_a_currency_change_gives_one_row_per_currency():
    history = [
        change(1, date(2025, 1, 1), "30.00", provider="provider-a", plan="small"),
        change(2, date(2025, 6, 16), "60.00", currency="XTS", provider="provider-b", plan="large"),
    ]
    result = month_rows(JUNE, history, first_day=date(2020, 1, 1), last_day=None)
    assert result == [
        MonthRow(currency="XTS", amount_minor=3000, days_counted=15, provider="provider-b", plan="large"),
        MonthRow(currency="XXX", amount_minor=1500, days_counted=15, provider="provider-a", plan="small"),
    ]


def test_the_newest_change_in_force_names_the_provider_and_plan():
    history = [
        change(1, date(2025, 1, 1), "30.00", provider="provider-a", plan="small"),
        change(2, date(2025, 6, 10), "30.00", provider="provider-a", plan="medium"),
    ]
    (row,) = month_rows(JUNE, history, first_day=date(2020, 1, 1), last_day=None)
    assert (row.amount_minor, row.plan) == (3000, "medium")


def test_two_changes_on_one_day_the_later_one_counts():
    history = [change(1, date(2025, 1, 1), "30.00"), change(2, date(2025, 6, 1), "90.00"),
               change(3, date(2025, 6, 1), "60.00")]  # fmt: skip
    assert rows(JUNE, history) == [("XXX", 6000, 30)]
    assert rows(JUNE, list(reversed(history))) == [("XXX", 6000, 30)]  # by sequence, not by list order


def test_an_unknown_period_is_refused_not_guessed():
    with pytest.raises(ValueError, match="period"):
        rows(JUNE, [Change(1, date(2025, 1, 1), Decimal("1.00"), "XXX", "week")])


# --- rounding: once per row, half up, in the currency's minor unit ---------------------------------------------------


def test_rounding_happens_once_for_the_row_not_per_day():
    # 10.00 a month over 31 days: one day is 0.3225…; rounding each day would give 32 x 31 = 992 and 32 x 3 = 96
    assert rows(JULY, [change(1, date(2025, 1, 1), "10.00")]) == [("XXX", 1000, 31)]
    assert rows(JULY, [change(1, date(2025, 1, 1), "10.00")], last_day=date(2025, 7, 3)) == [("XXX", 97, 3)]


def test_rounding_is_half_up():
    assert rows(JUNE, [change(1, date(2025, 6, 16), "0.01")]) == [("XXX", 1, 15)]  # 0.5 → 1 (half-even: 0)
    assert rows(JUNE, [change(1, date(2025, 6, 16), "0.05")]) == [("XXX", 3, 15)]  # 2.5 → 3 (half-even: 2)
    assert rows(JUNE, [change(1, date(2025, 6, 16), "0.03")]) == [("XXX", 2, 15)]  # 1.5 → 2
    assert round_once(Decimal(149), 100) == 1 and round_once(Decimal(150), 100) == 2
    assert round_once(Decimal(0), 372) == 0


def test_minor_units_follow_the_currency_exponent():
    assert server_costs.exponent("XXX") == 2
    assert rows(JUNE, [change(1, date(2025, 1, 1), "1234.50", currency="JPY")]) == [("JPY", 1235, 30)]
    assert rows(JUNE, [change(1, date(2025, 1, 1), "10.25", currency="KWD")]) == [("KWD", 10250, 30)]


def test_the_largest_cost_stays_exact():
    amount = "99999999.99"  # the server field's largest value (10 digits, 2 places)
    assert rows(JULY, [change(1, date(2025, 1, 1), amount)]) == [("XXX", 9_999_999_999, 31)]
    assert rows(JULY, [change(1, date(2025, 1, 1), amount, currency="KWD", period="year")]) == [
        ("KWD", 8_333_333_333, 31)
    ]


# --- months ----------------------------------------------------------------------------------------------------------


def test_months_are_written_yyyy_mm():
    assert server_costs.parse_month("2025-06") == JUNE
    for bad in ("2025-6", "2025-13", "2025-00", "25-06", "2025-06-01", "", "June"):
        with pytest.raises(ValueError):
            server_costs.parse_month(bad)


def test_the_last_closed_month_is_read_in_cairo():
    # 22:30 UTC on 30 November is 00:30 on 1 December in Cairo: November has closed
    assert server_costs.last_closed_month(datetime(2026, 11, 30, 22, 30, tzinfo=UTC)) == date(2026, 11, 1)
    assert server_costs.last_closed_month(datetime(2026, 11, 30, 21, 30, tzinfo=UTC)) == date(2026, 10, 1)
    assert server_costs.last_closed_month(datetime(2026, 1, 15, tzinfo=UTC)) == date(2025, 12, 1)
    assert not server_costs.is_closed(date(2026, 11, 1), datetime(2026, 11, 30, 21, 30, tzinfo=UTC))


def test_the_beat_job_runs_on_the_second_of_the_month():
    entry = settings.CELERY_BEAT_SCHEDULE["finance-server-cost-months"]
    assert entry["task"] == "finance.tasks.compute_server_cost_months"
    assert entry["schedule"].day_of_month == {2} and entry["schedule"].hour == {1}
    assert settings.TIME_ZONE == "Africa/Cairo"  # beat's crontabs follow it


# --- the computation in the database ---------------------------------------------------------------------------------


def _server(created: datetime, history: list[tuple], **fields) -> Server:
    server = make_server(**fields)
    Server.objects.filter(pk=server.pk).update(created_at=created)  # guard: unscoped-ok: test
    for sequence, (day, amount, currency, period) in enumerate(history, start=1):
        ServerCostChange.objects.create(
            server=server, sequence=sequence, effective_on=day, amount=Decimal(amount) if amount else None,
            currency=currency if amount else "", period=period if amount else "", provider="provider-a", plan="small",
        )  # fmt: skip
    return server


def _month_rows(month: date) -> list[tuple]:
    # guard: unscoped-ok: test
    found = ServerCostMonth.objects.filter(month=month).order_by("server__label", "currency")
    return list(found.values_list("server__label", "client_id", "currency", "amount_minor", "days_counted"))


def _events() -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action="finance.cost_months_computed").order_by("seq"))  # guard: unscoped-ok


@pytest.fixture
def fleet(db):
    client = make_client()
    whole = _server(datetime(2025, 1, 1, tzinfo=UTC), [(date(2025, 1, 1), "30.00", "XXX", "month")], label="a-whole",
                    client=client)  # fmt: skip
    # created 15 June 23:00 UTC: 16 June in Cairo
    late = _server(datetime(2025, 6, 15, 23, 0, tzinfo=UTC), [(date(2025, 6, 16), "120.00", "XXX", "year")],
                   label="b-late")  # fmt: skip
    gone = _server(datetime(2025, 1, 1, tzinfo=UTC), [(date(2025, 1, 1), "30.00", "XXX", "month")], label="c-gone",
                   archived_at=datetime(2025, 6, 10, 12, 0, tzinfo=UTC))  # fmt: skip
    moved = _server(
        datetime(2025, 1, 1, tzinfo=UTC),
        [(date(2025, 1, 1), "30.00", "XXX", "month"), (date(2025, 6, 16), "60.00", "XTS", "month")],
        label="d-moved",
        client=client,
    )
    _server(datetime(2025, 1, 1, tzinfo=UTC), [(date(2025, 1, 1), None, "", "")], label="e-free")
    make_server(label="f-new")  # no history: no cost recorded yet
    return client, whole, late, gone, moved


def test_compute_month_writes_one_row_per_server_and_currency(fleet):
    client, *_ = fleet
    assert server_costs.compute_month(JUNE) == 5
    assert _month_rows(JUNE) == [
        ("a-whole", client.pk, "XXX", 3000, 30),
        ("b-late", None, "XXX", 500, 15),  # inventory: no client
        ("c-gone", None, "XXX", 1000, 10),
        ("d-moved", client.pk, "XTS", 3000, 15),
        ("d-moved", client.pk, "XXX", 1500, 15),
    ]
    (event,) = _events()
    assert (event.actor_label, event.actor_id) == ("system", None)
    assert event.details == {"month": "2025-06", "rows": 5}
    assert (event.target_type, event.target_id) == ("cost_month", "2025-06")


def test_a_re_run_replaces_the_month_and_nothing_else(fleet):
    _client, whole, *_ = fleet
    server_costs.compute_month(JUNE)
    server_costs.compute_month(date(2025, 5, 1))
    first = _month_rows(JUNE)
    may = _month_rows(date(2025, 5, 1))
    assert server_costs.compute_month(JUNE) == 5
    assert _month_rows(JUNE) == first and _month_rows(date(2025, 5, 1)) == may
    Server.objects.filter(pk=whole.pk).update(client=None)  # guard: unscoped-ok: test (the assignment changed)
    server_costs.compute_month(JUNE)
    assert _month_rows(JUNE)[0] == ("a-whole", None, "XXX", 3000, 30)
    assert ServerCostMonth.objects.filter(month=JUNE).count() == 5  # guard: unscoped-ok: test
    assert [e.details["rows"] for e in _events()] == [5, 3, 5, 5]


def test_a_failed_re_run_keeps_the_rows_it_would_replace(fleet, monkeypatch):
    server_costs.compute_month(JUNE)
    before = list(ServerCostMonth.objects.filter(month=JUNE).order_by("pk").values())  # guard: unscoped-ok: test

    def broken(*args, **kwargs):
        raise DatabaseError("the audit write failed")

    monkeypatch.setattr(server_costs.audit, "record", broken)
    with pytest.raises(DatabaseError):
        server_costs.compute_month(JUNE)
    assert list(ServerCostMonth.objects.filter(month=JUNE).order_by("pk").values()) == before  # guard: unscoped-ok


def test_an_open_month_is_not_computed(fleet):
    for month in (server_costs.cairo_today().replace(day=1), date(2999, 1, 1)):
        with pytest.raises(MonthNotClosed):
            server_costs.compute_month(month)
    assert not ServerCostMonth.objects.exists() and _events() == []  # guard: unscoped-ok: test


def test_an_empty_fleet_writes_no_row_but_is_recorded(db):
    assert server_costs.compute_month(JUNE) == 0
    assert [e.details for e in _events()] == [{"month": "2025-06", "rows": 0}]


def test_the_host_command_runs_one_month(fleet, capsys):
    call_command("finance_cost_months", "--month", "2025-06")
    out = capsys.readouterr().out
    assert "2025-06: 5 row(s)" in out and "3000" not in out
    (event,) = _events()
    assert event.actor_label == "host"
    for bad in ("2025-13", "june", "2999-01"):
        with pytest.raises(CommandError):
            call_command("finance_cost_months", "--month", bad)
    assert len(_events()) == 1


def test_the_beat_task_computes_the_last_closed_month(fleet):
    tasks.compute_server_cost_months()
    (event,) = _events()
    assert event.details["month"] == f"{server_costs.last_closed_month():%Y-%m}"


def test_the_audit_event_carries_no_amount(fleet):
    server_costs.compute_month(JUNE)
    (event,) = _events()
    assert set(event.details) == {"month", "rows"}
    assert all(text not in without_random_values(str(event.details)) for text in ("3000", "30.00", "XXX", "XTS"))
