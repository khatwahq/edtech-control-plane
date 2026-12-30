"""``GET /api/reports/money/`` (docs/design/reports.md §2). "Today" is 15 December 2026, Cairo. Amounts are made up, in
``EGP`` and ``XTS`` (one XTS is 50 EGP in November and has no rate in December)."""

from __future__ import annotations

from datetime import date

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from expenses import profit_loss
from finance import services as finance
from finance.models import PaymentAllocation
from monitoring.models import BusinessDay
from reports import views
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.expenses.test_profit_loss import Books
from tests.finance.test_revenue import credit
from tests.finance.test_revenue import invoice as make_invoice
from tests.fleet.conftest import live_client, make_client, make_server, uncounted_clients
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db
PATH = "/api/reports/money/"
TODAY = date(2026, 12, 15)
KEYS = ("finance.revenue", "clients.business_metrics", "finance.expenses.view")


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(profit_loss, "cairo_today", lambda now=None: TODAY)
    monkeypatch.setattr(finance, "cairo_today", lambda now=None: TODAY)
    real = views.parse_period
    monkeypatch.setattr(views, "parse_period", lambda params: real(params, TODAY))


@pytest.fixture
def reader(db, clock):  # noqa: F811
    return sign_in(clock, "reports.reader@example.test", dict.fromkeys(KEYS, "all"))


@pytest.fixture
def books(reader):
    held = Books(reader.user)
    held.client = live_client()
    return held


def read(reader, query: str = "") -> dict:
    answer = reader.get(PATH + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


def bill(books, day: date, total: int, *, currency="EGP", client=None, **fields):
    return make_invoice(client or books.client, books.user, issued_on=day, total=total, currency=currency, **fields)


def students(client, day: date, count: int) -> None:
    # guard: unscoped-ok: test
    BusinessDay.objects.create(
        client=client, day=day, server=make_server(client=client), sampled_at=timezone.now(), students_total=count
    )


def settle(books, held, day: date) -> None:
    paid = books.pay(day, held.total_minor, "lms", currency=held.currency)
    # guard: unscoped-ok: test
    PaymentAllocation.objects.create(
        payment=paid, invoice=held, amount_minor=held.total_minor, recorded_by=books.user, recorded_at=timezone.now()
    )


@pytest.mark.parametrize("missing", KEYS)
def test_it_needs_what_the_profit_and_loss_needs(clock, missing):  # noqa: F811
    held = dict.fromkeys((key for key in KEYS if key != missing), "all")
    assert sign_in(clock, "less@example.test", held).get(PATH).status_code == 403


def test_a_month_under_way_is_compared_with_the_same_days(reader, books):
    books.pay(date(2026, 11, 10), 40_000, "lms")
    books.pay(date(2026, 11, 20), 99_000, "lms")  # after the 15th: not compared
    books.pay(date(2026, 12, 3), 60_000, "lms")
    books.pay(date(2026, 12, 4), 10_000, "lms", kind="refund")
    bill(books, date(2026, 12, 2), 80_000)
    credit(bill(books, date(2026, 11, 2), 20_000), books.user, issued_on=date(2026, 12, 5), amount=5_000)
    bill(books, date(2026, 12, 2), 7_000, status="void")
    data = read(reader)
    assert data["period"] == {"name": "this_month", "from": "2026-12-01", "to": "2026-12-15"}
    assert (data["compared_with"]["from"], data["compared_with"]["to"]) == ("2026-11-01", "2026-11-15")
    assert data["collected"] == {
        "amount_minor": 50_000, "without_rate": [], "previous_minor": 40_000, "change_bp": 2_500,
    }  # fmt: skip
    assert (data["invoiced"]["amount_minor"], data["invoiced"]["previous_minor"]) == (75_000, 20_000)
    assert data["months"] == ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]
    november = data["by_month"][4]
    assert (november["collected"]["amount_minor"], november["invoiced"]["amount_minor"]) == (139_000, 20_000)


def test_another_currency_counts_by_a_stored_rate_or_stands_apart(reader, books):
    books.rate(date(2026, 11, 1), "50")
    books.pay(date(2026, 11, 5), 100, "lms", currency="XTS")
    books.pay(date(2026, 12, 5), 300, "lms", currency="XTS")
    books.pay(date(2026, 12, 6), 200, "lms", currency="XTS", fx_rate=60)
    data = read(reader)
    unit = finance.to_egp(100, "XTS", 1)
    assert data["collected"]["previous_minor"] == 50 * unit
    assert data["collected"]["amount_minor"] == 60 * 2 * unit
    [left] = data["collected"]["without_rate"]
    assert (left["currency"], left["amount_minor"]) == ("XTS", 300)
    assert data["by_client"][0]["margin_bp"] is None


