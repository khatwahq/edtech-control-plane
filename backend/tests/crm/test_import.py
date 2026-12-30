"""Leads from a file (docs/design/crm.md §13): the check, the import, duplicates in and out of the caller's scope, the
same request twice, who may, the limits, and an audit log without a name or a contact. All data is invented."""

from __future__ import annotations

import json
import threading
import time

import pytest
from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import AuditEvent
from crm import contacts, lead_import, services
from crm.models import AppendOnlyError, LeadImport, LostReason, Prospect, Source, Stage
from crm.throttles import ImportThrottle
from exports import labels, xlsxfile
from features.models import Package
from fleet.models import Client
from rbac import catalog
from rbac.models import RolePermission
from tests.accounts.test_review_blockers import _run_named
from tests.rbac.test_staff_races import RACE, _join

from .conftest import LEAD, SALES, make_prospect, phone, sign_in, staff
from .test_import_files import book

pytestmark = pytest.mark.django_db

CHECK, IMPORT = "/api/crm/prospects/import/check/", "/api/crm/prospects/import/"
MAY = {"crm.import": "all"}
ENGLISH = ["Name", "Brand", "Subject", "Phone", "WhatsApp", "Email", "Stage", "Source", "Priority", "Estimate",
           "Estimate currency", "Package", "Notes"]  # fmt: skip
ARABIC = ["الاسم", "البراند", "المادة", "التليفون", "واتساب", "الإيميل", "المرحلة", "المصدر", "الأولوية",
          "القيمة المتوقعة", "عملة التقدير", "الباقة", "ملاحظات"]  # fmt: skip


@pytest.fixture
def lead(db, clock):
    return sign_in(clock, "lead@example.test", {**LEAD, **MAY})


@pytest.fixture
def seller(db, clock):
    return sign_in(clock, "seller@example.test", {**SALES, **MAY})


def csv_of(*rows) -> bytes:
    return "\r\n".join(",".join(f'"{cell}"' for cell in row) for row in rows).encode()


def send(actor, path, content: bytes, name="leads.csv", **form):
    cache.clear()  # the throttle has its own test
    return actor.client.post(path, {"file": SimpleUploadedFile(name, content), **form})


def check(actor, content, name="leads.csv", **form) -> dict:
    answer = send(actor, CHECK, content, name, **form)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


def save(actor, clock, content, name="leads.csv", *, check_hash=None, step_up=True, **form):
    """The import of what was checked (checked here, unless the test did)."""
    seen = check_hash or check(actor, content, name, **form)["check_hash"]
    if step_up:
        cache.clear()
        actor.step_up(clock, "crm.import")
    return send(actor, IMPORT, content, name, check_hash=seen, duplicates="skip", **form)


def leads() -> dict[str, Prospect]:
    return {row.name: row for row in Prospect.objects.all()}  # guard: unscoped-ok: test


def results(answer: dict) -> list[str]:
    return [row["result"] for row in answer["rows"]]


def problems(answer: dict) -> list[dict[str, str]]:
    return [{one["field"]: one["code"] for one in row["problems"]} for row in answer["rows"]]


def events(*actions) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action__in=actions or ("crm.leads_imported",)).order_by("seq"))


def refused(answer) -> tuple[int, str]:
    return answer.status_code, answer.json()["code"]


