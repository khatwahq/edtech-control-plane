"""The leads list of the redesign (docs/design/crm.md §12): what was done last, who was never contacted, the priority,
the masked phone, the saved filters with their counts, and the move in bulk."""

from __future__ import annotations

import unicodedata
from datetime import timedelta
from time import perf_counter

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import AuditEvent
from crm.contacts import MASK, hide_in_text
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
        ("some-one{at}example.test", "•••"),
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


RLM = "\u200f"
ARABIC = {ord("0") + n: 0x660 + n for n in range(10)}  # the digits of Arabic text
UNSEEN = "\u00ad\u061c\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2060\u2066\u2067\u2068\u2069\ufeff"


@pytest.mark.parametrize(
    ("typed", "shown"),
    [
        ("0100:555:0123", "•••"),
        ("0100|555|0123", "•••"),
        ("0100 | 555 | 0123", "•••"),
        ("+20:100:555:0123", "•••"),
        ("20|100|555|0123", "•••"),
        ("0100-555:0123", "•••"),
        ("0100:555:0123".translate(ARABIC), "•••"),
        ("tel:0100:555:0123", "tel:•••"),
        ("At 09:30 0100:555:0123", "At 09:30 •••"),
        ("0100:555:0123, 2027-01-05", "•••, 2027-01-05"),
        (f"0100 {RLM}-{RLM} 555{RLM}{RLM}0123", "•••"),
        (f"+{RLM}20{RLM}100{RLM}555{RLM}0123", "•••"),
        *[(f"0100{mark}555{mark}0123", "•••") for mark in UNSEEN],
    ],
)
def test_a_number_split_by_a_colon_a_bar_or_an_unseen_mark_is_hidden(typed, shown):
    assert hide_in_text(typed) == shown


def signs() -> list[str]:
    """Every sign of the first plane that is no letter and no digit, spaces and control characters included."""
    return [chr(n) for n in range(0x10000) if not chr(n).isalnum() and unicodedata.category(chr(n)) != "Cs"]


@pytest.mark.parametrize("around", ["{}", " {} ", "  {}  ", "{0}{0}"])
@pytest.mark.parametrize(
    "number", ["010 1234 5678", "+20 100 555 0123", "20 10 1234 5678", "0020 10 1234 5678", "03 123 4567"]
)
def test_no_sign_between_the_groups_of_a_phone_number_shows_it(number, around):
    """A list of the signs people type always misses one, so this tries them all."""
    shown = [sign for sign in signs() if hide_in_text(number.replace(" ", around.format(sign))).count(MASK) != 3]
    assert [f"{ord(sign):04x}" for sign in shown] == []


def cuts(digits: str) -> list[str]:
    """Every way to cut ``digits`` into groups, with a space between them."""
    found = [digits[0]]
    for digit in digits[1:]:
        found = [f"{start}{space}{digit}" for start in found for space in ("", " ")]
    return found


@pytest.mark.parametrize("digits", ["01012345678", "201012345678", "0212345678", "031234567", "0401234567"])
def test_a_phone_number_is_hidden_however_it_is_cut(digits):
    left = [
        text
        for cut in cuts(digits)
        for sign in (", ", " | ", ":", "*", " - ")
        if hide_in_text(text := cut.replace(" ", sign)) != "•••"
    ]
    assert left == []