def test_the_money_agrees_with_the_profit_and_loss(reader, books):
    books.rate(date(2026, 11, 1), "48.37")
    for day, amount, currency in ((8, 1_234, "XTS"), (9, 77_701, "EGP"), (28, 999, "XTS")):
        books.pay(date(2026, 11, day), amount, "lms", currency=currency)
    books.spend(date(2026, 11, 9), 30_000, [("lms", 10_000), ("", 20_000)])
    data = read(reader, "?period=last_month")
    book = reader.get("/api/finance/profit-and-loss/?period=last_month").json()["converted"]["total"]
    assert data["collected"]["amount_minor"] == book["revenue_minor"]
    assert data["profit"]["cards"]["profit"]["amount_minor"] == book["profit_minor"]
    assert data["profit"]["cards"]["expenses"]["amount_minor"] == 30_000
    months = data["profit"]["by_month"]
    assert months[-1]["month"] == "2026-11" and months[-1]["running_minor"] == book["profit_minor"]
    assert [row["amount_minor"] for row in data["profit"]["expenses_by_category"]] == [30_000]


def test_what_is_owed_by_age(reader, books):
    # due 14 days after the issue
    for day, total in ((date(2026, 12, 10), 1), (date(2026, 11, 20), 20), (date(2026, 10, 20), 300), (date(2026, 8, 1), 4_000)):  # noqa: E501  # fmt: skip
        bill(books, day, total)
    settle(books, bill(books, date(2026, 8, 1), 9_999), date(2026, 8, 3))
    owed = read(reader, "?period=last_month")["owed"]
    assert (owed["as_of"], owed["amount_minor"]) == ("2026-12-15", 4_321)
    assert (owed["overdue"]["amount_minor"], owed["overdue"]["invoices"]) == (4_320, 3)
    assert [(row["age"], row["invoices"], row["amount_minor"]) for row in owed["ages"]] == [
        ("0_30", 1, 20), ("31_60", 1, 300), ("over_60", 1, 4_000),
    ]  # fmt: skip
    assert owed["latest"][0]["days"] == (TODAY - date(2026, 8, 15)).days


def test_days_to_pay(reader, books):
    settle(books, bill(books, date(2026, 11, 1), 100), date(2026, 11, 20))
    settle(books, bill(books, date(2026, 12, 1), 100), date(2026, 12, 2))
    settle(books, bill(books, date(2026, 12, 5), 100), date(2026, 12, 1))  # ahead
    bill(books, date(2026, 12, 6), 100)
    found = read(reader)["days_to_pay"]
    assert (found["days"], found["invoices"], found["unpaid"]) == (7, 3, 1)
    assert [(row["client"]["name"], row["days"]) for row in found["by_client"]] == [(books.client.name, 7)]


def test_what_the_money_was_for(reader, books):
    day = date(2026, 12, 2)
    books.pay(day, 1, purpose="upfront")
    books.pay(day, 20, purpose="revenue_share")
    books.pay(day, 300, "khatwa_ai", purpose="other")
    books.pay(day, 4_000, purpose="other")
    books.pay(day, 50_000)
    row = read(reader)["by_kind"][-1]
    kinds = {name: value["amount_minor"] for name, value in row.items() if name != "month"}
    assert kinds == {
        "upfront": 1, "revenue_share": 20, "khatwa_ai": 300, "vstream": 0, "other": 4_000, "untagged": 50_000,
    }  # fmt: skip


def test_each_client_and_its_margin(reader, books):
    other = make_client(name="Second")
    books.pay(date(2026, 12, 2), 10_000, "lms")
    books.spend(date(2026, 12, 3), 2_500, [("", 2_500)])
    books.client, first = other, books.client
    books.pay(date(2026, 11, 2), 3_000, "lms")
    rows = {row["client"]["id"]: row for row in read(reader)["by_client"]}
    one, two = rows[str(first.pk)], rows[str(other.pk)]
    assert (one["by_month"], one["cost_minor"], one["margin_bp"]) == ([0, 0, 0, 0, 0, 10_000], 2_500, 7_500)
    assert (two["amount_minor"], two["cost_minor"], two["margin_bp"]) == (3_000, None, None)