# --- the happy path ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
@pytest.mark.parametrize("language", ["en", "ar"])
def test_a_file_in_each_language_and_type(lead, clock, language, kind):
    package = Package.objects.create(name="Gold")
    stage = Stage.objects.get(slug="contacted")  # guard: unscoped-ok: test
    source = Source.objects.get(slug="facebook")  # guard: unscoped-ok: test
    headings = ENGLISH if language == "en" else ARABIC
    high, amount = ("High", "1,500.50") if language == "en" else ("عالية", "\u0661\u0665\u0660\u0660\u066b\u0665")
    full = ["=SUM(1)", "Brand A", "Physics", "\u0660\u0661" + "\u0660" * 8 + "\u0661",
            "+20 100 000 0002", " Someone@Example.test ", stage.name, source.name, high, amount, "egp", "gold",
            "Met at an event"]  # fmt: skip
    rows = [full, ["Second", *[""] * 12]]
    if kind == "csv":
        content = csv_of(headings, *rows)
    else:
        content = xlsxfile.render(
            headings, ENGLISH, [dict(zip(ENGLISH, r, strict=True)) for r in rows], sheet="A", right_to_left=False
        )
    seen = check(lead, content, f"leads.{kind}")
    assert not leads(), "a check writes no lead"
    assert seen["file"]["type"] == kind and seen["ignored_columns"] == [] and len(seen["columns"]) == 13
    assert seen["totals"] == {"rows": 2, "create": 2, "duplicate": 0, "invalid": 0, "create_without_contact": 1}
    first, second = seen["rows"]
    assert first == {
        "row": 2,
        "result": "create",
        "problems": [],
        "duplicate": None,
        "values": {
            "name": "=SUM(1)",
            "brand_name": "Brand A",
            "subject": "Physics",
            "notes": "Met at an event",
            "stage": "contacted",
            "source": "facebook",
            "priority": "high",
            "estimate_minor": 150_050,
            "estimate_currency": "EGP",
            "package": str(package.pk),
            "contacts": {"phone": "•••• 01", "whatsapp": "•••• 02", "email": "s•••@•••"},
        },
    }
    assert (second["values"]["stage"], second["values"]["source"], second["values"]["priority"]) == (
        "new", None, "medium",
    )  # fmt: skip
    saved = save(lead, clock, content, f"leads.{kind}", check_hash=seen["check_hash"])
    assert saved.status_code == 201, saved.content
    record = LeadImport.objects.get()  # guard: unscoped-ok: test
    assert saved.json() == {"id": str(record.pk), "created": 2, "duplicates": 0, "invalid": 0, "repeated": False}
    row = leads()["=SUM(1)"]
    assert [contacts.unseal(row, field) for field in ("phone", "whatsapp", "email")] == [
        "+201000000001", "+201000000002", "someone@example.test",
    ]  # fmt: skip
    assert (row.stage_id, row.source_id, row.priority, row.package_id) == ("contacted", "facebook", "high", package.pk)
    assert (row.estimate_minor, row.estimate_currency, row.version) == (150_050, "EGP", 1)
    assert (row.assignee_id, row.created_by_id, row.notes) == (lead.user.pk, lead.user.pk, "Met at an event")


def test_a_lead_from_a_file_is_a_lead_made_by_hand(lead, clock):
    """The same values through both ways give the same row, but for ids, times and what is encrypted."""
    values = {"name": "By hand", "brand_name": "B", "phone": phone(1), "email": "a@example.test", "notes": "N"}
    assert lead.send("post", "/api/crm/prospects/", values).status_code == 201
    values = {**values, "name": "By file", "phone": phone(2), "email": "b@example.test"}
    assert save(lead, clock, csv_of(values, values.values())).status_code == 201
    differ = {"id", "name", "created_at", "updated_at"}
    hand, filed = (
        {f.attname: getattr(leads()[name], f.attname) for f in Prospect._meta.fields} for name in ("By hand", "By file")
    )
    for field in hand.keys() - differ:
        if not field.endswith(("_nonce", "_ciphertext", "_digest")):
            assert hand[field] == filed[field], field


def test_the_timeline_says_that_the_lead_came_from_a_file(lead, clock):
    assert save(lead, clock, csv_of(["Name"], ["From a file"])).status_code == 201
    assert lead.send("post", "/api/crm/prospects/", {"name": "By hand"}).status_code == 201
    seen = {}
    for name, row in leads().items():
        [line] = lead.get(f"/api/crm/prospects/{row.pk}/timeline/").json()["results"]
        assert (line["kind"], line["to_stage"], line["assignee"]) == ("created", "new", str(lead.user.pk))
        seen[name] = line["from_import"]
    assert seen == {"From a file": True, "By hand": False}


def test_columns_in_any_order_and_the_unknown_ones_are_named(lead):
    content = csv_of(
        ["Phone (masked)", "  NAME ", "Shoe size", "", "الايميل"], ["•••• 12", "Sara", "38", "loose", "s@example.test"]
    )
    seen = check(lead, content)
    assert seen["columns"] == ["name", "email"]
    assert seen["ignored_columns"] == [
        {"column": 1, "heading": "Phone (masked)"},
        {"column": 3, "heading": "Shoe size"},
        {"column": 4, "heading": ""},
    ]
    assert seen["rows"][0]["values"]["contacts"] == {"phone": None, "whatsapp": None, "email": "s•••@•••"}


