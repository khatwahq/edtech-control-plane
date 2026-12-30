"""``GET /api/today/`` (the Today page): each section only for the permission its own page asks, the same scopes as
those pages, empty states, the hidden-commission rule on an overdue total, and a query count that does not grow with
the rows. Neutral invented names; amounts in ``XXX``."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.core.cache import cache
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.today import LIMIT
from crm.models import FollowUp
from finance import services as finance_services
from finance.models import ContractVersion, Invoice, InvoiceLine
from notifications import services as alerts
from tests.crm.conftest import make_followup, make_prospect
from tests.currencies import placeholder_currencies  # noqa: F401  (autouse)
from tests.finance.conftest import create, first_version
from tests.finance.noise import without_random_values
from tests.fleet.conftest import make_client
from tests.onboarding.conftest import ONBOARDER, start
from tests.onboarding.conftest import make_client as onboarding_client
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db

URL = "/api/today/"
TODAY = date(2027, 2, 3)


@pytest.fixture(autouse=True)
def cairo(monkeypatch):
    monkeypatch.setattr(finance_services, "cairo_today", lambda now=None: TODAY)


def today(actor) -> dict:
    response = actor.get(URL)
    assert response.status_code == 200, response.content
    return response.json()["sections"]


def _alert(kind: str, severity: str, **fields):
    with transaction.atomic():
        return alerts.open_alert(kind, severity, subject_type="panel", text=f"Example {kind}.", **fields)


def _overdue_invoice(actor, clock, *, commission: bool = False, days: int = 5, n: int = 1) -> Invoice:
    cache.clear()  # the step-up throttle: several contracts are made in one session
    client = make_client()
    contract = create(actor, clock, client, version=first_version())
    version = ContractVersion.objects.for_user(actor.user, "finance.view").get(contract_id=contract["id"])
    invoice = Invoice.objects.create(
        client=client,
        contract_version=version,
        period=date(2027, 1, 1),
        period_start=date(2027, 1, 1),
        period_end=date(2027, 1, 31),
        number=f"INV-2027-{n:04d}",
        status="overdue",
        currency="XXX",
        subtotal_minor=1_000,
        total_minor=1_234,
        built_at=timezone.now(),
        issued_on=TODAY - timedelta(days=days + 14),
        issued_at=timezone.now(),
        due_on=TODAY - timedelta(days=days),
        snapshot="{}",
        snapshot_sha256="a" * 64,
    )
    if commission:
        # the lines of an issued invoice are frozen by a trigger: for this fixture only, the way the invoice tests do
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute("ALTER TABLE finance_invoiceline DISABLE TRIGGER finance_invoice_line_draft_only")
            InvoiceLine.objects.create(
                invoice=invoice, position=1, kind="base_fee", description="Base fee", amount_minor=1_000
            )
            InvoiceLine.objects.create(
                invoice=invoice, position=2, kind="commission", description="Commission", amount_minor=234
            )
            cursor.execute("ALTER TABLE finance_invoiceline ENABLE TRIGGER finance_invoice_line_draft_only")
    return invoice


# --- who gets which section -----------------------------------------------------------------------------------------


def test_a_user_without_any_section_permission_gets_an_empty_page(clock):
    nobody = sign_in(clock, "nobody@example.test", {"servers.view": "all"})
    assert today(nobody) == {}


@pytest.mark.parametrize(
    ("perms", "section"),
    [
        ({"crm.view": "own"}, "follow_ups"),
        ({"crm.manage": "own"}, "follow_ups"),
        ({"alerts.view": "all"}, "alerts"),
        ({"alerts.ack": "all"}, "alerts"),
        (ONBOARDER, "onboardings"),
    ],
)
def test_each_section_comes_only_with_its_own_permission(clock, perms, section):
    actor = sign_in(clock, "one@example.test", perms)
    assert set(today(actor)) == {section}


@pytest.mark.parametrize("key", ["finance.view", "finance.manage"])
def test_a_finance_permission_also_opens_the_alerts_section_for_its_own_audience_alerts(clock, key):
    # as on the Alerts page: each is an alert audience (design/finance.md §7.4), so the alerts section comes with it,
    # holding the alerts of that audience only
    actor = sign_in(clock, "accountant@example.test", {key: "all"})
    assert set(today(actor)) == {"invoices", "alerts"}


def test_a_finance_less_user_has_no_invoice_section_and_the_api_omits_it(clock):
    seller = sign_in(clock, "seller@example.test", {"crm.view": "own", "crm.manage": "own", "alerts.view": "all"})
    sections = today(seller)
    assert "invoices" not in sections and "onboardings" not in sections
    assert set(sections) == {"follow_ups", "alerts"}


def test_an_owner_gets_all_four(clock):
    owner = sign_in(clock, "owner@example.test", owner=True)
    assert set(today(owner)) == {"follow_ups", "alerts", "invoices", "onboardings"}


def test_signed_out_is_refused(client):
    assert client.get(URL).status_code in (401, 403)


# --- follow-ups -----------------------------------------------------------------------------------------------------


def test_follow_ups_are_mine_overdue_or_due_today_only(clock):
    me = sign_in(clock, "me@example.test", {"crm.view": "all", "crm.manage": "all"})
    other = sign_in(clock, "other@example.test", {"crm.view": "all", "crm.manage": "all"})
    prospect = make_prospect(me.user)
    local = timezone.localdate()
    mine_today = make_followup(prospect, assignee=me.user, due_on=local, title="Today one")
    mine_late = make_followup(prospect, assignee=me.user, due_on=local - timedelta(days=3), title="Late one")
    make_followup(prospect, assignee=me.user, due_on=local + timedelta(days=4))  # upcoming
    make_followup(prospect, assignee=me.user, due_on=local, done_at=timezone.now(), done_by=me.user)  # done
    make_followup(prospect, assignee=other.user, due_on=local)  # someone else's
    section = today(me)["follow_ups"]
    assert section["count"] == 2 and section["can_act"] is True
    assert [row["id"] for row in section["results"]] == [str(mine_late.pk), str(mine_today.pk)]  # earliest first
    assert section["results"][0]["status"] == "overdue"
    assert today(other)["follow_ups"]["count"] == 1


def test_own_scope_sees_only_follow_ups_on_its_own_prospects_all_scope_sees_them_all(clock):
    own = sign_in(clock, "own@example.test", {"crm.view": "own"})
    wide = sign_in(clock, "wide@example.test", {"crm.view": "all"})
    local = timezone.localdate()
    mine = make_prospect(own.user)
    theirs = make_prospect(wide.user)  # not assigned to ``own``
    make_followup(mine, assignee=own.user, due_on=local)
    make_followup(theirs, assignee=own.user, due_on=local)  # assigned to me on a prospect my scope cannot see
    make_followup(theirs, assignee=wide.user, due_on=local)
    make_followup(mine, assignee=wide.user, due_on=local)
    make_followup(mine, assignee=wide.user, due_on=local + timedelta(days=2))  # upcoming: not today's
    own_section = today(own)["follow_ups"]
    assert own_section["count"] == 1 and own_section["can_act"] is False  # crm.view alone cannot act
    assert today(wide)["follow_ups"]["count"] == 2  # all scope: mine on both prospects, never the other person's


def test_the_section_shows_at_most_limit_rows_but_counts_all(clock):
    me = sign_in(clock, "me@example.test", {"crm.view": "all"})
    prospect = make_prospect(me.user)
    for n in range(LIMIT + 3):
        make_followup(prospect, assignee=me.user, due_on=timezone.localdate() - timedelta(days=n))
    section = today(me)["follow_ups"]
    assert section["count"] == LIMIT + 3 and len(section["results"]) == LIMIT


# --- alerts ---------------------------------------------------------------------------------------------------------


def test_open_alerts_come_critical_first_and_acknowledged_or_resolved_ones_do_not(clock):
    reader = sign_in(clock, "reader@example.test", {"alerts.view": "all", "alerts.ack": "all"})
    _alert("health.a", "info")
    _alert("health.b", "critical")
    _alert("health.c", "warning")
    done = _alert("health.d", "critical")
    with transaction.atomic():
        alerts.resolve_alert(done.dedupe)
    assert done.pk
    section = today(reader)["alerts"]
    assert section["count"] == 3 and section["can_act"] is True
    assert [row["severity"] for row in section["results"]] == ["critical", "warning", "info"]
    assert section["by_severity"] == {"info": 1, "warning": 1, "critical": 1}
    assert set(section["results"][0]) >= {"id", "text", "link", "version", "opened_at"}


def test_an_audience_alert_reaches_only_its_audience_in_the_section(clock):
    viewer = sign_in(clock, "viewer@example.test", {"alerts.view": "all"})
    finance = sign_in(clock, "finance@example.test", {"finance.view": "all"})
    _alert("finance.example", "warning", audience="finance.view")
    assert today(viewer)["alerts"]["count"] == 0
    assert today(finance)["alerts"]["count"] == 1 and today(finance)["alerts"]["can_act"] is False


# --- invoices -------------------------------------------------------------------------------------------------------


def test_overdue_invoices_longest_first_with_days_and_client(clock):
    boss = sign_in(clock, "boss@example.test", {"finance.manage": "all", "finance.view": "all"})
    young = _overdue_invoice(boss, clock, days=3, n=1)
    old = _overdue_invoice(boss, clock, days=40, n=2)
    section = today(boss)["invoices"]
    assert section["count"] == 2 and section["can_act"] is False
    assert [(row["id"], row["days_overdue"]) for row in section["results"]] == [(str(old.pk), 40), (str(young.pk), 3)]
    first = section["results"][0]
    assert first["number"] == "INV-2027-0002" and first["client"]["name"] == old.client.name
    assert first["total_minor"] == 1_234 and first["currency"] == "XXX"


def test_a_total_that_would_reveal_the_commission_stays_hidden_without_business_metrics(clock):
    boss = sign_in(
        clock, "boss@example.test", {"finance.manage": "all", "finance.view": "all", "clients.business_metrics": "all"}
    )
    plain = sign_in(clock, "plain@example.test", {"finance.view": "all"})
    _overdue_invoice(boss, clock, commission=True)
    assert today(boss)["invoices"]["results"][0]["total_minor"] == 1_234
    row = today(plain)["invoices"]["results"][0]
    assert row["total_minor"] is None and row["commission"] == "hidden"
    assert "1234" not in without_random_values(plain.get(URL).content.decode())


# --- onboardings ----------------------------------------------------------------------------------------------------


def test_onboardings_in_progress_with_their_current_step(clock):
    wizard = sign_in(clock, "wizard@example.test", ONBOARDER)
    start(wizard, onboarding_client("one-co", "One Co"))
    section = today(wizard)["onboardings"]
    assert section["count"] == 1
    row = section["results"][0]
    assert row["client"]["name"] == "One Co" and row["current_step"] == "Client details"
    assert (row["steps_done"], row["steps_total"], row["resume_step"]) == (0, 12, "client")
    assert row["updated_at"] and row["id"]


# --- empty states and the query bound -------------------------------------------------------------------------------


def test_every_section_is_present_and_empty_for_a_user_with_nothing_to_do(clock):
    owner = sign_in(clock, "owner@example.test", owner=True)
    for name, section in today(owner).items():
        assert section["count"] == 0 and section["results"] == [], name


def _queries(actor) -> int:
    with CaptureQueriesContext(connection) as captured:
        assert actor.get(URL).status_code == 200
    return len(captured)


def test_the_query_count_is_bounded_and_does_not_grow_with_the_rows(clock):
    owner = sign_in(clock, "owner@example.test", owner=True)
    prospect = make_prospect(owner.user)
    _overdue_invoice(owner, clock, commission=True, n=1)
    _alert("health.a", "critical")
    start(owner, onboarding_client("one-co", "One Co"))
    make_followup(prospect, assignee=owner.user, due_on=timezone.localdate())
    few = _queries(owner)
    for n in range(2, 7):
        _overdue_invoice(owner, clock, commission=True, n=n)
        _alert(f"health.cond_{n}", "warning")
        start(owner, onboarding_client(f"co-{n}", f"Co {n}"))
        make_followup(prospect, assignee=owner.user, due_on=timezone.localdate() - timedelta(days=n))
    many = _queries(owner)
    assert many == few  # no N+1: the rows add no queries
    # session and permissions (about 15), the four sections, and one or two for each checked step of the wizards
    assert many <= 36, many
    assert FollowUp.objects.for_user(owner.user, "crm.view").count() == 6
