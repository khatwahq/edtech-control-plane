"""What the board needs beyond C3 (phase 4 PR C4; docs/design/crm.md §6, §7): its column headers count with the
drawer's next follow-up status (``counts/?board=true``), always on the caller's scoped queryset, and each column pages
its own stage by 50. Test data is invented ("Prospect A", example.test addresses)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from .conftest import LEAD, SALES, make_followup, make_prospect, sign_in

pytestmark = pytest.mark.django_db


def _counts(actor, query: str) -> dict:
    response = actor.get(f"/api/crm/prospects/counts/{query}")
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "no-store"
    return response.json()


def _overdue(prospect, **fields):
    make_followup(prospect, due_on=timezone.localdate() - timedelta(days=1), **fields)


def test_board_counts_apply_the_next_follow_up_status_per_stage(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    late_new = make_prospect(lead.user)
    late_contacted = make_prospect(lead.user, stage_id="contacted")
    make_prospect(lead.user)  # no next step
    make_prospect(lead.user, stage_id="contacted")
    _overdue(late_new)
    _overdue(late_contacted)

    board = _counts(lead, "?board=true&next=overdue")
    assert (board["stages"]["new"], board["stages"]["contacted"], board["open"]) == (1, 1, 2)
    none = _counts(lead, "?board=true&next=none")
    assert (none["stages"]["new"], none["stages"]["contacted"]) == (1, 1)
    # without board=true the next follow-up status stays the pills' own filter (C3): not applied
    pills = _counts(lead, "?next=overdue")
    assert (pills["stages"]["new"], pills["stages"]["contacted"]) == (2, 2)


def test_board_counts_take_the_drawer_filters_and_assignee_me(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    sales = sign_in(clock, "sales@example.test", SALES)
    make_prospect(lead.user, name="Prospect Amber")
    make_prospect(sales.user, name="Prospect Basil")
    assert _counts(lead, "?board=true&assignee=me")["stages"]["new"] == 1
    assert _counts(lead, "?board=true&search=basil")["stages"]["new"] == 1


def test_board_counts_are_scoped_to_own(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    sales = sign_in(clock, "sales@example.test", SALES)
    _overdue(make_prospect(lead.user))
    _overdue(make_prospect(lead.user, assignee=None), assignee=lead.user)
    _overdue(make_prospect(sales.user))
    # 'own' counts only what is assigned to the caller, never all prospects (§9.2)
    assert _counts(sales, "?board=true&next=overdue")["stages"]["new"] == 1
    assert _counts(lead, "?board=true&next=overdue")["stages"]["new"] == 3


def test_board_counts_refuse_an_unknown_status_and_a_non_reader(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    assigner = sign_in(clock, "assigner@example.test", {"crm.assign": "all"})
    assert lead.get("/api/crm/prospects/counts/?board=true&next=later").status_code == 400
    assert assigner.get("/api/crm/prospects/counts/?board=true").status_code == 403


def test_a_column_pages_its_own_stage_by_50_within_the_callers_scope(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    sales = sign_in(clock, "sales@example.test", SALES)
    for _ in range(52):
        make_prospect(sales.user, stage_id="contacted")
    make_prospect(sales.user)
    make_prospect(lead.user, stage_id="contacted")  # not the sales person's: never in their column

    first = sales.get("/api/crm/prospects/?stage=contacted").json()
    assert (first["count"], len(first["results"]), bool(first["next"])) == (52, 50, True)
    second = sales.get("/api/crm/prospects/?stage=contacted&page=2").json()
    assert (len(second["results"]), second["next"]) == (2, None)
    ids = {row["id"] for row in first["results"]} | {row["id"] for row in second["results"]}
    assert len(ids) == 52
    assert {row["stage"] for row in first["results"] + second["results"]} == {"contacted"}
    # a column asks for at most 50 cards, whatever it requests
    assert len(sales.get("/api/crm/prospects/?stage=contacted&page_size=500").json()["results"]) == 50
    assert lead.get("/api/crm/prospects/?stage=contacted").json()["count"] == 53


def test_the_lost_and_converted_columns_list_their_stage(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    lost = make_prospect(lead.user)
    make_prospect(lead.user)
    response = lead.send("post", f"/api/crm/prospects/{lost.pk}/lost/", {"reason": "price", "version": 1})
    assert response.status_code == 200, response.content
    rows = lead.get("/api/crm/prospects/?stage=lost").json()["results"]
    assert [row["id"] for row in rows] == [str(lost.pk)]
    assert lead.get("/api/crm/prospects/?stage=converted").json()["count"] == 0
