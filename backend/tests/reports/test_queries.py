"""The Sales and the CRM activity reports add the leads up in the database. The answers are those of the copies in
``before/``, which read every lead, and the rows read do not grow with the leads. Now is 15 December 2026, 12:00 Cairo;
the mix touches the days the clock changes (24 April and 29 October 2026)."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, time, timedelta

import pytest
from django.db import connection
from django.utils import timezone

from core.periods import parse_period
from crm.models import FollowUp, Prospect, ProspectActivity, Stage
from features.models import Package
from finance import services as finance
from reports import crm_activity, sales
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.crm.conftest import make_followup, make_prospect, staff
from tests.expenses.test_profit_loss import Books
from tests.fleet.conftest import make_client
from tests.rbac.conftest import sign_in

from .before import crm_activity as activity_before
from .before import sales as sales_before

pytestmark = pytest.mark.django_db
TODAY = date(2026, 12, 15)
NOW = timezone.make_aware(datetime(2026, 12, 15, 12)).astimezone(UTC)
MONEY = ("finance.revenue", "clients.business_metrics")
PERIODS = (
    {"period": "7d"},
    {"period": "30d"},
    {"period": "this_month"},
    {"period": "last_month"},
    {"period": "this_year"},
    {"period": "lifetime"},
    {"period": "custom", "from": "2026-10-20", "to": "2026-11-03"},
    {"period": "custom", "from": "2026-04-24", "to": "2026-04-24"},
)
OUTCOMES = {
    "call": ("answered", "answered", "no_answer", "busy", "wrong_number"),
    "whatsapp": ("replied", "sent"),
    "meeting": ("held", "no_show"),
    "demo": ("held", "held", "no_show", "cancelled"),
    "note": ("",),
}


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    for module in (sales, crm_activity, sales_before, activity_before):
        monkeypatch.setattr(module, "_now", lambda: NOW)
    monkeypatch.setattr(finance, "cairo_today", lambda now=None: TODAY)


def log(row, at: datetime, kind: str, author, start="", target="", outcome="") -> ProspectActivity:
    return ProspectActivity(
        prospect=row, kind=kind, occurred_at=at, author=author, from_stage=start, to_stage=target, outcome=outcome
    )


def seed(rng: random.Random, sellers: list, count: int, books=None) -> None:
    """Leads of every kind over 14 months, many of them at the hours where a day or an offset changes."""
    stages = list(Stage.objects.filter(kind="open").values_list("slug", flat=True))  # guard: unscoped-ok: test
    author = sellers[0]
    packages = [
        # guard: unscoped-ok: test
        Package.objects.get_or_create(name=name, defaults={"created_by": author, "updated_by": author})[0]
        for name in ("Basic", "Lifetime")
    ]
    edges = [datetime(2026, 4, 23, 21, 30), datetime(2026, 10, 29, 20, 10), datetime(2026, 11, 30, 21, 59)]

    def moment(after: datetime, days: int) -> datetime:
        return min(after + timedelta(minutes=rng.randrange(days * 1_440)), NOW - timedelta(minutes=1))

    acts = []
    for n in range(count):
        start = rng.choice(edges) if rng.random() < 0.2 else datetime(2025, 11, 1) + timedelta(days=rng.randrange(409))
        came = start.replace(tzinfo=UTC) + timedelta(minutes=rng.randrange(120))
        amount = rng.choice((None, 0, 5_000, 120_050))
        row = make_prospect(
            rng.choice(sellers),
            name=rng.choice(("adam", "Basma", "Adam", "\u0645\u0646\u0649", "zain")) + str(n % 7),
            subject=rng.choice(("", "English", " english ", "Maths", "MATHS", "Physics  2", "Physics 2", f"S{n % 11}")),
            source_id=rng.choice((None, "referral", "event")),
            package=rng.choice((None, *packages)),
            estimate_minor=amount,
            estimate_currency="" if amount is None else rng.choice(("EGP", "EGP", "XTS")),
        )
        at, stage, end = came, "new", {}
        if rng.random() < 0.9:  # an old lead may have no first move
            acts.append(log(row, came, "created", author, "", "new"))
        for _ in range(rng.randrange(5)):
            at = moment(at, 30)
            if stage == "lost":
                kind, target, end = "reopened", rng.choice(stages), {}
            else:
                target = rng.choice((*stages, "lost", "lost", "converted"))
                kind = target if target in ("lost", "converted") else "stage_changed"
            if target == stage:
                continue
            acts.append(log(row, at, kind, author, stage, target))
            stage = target
            if target == "lost":
                end = {"lost_at": at, "lost_reason_id": rng.choice(("price", "timing"))}
            if target == "converted":
                client = make_client()
                end = {"converted_at": at, "converted_by": author, "converted_client": client}
                if books and rng.random() < 0.7:
                    books.client = client
                    books.pay(date(2026, 12, 1), 1_000 + n, "lms", currency=rng.choice(("EGP", "XTS")))
                break
        # guard: unscoped-ok: test
        Prospect.objects.filter(pk=row.pk).update(created_at=came, stage_id=stage, **end)
        for _ in range(rng.randrange(7)):
            kind = rng.choice(tuple(OUTCOMES))
            when = came + timedelta(minutes=rng.choice((-5, 0, 30, 59, 60, 61, 1_440, 1_441)))
            when = when if rng.random() < 0.4 else moment(came, 60)
            acts.append(log(row, min(when, NOW), kind, rng.choice(sellers), outcome=rng.choice(OUTCOMES[kind])))
        for _ in range(rng.randrange(3)):
            due = rng.choice((date(2026, 10, 29), date(2026, 4, 24), (came + timedelta(days=rng.randrange(40))).date()))
            clock_time = rng.choice((None, time(0, 0), time(0, 40), time(12), time(22, 45), time(23, 15), time(23, 45)))
            held = make_followup(
                row, due_on=due, due_time=clock_time, kind=rng.choice(("call", "demo")), assignee=rng.choice(sellers)
            )
            fate, late = rng.random(), datetime.combine(due, clock_time or time(21), UTC) - timedelta(hours=3)
            done = {"done_at": late + timedelta(minutes=rng.randrange(-90, 180, 15)), "done_by": author}
            gone = {"cancelled_at": NOW, "cancelled_by": author}
            if fate < 0.7:
                # guard: unscoped-ok: test
                FollowUp.objects.filter(pk=held.pk).update(**(done if fate < 0.6 else gone))
    ProspectActivity.objects.bulk_create(acts)  # guard: unscoped-ok: test


@pytest.fixture
def mix(clock):  # noqa: F811
    boss = sign_in(clock, "boss@example.test", {"crm.view": "all", **dict.fromkeys(MONEY, "all")}).user
    one = sign_in(clock, "one@example.test", {"crm.view": "own"}).user
    rng = random.Random(20261215)  # noqa: S311  (the same mix every time)
    seed(rng, [one, boss, staff("two@example.test")], 150, Books(boss))
    return boss, one


def differences(now, then, path="") -> list[str]:
    """Where two answers differ, named: a whole answer is too long to read."""
    if isinstance(now, dict) and isinstance(then, dict) and now.keys() == then.keys():
        return [found for key in now for found in differences(now[key], then[key], f"{path}.{key}")]
    if isinstance(now, list) and isinstance(then, list) and len(now) == len(then):
        return [
            found for n, pair in enumerate(zip(now, then, strict=True)) for found in differences(*pair, f"{path}[{n}]")
        ]
    return [] if now == then else [f"{path}: {now!r} was {then!r}"]


@pytest.mark.parametrize("name", ["sales", "crm_activity"])
def test_the_sums_are_those_of_reading_every_lead(mix, name):
    now, then = {"sales": (sales, sales_before), "crm_activity": (crm_activity, activity_before)}[name]
    for user in mix:
        for params in PERIODS:
            period = parse_period(params, TODAY)
            answer = now.report(user, "crm.view", period)
            assert differences(answer, then.report(user, "crm.view", period)) == [], (user.email, params)
            if user is mix[0] and params == {"period": "lifetime"}:  # the mix has something of everything
                blocks = ("new", "won", "lost", "stuck") if name == "sales" else ("calls", "overdue")
                assert all(answer[block]["count"] > 5 for block in blocks)


def test_the_widest_permission_decides_which_leads(clock):  # noqa: F811
    held = sign_in(clock, "both@example.test", {"crm.view": "own", "crm.manage": "all"})
    make_prospect(staff("other@example.test"))
    assert sales.crm_key(held.user) == "crm.manage"
    for path in ("sales", "crm-activity"):
        assert held.get(f"/api/reports/{path}/?period=lifetime").json()["scope"] == "all"
    assert held.get("/api/reports/sales/?period=lifetime").json()["new"]["count"] == 1
    assert sales.crm_key(sign_in(clock, "none@example.test", {"clients.view": "all"}).user) is None


@pytest.mark.parametrize("module", [sales, crm_activity])
def test_neither_the_queries_nor_the_rows_read_grow_with_the_leads(clock, module):  # noqa: F811
    boss = sign_in(clock, "boss@example.test", {"crm.view": "all"}).user
    period = parse_period({"period": "lifetime"}, TODAY)

    def add() -> None:
        """The same leads again: open, stuck and lost, each with a call and a late follow-up."""
        acts = []
        for n in range(24):  # 12 stuck: more than the report names
            row = make_prospect(boss, name="Same", subject="English", source_id="referral")
            came = NOW - timedelta(days=40)
            end = {"stage_id": "lost", "lost_at": came, "lost_reason_id": "price"} if n % 2 else {}
            Prospect.objects.filter(pk=row.pk).update(created_at=came, **end)  # guard: unscoped-ok: test
            acts += [log(row, came, "created", boss, "", "new"), log(row, came, "call", boss, outcome="answered")]
            if n % 2:
                acts.append(log(row, came, "lost", boss, "new", "lost"))
            make_followup(row, due_on=date(2026, 12, 1), assignee=boss)
        ProspectActivity.objects.bulk_create(acts)  # guard: unscoped-ok: test

    def cost() -> tuple[int, int]:
        read = []

        def count(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            read.append(max(context["cursor"].rowcount, 0))
            return result

        with connection.execute_wrapper(count):
            module.report(boss, "crm.view", period)
        return len(read), sum(read)

    add()
    before = cost()
    for _ in range(3):
        add()
    assert cost() == before
