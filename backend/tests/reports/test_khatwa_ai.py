"""``GET /api/reports/khatwa-ai/`` (docs/design/reports.md §4). "Today" is 15 December 2026."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.utils import timezone

from aireviewer import clients_tab
from aireviewer.models import AiPlan, AiSettings, AiUsageMonth
from finance import services as finance
from fleet.models import Client
from monitoring.models import BusinessDay
from reports import views
from tests.aireviewer.conftest import (  # noqa: F401  (the shared fixtures)
    ALL_KEYS,
    clock,
    fake,
    link,
    unthrottled_step_ups,
)
from tests.fleet.conftest import live_client, make_server, out_of_totals
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db
PATH = "/api/reports/khatwa-ai/"
TODAY = date(2026, 12, 15)
NEEDS = ("clients.business_metrics", "aireviewer.view", "aireviewer.costs")
USD, MINUTE = 1_000_000, 60_000


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(finance, "cairo_today", lambda now=None: TODAY)
    monkeypatch.setattr(clients_tab, "service_today", lambda: TODAY)
    real = views.parse_period
    monkeypatch.setattr(views, "parse_period", lambda params: real(params, TODAY))


@pytest.fixture
def reader(db, clock):  # noqa: F811
    return sign_in(clock, "ai.reader@example.test", {**ALL_KEYS, "clients.business_metrics": "all"})


def client_named(name: str, since: date = date(2026, 1, 1)):
    row = live_client(since, name=name)
    row.server = make_server(client=row)
    return row


def say(client, day: date, minutes, attempts, score=None, students=10, active=40) -> None:
    # guard: unscoped-ok: test
    BusinessDay.objects.create(
        client=client, day=day, server=client.server, sampled_at=timezone.now(), active_30d=active,
        speaking_minutes=minutes, speaking_attempts=attempts, speaking_score_avg=score, speaking_students_30d=students,
    )  # fmt: skip


def read(reader, query: str = "") -> dict:
    answer = reader.get(PATH + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


@pytest.mark.parametrize("missing", NEEDS)
def test_it_needs_the_numbers_and_the_money(clock, missing):  # noqa: F811
    held = {key: "all" for key in NEEDS if key != missing}
    assert sign_in(clock, "less@example.test", held).get(PATH).status_code == 403


def test_the_platforms_numbers_and_the_same_days_before(reader):
    one, two = client_named("One"), client_named("Two")
    say(one, date(2026, 11, 3), 10.5, 20, 50.0)
    say(one, date(2026, 11, 28), 99, 99, 99.0)  # after the 15th: not compared
    say(one, date(2026, 12, 2), 6, 30, 60.0)
    say(one, TODAY, 10, 10, 80.0, students=12, active=48)
    say(two, TODAY, 5, 0, None, students=3, active=52)
    data = read(reader)
    assert data["minutes"] == {"count": 21, "previous": 10.5, "change_bp": 10_000, "compared_clients": 2}
    assert (data["attempts"]["count"], data["attempts"]["previous"]) == (40, 20)
    assert data["score"] == {"average": 65.0, "previous": 50.0}  # 30 recordings at 60 and 10 at 80
    assert data["students"] == {"count": 15, "share_of_active_bp": 1_500}
    days = {row["day"]: row for row in data["by_day"]}
    assert len(days) == 15 and days["2026-12-15"]["minutes"] == 15 and days["2026-12-03"]["minutes"] is None
    assert [row["minutes"] for row in data["by_month"]] == [None, None, None, None, 109.5, 21]
    assert [(row["client"]["name"], row["minutes"], row["subscribed"]) for row in data["by_client"]] == [
        ("One", 16, False), ("Two", 5, False),
    ]  # fmt: skip


def test_the_page_opens_while_the_service_is_off(reader):
    say(client_named("One"), TODAY, 5, 9)
    data = read(reader)
    assert data["money"]["why"] == data["minutes_left"]["why"] == "ai_reviewer_off"
    assert data["money"]["totals"] is None and data["minutes_left"]["clients"] is None
    assert data["minutes"]["count"] == 5


def test_and_while_it_does_not_answer(reader, fake):  # noqa: F811
    fake.fail[("GET", "/admin/tenants")] = fake.fail[("GET", "/admin/reports/extra-requests")] = (500, b"{}")
    fake.fail[("GET", "/admin/extra-requests")] = (500, b"{}")
    data = read(reader)
    assert data["money"]["why"].startswith("ai_reviewer_") and data["minutes_left"]["why"].startswith("ai_reviewer_")


def test_the_money_is_the_money_tabs_and_the_minutes_run_out(reader, clock, fake):  # noqa: F811
    one, quiet = client_named("One"), client_named("Quiet")
    tenants = {}
    for client in (one, quiet):
        made = link(reader, clock, client)
        tenants[client.pk] = next(row for row in fake.tenants.values() if row["id"] == made["tenant"]["id"])
        tenants[client.pk]["pool_ms"] = 1_000 * MINUTE
        # guard: unscoped-ok: test
        if not AiPlan.objects.filter(client=client).exists():
            AiPlan.objects.create(  # guard: unscoped-ok: test
                client=client, starts_on=date(2026, 1, 1), version=1, kind="custom", price_micro=310 * USD,
                pool_ms=1_000 * MINUTE, created_by=reader.user,
            )  # fmt: skip
    # guard: unscoped-ok: test
    AiSettings.objects.create(
        version=1, starts_on=date(2026, 1, 1), server_month_micro=31 * USD, break_even_ms=1, created_by=reader.user
    )
    fake.add_cost(tenants[one.pk], speech=40 * USD, attempts=100, billed_ms=750 * MINUTE)
    fake.add_usage(tenants[one.pk], cycle_start="2026-12-01", billed_ms=750 * MINUTE)
    data = read(reader)
    tab = reader.get("/api/ai-reviewer/money/?period=custom&from=2026-12-01&to=2026-12-15").json()
    assert data["money"]["why"] is None and data["money"]["totals"] == tab["totals"]
    mine = {row["client"]["name"]: row for row in data["by_client"]}
    assert mine["One"]["money"]["provider_micro"] == 40 * USD and mine["One"]["minutes"] is None
    assert (data["subscribed"], data["measured"]) == (2, 0)
    left = data["minutes_left"]["clients"]
    assert [row["client"]["name"] for row in left] == ["One", "Quiet"]
    # 750 minutes in 15 days, 250 left: 5 days more
    assert (left[0]["left_ms"], left[0]["runs_out_on"]) == (250 * MINUTE, "2026-12-20")
    assert (left[1]["runs_out_on"], left[1]["renews_on"]) == (None, "2027-01-01")
    alone = read(reader, f"?client={one.pk}")
    assert alone["money"]["totals"]["provider_micro"] == 40 * USD and list(alone["money"]["clients"]) == [str(one.pk)]
    assert alone["subscribed"] == 1 and len(alone["minutes_left"]["clients"]) == 1


def test_what_a_minute_costs_us_by_month(reader):
    one = client_named("One")
    for start, cost, minutes, hours in (
        (date(2026, 11, 5), 100, 1, 9),
        (date(2026, 11, 5), 60_000, 2, 1),  # the cycle's newest reading
        (date(2026, 12, 5), 25_000, 1, 1),
    ):
        # guard: unscoped-ok: test
        AiUsageMonth.objects.create(
            client=one, period_start=start, attempts=1, billed_ms=minutes * MINUTE, cost_micro_usd=cost,
            storage_bytes=0, read_at=timezone.now() - timedelta(hours=hours),
        )  # fmt: skip
    found = {row["month"]: row["micro_usd"] for row in read(reader)["provider_cost_per_minute"]}
    assert (found["2026-10"], found["2026-11"], found["2026-12"]) == (None, 30_000, 25_000)


def test_a_long_period_is_by_month_only(reader):
    say(client_named("One"), date(2026, 3, 1), 5, 9)
    data = read(reader, "?period=this_year")
    assert data["by_day"] == [] and len(data["by_month"]) == 12
    assert read(reader, "?period=lifetime")["period"]["from"] == "2026-03-01"


def test_a_client_that_is_not_counted_changes_no_total(reader):
    one = client_named("One")
    say(one, date(2026, 11, 3), 10, 20, 50.0)
    say(one, TODAY, 20, 30, 60.0)
    pages = ("", "?period=lifetime")
    before = [read(reader, query) for query in pages]
    for row in out_of_totals():
        row.server = make_server(client=row)
        for day in (date(2025, 5, 1), date(2026, 11, 3), TODAY):  # a trial's first day begins no lifetime
            say(row, day, 500, 700, 99.0, students=90, active=100)
    assert [read(reader, query) for query in pages] == before


def test_a_client_that_went_live_since_is_neither_growth_nor_its_trial_a_fall(reader):
    one, newer = client_named("One"), client_named("Newer", date(2026, 12, 10))
    say(one, date(2026, 11, 3), 10, 20, 50.0)
    say(one, TODAY, 15, 30, 60.0)
    say(newer, date(2026, 11, 3), 900, 900, 99.0)  # on trial
    say(newer, date(2026, 12, 9), 900, 900, 99.0)
    say(newer, date(2026, 12, 11), 100, 10, 60.0)
    data = read(reader)
    assert data["minutes"] == {"count": 115, "previous": 10, "change_bp": 5_000, "compared_clients": 1}
    assert (data["attempts"]["count"], data["attempts"]["change_bp"]) == (40, 5_000)
    assert data["score"] == {"average": 60.0, "previous": 50.0}
    assert [row["minutes"] for row in data["by_month"]][-2:] == [10, 115]
    assert {row["client"]["name"]: row["minutes"] for row in data["by_client"]} == {"One": 15, "Newer": 100}
    then = read(reader, "?period=last_month")
    assert [row["client"]["name"] for row in then["by_client"]] == ["One"]


def test_one_client_that_is_not_counted_has_its_own_numbers_and_says_so(reader):
    for row in out_of_totals():
        row.server = make_server(client=row)
        say(row, date(2026, 11, 3), 10, 20, 50.0)
        say(row, TODAY, 15, 30, 60.0)
        data = read(reader, f"?client={row.pk}")
        assert (data["client"]["counted"], data["client"]["counted_from"]) == (False, None)
        assert data["minutes"] == {"count": 15, "previous": 10, "change_bp": 5_000, "compared_clients": 1}
        assert [(line["counted"], line["minutes"]) for line in data["by_client"]] == [(False, 15)]
        assert read(reader, f"?client={row.pk}&period=lifetime")["period"]["from"] == "2026-11-03"


def test_the_ai_money_of_a_client_that_is_not_counted_is_real(reader, clock, fake):  # noqa: F811
    trial, quiet, _, gone = out_of_totals()
    Client.objects.filter(pk=gone.pk).update(status="active")  # it leaves after it used the AI
    for client in (trial, quiet, gone):
        made = link(reader, clock, client)
        tenant = next(row for row in fake.tenants.values() if row["id"] == made["tenant"]["id"])
        if client in (trial, gone):
            fake.add_cost(tenant, speech=40 * USD, attempts=100, billed_ms=750 * MINUTE)
    Client.objects.filter(pk=gone.pk).update(status="archived")
    data = read(reader)
    assert data["money"]["totals"]["provider_micro"] == 80 * USD
    assert (data["subscribed"], data["minutes_left"]["clients"]) == (0, [])
    rows = [(row["client"]["name"], row["counted"], row["minutes"]) for row in data["by_client"] if row["money"]]
    assert rows == [("Gone", False, None), ("Trial", False, None)]
    assert data["by_client"][0]["money"]["provider_micro"] == 40 * USD