@pytest.mark.parametrize(
    ("typed", "shown"),
    [
        ("5678 010*1234*5678", "•••"),
        ("20, 10, 1234, 5678".translate(ARABIC), "•••"),
        ("(20), 10, 1234, 5678", "(•••"),
        ("010\u06401234\u06405678", "•••"),
        ("03, 123, 4567 or 040 | 331 | 1234", "••• or •••"),
        ("Ask user (at) example.com", "Ask •••"),
        ("Look (at) this. Now", "Look (at) this. Now"),
        ("name [at] example . test now", "••• now"),
        ("name @ example dot test now", "••• now"),
        ("name [at] example [.] test", "•••"),
        ("name\u200f [at] example [dot] test", "•••"),
        ("name\u200f [\u200fat] example dot test", "•••"),
        ("We looked at the dot com bubble", "We looked at the dot com bubble"),
        ("We met at school . Next week he calls.", "We met at school . Next week he calls."),
        ("Price @ 500 . Confirmed", "Price @ 500 . Confirmed"),
        ("هو آت غدا . انتظر", "هو آت غدا . انتظر"),
        ("Ali at 163 dot com", "•••"),
        ("ali at my dot com", "•••"),
        ("ali at a dot test", "•••"),
        ("ali at the [dot] test", "•••"),
        ("name at mail dot example dot test now", "••• now"),
        ("He is at school.Next week", "He is at school.Next week"),
        ("name at mail.example dot test now", "••• now"),
        ("Ready at 9.30", "Ready at 9.30"),
        ("Call at 5 dot 30", "Call at 5 dot 30"),
        ("Meet at gate 5 dot", "Meet at gate 5 dot"),
        ("20 | 10 | 300 | 450", "20 | 10 | 300 | 450"),
        ("Ages 12, 13, 14, 15, 16", "Ages 12, 13, 14, 15, 16"),
        ("5678 010, 1234, 5678", "•••"),
        ("0, 1, 0, 1, 2, 3, 4, 5, 6, 7, 8", "•••"),
        ("0\ufe0f\u20e31\ufe0f\u20e30\ufe0f\u20e3 1234 5678", "•••"),
        ("010, 1234, 5678".translate(ARABIC), "•••"),
        ("Ask user @example.test", "Ask •••"),
        ("Ask user @ example.test today", "Ask ••• today"),
        ("Ask user\uff20example.test", "Ask •••"),
        ("0100@555@0123 or a01005550123@example.test", "••• or •••"),
        ("Call me @ 5 today", "Call me @ 5 today"),
        ("5 x 300 = 1500", "5 x 300 = 1500"),
        ("12, 15, 20, 300", "12, 15, 20, 300"),
        ("Offer: 1,250,000 + 14% = 1,425,000", "Offer: 1,250,000 + 14% = 1,425,000"),
    ],
)
def test_other_ways_to_type_a_contact_and_what_is_none(typed, shown):
    assert hide_in_text(typed) == shown


@pytest.mark.parametrize(
    "text",
    [
        "10:30",
        "10:30:45",
        "09:00-10:30, 12:00-13:30",
        "09:00 - 10:30 | 11:00 - 12:30",
        "08:00|09:30|11:00",
        "2027-01-05 10:30",
        "2027-01-05T10:30:00",
        "05/01/2027|300|450",
        "01|02|2027",
        "02 | 2027-01-05",
        "300 | 450 | 1200",
        "45,000|1,250,000",
        "1234:5678:9012",
        "01|02|03|04|05",
        "1:1200",
        "09:30-10:45".translate(ARABIC),
        f"10:30{RLM} - {RLM}11:45",
        f"2027{RLM}-{RLM}01{RLM}-{RLM}05",
        f"5{RLM}/1{RLM}/2027",
        f"1{RLM},250{RLM},000 EGP",
        f"{RLM}300 students{RLM}",
    ],
)
def test_times_dates_prices_and_ids_stay(text):
    assert hide_in_text(text) == text


@pytest.mark.parametrize(
    "piece",
    [
        "a",
        "a@",
        "1",
        "0",
        "+",
        "0:",
        "0|",
        "05|",
        "09:00-",
        "1,234",
        "2027-01-05 ",
        RLM,
        f"0{RLM}",
        f"0100{RLM * 999}:",
        "0, ",
        "0 * ",
        "+ ",
        "a  ",
        "a  @  ",
        "\ufe0f*",
        "\u0640",  # the stroke is a letter and unseen
        "a\u0640",
        "a at ",
        "a [at] b . ",
        "a at b dot ",
    ],
)
def test_a_long_text_is_read_quickly(piece):
    text = (piece * 10_000)[:10_000] + "x"
    took = []
    for _ in range(3):  # the best one: a busy machine can stop any single run for longer than this
        started = perf_counter()
        hide_in_text(text)
        took.append(perf_counter() - started)
    assert min(took) < 0.1  # a few milliseconds; one that looks back over the text takes far longer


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