def test_the_headings_are_those_of_the_export():
    """Every column both have, by the export's own words; and the priorities' words."""
    for field, (name, *words) in lead_import.HEADINGS.items():
        if name in labels.COLUMNS:
            assert tuple(words) == labels.COLUMNS[name], field
    missing = {name for name, *_ in lead_import.HEADINGS.values()} - set(labels.COLUMNS)
    assert missing == {"phone", "whatsapp", "email", "notes"}  # never in the export
    for code, (_, *words) in lead_import.PRIORITIES.items():
        assert tuple(words) in (labels.WORDS[code],)


def test_a_number_that_excel_made_of_a_phone_is_still_the_phone(lead, clock):
    """Excel drops the 0 or the + of a number typed without quotes."""
    rows = '<row><c t="str"><v>Name</v></c><c t="str"><v>Phone</v></c></row>'
    for name, value in (("A", "1000000001"), ("B", "201000000002"), ("C", "2.01000000003E11")):
        rows += f'<row><c t="str"><v>{name}</v></c><c><v>{value}</v></c></row>'
    assert save(lead, clock, book(rows), "a.xlsx").status_code == 201
    assert {name: contacts.unseal(row, "phone") for name, row in leads().items()} == {
        "A": "+201000000001", "B": "+201000000002", "C": "+201000000003",
    }  # fmt: skip


# --- problems ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("heading", "cell", "field", "code"),
    [
        ("Name", "", "name", "blank"),
        ("Name", "x" * 201, "name", "max_length"),
        ("Brand", "x" * 201, "brand_name", "max_length"),
        ("Subject", "x" * 101, "subject", "max_length"),
        ("Notes", "x" * 1001, "notes", "max_length"),
        ("Notes", "x" * 100_000, "notes", "max_length"),
        ("Phone", "12", "phone", "invalid"),
        ("Phone", "2.01E+11", "phone", "invalid"),
        ("Phone", "=1+1", "phone", "invalid"),
        ("WhatsApp", "call him", "whatsapp", "invalid"),
        ("Email", "nobody", "email", "invalid"),
        ("Stage", "Nowhere", "stage", "not_available"),
        ("Stage", "lost", "stage", "not_available"),
        ("Stage", "converted", "stage", "not_available"),
        ("Source", "Nowhere", "source", "not_available"),
        ("Package", "Nothing", "package", "not_available"),
        ("Priority", "urgent", "priority", "invalid_choice"),
        ("Estimate", "100", "estimate_currency", "required"),
        ("Estimate", "a lot", "estimate_amount", "invalid"),
        ("Estimate", "-5", "estimate_amount", "invalid"),
        ("Estimate", "1.005", "estimate_amount", "invalid"),
        ("Estimate currency", "EGP", "estimate_amount", "required"),
        ("Estimate currency", "pounds", "estimate_currency", "invalid"),
    ],
)
def test_each_problem_has_its_field_and_its_code(lead, heading, cell, field, code):
    columns = {"Name": "Sara", "Brand": "Kept", heading: cell}
    seen = check(lead, csv_of(columns, columns.values()))
    [row] = seen["rows"]
    assert (row["result"], problems(seen)) in (("invalid", [{field: code}]),)
    if heading != "Brand":
        assert row["values"]["brand_name"] == "Kept"  # the good values of a bad row are still shown
    assert seen["totals"]["create"] == 0


def test_every_problem_of_a_row_is_told_at_once_and_no_bad_value_comes_back(lead):
    seen = check(lead, csv_of(["Name", "Phone", "Email", "Stage"], ["", "SECRET-A", "SECRET-B", "SECRET-C"]))
    assert problems(seen) == [{"name": "blank", "phone": "invalid", "email": "invalid", "stage": "not_available"}]
    assert "SECRET" not in json.dumps(seen)


def test_an_excel_formula_is_a_problem_of_its_cell_and_is_never_read(lead):
    rows = '<row><c t="str"><v>Name</v></c><c t="str"><v>Notes</v></c></row>'
    rows += '<row><c t="str"><f>HYPERLINK("x")</f><v>Sara</v></c><c t="str"><v>Fine</v></c></row>'
    seen = check(lead, book(rows), "a.xlsx")
    assert problems(seen) == [{"name": "formula"}]
    assert (seen["rows"][0]["values"]["name"], seen["rows"][0]["values"]["notes"]) == (None, "Fine")


