"""The feed of every action on every lead as a file (decision 56): the feed's own rows, order, scope and refusals, no
contact in any text, and nothing of a lead in the audit log."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import urlencode

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crm.models import CONTACT_FIELDS, OUTCOMES, ActivityKind, ProspectActivity, Stage
from crm.throttles import RevealThrottle
from exports import datasets, labels
from exports.datasets import CrmActivityFilters
from tests.crm.conftest import make_prospect, phone, staff

from .conftest import URL, events, export, sign_in, table
from .test_finance_tabs import ask, sheet

pytestmark = pytest.mark.django_db
DATASET, FEED = "crm_activity", "/api/crm/activity/"
READ = {"crm.export": "all", "crm.view": "all"}
FULL = {**READ, "crm.manage": "all"}
OWN = {"crm.export": "all", "crm.view": "own", "crm.manage": "own"}


def act(prospect, author, kind="call", outcome="answered", ago=timedelta(0), **fields):
    return ProspectActivity.objects.create(
        prospect=prospect, kind=kind, outcome=outcome, occurred_at=timezone.now() - ago, author=author, **fields
    )


@pytest.fixture
def lead(db, clock):
    return sign_in(clock, "lead@example.test", FULL)


@pytest.fixture
def seller(lead):
    """Another seller, and actions that differ in everything the feed filters by."""
    other = staff("other@example.test", {"crm.view": "own"})
    a = make_prospect(lead.user, name="Alpha", brand_name="First brand", phone=phone(11))
    b = make_prospect(other, name="Beta", stage_id="contacted", email="hidden@example.test")
    act(a, lead.user, outcome="no_answer", duration_minutes=5, body=f"Asked to ring {phone(13)}\nSecond line")
    act(a, other, kind="whatsapp", outcome="interested", ago=timedelta(days=1))
    act(b, other, kind="note", outcome="", body="A note", ago=timedelta(days=2))
    act(b, other, kind="demo", outcome="held", ago=timedelta(days=40), from_stage="new", to_stage="contacted")
    act(b, lead.user, ago=timedelta(days=400))
    same = timezone.now() - timedelta(days=3)  # the same moment: the feed's second and third keys decide
    for _ in range(3):
        ProspectActivity.objects.create(
            prospect=a, kind="call", outcome="busy", occurred_at=same, created_at=same, author=other
        )
    act(b, lead.user, kind="stage_changed", outcome="", from_stage="new", to_stage="contacted")
    act(a, lead.user, kind="revealed", outcome="phone")
    return other


def listed(actor, **query) -> list[dict]:
    answer = actor.get(f"{FEED}?{urlencode(query)}")
    assert answer.status_code == 200, answer.content
    assert answer.json()["next"] is None
    return answer.json()["results"]


# --- who --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("held", [READ, OWN, {"crm.export": "all", "crm.manage": "all"}])
def test_it_is_offered_with_the_feeds_own_filters(clock, held):
    rows = sign_in(clock, "exporter@example.test", held).get("/api/exports/datasets/").json()["results"]
    [row] = [row for row in rows if row["dataset"] in (DATASET,)]
    assert row["filters"] == list(CrmActivityFilters().fields)
    assert set(row["filters"]) == {"seller", "kind", "outcome", "stage", "period", "from", "to"}


@pytest.mark.parametrize(
    "held",
    [
        {"crm.view": "all", "crm.manage": "all", "crm.assign": "all"},
        {"crm.export": "all"},
        {"activity.export": "all", "clients.business_metrics": "all", "crm.view": "all"},
    ],
)
def test_it_needs_the_export_and_a_read_permission(clock, held):
    refused = export(sign_in(clock, "less@example.test", held), clock, DATASET)
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    [event] = events()
    assert (event.details["dataset"], event.details["refusal"]) == (DATASET, "permission_denied")


def test_it_needs_a_fresh_code_for_each_file(lead, clock):
    refused = export(lead, clock, DATASET, step_up=False)
    assert refused.status_code == 403 and refused.json()["purpose"] == "exports.create"
    assert export(lead, clock, DATASET).status_code == 200
    assert export(lead, clock, DATASET, step_up=False).json()["code"] == "step_up_required"


def test_at_scope_own_the_file_holds_the_actions_on_the_callers_leads_only(seller, clock):
    me = sign_in(clock, "me@example.test", OWN)
    mine, theirs = make_prospect(me.user, name="Mine"), make_prospect(seller, name="Theirs")
    act(mine, seller)
    act(mine, me.user, ago=timedelta(days=1))
    act(theirs, me.user)
    for query in ({}, {"seller": "me"}, {"kind": "call"}, {"stage": "contacted"}):
        rows = table(export(me, clock, DATASET, query))
        assert [row["id"] for row in rows] == [row["id"] for row in listed(me, **query)], query
        assert {row["lead_name"] for row in rows} <= {"Mine"}
    assert len(table(export(me, clock, DATASET))) == 2
    assert me.get(f"{FEED}?seller={seller.pk}").status_code == 400  # refused by the feed too
    refused = export(me, clock, DATASET, {"seller": str(seller.pk)})
    assert (refused.status_code, refused.json()["code"]) == (400, "invalid_filters")


# --- the same rows ----------------------------------------------------------------------------------------------------


def test_every_filter_gives_the_feeds_rows_in_its_order(lead, seller, clock):
    today = timezone.localdate()
    day = str(today - timedelta(days=2))
    outcomes = {outcome for words in OUTCOMES.values() for outcome in words}
    queries = [
        {},
        *({"kind": kind} for kind in ActivityKind.values),
        *({"outcome": outcome} for outcome in sorted(outcomes)),
        *({"period": name} for name in ("7d", "30d", "this_month", "last_month", "this_year", "lifetime")),
        {"seller": "me"},
        {"seller": str(seller.pk)},
        {"stage": "contacted"},
        {"stage": "no-such-stage"},
        {"stage": " contacted "},
        {"seller": "", "kind": "", "outcome": "", "stage": ""},
        {"period": "custom", "from": day, "to": day},
        {"period": "custom", "from": str(today - timedelta(days=50)), "to": day},
        {"seller": str(seller.pk), "kind": "call", "outcome": "busy", "stage": "new", "period": "7d"},
        {"seller": "me", "kind": "stage_changed", "stage": "contacted"},
        {"seller": "me", "outcome": "held"},
    ]
    sizes = set()
    for query in queries:
        rows, shown = table(export(lead, clock, DATASET, query)), listed(lead, **query)
        assert [row["id"] for row in rows] == [row["id"] for row in shown], query
        sizes.add(len(rows))
    assert {0, 1, 3, 8} <= sizes


def test_a_row_says_what_the_feeds_row_says(lead, seller, clock):
    stages = {"": "", **dict(Stage.objects.values_list("slug", "name"))}  # guard: unscoped-ok: test
    seen = 0
    for query in ({}, {"kind": "stage_changed"}, {"kind": "revealed"}):
        for row, item in zip(table(export(lead, clock, DATASET, query)), listed(lead, **query), strict=True):
            prospect, seen = item["prospect"], seen + 1
            assert datetime.fromisoformat(row.pop("occurred_at")) == datetime.fromisoformat(
                item["occurred_at"]
            ).replace(microsecond=0)
            # guard: not-a-secret: compares who logged an action, by id and name
            assert row == {
                "id": item["id"],
                "author_id": item["author"],
                "author_name": item["author_name"],
                "lead_id": prospect["id"],
                "lead_name": prospect["name"],
                "lead_brand_name": prospect["brand_name"],
                "lead_stage_slug": prospect["stage"],
                "lead_stage_name": stages[prospect["stage"]],
                "action_kind": item["kind"],
                "action_outcome": item["outcome"],
                "duration_minutes": str(item["duration_minutes"] or ""),
                "action_text": item["body"],
                "from_stage_slug": item["from_stage"],
                "from_stage_name": stages[item["from_stage"]],
                "to_stage_slug": item["to_stage"],
                "to_stage_name": stages[item["to_stage"]],
            }
    assert seen == 10


def test_a_time_is_cairos(lead, clock):
    one = act(make_prospect(lead.user), lead.user)
    [row] = table(export(lead, clock, DATASET))
    assert row["occurred_at"] == timezone.localtime(one.occurred_at).isoformat(timespec="seconds")
    assert row["occurred_at"].endswith(("+02:00", "+03:00"))


# --- contacts ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("held", [READ, FULL])
@pytest.mark.parametrize("form", ["csv", "xlsx"])
def test_no_contact_is_ever_in_clear_even_for_who_may_reveal_it(seller, clock, monkeypatch, held, form):
    def spent(*args):
        raise AssertionError("an export is no reveal")

    monkeypatch.setattr(RevealThrottle, "allow_request", spent)
    actor = sign_in(clock, "exporter@example.test", held)
    for query, said in (({}, "Asked to ring •••"), ({"kind": "revealed"}, "Contact shown")):
        response = ask(actor, clock, DATASET, form=form, language="en", filters=query)
        text = response.content.decode() if form == "csv" else "".join(str(row) for row in sheet(response))
        assert said in text and "hidden@example.test" not in text
        for n in (11, 13):
            assert phone(n) not in text and phone(n)[3:] not in text


@pytest.mark.parametrize("held", [READ, FULL, OWN])
@pytest.mark.parametrize(
    "contact",
    [
        "+20 100 555 0123",
        "0100:555:0123",
        "0100-555-0123",
        "\u0660\u0661\u0660\u0660\u0665\u0665\u0665\u0660\u0661\u0662\u0663",  # Arabic digits
        "\u0660\u0661\u0660\u0660 \u0665\u0665\u0665 \u0660\u0661\u0662\u0663",  # and spaces
        "\u06f0\u06f1\u06f0\u06f0-\u06f5\u06f5\u06f5-\u06f0\u06f1\u06f2\u06f3",  # Persian digits
        "0100\u200f555\u200f0123",
        "someone@example.test",
    ],
)
def test_a_contact_typed_into_any_text_is_not_in_the_file(clock, held, contact):
    actor = sign_in(clock, "exporter@example.test", held)
    typed = f"Typed {contact}"
    act(make_prospect(actor.user, name=typed, brand_name=typed), actor.user, body=f"{typed}\n{typed}")
    [row] = table(export(actor, clock, DATASET))
    assert (row["lead_name"], row["lead_brand_name"]) == ("Typed •••", "Typed •••")
    assert row["action_text"] == "Typed •••\nTyped •••"


# --- the file ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t"])
def test_typed_text_never_becomes_a_formula(lead, clock, start):
    bad = f"{start}HYPERLINK(1)"
    act(make_prospect(lead.user, name=bad, brand_name=bad), lead.user, body=bad)
    [row] = table(export(lead, clock, DATASET))
    assert row["lead_name"] == row["lead_brand_name"] == row["action_text"] == f"'{bad}"
    response = ask(lead, clock, DATASET, language="en")
    head, line = sheet(response)
    at = {text: place for place, text in head.items()}
    assert line[at["Lead"]] == line[at["Lead's brand"]] == line[at["Text"]] == bad
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert b"<f>" not in archive.read("xl/worksheets/sheet1.xml")


HEADINGS = {
    "en": [
        "When", "By", "Lead", "Lead's brand", "Lead's stage now", "Action", "Result", "Minutes", "Text", "Moved from",
        "Moved to",
    ],
    "ar": [
        "إمتى", "مين", "العميل المحتمل", "براند العميل", "مرحلة العميل دلوقتي", "الحركة", "النتيجة",
        "المدة بالدقايق", "التفاصيل", "اتنقل من", "اتنقل لـ",
    ],
}  # fmt: skip


@pytest.mark.parametrize(("language", "words"), [("en", ("Call", "No answer")), ("ar", ("مكالمة", "مردش"))])
def test_a_file_for_a_person_has_headings_and_words(lead, seller, clock, language, words):
    query = {"outcome": "no_answer"}
    kind, result = HEADINGS[language][5:7]
    [row] = table(ask(lead, clock, DATASET, form="csv", language=language, filters=query))
    assert list(row) == HEADINGS[language] and (row[kind], row[result]) == words
    response = ask(lead, clock, DATASET, language=language, filters=query)
    head, line = sheet(response)
    assert list(head.values()) == HEADINGS[language]
    at = {text: place for place, text in head.items()}
    assert (line[at[kind]], line[at[result]]) == words
    assert line[at[HEADINGS[language][7]]] == Decimal(5)
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert labels.DATASETS[DATASET][language == "ar"] in archive.read("xl/workbook.xml").decode()
        assert (b'rightToLeft="1"' in archive.read("xl/worksheets/sheet1.xml")) == (language == "ar")


def test_every_code_of_an_action_has_words():
    codes = {*ActivityKind.values, *CONTACT_FIELDS, *(outcome for words in OUTCOMES.values() for outcome in words)}
    assert codes - set(labels.WORDS) == set()


def test_nothing_found_is_a_file_with_headings_only(lead, clock):
    assert table(export(lead, clock, DATASET)) == []
    assert [list(row.values()) for row in sheet(ask(lead, clock, DATASET, language="en"))] == [HEADINGS["en"]]
    assert [event.details["row_count"] for event in events()] == [0, 0]


# --- limits -----------------------------------------------------------------------------------------------------------


def test_too_many_rows_are_refused_whole_and_a_file_is_not_cut_at_the_feeds_page(lead, clock, monkeypatch):
    one = make_prospect(lead.user)
    for _ in range(52):  # the feed shows 50 a page
        act(one, lead.user)
    assert len(table(export(lead, clock, DATASET))) == 52
    monkeypatch.setattr(datasets, "MAX_ROWS", 52)
    assert export(lead, clock, DATASET).status_code == 200
    monkeypatch.setattr(datasets, "MAX_ROWS", 51)
    refused = export(lead, clock, DATASET)
    assert (refused.status_code, refused.json()["code"]) == (409, "too_many_rows")
    assert events()[-1].details["refusal"] == "too_many_rows"


def test_a_file_costs_the_same_queries_whatever_its_size(lead, clock):
    def one_more(n: int):  # with people of its own
        person = staff(f"s{n}@example.test")
        act(make_prospect(person), person, from_stage="new", to_stage="contacted")

    def cost() -> int:
        lead.step_up(clock, "exports.create")
        with CaptureQueriesContext(connection) as seen:
            assert export(lead, clock, DATASET, step_up=False).status_code == 200
        return len(seen)

    one_more(0)
    first = cost()
    for n in range(1, 9):
        one_more(n)
    assert cost() == first


# --- the audit --------------------------------------------------------------------------------------------------------


def test_the_audit_names_the_filters_and_holds_none_of_their_values(lead, seller, clock):
    given = {"seller": str(seller.pk), "kind": "whatsapp", "outcome": "interested", "stage": "new", "period": "7d"}
    assert len(table(export(lead, clock, DATASET, given))) == 1
    [event] = events()
    said = {name: value for name, value in event.details.items() if value is not None}
    assert set(said) == {"dataset", "format", "filter_names", "row_count", "sha256"}
    assert (said["dataset"], said["row_count"], said["filter_names"]) == (DATASET, 1, sorted(given))
    assert not any(word in str(event.details) for word in (str(seller.pk), "whatsapp", "interested", "Alpha", "•"))


@pytest.mark.parametrize(
    "filters",
    [
        {"page": 2},
        {"page_size": "50"},
        {"private words": ""},
        {"search": "private words"},
        {"seller": "private words"},
        {"kind": "private words"},
        {"outcome": "private words"},
        {"outcome": "phone"},
        {"period": "private words"},
        {"period": ""},
        {"period": "7d", "from": ""},
        {"from": "2026-01-01", "to": "2026-01-02"},
        {"period": "custom"},
        {"period": "custom", "from": "2026-02-30", "to": "2026-03-01"},
        {"period": "custom", "from": "2026-03-02", "to": "2026-03-01"},
        {"kind": ["private words"]},
    ],
)
def test_a_bad_filter_is_refused_as_the_feed_refuses_it_and_its_text_is_not_kept(lead, filters):
    refused = lead.send("post", URL, {"dataset": DATASET, "format": "csv", "filters": filters})
    assert (refused.status_code, refused.json()["code"]) == (400, "invalid_filters")
    [event] = events()
    assert event.details["refusal"] == "invalid_filters" and "private words" not in str(event.details)
    if not {"page", "page_size", "private words", "search"} & set(filters):  # the feed ignores or pages by those
        assert lead.get(f"{FEED}?{urlencode(filters)}").status_code == 400
