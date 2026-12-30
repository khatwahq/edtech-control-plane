"""``GET /api/reports/overview/`` (docs/design/reports.md §6). "Today" is 15 December 2026, Cairo."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from expenses import profit_loss
from finance import services as finance
from fleet.models import Client
from monitoring.models import BackupRun, BusinessDay
from notifications.models import Alert
from reports import khatwa_ai, views
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.expenses.test_profit_loss import Books
from tests.finance.test_revenue import invoice as make_invoice
from tests.fleet.conftest import live_client, make_client, make_server, uncounted_clients
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db
PATH = "/api/reports/overview/"
TODAY = date(2026, 12, 15)
NUMBERS = "clients.business_metrics"
EVERY = (
    NUMBERS, "finance.revenue", "finance.view", "finance.expenses.view", "servers.view", "alerts.view",
    "aireviewer.view", "aireviewer.costs",
)  # fmt: skip


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(profit_loss, "cairo_today", lambda now=None: TODAY)
    monkeypatch.setattr(finance, "cairo_today", lambda now=None: TODAY)
    real = views.parse_period
    monkeypatch.setattr(views, "parse_period", lambda params: real(params, TODAY))


@pytest.fixture
def reader(db, clock):  # noqa: F811
    return sign_in(clock, "overview.reader@example.test", dict.fromkeys(EVERY, "all"))


@pytest.fixture
def books(reader):
    held = Books(reader.user)
    held.client = live_client(name="Books")
    return held


def at(day: int, month: int = 12) -> datetime:
    return timezone.make_aware(datetime(2026, month, day, 12))


def client_since(name: str, month: int = 1) -> Client:
    row = live_client(date(2026, month, 1), name=name)
    row.server = make_server(client=row, label=f"server of {name}", status="ready")
    return row


def say(client, day: date, students=100, week=40, month=60) -> None:
    # guard: unscoped-ok: test
    BusinessDay.objects.create(
        client=client, day=day, server=client.server, sampled_at=timezone.now(), students_total=students,
        active_7d=week, active_30d=month,
    )  # fmt: skip


def read(reader, query: str = "") -> dict:
    answer = reader.get(PATH + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


def items(data: dict) -> dict:
    return {row["code"]: row for row in data["attention"]["items"]}


def test_without_the_numbers_there_is_no_page(clock):  # noqa: F811
    held = {key: "all" for key in EVERY if key != NUMBERS}
    assert sign_in(clock, "less@example.test", held).get(PATH).status_code == 403


def test_with_the_numbers_alone_the_rest_is_hidden_and_said_so(clock):  # noqa: F811
    one = client_since("One")
    say(one, TODAY, week=14)
    data = read(sign_in(clock, "numbers@example.test", {NUMBERS: "all"}))
    assert [row["active_share_bp"] for row in data["week"]["few_active"]] == [1_400]  # the numbers are enough for it
    assert data["money"] == data["khatwa_ai"] == data["week"]["collected"] == {"hidden": True}
    assert data["attention"]["hidden"] == ["money", "client_health", "backups"] and data["attention"]["items"] == []
    assert data["students"]["active_30d"] == 60


@pytest.mark.parametrize(
    ("missing", "block"),
    [("finance.expenses.view", "money"), ("finance.revenue", "money"), ("aireviewer.costs", "khatwa_ai")],
)
def test_a_block_needs_its_own_pages_permission(clock, missing, block):  # noqa: F811
    data = read(sign_in(clock, "less@example.test", {key: "all" for key in EVERY if key != missing}))
    assert data[block] == {"hidden": True}


def test_the_money_is_the_money_pages(reader, books):
    books.pay(date(2026, 11, 10), 10_000, "lms")
    books.pay(date(2026, 12, 10), 40_000, "lms")
    books.pay(date(2026, 12, 11), 10_000, "khatwa_ai")
    books.spend(date(2026, 12, 3), 20_000)
    data, page = read(reader)["money"], reader.get("/api/reports/money/").json()
    assert data["collected"] == page["collected"] and data["collected"]["amount_minor"] == 50_000
    assert data["profit"] == page["profit"]["cards"]["profit"] and data["profit"]["amount_minor"] == 30_000
    last = data["by_month"][-1]
    assert (last["month"], last["expenses_minor"], last["profit_minor"]) == ("2026-12", 20_000, 30_000)
    assert sum(data["by_kind"].values()) == 60_000 and data["by_kind"]["khatwa_ai"] == 10_000
    assert data["recurring"]["month"] == "2026-12" and data["recurring"]["amount_minor"] == 0


def test_the_largest_clients_and_the_others(reader, books):
    for n in range(7):
        books.client = make_client(name=f"Client {n}")
        books.pay(date(2026, 12, 2), 1_000 * (n + 1), "lms")
    found = read(reader)["money"]["by_client"]
    assert [row["amount_minor"] for row in found["rows"]] == [7_000, 6_000, 5_000, 4_000, 3_000]
    assert found["others"] == {"clients": 2, "amount_minor": 3_000}
    assert (found["rows"][0]["share_bp"], found["top_share_bp"]) == (2_500, 6_429)


def test_the_students_and_a_client_that_only_began_to_report(reader):
    one, two = client_since("One"), client_since("Two", month=11)
    client_since("Silent", month=12)
    say(one, date(2026, 11, 14), month=50)
    say(one, TODAY, month=60, week=20)
    say(two, TODAY, month=500, week=100)
    data = read(reader)
    found = data["students"]
    assert (found["active_30d"], found["active_7d"], found["students"]) == (560, 120, 200)
    assert (found["measured"], found["clients"]) == (2, 3)
    assert found["change"] == {"clients": 1, "count": 10, "change_bp": 2_000}  # 50 to 60, without the 500
    weeks = found["by_week"]
    assert len(weeks) == 8 and weeks[-1] == {"day": "2026-12-15", "active_30d": 560, "active_7d": 120, "measured": 2}
    assert weeks[-2]["active_30d"] is None  # nobody reported: not zero
    clients = data["clients"]
    assert (clients["count"], clients["reported_today"]) == (3, 2)
    assert [row["clients"] for row in clients["by_month"]] == [1, 1, 1, 1, 2, 3]


def test_what_needs_a_person_today_whatever_the_period(reader, books):
    losing, silent = client_since("Losing"), client_since("Silent")
    say(client_since("New"), TODAY, students=0, week=0, month=0)  # it did report
    say(losing, TODAY - timedelta(days=30), month=100)
    say(losing, TODAY, month=69)
    say(silent, date(2026, 12, 6))
    make_invoice(losing, reader.user, issued_on=date(2026, 11, 18), currency="EGP", total=1_850)
    # guard: unscoped-ok: test
    Alert.objects.create(
        kind="backup.stale",
        severity="warning",
        subject_type="server",
        subject_id=silent.server.pk,
        dedupe="b",
        text="x",
    )
    for stamp, ok in ((at(12), True), (at(14), False)):
        # guard: unscoped-ok: test
        BackupRun.objects.create(server=silent.server, kind="nightly", stamp=stamp, ok=ok, reported_at=stamp)
    data = read(reader, "?period=last_month")
    assert data["attention"]["as_of"] == "2026-12-15" and data["attention"]["hidden"] == []
    found = items(data)
    assert found["losing_students"]["rows"] == [
        {"client": {"id": str(losing.pk), "name": "Losing"}, "growth_bp": -3_100}
    ]
    assert found["invoice_late"]["count"] == 1 and found["invoice_late"]["rows"][0]["days"] == 13
    reports = {row["client"]["name"]: row["last_report"] for row in found["no_report"]["rows"]}
    assert reports == {"Books": None, "Silent": "2026-12-06"}
    backup = found["backup"]["rows"][0]
    assert backup["server"]["label"] == "server of Silent" and datetime.fromisoformat(backup["last_ok_at"]) == at(12)


def test_the_week_in_facts(reader, books):
    up, down, quiet = client_since("Up"), client_since("Down"), client_since("Quiet")
    for row, then, now, week in ((up, 100, 190, 60), (down, 100, 95, 60), (quiet, 100, 100, 14)):
        say(row, TODAY - timedelta(days=7), month=then)
        say(row, TODAY, month=now, week=week)
    books.pay(date(2026, 12, 8), 99, "lms")  # the day before the 7 days
    books.pay(date(2026, 12, 9), 30_000, "lms")
    week = read(reader)["week"]
    assert (week["from"], week["to"]) == ("2026-12-09", "2026-12-15")
    assert (week["collected"]["amount_minor"], week["collected"]["clients"]) == (30_000, 1)
    assert week["collected"]["rows"][0]["client"]["name"] == "Books"
    assert (week["students"]["change"], week["students"]["clients"]) == (85, 3)
    assert [(row["client"]["name"], row["change"]) for row in week["students"]["most"]] == [("Up", 90)]
    assert [(row["client"]["name"], row["active_share_bp"]) for row in week["few_active"]] == [("Quiet", 1_400)]


def test_the_ai_money_or_why_it_is_not_known(reader, monkeypatch):
    assert read(reader)["khatwa_ai"]["why"] == "ai_reviewer_off"
    totals = {"revenue_micro": 950, "cost_micro": 257, "profit_micro": 693, "margin_bp": 7_295, "azure_micro": 1}
    monkeypatch.setattr(
        khatwa_ai.ai, "money_report", lambda user, period: ({"totals": totals, "clients": [], "incomplete": []}, None)
    )
    found = read(reader)["khatwa_ai"]
    assert (found["why"], found["margin_bp"], found["cost_micro"]) == (None, 7_295, 257)
    assert "azure_micro" not in found


def test_one_client(reader, books):
    one, two = client_since("One"), client_since("Two")
    say(one, TODAY, month=10)
    say(two, TODAY, month=20)
    books.pay(date(2026, 12, 10), 5_000, "lms")
    data = read(reader, f"?client={one.pk}")
    assert data["students"]["active_30d"] == 10 and data["clients"]["count"] == 1
    assert data["money"]["collected"]["amount_minor"] == 0
    assert data["money"]["profit"] is None and data["money"]["profit_why"] == "company_wide"
    assert reader.get(f"{PATH}?client=nobody").status_code == 400


def test_an_empty_panel_and_a_lifetime(reader):
    for query in ("", "?period=lifetime"):
        data = read(reader, query)
        assert data["students"]["active_30d"] is None and data["week"]["students"]["change"] is None
        assert data["money"]["by_client"]["top_share_bp"] is None


def test_the_queries_do_not_grow(reader, books):
    def cost() -> int:
        with CaptureQueriesContext(connection) as seen:
            read(reader)
        return len(seen)

    def add(name: str) -> None:
        row = client_since(name)
        say(row, TODAY - timedelta(days=7))
        say(row, TODAY)
        make_invoice(row, reader.user, issued_on=date(2026, 11, 18), currency="EGP", total=100)
        books.client = row
        books.pay(date(2026, 12, 10), 100, "lms")
        # guard: unscoped-ok: test
        Alert.objects.create(
            kind="backup.stale",
            severity="warning",
            subject_type="server",
            subject_id=row.server.pk,
            dedupe=name,
            text="x",
        )

    add("One")
    before = cost()
    for name in ("Two", "Three", "Four"):
        add(name)
    assert cost() == before


def test_a_client_that_is_not_counted_changes_no_total(reader, books):
    one = client_since("One")
    for day, month in ((date(2026, 11, 14), 50), (TODAY - timedelta(days=7), 55), (TODAY, 60)):
        say(one, day, month=month)
    before = read(reader)
    others = uncounted_clients()
    for row in others:
        row.server = make_server(client=row, label=f"server of {row.name}", status="ready")
        for day, month in ((date(2026, 11, 14), 900), (TODAY - timedelta(days=7), 900), (TODAY, 100)):
            say(row, day, students=1_000, week=10, month=month)  # it loses students and few are active
    assert read(reader) == before and before["clients"]["count"] == 2
    books.client = others[0]
    books.pay(date(2026, 12, 10), 7_000, "lms")
    data = read(reader)
    assert (
        data["money"]["collected"]["amount_minor"] == data["week"]["collected"]["amount_minor"] == 7_000
    )  # real money
    assert data["students"] == before["students"] and data["clients"] == before["clients"]


def test_a_client_that_went_live_since_is_no_growth_and_its_trial_is_nowhere(reader):
    one, newer = client_since("One"), live_client(date(2026, 12, 10), name="Newer")
    newer.server = make_server(client=newer, label="server of Newer", status="ready")
    for day, month in ((date(2026, 11, 14), 50), (TODAY - timedelta(days=7), 58), (TODAY, 60)):
        say(one, day, month=month)
    for day in (date(2026, 11, 14), TODAY - timedelta(days=7)):
        say(newer, day, students=900, month=900)  # on trial
    say(newer, TODAY, students=30, week=1, month=20)
    data = read(reader)
    found = data["students"]
    assert (found["active_30d"], found["students"], found["measured"], found["clients"]) == (80, 130, 2, 2)
    assert found["change"] == {"clients": 1, "count": 10, "change_bp": 2_000}
    assert found["by_week"][-2]["active_30d"] == 58 and found["by_week"][-2]["measured"] == 1
    assert [row["clients"] for row in data["clients"]["by_month"]] == [1, 1, 1, 1, 1, 2]
    assert (data["week"]["students"]["change"], data["week"]["students"]["clients"]) == (2, 1)
    assert "losing_students" not in items(data)
    then = read(reader, "?period=last_month")
    assert (then["students"]["clients"], then["clients"]["count"]) == (1, 2)


def test_one_client_that_is_not_counted_has_its_own_numbers_and_says_so(reader):
    for row in uncounted_clients():
        row.server = make_server(client=row, label=f"server of {row.name}", status="ready")
        say(row, date(2026, 11, 14), month=50)
        say(row, TODAY)
        data = read(reader, f"?client={row.pk}")
        assert (data["client"]["counted"], data["client"]["counted_from"]) == (False, None)
        assert (data["clients"]["count"], data["students"]["clients"], data["students"]["active_30d"]) == (1, 1, 60)
        assert data["students"]["change"]["count"] == 10


def test_a_backup_alert_and_a_late_invoice_are_shown_whoever_the_client_is(reader):
    trial = uncounted_clients()[0]
    server = make_server(client=trial, label="server of a trial", status="ready")
    make_invoice(trial, reader.user, issued_on=date(2026, 11, 18), currency="EGP", total=1_850)
    # guard: unscoped-ok: test
    Alert.objects.create(
        kind="backup.stale", severity="warning", subject_type="server", subject_id=server.pk, dedupe="b", text="x"
    )
    found = items(read(reader))
    assert (found["invoice_late"]["count"], found["backup"]["count"]) == (1, 1) and "no_report" not in found
