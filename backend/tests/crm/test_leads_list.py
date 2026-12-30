"""The leads list of the redesign (docs/design/crm.md §12): what was done last, who was never contacted, the priority,
the masked phone, the saved filters with their counts, and the move in bulk."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import AuditEvent
from crm.models import ProspectActivity

from .conftest import LEAD, SALES, error_of, fresh, make_followup, make_prospect, phone, sign_in, staff

pytestmark = pytest.mark.django_db
LIST = "/api/crm/prospects/"


def act(prospect, kind="call", outcome="answered", body="", ago=timedelta(hours=1), author=None):
    return ProspectActivity.objects.create(
        prospect=prospect, kind=kind, outcome=outcome, body=body, occurred_at=timezone.now() - ago,
        author=author or prospect.created_by,
    )  # fmt: skip


def listed(actor, query="") -> dict:
    answer = actor.get(LIST + query)
    assert answer.status_code == 200, answer.content
    return {row["name"]: row for row in answer.json()["results"]}


@pytest.fixture
def lead(db, clock):
    return sign_in(clock, "lead@example.test", LEAD)


def test_a_row_says_what_a_person_did_last_and_its_first_line(lead):
    one = make_prospect(lead.user, name="One")
    seller = staff("seller@example.test")
    act(one, body="Old", ago=timedelta(days=3))
    newest = act(one, outcome="no_answer", body="Rang twice, no answer.\nWill try on Sunday.", author=seller)
    ProspectActivity.objects.create(prospect=one, kind="stage_changed", occurred_at=timezone.now(), author=seller)
    said = listed(lead)["One"]["last_action"]
    assert (said["id"], said["kind"], said["outcome"]) == (str(newest.pk), "call", "no_answer")
    assert (said["by_name"], said["text"], said["more"]) == (seller.name, "Rang twice, no answer.", True)


@pytest.mark.parametrize(
    ("body", "text", "more"),
    [("", "", False), ("Short.", "Short.", False), ("a" * 160, "a" * 160, False), ("a" * 161, "a" * 159 + "…", True)],
)
def test_the_first_line_is_cut_at_160_characters(lead, body, text, more):
    act(make_prospect(lead.user, name="One"), body=body)
    said = listed(lead)["One"]["last_action"]
    assert (said["text"], said["more"]) == (text, more)


@pytest.mark.parametrize(
    ("body", "text"),
    [
        ("Call him on +20 100 555 0123 at 5", "Call him on ••• at 5"),
        ("رقمه ٠١٠٠٥٥٥٠١٢٣ بعد العصر", "رقمه ••• بعد العصر"),
        ("0100-555-0123/0100.555.0124", "•••"),
        ("Write to someone@example.test, please", "Write to •••, please"),
        ("Write to some.one [at] example [dot] test, please", "Write to •••, please"),
        ("someone (AT) example.test", "•••"),
        ("someone at example dot co dot test now", "••• now"),
        ("some-one{at}example", "•••"),
        ("someone آت example دوت test", "•••"),
        ("إيميله someone [ات] example [نقطة] test", "إيميله •••"),
        ("Meet at school at 5, the dot on the map", "Meet at school at 5, the dot on the map"),
        ("He is at example.test", "He is at example.test"),
        ("Demo on 2027-01-05 at 10:30", "Demo on 2027-01-05 at 10:30"),
        ("Exams end 5/1/2027, 300 students, 45,000 EGP", "Exams end 5/1/2027, 300 students, 45,000 EGP"),
        ("20-10-2012-3456", "•••"),
        ("0100 \u2013 555 \u2013 0123", "•••"),
        ("0100—555—0123", "•••"),
        ("0100_555_0123", "•••"),
        ("0100,555,0123", "•••"),
        ("0100\u060c555\u060c0123", "•••"),
        ("20,100,555,0123", "•••"),
        ("0100\u066c555\u066c0123", "•••"),
        *[(text, text) for text in ("1\u066c250\u066c000", "\u0661\u066c\u0662\u0665\u0660\u066c\u0660\u0660\u0660")],
        ("He offered 1,250,000 EGP, for 1,200 students", "He offered 1,250,000 EGP, for 1,200 students"),
    ],
)
def test_a_contact_typed_into_a_note_is_not_in_the_list(lead, body, text):
    act(make_prospect(lead.user, name="One"), body=body)
    assert listed(lead)["One"]["last_action"]["text"] == text


def test_never_contacted_is_no_call_message_or_meeting_whatever_was_noted(lead):
    make_prospect(lead.user, name="New")
    act(make_prospect(lead.user, name="Noted"), kind="note", outcome="", body="Met his cousin")
    act(make_prospect(lead.user, name="Rung"), outcome="no_answer")
    act(make_prospect(lead.user, name="Lost one", stage_id="contacted"), kind="whatsapp", outcome="sent")
    rows = listed(lead)
    assert {name for name, row in rows.items() if row["never_contacted"]} == {"New", "Noted"}
    assert rows["New"]["last_action"] is None and rows["Noted"]["last_action"]["kind"] == "note"
    assert set(listed(lead, "?never_contacted=true")) == {"New", "Noted"}


def test_the_counts_agree_with_the_saved_filters(lead):
    other = staff("other@example.test", SALES)
    today = timezone.localdate()
    late = make_prospect(lead.user, name="Late")
    make_followup(late, due_on=today - timedelta(days=1))
    now = make_prospect(other, name="Today")
    make_followup(now, due_on=today, assignee=other)
    act(now)
    act(make_prospect(other, name="Quiet"))
    counts = lead.get(LIST + "counts/").json()
    filters = {"mine": "assignee=me", "due_today": "next=today", "overdue": "next=overdue",
               "never_contacted": "never_contacted=true"}  # fmt: skip
    assert {name: counts[name] for name in filters} == {name: len(listed(lead, f"?{q}")) for name, q in filters.items()}
    assert [counts[name] for name in filters] == [1, 1, 1, 1] and counts["open"] == 3


def test_the_phone_is_masked_and_the_whatsapp_number_stands_in(lead):
    make_prospect(lead.user, name="Both", phone=phone(4), whatsapp=phone(5))
    make_prospect(lead.user, name="Only WhatsApp", whatsapp=phone(6))
    make_prospect(lead.user, name="None")
    answer = lead.get(LIST)
    rows = {row["name"]: row for row in answer.json()["results"]}
    sheet = lead.get(f"{LIST}{rows['Both']['id']}/").json()["contacts"]
    assert rows["Both"]["phone_masked"] == sheet["phone"] != phone(4)
    assert rows["Only WhatsApp"]["phone_masked"] and rows["None"]["phone_masked"] is None
    assert [rows[name]["has_whatsapp"] for name in ("Both", "Only WhatsApp", "None")] == [True, True, False]
    assert not any(phone(n) in answer.content.decode() for n in (4, 5, 6))
    assert answer["Cache-Control"] == "no-store"


def test_a_page_costs_the_same_queries_whatever_its_size(lead):
    def cost() -> int:
        with CaptureQueriesContext(
            connection,
        ) as seen:
            listed(lead)
        return len(seen)

    act(make_prospect(lead.user))
    first = cost()
    for _ in range(8):
        one = make_prospect(lead.user, phone=phone(7))
        act(one)
        make_followup(one)
    assert cost() == first


def test_the_priority_is_set_edited_filtered_and_sorted(lead):
    for name, priority in (("A", "low"), ("B", "high"), ("C", None)):
        body = {"name": name, **({"priority": priority} if priority else {})}
        assert lead.send("post", LIST, body).json()["priority"] == (priority or "medium")
    assert list(listed(lead, "?sort=-priority")) == ["B", "C", "A"]
    assert set(listed(lead, "?priority=high")) == {"B"}
    assert lead.get(LIST + "?priority=urgent").status_code == 400
    row = listed(lead)["A"]
    done = lead.send("patch", f"{LIST}{row['id']}/", {"version": 1, "priority": "high"})
    assert done.status_code == 200 and done.json()["priority"] == "high"
    event = AuditEvent.objects.filter(action="crm.prospect_updated").latest("seq")  # guard: unscoped-ok: test
    assert event.details == {"fields": ["priority"]}


# --- the move in bulk -------------------------------------------------------------------------------------------------


def move(actor, prospects, stage="contacted", versions=None):
    items = [{"id": str(p.pk), "version": (versions or {}).get(p.pk, 1)} for p in prospects]
    return actor.send("post", LIST + "move/", {"stage": stage, "items": items})


def test_several_leads_move_to_a_stage_together(lead):
    rows = [make_prospect(lead.user), make_prospect(lead.user), make_prospect(lead.user, stage_id="contacted")]
    answer = move(lead, rows)
    assert (answer.status_code, answer.json()) == (200, {"moved": 2})
    assert {fresh(row).stage_id for row in rows} == {"contacted"} and [fresh(r).version for r in rows] == [2, 2, 1]
    moved = AuditEvent.objects.filter(action="crm.stage_changed")  # guard: unscoped-ok: test
    assert [event.details["to_stage"] for event in moved] == ["contacted"] * 2
    assert ProspectActivity.objects.filter(kind="stage_changed").count() == 2  # guard: unscoped-ok: test


def test_one_lead_that_cannot_move_stops_them_all(clock, lead):
    good = make_prospect(lead.user)
    old = make_prospect(lead.user, version=2)
    assert error_of(move(lead, [good, old])) == "stale_version"
    for stage in ("lost", "converted", "no-such-stage"):
        assert move(lead, [good], stage).status_code == 400
    assert move(lead, []).status_code == 400
    sales = sign_in(clock, "sales@example.test", SALES)
    mine = make_prospect(sales.user)
    assert move(sales, [mine, good]).status_code == 404  # not theirs to see, without saying which
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "all"})
    assert move(viewer, [good]).status_code == 403
    assert {fresh(row).stage_id for row in (good, old, mine)} == {"new"}