def test_what_was_switched_off_cannot_be_chosen(lead):
    Package.objects.create(name="Old", archived_at=timezone.now())
    Source.objects.filter(slug="facebook").update(is_active=False)  # guard: unscoped-ok: test
    Stage.objects.filter(slug="contacted").update(is_active=False)  # guard: unscoped-ok: test
    seen = check(lead, csv_of(["Name", "Stage", "Source", "Package"], ["A", "contacted", "facebook", "Old"]))
    assert problems(seen) == [dict.fromkeys(("package", "source", "stage"), "not_available")]
    for form in ({"stage": "contacted"}, {"source": "facebook"}, {"stage": "lost"}):
        assert send(lead, CHECK, csv_of(["Name"], ["A"]), **form).status_code == 400


def test_only_the_good_rows_are_imported(lead, clock):
    content = csv_of(["Name", "Phone"], ["Good", phone(1)], ["", phone(2)], ["Bad", "12"], ["Good too", ""])
    saved = save(lead, clock, content)
    assert saved.json() | {"id": ""} == {"id": "", "created": 2, "duplicates": 0, "invalid": 2, "repeated": False}
    assert set(leads()) == {"Good", "Good too"}


# --- duplicates -------------------------------------------------------------------------------------------------------


def test_duplicates_inside_the_file(lead, clock):
    content = csv_of(
        ["Name", "Phone", "WhatsApp", "Email"],
        ["", phone(1), "", ""],  # not imported, so the next row is no duplicate of it
        ["A", phone(1), "", "a@example.test"],
        ["B", "", phone(1), "b@example.test"],  # a phone and a WhatsApp number alike
        ["C", "", "", "b@example.test"],  # like B, which is not imported
        ["D", "", "", "A@EXAMPLE.TEST"],
        ["E", phone(5), phone(5), ""],  # the same number twice in one row
        ["F", "", "", ""],
        ["F", "", "", ""],  # no contact: nothing says they are one person
    )
    seen = check(lead, content)
    assert results(seen) == ["invalid", "create", "duplicate", "create", "duplicate", "create", "create", "create"]
    assert [row["duplicate"] for row in seen["rows"] if row["duplicate"]] == [{"of": "row", "row": 3}] * 2
    assert save(lead, clock, content).json()["created"] == 5


def _others(lead) -> dict[str, Prospect]:
    """A lead in each state a lead can be in, none of them the seller's."""
    client = Client.objects.create(name="C", slug="c")
    reason = LostReason.objects.first()  # guard: unscoped-ok: test
    now = timezone.now()
    lost = {"stage_id": "lost", "lost_reason": reason, "lost_at": now}
    won = {
        "stage_id": "converted", "converted_client": client, "converted_at": now, "converted_by": lead.user,
    }  # fmt: skip
    return {
        "open": make_prospect(lead.user, name="HIDDEN-1", phone=phone(1)),
        "whatsapp": make_prospect(lead.user, name="HIDDEN-2", whatsapp=phone(2)),
        "unassigned": make_prospect(lead.user, name="HIDDEN-3", assignee=None, email="three@example.test"),
        "lost": make_prospect(lead.user, name="HIDDEN-4", phone=phone(4), **lost),
        "converted": make_prospect(lead.user, name="HIDDEN-5", phone=phone(5), **won),
    }


def test_a_lead_that_exists_is_a_duplicate_whoever_may_see_it_and_nothing_else_is_said(lead, seller, clock):
    others = _others(lead)
    make_prospect(seller.user, name="Mine", phone=phone(6))
    content = csv_of(
        ["Name", "Phone", "Email"],
        *([f"New {n}", phone(n), ""] for n in (1, 2, 4, 5, 6)),
        ["New 3", "", "Three@example.test"],
        ["New 7", phone(7), ""],
    )
    seen = check(seller, content)
    assert results(seen) == ["duplicate"] * 6 + ["create"]
    # the seller's own lead and those of others look the same, as in a single create (409 duplicate_contact)
    assert [row["duplicate"] for row in seen["rows"][:6]] == [{"of": "lead", "row": None}] * 6
    text = json.dumps(seen)
    assert "HIDDEN" not in text and str(lead.user.pk) not in text
    assert not any(str(row.pk) in text for row in others.values())
    before = {name: row.updated_at for name, row in leads().items()}
    saved = save(seller, clock, content)
    assert (saved.json()["created"], saved.json()["duplicates"]) == (1, 6)
    now = leads()
    assert set(now) - set(before) == {"New 7"} and all(now[name].updated_at == at for name, at in before.items())


