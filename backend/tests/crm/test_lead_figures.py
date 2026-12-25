"""The figures of the leads screens (docs/design/crm.md §2.8): a lead's estimate and the pipeline's totals per
currency, the package it is interested in, the demos of the week and the next one, and the leads due today. Test data
is invented."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import AuditEvent
from crm import views
from crm.models import Prospect, week_of
from features.models import ChosenPackage, Package
from finance.models import Contract
from fleet.models import Client

from .conftest import LEAD, SALES, fresh, make_followup, make_prospect, sign_in, staff

pytestmark = pytest.mark.django_db
URL = "/api/crm/prospects/"


@pytest.fixture
def lead(clock):
    return sign_in(clock, "lead@example.test", LEAD)


@pytest.fixture
def sales(clock):
    return sign_in(clock, "sales@example.test", SALES)


def make_package(name="Sample Plan", **fields) -> Package:
    return Package.objects.create(name=name, features=[], **fields)


def worth(owner, amount: int, currency="EGP", **fields) -> Prospect:
    return make_prospect(owner, estimate_minor=amount, estimate_currency=currency, **fields)


def read(actor, path: str) -> dict:
    response = actor.get(f"/api/crm/{path}")
    assert response.status_code == 200, response.content
    return response.json()


def at(monkeypatch, now: datetime) -> None:
    """The crm views read ``now`` as the time; the session keeps the real one."""
    monkeypatch.setattr(views, "timezone", SimpleNamespace(now=lambda: now, localdate=timezone.localdate))


def counts(actor, query="") -> dict:
    return read(actor, f"prospects/counts/{query}")


def details(action: str) -> list[dict]:
    events = AuditEvent.objects.filter(action=action, outcome="success")  # guard: unscoped-ok: test
    return [event.details for event in events.order_by("seq")]


# --- the estimate -----------------------------------------------------------------------------------------------------


def test_an_estimate_and_a_package_are_set_at_creation_and_shown_in_the_list_and_the_sheet(sales):
    package = make_package()
    body = {"name": "Prospect A", "estimate_minor": 987_654, "estimate_currency": "EGP", "package": str(package.pk)}
    created = sales.send("post", URL, body)
    assert created.status_code == 201, created.content
    pk = created.json()["id"]
    for row in (created.json(), read(sales, "prospects/")["results"][0], read(sales, f"prospects/{pk}/")):
        assert (row["estimate_minor"], row["estimate_currency"]) == (987_654, "EGP")
        assert row["package"] == {"id": str(package.pk), "name": "Sample Plan", "archived": False}
    (event,) = details("crm.prospect_created")
    assert event["fields"] == ["estimate_currency", "estimate_minor", "package"]
    assert "987654" not in json.dumps(event) and "EGP" not in json.dumps(event)


def test_both_are_optional(sales):
    row = sales.send("post", URL, {"name": "Prospect A"}).json()
    assert (row["estimate_minor"], row["estimate_currency"], row["package"]) == (None, None, None)
    assert "fields" not in details("crm.prospect_created")[0]


def test_an_estimate_is_edited_in_part_and_cleared_whole(sales):
    prospect = make_prospect(sales.user)
    path = f"{URL}{prospect.pk}/"

    def patch(version, **body):
        return sales.send("patch", path, {**body, "version": version})

    assert patch(1, estimate_minor=500).status_code == 400  # no currency yet
    assert patch(1, estimate_currency="EGP").status_code == 400
    assert patch(1, estimate_minor=876_543, estimate_currency="EGP").json()["version"] == 2
    assert patch(2, estimate_minor=876_544).json()["estimate_currency"] == "EGP"
    assert patch(3, estimate_minor=None).status_code == 400  # half of it
    assert patch(3, estimate_currency="").status_code == 400
    assert patch(3, estimate_minor=876_544, estimate_currency="EGP").json()["version"] == 3  # nothing changed
    assert patch(3, notes="x").json()["estimate_minor"] == 876_544
    cleared = patch(4, estimate_minor=None, estimate_currency=None).json()
    assert (cleared["estimate_minor"], cleared["estimate_currency"], cleared["version"]) == (None, None, 5)
    both = ["estimate_currency", "estimate_minor"]
    events = details("crm.prospect_updated")
    assert [event["fields"] for event in events] == [both, ["estimate_minor"], ["notes"], both]
    assert "87654" not in json.dumps(events)


@pytest.mark.parametrize(
    "estimate",
    [
        {"estimate_minor": -1, "estimate_currency": "EGP"},
        {"estimate_minor": 10.5, "estimate_currency": "EGP"},
        {"estimate_minor": 1_000_000_000_000, "estimate_currency": "EGP"},
        {"estimate_minor": 100, "estimate_currency": "egp"},
        {"estimate_minor": 100, "estimate_currency": "POUND"},
        {"estimate_minor": 100},
        {"estimate_currency": "EGP"},
    ],
)
def test_a_wrong_or_half_estimate_is_refused(sales, estimate):
    assert sales.send("post", URL, {"name": "Prospect A", **estimate}).status_code == 400
    assert not Prospect.objects.exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize("values", [(5, ""), (None, "EGP"), (-1, "EGP"), (5, "egp")])
def test_the_database_refuses_half_an_estimate(values):
    prospect = make_prospect(staff("seller@example.test", SALES))
    rows = Prospect.objects.filter(pk=prospect.pk)  # guard: unscoped-ok: test
    with pytest.raises(IntegrityError), transaction.atomic():
        rows.update(estimate_minor=values[0], estimate_currency=values[1])


def test_a_viewer_and_another_seller_cannot_write_them(clock, sales):
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "all"})
    theirs = make_prospect(viewer.user)
    body = {"estimate_minor": 1, "estimate_currency": "EGP", "version": 1}
    assert viewer.send("patch", f"{URL}{theirs.pk}/", body).status_code == 403
    assert sales.send("patch", f"{URL}{theirs.pk}/", body).status_code == 404
    assert fresh(theirs).estimate_minor is None


# --- the totals -------------------------------------------------------------------------------------------------------


def test_the_totals_cover_the_open_leads_per_currency_and_never_add_two(lead):
    worth(lead.user, 100_00)
    worth(lead.user, 50_00, stage_id="negotiating")
    worth(lead.user, 7_00, "USD")
    make_prospect(lead.user)  # no estimate
    lost = worth(lead.user, 900_00)
    assert lead.send("post", f"{URL}{lost.pk}/lost/", {"reason": "price", "version": 1}).status_code == 200
    worth(
        lead.user, 800_00, stage_id="converted", converted_at=timezone.now(), converted_by=lead.user,
        converted_client=Client.objects.create(name="Bluebird Tutors", slug="bluebird"),
    )  # fmt: skip
    answer = counts(lead)
    assert answer["pipeline_totals"] == [
        {"currency": "EGP", "amount_minor": 150_00, "leads": 2},
        {"currency": "USD", "amount_minor": 7_00, "leads": 1},
    ]
    assert answer["open"] == 4
    assert fresh(lost).estimate_minor == 900_00  # kept: a reopened lead counts again
    assert lead.send("post", f"{URL}{lost.pk}/reopen/", {"version": 2}).status_code == 200
    assert counts(lead)["pipeline_totals"][0]["amount_minor"] == 1050_00


def test_the_totals_and_today_follow_the_scope_and_the_filters(lead, sales):
    today = timezone.localdate()
    make_followup(worth(sales.user, 10_00, name="Prospect Amber"), due_on=today)
    make_followup(worth(lead.user, 20_00), due_on=today)
    make_followup(worth(lead.user, 40_00, "SAR", assignee=None), due_on=today, assignee=lead.user)

    own = counts(sales)
    assert (own["pipeline_totals"], own["due_today"]) == ([{"currency": "EGP", "amount_minor": 10_00, "leads": 1}], 1)
    assert [row["currency"] for row in counts(lead)["pipeline_totals"]] == ["EGP", "SAR"]
    assert counts(lead)["pipeline_totals"][0]["amount_minor"] == 30_00
    for query, currency, amount in (
        ("?assignee=unassigned", "SAR", 40_00),
        ("?assignee=me", "EGP", 20_00),
        ("?search=amber", "EGP", 10_00),
    ):
        answer = counts(lead, query)
        assert answer["pipeline_totals"] == [{"currency": currency, "amount_minor": amount, "leads": 1}], query
        assert answer["due_today"] == 1, query
    assert counts(lead, "?search=nobody")["pipeline_totals"] == []


# --- the package ------------------------------------------------------------------------------------------------------


def test_an_archived_package_stays_on_its_lead_and_cannot_be_newly_chosen(sales):
    old, current = make_package("Sample Old"), make_package("Sample New")
    prospect = make_prospect(sales.user, package=old)
    Package.objects.filter(pk=old.pk).update(archived_at=timezone.now())  # guard: unscoped-ok: test
    path = f"{URL}{prospect.pk}/"
    assert read(sales, f"prospects/{prospect.pk}/")["package"] == {
        "id": str(old.pk), "name": "Sample Old", "archived": True,
    }  # fmt: skip
    kept = sales.send("patch", path, {"package": str(old.pk), "notes": "x", "version": 1})
    assert (kept.status_code, kept.json()["package"]["name"]) == (200, "Sample Old")

    unknown = "00000000-0000-4000-8000-000000000000"
    refused = [sales.send("post", URL, {"name": "Prospect B", "package": pk}) for pk in (str(old.pk), unknown)]
    assert [response.status_code for response in refused] == [400, 400]
    assert refused[0].json() == refused[1].json()  # archived or unknown: the same answer

    assert sales.send("patch", path, {"package": str(current.pk), "version": 2}).status_code == 200
    assert sales.send("patch", path, {"package": str(old.pk), "version": 3}).status_code == 400
    assert sales.send("patch", path, {"package": None, "version": 3}).json()["package"] is None
    assert [event["fields"] for event in details("crm.prospect_updated")] == [["notes"], ["package"], ["package"]]


def test_the_options_offer_the_active_packages_to_those_who_edit_leads_only(clock, sales):
    package = make_package("Sample New")
    make_package("Sample Old", archived_at=timezone.now())
    assert read(sales, "options/")["packages"] == [{"id": str(package.pk), "name": "Sample New"}]
    for email, held in (("viewer", {"crm.view": "all"}), ("admin", {"pipeline.configure": "all"})):
        assert read(sign_in(clock, f"{email}@example.test", held), "options/")["packages"] == []


# --- what moves a lead ------------------------------------------------------------------------------------------------


def test_a_conversion_keeps_both_on_the_lead_and_makes_nothing_from_them(clock):
    actor = sign_in(clock, "lead@example.test", {**LEAD, "clients.manage": "all"})
    package = make_package()
    prospect = worth(actor.user, 654_321, package=package)
    body = {"slug": "bluebird", "name": "Bluebird Tutors", "version": 1}
    response = actor.send("post", f"{URL}{prospect.pk}/convert/", body)
    assert response.status_code == 201, response.content
    shown = response.json()["prospect"]
    assert (shown["estimate_minor"], shown["estimate_currency"]) == (654_321, "EGP")
    assert shown["package"]["id"] == str(package.pk)
    assert not Contract.objects.exists()  # guard: unscoped-ok: test
    assert not ChosenPackage.objects.exists()  # guard: unscoped-ok: test
    events = AuditEvent.objects.values_list("details", flat=True)  # guard: unscoped-ok: test
    assert "654321" not in json.dumps(list(events))


def test_assigning_and_moving_the_stage_keep_both(lead, sales):
    prospect = worth(lead.user, 5_00, package=make_package())
    assert lead.send("post", f"{URL}{prospect.pk}/stage/", {"stage": "contacted", "version": 1}).status_code == 200
    body = {"assignee": str(sales.user.pk), "version": 2}
    assert lead.send("post", f"{URL}{prospect.pk}/assign/", body).status_code == 200
    row = read(sales, f"prospects/{prospect.pk}/")
    assert (row["estimate_minor"], row["package"]["name"]) == (5_00, "Sample Plan")
    assert counts(sales)["pipeline_totals"] == [{"currency": "EGP", "amount_minor": 5_00, "leads": 1}]


# --- due today --------------------------------------------------------------------------------------------------------


def test_next_today_is_the_cairo_day_and_leaves_next_due_as_it_was(lead, monkeypatch):
    now = datetime(2026, 12, 9, 22, 30, tzinfo=UTC)  # 00:30 on 10 December in Cairo
    at(monkeypatch, now)
    today = date(2026, 12, 10)
    user = lead.user

    def due(name, *followups, **fields):
        prospect = make_prospect(user, name=name, **fields)
        for day, at in followups:
            make_followup(prospect, due_on=day, due_time=at)
        return prospect

    due("Any time today", (today, None))
    due("Late today", (today, time(23, 0)))
    due("Overdue and today", (today - timedelta(days=3), None), (today, None))
    due("Yesterday", (today - timedelta(days=1), None))
    due("Tomorrow", (today + timedelta(days=1), None))
    due("Nothing")
    done = make_prospect(user, name="Done today")
    make_followup(done, due_on=today, done_at=now, done_by=user)
    cancelled = make_prospect(user, name="Cancelled today")
    make_followup(cancelled, due_on=today, cancelled_at=now, cancelled_by=user)

    def names(query):
        return {row["name"] for row in read(lead, f"prospects/{query}")["results"]}

    expected = {"Any time today", "Late today", "Overdue and today"}
    assert names("?next=today") == expected
    assert counts(lead)["due_today"] == len(expected)
    assert counts(lead, "?board=true&next=today")["open"] == len(expected)
    assert names("?next=due") == {"Any time today"}  # a status, not a day: unchanged


# --- the demos --------------------------------------------------------------------------------------------------------


def test_the_week_is_sunday_to_saturday():
    sunday, saturday = date(2026, 12, 6), date(2026, 12, 12)
    assert (sunday.strftime("%A"), saturday.strftime("%A")) == ("Sunday", "Saturday")
    for offset in range(7):
        assert week_of(sunday + timedelta(days=offset)) == (sunday, saturday)
    assert week_of(sunday - timedelta(days=1))[1] == sunday - timedelta(days=1)


def test_the_demos_of_the_week_and_the_next_one(lead, sales, monkeypatch):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)  # Wednesday noon in Cairo
    at(monkeypatch, now)
    prospect = make_prospect(sales.user, name="Prospect Private")

    def demo(day, at=None, **fields):
        return make_followup(prospect, **{"kind": "demo", "due_on": date(2026, 12, day), "due_time": at, **fields})

    demo(5)  # the Saturday before
    demo(6, done_at=now, done_by=sales.user)  # held on Sunday
    demo(9, time(9, 0))  # overdue: this week's, and not the next one
    demo(10, time(15, 0), title="Private title")
    demo(10, time(11, 0), cancelled_at=now, cancelled_by=sales.user)
    demo(10, time(10, 0), kind="call")
    demo(12)
    demo(13)  # the Sunday after
    expected = {
        "from": "2026-12-06",
        "to": "2026-12-12",
        "this_week": 4,
        "next": {"due_on": "2026-12-10", "due_time": "15:00:00", "status": "upcoming"},
    }
    answer = read(sales, "follow-ups/counts/")
    assert answer["demos"] == expected
    assert "Private" not in json.dumps(answer)
    # with the list's own assignee filter and scope
    nothing = {**expected, "this_week": 0, "next": None}
    assert read(lead, "follow-ups/counts/")["demos"] == nothing
    assert read(lead, "follow-ups/counts/?assignee=anyone")["demos"] == expected
    # a demo assigned to the seller on a lead that is no longer theirs is not theirs to count
    Prospect.objects.filter(pk=prospect.pk).update(assignee=lead.user)  # guard: unscoped-ok: test
    assert read(sales, "follow-ups/counts/")["demos"] == nothing


# --- queries and the release before -----------------------------------------------------------------------------------


def test_the_queries_do_not_grow_with_the_leads(lead):
    package = make_package()
    paths = ("prospects/", "prospects/?next=today", "prospects/counts/", "follow-ups/counts/")

    def add(count):
        for index in range(count):
            prospect = worth(lead.user, 100, ("EGP", "USD", "SAR")[index % 3], package=package)
            make_followup(prospect, kind="demo", due_on=timezone.localdate())

    def queries() -> list[int]:
        found = []
        for path in paths:
            with CaptureQueriesContext(connection) as captured:
                read(lead, path)
            found.append(len(captured))
        return found

    add(1)
    queries()  # the session's own first reads
    few = queries()
    add(12)
    assert queries() == few


def test_the_release_before_still_inserts_a_lead():
    """After a rollback the old code names none of the new columns."""
    owner = staff("seller@example.test", SALES)
    row = Prospect(name="Prospect A", stage_id="new", created_by=owner, assignee=owner)
    row.created_at = row.updated_at = timezone.now()
    new = {"estimate_minor", "estimate_currency", "package"}
    fields = [field for field in Prospect._meta.concrete_fields if field.name not in new]
    columns = ", ".join(field.column for field in fields)
    values = [field.get_db_prep_save(getattr(row, field.attname), connection) for field in fields]
    with connection.cursor() as cursor:
        marks = ", ".join(["%s"] * len(fields))
        cursor.execute(f"INSERT INTO crm_prospect ({columns}) VALUES ({marks})", values)  # noqa: S608
    saved = fresh(row)
    assert (saved.estimate_minor, saved.estimate_currency, saved.package_id) == (None, "", None)
