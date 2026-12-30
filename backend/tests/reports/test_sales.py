"""``GET /api/reports/sales/`` (docs/design/reports.md §7). Now is 15 December 2026, 12:00 in Cairo."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crm.models import FollowUp, Prospect, ProspectActivity
from features.models import Package
from finance import services as finance
from reports import sales, views
from reports.money import Amount
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.crm.conftest import make_followup, make_prospect, staff
from tests.expenses.test_profit_loss import Books
from tests.fleet.conftest import make_client
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db
PATH = "/api/reports/sales/"
NOW = timezone.make_aware(datetime(2026, 12, 15, 12))
TODAY = date(2026, 12, 15)
MONEY = ("finance.revenue", "clients.business_metrics")


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    monkeypatch.setattr(sales, "_now", lambda: NOW)
    monkeypatch.setattr(finance, "cairo_today", lambda now=None: TODAY)
    real = views.parse_period
    monkeypatch.setattr(views, "parse_period", lambda params: real(params, TODAY))


@pytest.fixture
def reader(db, clock):  # noqa: F811
    return sign_in(clock, "sales.reader@example.test", {"crm.view": "all"})


def at(day: int, month: int = 12) -> datetime:
    return timezone.make_aware(datetime(2026, month, day, 12))


def lead(user, came: datetime, *path: tuple[datetime, str], reason="price", **fields) -> Prospect:
    """A lead that began in ``new`` and then moved as ``path`` says."""
    row = make_prospect(user, **fields)
    stage, end = "new", {}
    move(row, came, "created", "", "new")
    for moment, target in path:
        kind = {"lost": "lost", "converted": "converted"}.get(
            target, "reopened" if stage == "lost" else "stage_changed"
        )
        move(row, moment, kind, stage, target)
        stage, end = target, {}
        if target == "lost":
            end = {"lost_at": moment, "lost_reason_id": reason}
        if target == "converted":
            end = {"converted_at": moment, "converted_by": user, "converted_client": make_client()}
    # guard: unscoped-ok: test
    Prospect.objects.filter(pk=row.pk).update(created_at=came, stage_id=stage, **end)
    row.refresh_from_db()
    return row


def move(row, moment: datetime, kind: str, start: str, target: str) -> None:
    # guard: unscoped-ok: test
    ProspectActivity.objects.create(
        prospect=row, kind=kind, occurred_at=moment, author=row.created_by, from_stage=start, to_stage=target
    )


def read(reader, query: str = "") -> dict:
    answer = reader.get(PATH + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


def by(rows: list[dict], name: str) -> dict:
    return {row[name]: row for row in rows}


def test_who_may_read_it_and_whose_leads(clock):  # noqa: F811
    assert sign_in(clock, "none@example.test", {"clients.view": "all"}).get(PATH).status_code == 403
    seller = sign_in(clock, "seller@example.test", {"crm.view": "own"})
    lead(seller.user, at(2))
    lead(staff("other@example.test"), at(2))
    data = read(seller)
    assert (data["scope"], data["new"]["count"]) == ("own", 1)
    assert data["sources"]["collected"] == {"hidden": True}


def test_came_in_and_ended_are_two_sets(reader):
    user = reader.user
    lead(user, at(3), (at(5), "converted"))
    lead(user, at(4))
    lead(user, at(3, 11), (at(6), "converted"))  # came in November, won in December
    lead(user, at(20, 11))  # after the 15th: not compared
    lead(user, at(4, 11), (at(8), "lost"))
    data = read(reader)
    assert data["new"] == {"count": 2, "previous": 2, "change_bp": 0}
    assert data["won"] == {"count": 2, "previous": 0, "change_bp": None}
    assert data["conversion"] == {"won": 1, "of": 2, "bp": 5_000, "previous_bp": 5_000}
    assert data["lost"]["count"] == 1


def test_the_funnel_counts_a_lead_in_every_stage_it_passed(reader):
    user = reader.user
    lead(user, at(1))
    lead(user, at(1), (at(2), "offer_sent"))  # over three stages at once
    lead(user, at(1), (at(2), "contacted"), (at(3), "lost"))
    lead(user, at(1), (at(2), "demo_scheduled"), (at(3), "contacted"))  # moved back
    lead(user, at(1), (at(2), "contacted"), (at(3), "converted"))
    funnel = by(read(reader)["funnel"], "stage")
    assert [row["count"] for row in funnel.values()] == [5, 4, 3, 3, 2, 2, 1, 1]
    assert funnel["new"]["of_previous_bp"] is None and funnel["contacted"]["of_previous_bp"] == 8_000


def test_the_days_in_each_stage_add_up_without_the_time_it_was_lost(reader):
    user = reader.user
    lead(user, at(1), (at(3), "contacted"), (at(4), "lost"), (at(8), "contacted"), (at(9), "converted"))
    lead(user, at(1), (at(5), "converted"))
    found = read(reader)["stage_days"]
    stages = by(found["stages"], "stage")
    assert (stages["new"]["days"], stages["contacted"]["days"], stages["offer_sent"]["days"]) == (3, 1, 0)
    assert (found["leads"], found["days"]) == (2, 4)
    assert found["days"] == sum(row["days"] for row in stages.values())


def test_a_stages_chance_is_measured_and_needs_enough_leads(reader):
    user = reader.user
    lead(user, at(1), (at(2), "contacted"), estimate_minor=100_000, estimate_currency="EGP")
    lead(user, at(1), estimate_minor=50_000, estimate_currency="EGP")
    lead(user, at(1), estimate_minor=700, estimate_currency="XTS")
    lead(user, at(1))
    for _ in range(9):
        lead(user, at(1, 10), (at(2, 10), "contacted"), (at(3, 10), "lost"))
    data = read(reader)
    assert data["open"]["count"] == 4 and data["open"]["amount_minor"] == 150_000
    assert data["open"]["without_estimate"] == 1 and data["open"]["without_rate"][0]["currency"] == "XTS"
    assert data["forecast"]["expected_minor"] is None  # nine have ended: too few
    for _ in range(3):
        lead(user, at(1, 10), (at(2, 10), "contacted"), (at(3, 10), "converted"))
    for _ in range(8):
        lead(user, at(1, 10), (at(3, 10), "lost"))
    found = read(reader)["forecast"]
    stages = by(found["stages"], "stage")
    assert (stages["contacted"]["chance_bp"], stages["contacted"]["closed"]) == (2_500, 12)
    assert (stages["new"]["chance_bp"], stages["new"]["expected_minor"]) == (1_500, 7_500)
    assert stages["offer_sent"]["chance_bp"] is None  # three only, but nothing open there
    assert found["expected_minor"] == 32_500


def test_the_leads_that_stand_still(reader):
    user = reader.user
    old = lead(user, at(1, 11), (at(20, 11), "offer_sent"), name="Old", estimate_minor=900, estimate_currency="EGP")
    lead(user, at(1, 11), (at(1), "contacted"))  # exactly 14 days
    lead(user, at(1, 11), (at(2, 11), "lost"))
    found = read(reader)["stuck"]
    assert (found["count"], found["amount_minor"]) == (1, 900)
    row = found["rows"][0]
    assert (row["id"], row["name"], row["days"], row["stage"]["slug"]) == (str(old.pk), "Old", 25, "offer_sent")
    assert row["assignee"] == user.name


def test_why_leads_were_lost_and_from_where(reader):
    user = reader.user
    lead(user, at(1), (at(2), "offer_sent"), (at(3), "lost"))
    lead(user, at(1), (at(3), "lost"))
    lead(user, at(1), (at(3), "lost"), reason="timing")
    lead(user, at(1), (at(3), "lost"), (at(4), "contacted"))  # reopened: not lost any more
    found = read(reader)["lost"]
    assert found["count"] == 3
    first = found["reasons"][0]
    assert (first["reason"], first["count"], first["share_bp"]) == ("price", 2, 6_667)
    assert first["from_stages"] == [{"stage": "new", "count": 1}, {"stage": "offer_sent", "count": 1}]


def test_by_source_package_and_subject(reader, clock):  # noqa: F811
    user = reader.user
    # guard: unscoped-ok: test
    package = Package.objects.create(name="Lifetime", created_by=user, updated_by=user)
    won = lead(user, at(1), (at(5), "converted"), source_id="referral", package=package, subject="English")
    shown = lead(user, at(1), source_id="referral", subject=" english ")
    make_followup(shown, kind="demo")
    lead(user, at(1), subject="Maths")
    books = Books(user)
    books.client = won.converted_client
    books.pay(date(2026, 12, 6), 52_000, "lms")
    books.pay(date(2026, 12, 7), 9_000, "lms", currency="USD")
    data = read(reader)
    assert [(row["name"], row["count"], row["won"]) for row in data["packages"]] == [("Lifetime", 1, 1), (None, 2, 0)]
    assert [(row["name"], row["count"], row["won_bp"]) for row in data["subjects"]["rows"]] == [
        ("English", 2, 5_000), ("Maths", 1, 0),
    ]  # fmt: skip
    first, unknown = data["sources"]["rows"]
    assert (first["name"], first["count"], first["demos"], first["won"]) == ("Referral", 2, 1, 1)
    assert (first["days_to_win"], first["collected_minor"]) == (4, None)
    assert unknown["source"] is None and data["sources"]["total"]["count"] == 3
    assert data["new_by_month"][-1] == {
        "month": "2026-12", "count": 3, "by_source": [{"source": None, "count": 1}, {"source": "referral", "count": 2}],
    }  # fmt: skip
    rich = sign_in(clock, "rich@example.test", {"crm.view": "all", **dict.fromkeys(MONEY, "all")})
    found = read(rich)["sources"]
    left = [{"currency": "USD", "amount_minor": 9_000, "exponent": 2}]  # no rate: beside the figure, not a silent zero
    assert [(row["collected_minor"], row["without_rate"]) for row in found["rows"]] == [(52_000, left), (0, [])]
    assert found["total"]["without_rate"] == left and first["without_rate"] is None


def test_what_clients_paid_is_the_same_added_up_by_the_database(clock, reader):  # noqa: F811
    """EGP is one row a client; every other payment keeps its own rate and rounding, as in the revenue report."""
    books, held = Books(reader.user), []
    books.rate(date(2026, 11, 1), "48.333333", source="USD")
    for _ in range(3):
        books.client = make_client()
        held.append(books.client.pk)
        books.pay(date(2026, 11, 3), 12_345)
        books.pay(date(2026, 12, 4), 700)
        books.pay(date(2026, 12, 5), 1_045, kind="refund")
        for amount in (101, 103, 107):  # by the month's rate, each rounded alone
            books.pay(date(2026, 11, 6), amount, currency="USD")
        books.pay(date(2026, 12, 7), 333, currency="USD", fx_rate=Decimal("50.55555"))
        books.pay(date(2026, 12, 8), 95, currency="USD", kind="refund")  # no rate that month
        books.pay(TODAY + timedelta(days=1), 9_999)  # not collected yet
    rich = sign_in(clock, "rich@example.test", dict.fromkeys(MONEY, "all")).user
    every = finance.money_in_egp(rich, date(2026, 1, 1), TODAY)
    found = finance.money_from(rich, held[:2], TODAY)
    assert set(found) == set(held[:2])
    for pk, rows in found.items():
        assert Amount(rows).data() == Amount(row for row in every if row.client_id == pk).data()
        assert Amount(rows).data()["without_rate"] and len(rows) == 6
    assert finance.money_from(rich, [], TODAY) == {}


def test_the_overview_tells_the_week(clock, reader):  # noqa: F811
    user = reader.user
    booked = lead(user, at(1))
    for _ in range(2):
        make_followup(booked, kind="demo")
    make_followup(lead(user, at(1)), kind="call")
    FollowUp.objects.update(created_at=at(10))  # guard: unscoped-ok: test
    lead(user, at(1), (at(8), "lost"))  # the day before the 7 days
    lead(user, at(1), (at(9), "converted"))
    all_leads = sign_in(clock, "all@example.test", {"clients.business_metrics": "all", "crm.view": "all"})
    week = all_leads.get("/api/reports/overview/").json()["week"]
    assert week["sales"] == {"hidden": False, "demos_booked": 1, "won": 1, "lost": 0}
    own = sign_in(clock, "own@example.test", {"clients.business_metrics": "all", "crm.view": "own"})
    assert own.get("/api/reports/overview/").json()["week"]["sales"] == {"hidden": True}


def test_no_lead_at_all(reader):
    for query in ("", "?period=lifetime"):
        data = read(reader, query)
        assert data["conversion"]["bp"] is None and data["forecast"]["expected_minor"] == 0
        assert data["stage_days"]["days"] is None and data["stuck"]["rows"] == []


def test_the_queries_do_not_grow(reader):
    def cost() -> int:
        with CaptureQueriesContext(connection) as seen:
            read(reader)
        return len(seen)

    def add() -> None:
        lead(reader.user, at(1, 11), (at(2, 11), "contacted"), source_id="referral", subject="English")
        lead(reader.user, at(1), (at(2), "lost"))
        lead(reader.user, at(1), (at(2), "converted"), source_id="event")

    add()
    before = cost()
    for _ in range(3):
        add()
    assert cost() == before


def test_no_contact_or_text_leaves(reader):
    row = lead(reader.user, at(1, 11), phone="+201000000123", notes="secret note")
    body = reader.get(PATH).content.decode()
    assert str(row.pk) in body and "secret note" not in body and "0123" not in body


def test_a_day_is_a_cairo_day(reader):
    midnight = timezone.make_aware(datetime(2026, 12, 1))
    lead(reader.user, midnight)
    lead(reader.user, midnight - timedelta(minutes=1))
    assert read(reader)["new"]["count"] == 1