def test_an_erased_lead_is_nobodys_duplicate(lead):
    """Erasure empties the contacts (a prospect is never deleted): as in a single create, the number is free again."""
    make_prospect(lead.user, name="Erased", erased_at=timezone.now())
    assert results(check(lead, csv_of(["Name", "Phone"], ["A", phone(1)]))) == ["create"]


def test_the_choice_about_duplicates_is_skip_and_must_be_made(lead, clock):
    content = csv_of(["Name"], ["A"])
    seen = check(lead, content)["check_hash"]
    lead.step_up(clock, "crm.import")
    for form in ({}, {"duplicates": "overwrite"}, {"duplicates": ""}):
        answer = send(lead, IMPORT, content, check_hash=seen, **form)
        assert answer.status_code == 400 and "duplicates" in answer.json()["fields"]
    for wrong in ("", "x", seen.upper() + "!"):
        answer = send(lead, IMPORT, content, check_hash=wrong, duplicates="skip")
        assert answer.status_code == 400 and "check_hash" in answer.json()["fields"]
    assert not leads()


# --- what was checked is what is saved --------------------------------------------------------------------------------


def test_another_file_or_another_choice_after_the_check_is_refused(lead, clock):
    content = csv_of(["Name"], ["A"])
    seen = check(lead, content)["check_hash"]
    changed = (409, "check_changed")
    assert refused(save(lead, clock, csv_of(["Name"], ["B"]), check_hash=seen)) == changed
    assert refused(save(lead, clock, content, check_hash=seen, stage="contacted")) == changed
    assert refused(save(lead, clock, content, check_hash=seen, source="facebook")) == changed
    assert refused(save(lead, clock, content, check_hash=seen, assignee="")) == changed
    assert not leads() and not events()
    assert save(lead, clock, content, check_hash=seen).status_code == 201


def test_a_panel_that_changed_after_the_check_is_refused(lead, clock):
    content = csv_of(["Name", "Phone", "Stage"], ["A", phone(1), "contacted"], ["B", phone(2), ""])
    seen = check(lead, content)["check_hash"]
    taken = make_prospect(lead.user, phone=phone(2))
    assert refused(save(lead, clock, content, check_hash=seen)) == (409, "check_changed")
    seen = check(lead, content)["check_hash"]
    Stage.objects.filter(slug="contacted").update(is_active=False)  # guard: unscoped-ok: test
    assert refused(save(lead, clock, content, check_hash=seen)) == (409, "check_changed")
    assert list(leads()) == [taken.name]


def test_all_or_nothing(lead, clock, monkeypatch):
    content = csv_of(["Name"], *([f"Lead {n}"] for n in range(5)))
    seen = check(lead, content)["check_hash"]

    def fail(*args, **kwargs):
        raise RuntimeError("the last step fails")

    lead.client.raise_request_exception = False
    with monkeypatch.context() as patch:
        patch.setattr("crm.lead_import._create", _then(lead_import._create, fail))
        assert save(lead, clock, content, check_hash=seen).status_code == 500
    assert not leads() and not LeadImport.objects.exists() and not events()  # guard: unscoped-ok: test
    assert save(lead, clock, content, check_hash=seen, step_up=False).status_code == 201  # the code was not spent


def _then(first, second):
    def both(*args, **kwargs):
        first(*args, **kwargs)
        second()

    return both


# --- once -------------------------------------------------------------------------------------------------------------


def test_the_same_request_twice_creates_the_leads_once(lead, clock):
    content = csv_of(["Name"], ["No contact, so no duplicate"])
    seen = check(lead, content)["check_hash"]
    first = save(lead, clock, content, check_hash=seen)
    again = send(lead, IMPORT, content, check_hash=seen, duplicates="skip")  # no new code: nothing is written
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == {**first.json(), "repeated": True}
    assert len(leads()) == 1 and len(events()) == 1


def test_a_file_is_imported_once_whoever_sends_it(lead, seller, clock):
    content = csv_of(["Name"], ["A"])
    assert check(lead, content)["already_imported"] is False
    assert save(lead, clock, content).status_code == 201
    for actor, form in ((lead, {"stage": "contacted"}), (seller, {})):
        seen = check(actor, content, **form)
        assert seen["already_imported"] is True
        answer = save(actor, clock, content, check_hash=seen["check_hash"], **form)
        assert refused(answer) == (409, "already_imported")
        assert set(answer.json()) == {"status", "code", "message", "fields"}  # not by whom, nor when
    assert len(leads()) == 1


