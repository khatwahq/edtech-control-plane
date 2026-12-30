"""The leads list as a file (decision 56): the list's own rows, order, scope and masking, and nothing of a lead in the
audit log."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, time, timedelta
from decimal import Decimal
from urllib.parse import urlencode

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crm.lead_list import SORTS
from crm.models import OUTCOMES, PEOPLE_KINDS, FollowUp, LostReason, Priority, Prospect, Source, Stage
from crm.throttles import RevealThrottle
from exports import datasets, labels
from exports.datasets import LeadFilters
from features.models import Package
from rbac import catalog
from tests.crm.conftest import make_followup, make_prospect, phone, staff
from tests.crm.test_leads_list import act

from .conftest import URL, events, export, sign_in, table
from .test_finance_tabs import ask, sheet

pytestmark = pytest.mark.django_db
LIST = "/api/crm/prospects/"
READ = {"crm.export": "all", "crm.view": "all"}
FULL = {**READ, "crm.manage": "all"}
OWN = {"crm.export": "all", "crm.view": "own", "crm.manage": "own"}


@pytest.fixture
def lead(db, clock):
    return sign_in(clock, "lead@example.test", FULL)


@pytest.fixture
def leads(lead):
    """Leads that differ in everything the list filters and sorts by."""
    today = timezone.localdate()
    other = staff("other@example.test", {"crm.view": "own"})
    a = make_prospect(
        lead.user, name="Alpha", brand_name="First brand", subject="Physics", phone=phone(11), whatsapp=phone(12),
        email="hidden@example.test", priority="high", estimate_minor=150_050, estimate_currency="EGP",
        source_id=_first(Source), notes="STANDING-NOTE",
        last_activity_at=timezone.now(),
    )  # fmt: skip
    act(a, body=f"Asked to ring {phone(13)}\nSECOND-LINE", outcome="no_answer")
    make_followup(a, due_on=today, due_time=time(0, 0), title="Send the offer")
    b = make_prospect(other, name="Beta", whatsapp=phone(14), priority="low", stage_id="contacted")
    make_followup(b, due_on=today - timedelta(days=2), assignee=other)
    make_prospect(lead.user, name="Gamma", assignee=None, created_at=timezone.now() - timedelta(days=40))
    lost = {"stage_id": "lost", "lost_reason_id": _first(LostReason), "lost_at": timezone.now()}
    make_prospect(lead.user, name="Delta", **lost, lost_description="LOST-TEXT")
    return other


def _first(model) -> str:
    return model.objects.values_list("slug", flat=True).first()  # guard: unscoped-ok: test


def names(rows) -> list[str]:
    return [row["name"] for row in rows]


def listed(actor, **query) -> list[dict]:
    answer = actor.get(f"{LIST}?{urlencode(query)}")
    assert answer.status_code == 200, answer.content
    return answer.json()["results"]


# --- who --------------------------------------------------------------------------------------------------------------


def test_the_permission_is_its_own_and_dangerous(clock):
    assert catalog.get("crm.export").dangerous
    actor = sign_in(clock, "lead@example.test", READ)
    row, other = actor.get("/api/exports/datasets/").json()["results"]
    assert (row["dataset"], other["dataset"]) == ("leads", "crm_activity")
    assert set(row["filters"]) == set(LeadFilters().fields)


@pytest.mark.parametrize(
    "held",
    [
        {"crm.view": "all", "crm.manage": "all", "crm.assign": "all"},
        {"crm.export": "all"},
        {"crm.export": "all", "crm.assign": "all", "pipeline.configure": "all"},
        {"clients.export": "all", "finance.export": "all", "crm.view": "all"},
    ],
)
def test_it_needs_the_export_and_a_read_permission(clock, held):
    refused = export(sign_in(clock, "less@example.test", held), clock, "leads")
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    assert events()[-1].details["refusal"] == "permission_denied"


def test_it_needs_a_fresh_code_for_each_file(lead, clock):
    refused = export(lead, clock, "leads", step_up=False)
    assert refused.status_code == 403 and refused.json()["purpose"] == "exports.create"
    assert export(lead, clock, "leads").status_code == 200
    assert export(lead, clock, "leads", step_up=False).json()["code"] == "step_up_required"


def test_at_scope_own_the_file_holds_the_callers_leads_only(leads, clock):
    seller = sign_in(clock, "seller@example.test", OWN)
    make_prospect(seller.user, name="Mine")
    assert names(table(export(seller, clock, "leads", {"include_closed": True}))) == ["Mine"]
    for assignee in ("unassigned", str(leads.pk)):  # refused by the list too: it would say who else has leads
        assert seller.get(f"{LIST}?assignee={assignee}").status_code == 400
        refused = export(seller, clock, "leads", {"assignee": assignee})
        assert (refused.status_code, refused.json()["code"]) == (400, "invalid_filters")


# --- the same rows ----------------------------------------------------------------------------------------------------


def test_every_filter_view_and_sort_gives_the_lists_rows_in_its_order(lead, leads, clock):
    today = timezone.localdate()
    queries = [
        {},
        *({"sort": sort, "include_closed": "true"} for sort in SORTS),
        *({"next": value} for value in ("none", "upcoming", "due", "overdue", "today")),
        {"assignee": "me"},
        {"assignee": "unassigned"},
        {"assignee": str(leads.pk)},
        {"never_contacted": "true"},
        {"never_contacted": "false", "include_closed": "false"},
        {"search": "first BRAND"},
        {"search": ""},
        {"search": "  "},
        {"search": " alpha "},
        {name: "" for name in LeadFilters().fields if name != "sort"},
        {"stage": " contacted "},
        {"subject": "phys"},
        {"stage": "contacted"},
        {"stage": "lost"},
        {"lost_reason": _first(LostReason)},
        {"source": _first(Source)},
        {"source": "no-such-source"},
        {"priority": "high", "assignee": "me"},
        {"created_from": str(today)},
        {"created_to": str(today - timedelta(days=30))},
        {"activity_from": str(today), "activity_to": str(today)},
    ]
    sizes = set()
    for query in queries:
        rows, shown = table(export(lead, clock, "leads", query)), listed(lead, **query)
        assert [row["id"] for row in rows] == [row["id"] for row in shown], query
        sizes.add(len(rows))
    assert sizes == {0, 1, 2, 3, 4}


def test_a_row_says_what_the_lists_row_says(lead, leads, clock):
    package = Package.objects.create(name="Starter pack")  # guard: unscoped-ok: test
    Prospect.objects.filter(name="Beta").update(package=package)  # guard: unscoped-ok: test
    shown = {row["name"]: row for row in listed(lead, include_closed="true")}
    rows = {row["name"]: row for row in table(export(lead, clock, "leads", {"include_closed": True}))}
    stages = dict(Stage.objects.values_list("slug", "name"))  # guard: unscoped-ok: test
    for name, item in shown.items():
        row, step, last = rows[name], item["next_follow_up"] or {}, item["last_action"] or {}
        assert (row["stage_slug"], row["stage_name"]) == (item["stage"], stages[item["stage"]])
        for column in ("brand_name", "subject", "priority", "phone_masked", "assignee_name"):
            assert row[column] == (item[column] or ""), column
        assert row["has_whatsapp"] == ("yes" if item["has_whatsapp"] else "no")
        assert row["never_contacted"] == ("yes" if item["never_contacted"] else "no")
        assert row["next_step_title"] == step.get("title", "") and row["next_step_status"] == step.get("status", "")
        assert row["next_step_due_on"] == step.get("due_on", "")
        assert row["last_action_text"] == last.get("text", "") and row["last_action_by"] == last.get("by_name", "")
        made = datetime.fromisoformat(item["created_at"]).replace(microsecond=0)
        assert datetime.fromisoformat(row["created_at"]) == made
    alpha = rows["Alpha"]
    assert (rows["Beta"]["package_name"], alpha["package_name"]) == ("Starter pack", "")
    assert (alpha["estimate_amount"], alpha["estimate_currency"]) == ("1500.50", "EGP")
    assert alpha["next_step_due_time"] == "00:00" and alpha["last_action_outcome"] == "no_answer"
    assert rows["Delta"]["lost_reason_slug"] == _first(LostReason) and rows["Delta"]["lost_reason_name"]


# --- contacts ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("held", [READ, FULL])
@pytest.mark.parametrize("form", ["csv", "xlsx"])
def test_no_contact_is_ever_in_clear_even_for_who_may_reveal_it(lead, leads, clock, monkeypatch, held, form):
    def spent(*args):
        raise AssertionError("an export is no reveal")

    monkeypatch.setattr(RevealThrottle, "allow_request", spent)
    actor = sign_in(clock, "exporter@example.test", held)
    response = ask(actor, clock, "leads", form=form, language="en", filters={"include_closed": True})
    text = response.content.decode() if form == "csv" else "".join(str(row) for row in sheet(response))
    assert "•••• 11" in text and "•••• 14" in text and "Asked to ring •••" in text
    for n in (11, 12, 13, 14):
        assert phone(n) not in text and phone(n)[3:] not in text
    for hidden in ("hidden@example.test", "STANDING-NOTE", "SECOND-LINE", "LOST-TEXT"):
        assert hidden not in text


@pytest.mark.parametrize("held", [READ, FULL, OWN])
@pytest.mark.parametrize("contact", ["+20 100 555 0123", "0100:555:0123", "someone@example.test"])
def test_a_contact_typed_into_any_text_of_a_lead_is_not_in_the_file(clock, held, contact):
    actor = sign_in(clock, "exporter@example.test", held)
    typed = f"Typed {contact}"
    one = make_prospect(actor.user, name=typed, brand_name=typed, subject=typed)
    make_followup(one, title=typed)
    act(one, body=typed)
    [row] = table(export(actor, clock, "leads"))
    for column in ("name", "brand_name", "subject", "next_step_title", "last_action_text"):
        assert row[column] == "Typed •••", column


# --- the file ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t"])
def test_a_leads_text_never_becomes_a_formula(lead, clock, start):
    bad = f"{start}HYPERLINK(1)"
    one = make_prospect(lead.user, name=bad, brand_name=bad, subject=bad)
    act(one, body=f"{bad}x")
    make_followup(one, title=bad)
    [row] = table(export(lead, clock, "leads"))
    for column in ("name", "brand_name", "subject", "next_step_title"):
        assert row[column] == f"'{bad}"
    assert row["last_action_text"] == (f"'{bad}x" if start != "\t" else "HYPERLINK(1)x")  # the list trims it
    response = ask(lead, clock, "leads", language="en")
    head, line = sheet(response)
    at = {text: place for place, text in head.items()}
    assert line[at["Name"]] == line[at["Brand"]] == line[at["Next step: what"]] == bad
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert b"<f>" not in archive.read("xl/worksheets/sheet1.xml")


def test_an_arabic_excel_file_has_headings_and_words(lead, leads, clock):
    response = ask(lead, clock, "leads", filters={"assignee": "me", "sort": "name"})
    head, row = sheet(response)
    at = {text: place for place, text in head.items()}
    assert {"الاسم", "المرحلة", "المسؤول", "التليفون (مخفي)"} <= set(at)
    assert not {"stage_slug", "assignee_id", "id"} & set(at)
    assert (row[at["الأولوية"]], row[at["آخر حركة: النتيجة"]]) == ("عالية", "مردش")
    assert row[at["القيمة المتوقعة"]] == Decimal("1500.50")
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert "العملاء المحتملين" in archive.read("xl/workbook.xml").decode()


def test_every_code_of_a_lead_has_words():
    codes = {*Priority.values, *PEOPLE_KINDS, *FollowUp.Kind.values, "upcoming", "due", "overdue"}
    codes |= {outcome for outcomes in OUTCOMES.values() for outcome in outcomes}
    assert codes - set(labels.WORDS) == set()


# --- limits -----------------------------------------------------------------------------------------------------------


def test_too_many_rows_are_refused_whole_and_a_file_is_not_cut_at_the_lists_page(lead, clock, monkeypatch):
    for _ in range(52):  # the list shows 50 a page
        make_prospect(lead.user)
    assert len(table(export(lead, clock, "leads"))) == 52
    monkeypatch.setattr(datasets, "MAX_ROWS", 52)
    assert export(lead, clock, "leads").status_code == 200
    monkeypatch.setattr(datasets, "MAX_ROWS", 51)
    refused = export(lead, clock, "leads")
    assert (refused.status_code, refused.json()["code"]) == (409, "too_many_rows")
    assert events()[-1].details["refusal"] == "too_many_rows"


def test_a_file_costs_the_same_queries_whatever_its_size(lead, clock):
    package = Package.objects.create(name="Starter pack")  # guard: unscoped-ok: test

    def full_lead(n: int):  # with people of its own
        one = make_prospect(lead.user, phone=phone(7), assignee=staff(f"s{n}@example.test"), package=package)
        act(one, author=staff(f"a{n}@example.test"))
        make_followup(one)

    def cost() -> int:
        lead.step_up(clock, "exports.create")
        with CaptureQueriesContext(connection) as seen:
            assert export(lead, clock, "leads", step_up=False).status_code == 200
        return len(seen)

    full_lead(0)
    first = cost()
    for n in range(1, 9):
        full_lead(n)
    assert cost() == first


# --- the audit --------------------------------------------------------------------------------------------------------


def test_the_audit_names_the_filters_and_holds_none_of_their_values(lead, leads, clock):
    given = {"search": "Alpha", "subject": "Physics", "stage": "new", "assignee": "me", "include_closed": True}
    assert names(table(export(lead, clock, "leads", given))) == ["Alpha"]
    [event] = events()
    said = {name: value for name, value in event.details.items() if value is not None}
    assert set(said) == {"dataset", "format", "filter_names", "row_count", "sha256"}
    assert (said["dataset"], said["row_count"], said["filter_names"]) == ("leads", 1, sorted(given))
    assert not any(word in str(event.details) for word in ("Alpha", "Physics", "First brand", "•"))


@pytest.mark.parametrize(
    "filters",
    [
        {"phone": "private words"},
        {"page": 2},
        {"sort": "private words"},
        {"sort": ""},
        {"private words": ""},
        {"next": "private words"},
        {"priority": "private words"},
        {"assignee": "private words"},
        {"created_from": "private words"},
        {"search": ["private words"]},
    ],
)
def test_a_bad_filter_is_refused_and_its_text_is_not_kept(lead, filters):
    refused = lead.send("post", URL, {"dataset": "leads", "format": "csv", "filters": filters})
    assert (refused.status_code, refused.json()["code"]) == (400, "invalid_filters")
    [event] = events()
    assert event.details["refusal"] == "invalid_filters" and "private words" not in str(event.details)
