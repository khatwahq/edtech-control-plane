"""What the list and the sheet need beyond C1 and C2 (phase 4 PR C3; docs/design/crm.md §6, §7): each row's next
follow-up with its status, the drawer's filters (subject, lost reason, dates, next follow-up status), the sort by next
follow-up, the pill counts on the caller's scoped queryset, the assignee picker, and the creator's name on the sheet.
Test data is invented ("Prospect A", +20 100 000 xxxx numbers)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import StaffUser
from crm.models import Prospect

from .conftest import LEAD, SALES, make_followup, make_prospect, sign_in, staff

pytestmark = pytest.mark.django_db


def _named(email: str, perms: dict[str, str], name: str, **fields):
    user = staff(email, perms, **fields)
    StaffUser.objects.filter(pk=user.pk).update(name=name)  # guard: unscoped-ok: test
    user.refresh_from_db()
    return user


def _today():
    return timezone.localdate()


def _ids(actor, query: str = "") -> list[str]:
    response = actor.get(f"/api/crm/prospects/{query}")
    assert response.status_code == 200, response.content
    return [row["id"] for row in response.json()["results"]]


# --- the next follow-up column, its filter and its sort ---------------------------------------------------------------


def test_each_row_carries_its_earliest_open_follow_up_with_its_status_and_words(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    late = make_prospect(lead.user, name="Prospect Late")
    soon = make_prospect(lead.user, name="Prospect Soon")
    none = make_prospect(lead.user, name="Prospect None")
    first = make_followup(late, due_on=_today() - timedelta(days=2), title="The offer")
    make_followup(late, due_on=_today() + timedelta(days=5))
    make_followup(soon, due_on=_today() + timedelta(days=3))
    make_followup(none, due_on=_today() - timedelta(days=9), done_at=timezone.now(), done_by=lead.user)
    rows = {row["name"]: row for row in lead.get("/api/crm/prospects/").json()["results"]}
    assert rows["Prospect Late"]["next_follow_up"] == {
        "due_on": (_today() - timedelta(days=2)).isoformat(),
        "due_time": None,
        "status": "overdue",
        "id": str(first.pk),
        "kind": "call",
        "title": "The offer",
        "version": 1,
    }
    assert rows["Prospect Soon"]["next_follow_up"]["status"] == "upcoming"
    assert rows["Prospect None"]["next_follow_up"] is None  # a done follow-up is not a next step
    for row in rows.values():
        assert not {"phone", "whatsapp", "email", "contacts"} & set(row)


def test_the_next_follow_up_status_filter(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    overdue = make_prospect(lead.user)
    due = make_prospect(lead.user)
    upcoming = make_prospect(lead.user)
    none = make_prospect(lead.user)
    make_followup(overdue, due_on=_today() - timedelta(days=1))
    make_followup(overdue, due_on=_today() + timedelta(days=1))
    make_followup(due, due_on=_today())
    make_followup(upcoming, due_on=_today() + timedelta(days=2))
    make_followup(none, due_on=_today(), cancelled_at=timezone.now(), cancelled_by=lead.user)
    assert _ids(lead, "?next=overdue") == [str(overdue.pk)]
    assert _ids(lead, "?next=due") == [str(due.pk)]
    assert _ids(lead, "?next=upcoming") == [str(upcoming.pk)]
    assert _ids(lead, "?next=none") == [str(none.pk)]
    assert lead.get("/api/crm/prospects/?next=later").status_code == 400


def test_sort_by_next_follow_up_puts_prospects_without_one_last_both_ways(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    first = make_prospect(lead.user)
    second = make_prospect(lead.user)
    without = make_prospect(lead.user)
    make_followup(first, due_on=_today() + timedelta(days=1))
    make_followup(second, due_on=_today() + timedelta(days=4))
    assert _ids(lead, "?sort=next_follow_up") == [str(first.pk), str(second.pk), str(without.pk)]
    assert _ids(lead, "?sort=-next_follow_up") == [str(second.pk), str(first.pk), str(without.pk)]


# --- the drawer's other filters ---------------------------------------------------------------------------------------


def test_subject_lost_reason_and_date_filters(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    physics = make_prospect(lead.user, subject="Physics, secondary stage")
    maths = make_prospect(lead.user, subject="Maths")
    lost = make_prospect(lead.user)
    lead.send("post", f"/api/crm/prospects/{lost.pk}/lost/", {"reason": "price", "version": 1})
    old = make_prospect(lead.user)
    Prospect.objects.filter(pk=old.pk).update(  # guard: unscoped-ok: test
        created_at=timezone.now() - timedelta(days=40), last_activity_at=timezone.now() - timedelta(days=35)
    )
    assert _ids(lead, "?subject=physics") == [str(physics.pk)]
    assert _ids(lead, "?lost_reason=price") == [str(lost.pk)]  # a lost reason reaches the lost prospects
    assert _ids(lead, "?lost_reason=timing") == []
    since = (_today() - timedelta(days=10)).isoformat()
    assert str(old.pk) not in _ids(lead, f"?created_from={since}")
    assert set(_ids(lead, f"?created_from={since}")) == {str(physics.pk), str(maths.pk)}
    before = (_today() - timedelta(days=30)).isoformat()
    assert _ids(lead, f"?created_to={before}") == [str(old.pk)]
    assert _ids(lead, f"?activity_to={before}") == [str(old.pk)]
    assert _ids(lead, f"?activity_from={before}") == []
    assert lead.get("/api/crm/prospects/?created_from=yesterday").status_code == 400


# --- the pill counts --------------------------------------------------------------------------------------------------


def _counts(actor, query: str = "") -> dict:
    response = actor.get(f"/api/crm/prospects/counts/{query}")
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "no-store"
    return response.json()


def test_counts_cover_every_pill_on_the_scoped_queryset(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    sales = sign_in(clock, "sales@example.test", SALES)
    mine = make_prospect(sales.user, name="Prospect Mine")
    make_followup(mine, due_on=_today() + timedelta(days=1))
    make_prospect(sales.user, stage_id="contacted", name="Prospect Contacted")
    make_prospect(lead.user, name="Prospect Lead")
    make_prospect(lead.user, assignee=None, name="Prospect Nobody")
    lost = make_prospect(sales.user, name="Prospect Lost")
    sales.send("post", f"/api/crm/prospects/{lost.pk}/lost/", {"reason": "price", "version": 1})

    everyone = _counts(lead)
    assert everyone["stages"]["new"] == 3
    assert everyone["stages"]["contacted"] == 1
    assert everyone["stages"]["lost"] == 1
    assert everyone["stages"]["converted"] == 0
    assert set(everyone["stages"]) >= {"new", "negotiating", "converted", "lost"}
    assert (everyone["open"], everyone["mine"], everyone["no_next_step"]) == (4, 1, 3)

    own = _counts(sales)  # 'own': only what is assigned to them, never all prospects (§9.2)
    assert own["stages"]["new"] == 1
    assert own["stages"]["lost"] == 1
    assert (own["open"], own["mine"], own["no_next_step"]) == (2, 2, 1)


def test_counts_follow_the_search_and_drawer_filters_but_not_the_pills_own(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    make_prospect(lead.user, name="Prospect Amber", subject="Physics")
    make_prospect(lead.user, name="Prospect Basil", stage_id="contacted")
    counts = _counts(lead, "?search=amber&stage=contacted&next=overdue&include_closed=true")
    assert (counts["open"], counts["stages"]["new"], counts["stages"]["contacted"]) == (1, 1, 0)
    assert _counts(lead, "?subject=chemistry")["open"] == 0
    assert lead.get("/api/crm/prospects/counts/?assignee=someone").status_code == 400


def test_counts_need_a_reader_and_own_cannot_count_by_person(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    assigner = sign_in(clock, "assigner@example.test", {"crm.assign": "all"})
    nobody = sign_in(clock, "nobody@example.test", {"audit.view": "all"})
    assert assigner.get("/api/crm/prospects/counts/").status_code == 403
    assert nobody.get("/api/crm/prospects/counts/").status_code == 403
    assert sales.get("/api/crm/prospects/counts/?assignee=unassigned").status_code == 400
    assert sales.get("/api/crm/prospects/counts/?assignee=me").status_code == 200


# --- the assignee picker ----------------------------------------------------------------------------------------------


def test_assignees_lists_the_people_holding_crm_view_by_name_without_emails(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    _named("seller@example.test", SALES, "Sample Seller")
    _named("viewer@example.test", {"crm.view": "all"}, "Sample Viewer")
    _named("ops@example.test", {"servers.view": "all"}, "Sample Operator")
    _named("gone@example.test", SALES, "Sample Gone", is_active=False)
    response = lead.get("/api/crm/assignees/")
    assert response.status_code == 200, response.content
    rows = response.json()["results"]
    names = [row["name"] for row in rows]
    assert "Sample Seller" in names and "Sample Viewer" in names
    assert "Sample Operator" not in names and "Sample Gone" not in names
    assert all(set(row) == {"id", "name"} for row in rows)
    assert "example.test" not in response.content.decode()


def test_assignees_is_for_assigners_and_readers_at_scope_all(clock):
    assigner = sign_in(clock, "assigner@example.test", {"crm.assign": "all"})
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "all"})
    sales = sign_in(clock, "sales@example.test", SALES)
    nobody = sign_in(clock, "nobody@example.test", {"audit.view": "all"})
    assert assigner.get("/api/crm/assignees/").status_code == 200
    assert viewer.get("/api/crm/assignees/").status_code == 200
    assert sales.get("/api/crm/assignees/").status_code == 403  # 'own' can neither assign nor filter by person
    assert nobody.get("/api/crm/assignees/").status_code == 403


# --- the sheet --------------------------------------------------------------------------------------------------------


def test_the_detail_names_its_creator(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    creator = _named("creator@example.test", SALES, "Sample Creator")
    prospect = make_prospect(creator, assignee=lead.user)
    data = lead.get(f"/api/crm/prospects/{prospect.pk}/").json()
    assert (data["created_by"], data["created_by_name"]) == (str(creator.pk), "Sample Creator")