def test_a_file_that_gives_no_lead_is_not_an_import(lead, clock):
    make_prospect(lead.user, name="There", phone=phone(1))
    content = csv_of(["Name", "Phone"], ["A", phone(1)], ["", phone(2)])
    assert refused(save(lead, clock, content)) == (400, "nothing_to_import")
    assert list(leads()) == ["There"] and not LeadImport.objects.exists()  # guard: unscoped-ok: test


@RACE
@pytest.mark.parametrize("people", [1, 2])
def test_two_submits_at_once_create_the_leads_once(clock, people):
    actors = [sign_in(clock, f"race-{n}@example.test", {**LEAD, **MAY}) for n in range(people)] * (3 - people)
    content = csv_of(["Name"], *([f"Lead {n}"] for n in range(30)))
    form = {"duplicates": "skip", "assignee": str(actors[0].user.pk)}
    seen = [check(actor, content, assignee=form["assignee"])["check_hash"] for actor in actors]
    for actor in actors[:people]:
        cache.clear()
        actor.step_up(clock, "crm.import")
    barrier = threading.Barrier(2, timeout=10)
    answers: dict = {}

    def submit(place):
        barrier.wait()
        file = SimpleUploadedFile("leads.csv", content)
        return actors[place].client.post(IMPORT, {"file": file, "check_hash": seen[place], **form}).status_code

    _join(*[_run_named(str(n), lambda n=n: submit(n), answers) for n in range(2)])
    assert sorted(answers.values(), key=str) == ([200, 201] if people == 1 else [201, 409]), answers
    assert Prospect.objects.count() == 30  # guard: unscoped-ok: test
    assert LeadImport.objects.count() == 1 and len(events()) == 1  # guard: unscoped-ok: test


# --- who --------------------------------------------------------------------------------------------------------------


def test_the_permission_is_dangerous_and_no_role_but_the_owners_has_it():
    assert catalog.get("crm.import").dangerous and catalog.get("crm.import").scopes == catalog.get("crm.export").scopes
    assert not RolePermission.objects.filter(permission="crm.import").exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize("held", [LEAD, MAY, {**MAY, "crm.view": "all", "crm.assign": "all"}, {"crm.export": "all"}])
@pytest.mark.parametrize("path", [CHECK, IMPORT])
def test_it_needs_the_import_and_the_right_to_create(clock, held, path):
    actor = sign_in(clock, "less@example.test", held)
    # refused before the file or the form is looked at
    for content, name in ((csv_of(["Name"], ["A"]), "a.csv"), (b"\0", "a.exe")):
        assert refused(send(actor, path, content, name)) == (403, "permission_denied")
    action = "crm.import_checked" if path == CHECK else "crm.leads_imported"
    assert [(e.outcome, e.details) for e in events(action)] == [("refused", {"refusal": "permission_denied"})] * 2


def test_nobody_signed_in_is_refused(client):
    for path in (CHECK, IMPORT):
        assert client.post(path, {}).status_code in (401, 403)
    assert not events("crm.import_checked", "crm.leads_imported")


def test_an_owner_may(clock):
    owner = sign_in(clock, "owner@example.test", owner=True)
    assert save(owner, clock, csv_of(["Name"], ["A"])).status_code == 201


def test_every_import_needs_a_fresh_code_and_a_check_does_not(lead, clock):
    content = csv_of(["Name"], ["A"])
    answer = save(lead, clock, content, step_up=False)
    assert refused(answer) == (403, "step_up_required") and answer.json()["purpose"] == "crm.import"
    assert not leads()
    assert events()[-1].details == {"refusal": "step_up_required"}
    assert save(lead, clock, content).status_code == 201
    assert refused(save(lead, clock, csv_of(["Name"], ["B"]), step_up=False)) == (403, "step_up_required")


def test_the_assignee_is_the_importer_or_whom_they_may_assign_to(lead, seller, clock):
    content = csv_of(["Name"], ["A"])
    colleague = staff("colleague@example.test", {"crm.view": "own"})
    outsider = staff("outsider@example.test")
    for wanted in (str(colleague.pk), ""):  # to somebody, or to nobody: both need crm.assign
        assert refused(send(seller, CHECK, content, assignee=wanted)) == (403, "permission_denied")
    assert check(seller, content, assignee=str(seller.user.pk))["assignee"] == str(seller.user.pk)
    assert refused(send(lead, CHECK, content, assignee=str(outsider.pk))) == (400, "assignee_cannot_see")
    assert check(lead, content, assignee="")["assignee"] is None
    assert save(lead, clock, content, assignee=str(colleague.pk)).status_code == 201
    assert leads()["A"].assignee_id == colleague.pk