def test_one_client_has_no_profit_of_the_company(reader, books):
    mine = books.client
    books.pay(date(2026, 12, 2), 10_000, "lms")
    books.client = make_client(name="Second")
    books.pay(date(2026, 12, 2), 3_000, "lms")
    bill(books, date(2026, 12, 2), 500)
    data = read(reader, f"?client={mine.pk}")
    assert data["collected"]["amount_minor"] == 10_000 and data["owed"]["amount_minor"] == 0
    assert data["profit"]["why"] == "company_wide" and data["profit"]["cards"] is None
    assert [row["client"]["id"] for row in data["by_client"]] == [str(mine.pk)]
    for bad in ("nobody", "00000000-0000-4000-8000-000000000000"):
        assert reader.get(f"{PATH}?client={bad}").status_code == 400


def test_the_students_say_how_many_clients_they_are_of(reader, books):
    books.pay(date(2026, 12, 2), 10_000, "lms")
    none = {"amount_minor": None, "collected_minor": None, "students": None}
    assert read(reader)["per_student"] == {**none, "measured": 0, "clients": 1}
    silent = live_client(name="Silent")
    students(books.client, date(2026, 12, 14), 30)
    students(books.client, date(2026, 12, 15), 40)
    students(silent, date(2026, 12, 1), 900)
    data = read(reader)
    known = {"amount_minor": 250, "collected_minor": 10_000, "students": 40, "measured": 1, "clients": 2}
    assert data["per_student"] == known
    assert data["by_client"][0]["per_student_minor"] == 250
    books.client = silent
    books.pay(date(2026, 12, 2), 90_000, "lms")  # its students are not known: its money is not over the others'
    data = read(reader)
    assert data["per_student"] == known and data["collected"]["amount_minor"] == 100_000


def test_a_client_that_is_not_counted_changes_no_total_but_its_money_is_real(reader, books):
    books.pay(date(2026, 12, 2), 10_000, "lms")
    students(books.client, TODAY, 40)
    newer = live_client(date(2026, 12, 10), name="Newer")  # in the middle of the period
    students(newer, date(2026, 12, 9), 5_000)  # a trial's day
    before = read(reader)["per_student"]
    assert before == {"amount_minor": 250, "collected_minor": 10_000, "students": 40, "measured": 1, "clients": 2}
    assert read(reader, "?period=last_month")["per_student"]["clients"] == 1  # it was not live yet
    others = uncounted_clients()
    for client in others:
        students(client, TODAY, 1_000)
    assert read(reader)["per_student"] == before
    books.client = others[0]
    books.pay(date(2026, 12, 3), 3_000, "lms")
    data = read(reader)
    assert data["per_student"] == before
    assert data["collected"]["amount_minor"] == 13_000  # it was really paid
    rows = {row["client"]["name"]: row["per_student_minor"] for row in data["by_client"]}
    assert rows["Trial"] is None and len(rows) == 2
    students(newer, date(2026, 12, 11), 60)
    found = read(reader)["per_student"]
    assert (found["students"], found["measured"], found["amount_minor"]) == (100, 2, 100)


def test_one_client_that_is_not_counted_has_its_own_numbers_and_says_so(reader, books):
    live = read(reader, f"?client={books.client.pk}")["client"]
    assert (live["counted"], live["counted_from"]) == (True, "2026-01-01")
    for client in uncounted_clients():
        students(client, TODAY, 20)
        books.client = client
        books.pay(date(2026, 12, 3), 3_000, "lms")
        data = read(reader, f"?client={client.pk}")
        assert data["client"] == {
            "id": str(client.pk), "name": client.name, "counted": False, "counted_from": None,
        }  # fmt: skip
        assert (data["per_student"]["amount_minor"], data["per_student"]["students"]) == (150, 20)
        assert data["by_client"][0]["per_student_minor"] == 150


def test_nothing_at_all_is_zero_money_and_no_rate_of_change(reader):
    for query in ("", "?period=lifetime"):
        data = read(reader, query)
        assert data["collected"]["amount_minor"] == 0 and data["collected"]["change_bp"] is None
        assert data["days_to_pay"]["days"] is None and data["by_client"] == []
        assert data["forecast"] == {"why": "no_instalments_recorded", "months": None}
    assert data["compared_with"] is None


def test_the_queries_do_not_grow(reader, books):
    def cost() -> int:
        with CaptureQueriesContext(connection) as seen:
            read(reader)
        return len(seen)

    def add(name: str) -> None:
        books.client = make_client(name=name)
        settle(books, bill(books, date(2026, 11, 1), 100), date(2026, 11, 20))
        bill(books, date(2026, 11, 1), 100)
        books.spend(date(2026, 12, 3), 2_500, [("", 2_500)])

    add("One")
    before = cost()
    for name in ("Two", "Three", "Four"):
        add(name)
    assert cost() == before