def test_nobody_gives_more_than_they_hold(clock):
    actor = sign_in(clock, "part@example.test", {**MAY, "crm.manage": "all", "crm.assign": "all"})
    viewer = staff("viewer@example.test", {"crm.view": "own"})
    answer = send(actor, CHECK, csv_of(["Name"], ["A"]), assignee=str(viewer.pk))
    assert refused(answer) == (403, "assign_exceeds_actor")


def test_the_stage_and_the_source_of_the_form_fill_the_empty_cells(lead):
    content = csv_of(["Name", "Stage", "Source"], ["A", "", ""], ["B", "qualified", "event"])
    seen = check(lead, content, stage="contacted", source="facebook")
    assert [(r["values"]["stage"], r["values"]["source"]) for r in seen["rows"]] == [
        ("contacted", "facebook"), ("qualified", "event"),
    ]  # fmt: skip


# --- limits and bad requests ------------------------------------------------------------------------------------------


def test_the_limits_are_told(lead):
    limits = settings.CRM_IMPORT
    big = send(lead, CHECK, b"Name\n" + b"A\n" * (limits["MAX_BYTES"] // 2))
    assert refused(big) == (400, "file_too_big") and big.json()["max_bytes"] == limits["MAX_BYTES"] == 900_000
    long = send(lead, CHECK, b"Name\n" + b"A\n" * 1001)
    assert refused(long) == (400, "too_many_rows") and long.json()["max_rows"] == limits["MAX_ROWS"] == 1000


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"", "file_empty"),
        (b"\n\n", "file_empty"),
        (b"Name,Phone\n", "file_empty"),
        (b"Phone\n0100\n", "name_column_missing"),
        (b"Sara,0100\nAhmed,0101\n", "name_column_missing"),
        ("Name,الاسم\nA,B\n".encode(), "repeated_column"),
        ("Name\nأحمد\n".encode("cp1256"), "file_encoding"),
    ],
)
def test_a_file_that_is_no_list_of_leads(lead, content, code):
    assert refused(send(lead, CHECK, content)) in ((400, code),)


def test_the_request_is_one_file_and_known_fields(lead):
    file = SimpleUploadedFile("a.csv", b"Name\nA\n")
    post = lead.client.post
    assert refused(post(CHECK, {})) == (400, "file_required")
    assert refused(post(CHECK, {"file": "Name\nA\n"})) == (400, "file_required")
    two = [SimpleUploadedFile("a.csv", b"Name\nA\n") for _ in range(2)]
    assert refused(post(CHECK, {"file": two})) == (400, "file_required")
    answer = post(CHECK, {"file": file, "owner": "x"})
    assert answer.status_code == 400 and "owner" in answer.json()["fields"]
    assert lead.send("post", CHECK, {"file": "x"}).status_code == 415
    assert lead.get(IMPORT).status_code == 405


def test_the_budget_is_small_and_a_refusal_is_recorded(lead, monkeypatch):
    assert settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"][ImportThrottle.scope] == "20/hour"
    cache.clear()
    monkeypatch.setattr(ImportThrottle, "rate", "2/hour", raising=False)
    codes = []
    for path in (CHECK, IMPORT, CHECK, IMPORT):  # one budget for both
        file = SimpleUploadedFile("a.csv", b"Name\nA\n")
        codes.append(lead.client.post(path, {"file": file}).status_code)
    assert codes == [200, 400, 429, 429]
    assert [e.details for e in events("crm.import_checked", "crm.leads_imported")][1:] == [{"refusal": "throttled"}] * 2


# --- what is kept -----------------------------------------------------------------------------------------------------


def test_one_event_for_the_file_and_nothing_personal_in_it(lead, clock, caplog):
    make_prospect(lead.user, phone=phone(3))
    content = csv_of(
        ["Name", "Phone", "Email", "Notes"],
        ["PRIVATE-NAME", phone(1), "private@example.test", "PRIVATE-NOTE"],
        ["PRIVATE-TWO", phone(3), "", ""],
        ["PRIVATE-THREE", "PRIVATE-PHONE", "", ""],
    )
    with caplog.at_level("DEBUG"):
        assert save(lead, clock, content, "PRIVATE-FILE.csv").status_code == 201
    [checked], [saved] = events("crm.import_checked"), events()
    record = LeadImport.objects.get()  # guard: unscoped-ok: test
    counts = {"rows": 3, "duplicates": 1, "invalid": 1}
    common = {"file_type": "csv", "sha256": record.file_sha256, "assignee_id": str(lead.user.pk), "stage": "new"}
    assert checked.details == {"to_create": 1, "source": None, **counts, **common}
    assert saved.details == {"created": 1, "source": None, **counts, **common}
    assert (saved.target_type, saved.target_id) == ("lead_import", str(record.pk))
    assert not events("crm.prospect_created")
    kept = (
        json.dumps([[e.details, e.target_id] for e in AuditEvent.objects.all()]) + caplog.text
    )  # guard: unscoped-ok: test
    kept += json.dumps(list(LeadImport.objects.values()), default=str)  # guard: unscoped-ok: test
    for private in ("PRIVATE", "private@", phone(1), phone(1)[3:], phone(3)[3:]):
        assert private not in kept


def test_the_record_of_an_import_is_append_only(lead, clock):
    assert save(lead, clock, csv_of(["Name"], ["A"])).status_code == 201
    record = LeadImport.objects.get()  # guard: unscoped-ok: test
    rows = LeadImport.objects.filter(pk=record.pk)  # guard: unscoped-ok: test
    for attempt in (record.save, record.delete, rows.delete, lambda: rows.update(created_count=5)):
        with pytest.raises(AppendOnlyError):
            attempt()
    for sql in (
        "UPDATE crm_leadimport SET created_count = 9",
        "DELETE FROM crm_leadimport",
        "TRUNCATE crm_leadimport CASCADE",
    ):
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(sql)
    with pytest.raises(IntegrityError), transaction.atomic():
        LeadImport.objects.create(
            created_by=lead.user, file_type="csv", file_sha256=record.file_sha256, check_hash="0" * 64,
            created_count=1, duplicate_count=0, invalid_count=0,
        )  # fmt: skip


# --- how much it costs ------------------------------------------------------------------------------------------------


def _many(count: int, start: int = 0) -> bytes:
    return csv_of(
        ENGLISH,
        *(
            [f"Lead {n}", f"Brand {n}", "Physics", phone(n), phone(n + 5000), f"lead{n}@example.test", "contacted",
             "facebook", "High", "1500", "EGP", "", "A note"]
            for n in range(start, start + count)
        ),
    )  # fmt: skip


def test_the_number_of_queries_does_not_grow_with_the_rows(lead, clock):
    counted = []
    for start, count in ((0, 2), (100, 200)):
        content = _many(count, start)
        with CaptureQueriesContext(connection) as checking:
            seen = check(lead, content)
        checked = len(checking)  # now: the next request empties the log
        lead.step_up(clock, "crm.import")
        with CaptureQueriesContext(connection) as saving:
            answer = save(lead, clock, content, check_hash=seen["check_hash"], step_up=False)
        assert answer.json()["created"] == count
        counted.append((checked, len(saving)))
    assert counted[0] == counted[1]


def test_a_thousand_rows_take_a_few_seconds(lead, clock):
    make_prospect(lead.user, phone=phone(1))
    content = _many(1000)
    started = time.monotonic()
    seen = check(lead, content)
    checked = time.monotonic()
    lead.step_up(clock, "crm.import")
    before = time.monotonic()
    answer = save(lead, clock, content, check_hash=seen["check_hash"], step_up=False)
    saved = time.monotonic() - before
    print(f"1000 rows, {len(content)} bytes: check {checked - started:.2f} s, save {saved:.2f} s")
    assert answer.json()["created"] == 999
    assert saved < 30  # far above what it takes (docs/design/crm.md §13), for a loaded machine


def test_the_bulk_duplicate_check_agrees_with_the_single_one(lead):
    make_prospect(lead.user, phone=phone(1), email="a@example.test")
    make_prospect(lead.user, whatsapp=phone(2))
    wanted = [("phone", phone(n)) for n in (1, 2, 3)] + [("email", f"{n}@example.test") for n in "ab"]
    single = {one for one in wanted if services.find_by_contact(*one).exists()}
    assert services.taken_contacts(wanted) == single == {wanted[0], wanted[1], wanted[3]}
