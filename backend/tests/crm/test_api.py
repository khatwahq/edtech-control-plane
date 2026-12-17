"""The crm prospects API (phase 4 PR C1): permissions per endpoint, the 'own' scope on every endpoint, create, edit,
the pipeline (stage, lost, reopen), versions, filters, and what the audit log keeps (ids, slugs, field names)."""

from __future__ import annotations

import pytest
from django.urls import get_resolver

from audit.models import AuditEvent
from crm import views
from crm.models import Prospect

from .conftest import LEAD, SALES, error_of, fresh, make_prospect, phone, sign_in, staff, version_of

pytestmark = pytest.mark.django_db

PERMS = ["crm.view", "crm.manage", "crm.assign", "crm.erase", "pipeline.configure"]


def _events(action: str, **filters):
    return list(AuditEvent.objects.filter(action=action, **filters).order_by("seq"))


# --- permission matrix: every endpoint and method, for every single CRM permission and for none ---------------------


def _routes(prospect, assignee):
    p = prospect.pk
    v = {"version": 1}
    readers = {"crm.view", "crm.manage"}
    return [
        ("get", "/api/crm/options/", None, readers | {"crm.assign", "pipeline.configure"}),
        ("get", "/api/crm/prospects/", None, readers),
        ("post", "/api/crm/prospects/", {"name": "Prospect New"}, {"crm.manage"}),
        ("get", f"/api/crm/prospects/{p}/", None, readers),
        ("patch", f"/api/crm/prospects/{p}/", {**v, "notes": "x"}, {"crm.manage"}),
        ("post", f"/api/crm/prospects/{p}/stage/", {**v, "stage": "contacted"}, {"crm.manage"}),
        ("post", f"/api/crm/prospects/{p}/lost/", {**v, "reason": "price"}, {"crm.manage"}),
        ("post", f"/api/crm/prospects/{p}/reopen/", v, {"crm.manage"}),
        ("post", f"/api/crm/prospects/{p}/assign/", {**v, "assignee": str(assignee.pk)}, {"crm.assign"}),
        (
            "post",
            "/api/crm/prospects/assign/",
            {"assignee": str(assignee.pk), "items": [{"id": str(p), **v}]},
            {"crm.assign"},
        ),
        ("post", "/api/crm/prospects/lookup/", {"phone": phone(1)}, readers),
        ("post", f"/api/crm/prospects/{p}/reveal/", {"field": "phone"}, {"crm.manage"}),
    ]


@pytest.mark.parametrize("held", [None, *PERMS])
def test_every_endpoint_answers_403_without_its_permission_and_passes_the_gate_with_it(clock, held):
    actor = sign_in(clock, f"c-{held or 'none'}@example.test", {held: "all"} if held else {})
    assignee = staff("assignee@example.test", SALES)
    prospect = make_prospect(actor.user, phone=phone(1))
    for method, path, body, opens in _routes(prospect, assignee):
        response = actor.send(method, path, body) if method != "get" else actor.get(path)
        if held in opens:
            assert not (response.status_code == 403 and error_of(response) == "permission_denied"), (method, path)
        else:
            assert response.status_code == 403, (held, method, path, response.status_code, response.content)


def test_anonymous_requests_are_refused(client):
    for path in ("/api/crm/prospects/", "/api/crm/options/"):
        assert client.get(path).status_code in (401, 403)


def test_no_route_deletes_a_prospect(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    prospect = make_prospect(lead.user)
    assert lead.send("delete", f"/api/crm/prospects/{prospect.pk}/").status_code == 405
    for name in dir(views):
        view = getattr(views, name)
        if isinstance(view, type) and issubclass(view, views.APIView):
            assert not hasattr(view, "delete"), name
    assert Prospect.objects.filter(pk=prospect.pk).exists()  # guard: unscoped-ok: test


def test_no_crm_route_takes_a_contact_in_its_url():
    from tests.guards.runtime_checks import _walk

    paths = [path for path, _ in _walk(get_resolver().url_patterns) if "crm/" in path]
    # C1: 10; C2: 8 (timeline, activities, notes, follow-ups and their actions); C3: 2; C5: 3 (counts, reminders,
    # reminded); C7: 9 (add, edit and reorder for stages, lost reasons and sources); C6: 2 (convert, by client); C-A:
    # 10 (lists counts, five actions, duplicates x3, rotation); C-B: 2 (activities, preferences)
    assert len(paths) == 46
    assert [path for path in paths if any(word in path for word in ("phone", "whatsapp", "email"))] == []


# --- 'own' hides other prospects on every endpoint (table-driven over all, own and not held) ------------------------

ENDPOINTS = [
    # (name, method, path suffix, body)
    ("detail", "get", "", None),
    ("edit", "patch", "", {"notes": "x"}),
    ("stage", "post", "stage/", {"stage": "contacted"}),
    ("lost", "post", "lost/", {"reason": "price"}),
    ("reopen", "post", "reopen/", {}),
    ("assign", "post", "assign/", {"assignee": None}),
    ("reveal", "post", "reveal/", {"field": "phone"}),
]


def _payload(name: str, body: dict | None, version: int) -> dict | None:
    if body is None or name == "reveal":  # a read: no version
        return body
    return {**body, "version": version}


@pytest.fixture
def scoped(clock):
    """``own``: an actor holding every CRM permission it can at 'own' (and crm.assign, which is 'all' only); a prospect
    of theirs and one assigned to someone else."""
    actor = sign_in(clock, "own@example.test", {**SALES, "crm.assign": "all"})
    other = staff("other@example.test", SALES)
    mine = make_prospect(actor.user, phone=phone(10))
    theirs = make_prospect(other, phone=phone(11))
    unassigned = make_prospect(other, assignee=None, phone=phone(12))
    return actor, mine, theirs, unassigned


@pytest.mark.parametrize(("name", "method", "suffix", "body"), ENDPOINTS, ids=[e[0] for e in ENDPOINTS])
def test_own_answers_404_for_a_prospect_assigned_to_someone_else_or_to_nobody(scoped, name, method, suffix, body):
    actor, _, theirs, unassigned = scoped
    for prospect in (theirs, unassigned):
        path = f"/api/crm/prospects/{prospect.pk}/{suffix}"
        payload = _payload(name, body, prospect.version)
        response = actor.get(path) if method == "get" else actor.send(method, path, payload)
        assert response.status_code == 404, (name, response.status_code, response.content)
        assert fresh(prospect).version == prospect.version


@pytest.mark.parametrize(("name", "method", "suffix", "body"), ENDPOINTS, ids=[e[0] for e in ENDPOINTS])
def test_own_reaches_its_own_prospect_on_every_endpoint(scoped, name, method, suffix, body):
    actor, mine, _, _ = scoped
    if name == "reopen":
        actor.send("post", f"/api/crm/prospects/{mine.pk}/lost/", {"reason": "price", "version": mine.version})
    if name == "assign":
        body = {"assignee": str(actor.user.pk)}  # a no-op on its own prospect: passes all three checks
    path = f"/api/crm/prospects/{mine.pk}/{suffix}"
    payload = _payload(name, body, version_of(mine))
    response = actor.get(path) if method == "get" else actor.send(method, path, payload)
    assert response.status_code == 200, (name, response.status_code, response.content)


@pytest.mark.parametrize(("name", "method", "suffix", "body"), ENDPOINTS, ids=[e[0] for e in ENDPOINTS])
def test_all_reaches_every_prospect(clock, scoped, name, method, suffix, body):
    _, _, theirs, _ = scoped
    lead = sign_in(clock, "lead@example.test", LEAD)
    if name == "reopen":
        lead.send("post", f"/api/crm/prospects/{theirs.pk}/lost/", {"reason": "price", "version": theirs.version})
    path = f"/api/crm/prospects/{theirs.pk}/{suffix}"
    payload = _payload(name, body, version_of(theirs))
    response = lead.get(path) if method == "get" else lead.send(method, path, payload)
    assert response.status_code == 200, (name, response.status_code, response.content)


def test_own_list_lookup_and_bulk_assign_see_only_its_own_prospects(scoped):
    actor, mine, theirs, _ = scoped
    listed = actor.get("/api/crm/prospects/").json()
    assert [row["id"] for row in listed["results"]] == [str(mine.pk)]
    assert listed["count"] == 1
    for number in (phone(11), phone(12)):
        assert actor.send("post", "/api/crm/prospects/lookup/", {"phone": number}).json()["results"] == []
    found = actor.send("post", "/api/crm/prospects/lookup/", {"phone": phone(10)}).json()["results"]
    assert [row["id"] for row in found] == [str(mine.pk)]
    body = {"assignee": str(actor.user.pk), "items": [{"id": str(theirs.pk), "version": theirs.version}]}
    assert actor.send("post", "/api/crm/prospects/assign/", body).status_code == 404
    assert fresh(theirs).assignee_id == theirs.assignee_id


def test_not_held_sees_nothing(clock, scoped):
    _, mine, _, _ = scoped
    nobody = sign_in(clock, "nobody@example.test", {"audit.view": "all"})
    assert nobody.get("/api/crm/prospects/").status_code == 403
    assert nobody.get(f"/api/crm/prospects/{mine.pk}/").status_code == 403


def test_a_viewer_at_all_who_manages_only_their_own_is_refused_on_others_and_it_is_recorded(clock):
    actor = sign_in(clock, "mixed@example.test", {"crm.view": "all", "crm.manage": "own"})
    other = staff("other@example.test", SALES)
    theirs = make_prospect(other)
    assert actor.get(f"/api/crm/prospects/{theirs.pk}/").status_code == 200
    response = actor.send("patch", f"/api/crm/prospects/{theirs.pk}/", {"notes": "x", "version": 1})
    assert response.status_code == 403
    assert error_of(response) == "permission_denied"
    refused = _events("crm.prospect_updated", outcome="refused")
    assert [(e.target_id, e.details) for e in refused] == [(str(theirs.pk), {"refusal": "permission_denied"})]


# --- create -----------------------------------------------------------------------------------------------------------


def test_create_assigns_the_creator_starts_at_the_first_stage_and_records_ids_only(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    body = {
        "name": "Prospect Alpha",
        "brand_name": "Alpha Lessons",
        "subject": "Physics",
        "source": "referral",
        "phone": "010 0000 0001",
        "email": "Alpha@Example.test",
    }
    response = sales.send("post", "/api/crm/prospects/", body)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["assignee"] == str(sales.user.pk)
    assert data["stage"] == "new"
    assert data["source"] == "referral"
    assert not {"phone", "whatsapp", "email", "contacts"} & set(data)
    prospect = Prospect.objects.get(pk=data["id"])  # guard: unscoped-ok: test
    assert prospect.created_by_id == sales.user.pk
    (event,) = _events("crm.prospect_created")
    assert event.target_id == data["id"]
    assert event.details == {
        "assignee_id": str(sales.user.pk),
        "source": "referral",
        "stage": "new",
        "contacts": ["email", "phone"],
    }


def test_create_validates_its_input(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    cases = [
        ({"name": ""}, "name"),
        ({"name": "Prospect B", "colour": "x"}, "colour"),
        ({"name": "Prospect B", "phone": "not a number"}, "phone"),
        ({"name": "Prospect B", "phone": "+0123"}, "phone"),
        ({"name": "Prospect B", "email": "nobody"}, "email"),
        ({"name": "Prospect B", "source": "no_such_source"}, "source"),
        ({"name": "Prospect B", "stage": "lost"}, "stage"),
        ({"name": "Prospect B", "stage": "converted"}, "stage"),
    ]
    for body, field in cases:
        response = sales.send("post", "/api/crm/prospects/", body)
        assert response.status_code == 400, body
        assert field in response.json()["fields"], (body, response.json())
    refused = sales.send("post", "/api/crm/prospects/", {"name": "Prospect B", "phone": "not a number"})
    assert "not a number" not in refused.content.decode()  # an error never repeats a contact it refused
    assert Prospect.objects.count() == 0  # guard: unscoped-ok: test


def test_create_may_start_at_another_open_stage(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    response = sales.send("post", "/api/crm/prospects/", {"name": "Prospect C", "stage": "contacted"})
    assert response.json()["stage"] == "contacted"


# --- edit -------------------------------------------------------------------------------------------------------------


def test_edit_changes_fields_and_records_their_names_only(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user)
    body = {"version": 1, "subject": "Chemistry", "notes": "Prefers mornings", "phone": "01000000002"}
    response = sales.send("patch", f"/api/crm/prospects/{prospect.pk}/", body)
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["version"] == 2
    assert data["subject"] == "Chemistry"
    assert data["contacts"]["phone"].endswith("02")
    (event,) = _events("crm.prospect_updated")
    assert event.details == {"fields": ["notes", "phone", "subject"]}
    same = sales.send("patch", f"/api/crm/prospects/{prospect.pk}/", {**body, "version": 2})
    assert same.json()["version"] == 2  # nothing changed: no new version, no event
    assert len(_events("crm.prospect_updated")) == 1


def test_edit_can_clear_a_contact_and_change_the_source(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user, phone=phone(3), source_id="referral")
    body = {"version": 1, "phone": "", "source": "website"}
    data = sales.send("patch", f"/api/crm/prospects/{prospect.pk}/", body).json()
    assert data["contacts"]["phone"] is None
    assert data["source"] == "website"
    row = fresh(prospect)
    assert not row.phone_digest
    assert row.phone_ciphertext is None


def test_edit_needs_the_current_version(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user)
    missing = sales.send("patch", f"/api/crm/prospects/{prospect.pk}/", {"notes": "x"})
    assert (missing.status_code, error_of(missing)) == (428, "version_required")
    sales.send("patch", f"/api/crm/prospects/{prospect.pk}/", {"notes": "x", "version": 1})
    stale = sales.send("patch", f"/api/crm/prospects/{prospect.pk}/", {"notes": "y", "version": 1})
    assert (stale.status_code, error_of(stale)) == (409, "stale_version")
    assert stale.json()["version"] == 2
    assert stale.json()["current"]["notes"] == "x"
    assert fresh(prospect).notes == "x"
    assert _events("crm.prospect_updated", outcome="refused")[0].details == {"refusal": "stale_version"}


def test_edit_refuses_unknown_fields_and_the_pipeline_fields(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user)
    for field in ("stage", "assignee", "lost_reason", "version_x"):
        response = sales.send("patch", f"/api/crm/prospects/{prospect.pk}/", {"version": 1, field: "x"})
        assert response.status_code == 400, field


# --- the pipeline -----------------------------------------------------------------------------------------------------


def test_stage_moves_between_open_stages_and_is_recorded(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user)
    response = sales.send("post", f"/api/crm/prospects/{prospect.pk}/stage/", {"stage": "qualified", "version": 1})
    assert response.json()["stage"] == "qualified"
    (event,) = _events("crm.stage_changed")
    assert event.details == {"from_stage": "new", "to_stage": "qualified"}
    same = sales.send("post", f"/api/crm/prospects/{prospect.pk}/stage/", {"stage": "qualified", "version": 2})
    assert same.json()["version"] == 2
    assert len(_events("crm.stage_changed")) == 1


def test_stage_never_moves_to_lost_or_converted_and_not_from_them(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user)
    for stage in ("lost", "converted", "no_such_stage"):
        response = sales.send("post", f"/api/crm/prospects/{prospect.pk}/stage/", {"stage": stage, "version": 1})
        assert response.status_code == 400, stage
    sales.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"reason": "price", "version": 1})
    response = sales.send("post", f"/api/crm/prospects/{prospect.pk}/stage/", {"stage": "contacted", "version": 2})
    assert (response.status_code, error_of(response)) == (409, "prospect_lost")


def test_lost_needs_an_active_reason_and_its_description_when_required(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user)
    path = f"/api/crm/prospects/{prospect.pk}/lost/"
    assert sales.send("post", path, {"version": 1}).status_code == 400
    assert sales.send("post", path, {"reason": "no_such_reason", "version": 1}).status_code == 400
    needs = sales.send("post", path, {"reason": "other", "version": 1})
    assert needs.status_code == 400
    assert "description" in needs.json()["fields"]
    response = sales.send("post", path, {"reason": "other", "description": "Moved abroad", "version": 1})
    data = response.json()
    assert (data["stage"], data["lost_reason"], data["lost_description"]) == ("lost", "other", "Moved abroad")
    assert data["lost_at"]
    (event,) = _events("crm.prospect_lost")
    assert event.details == {"reason": "other", "from_stage": "new", "description_given": True}
    again = sales.send("post", path, {"reason": "price", "version": 2})
    assert (again.status_code, error_of(again)) == (409, "prospect_lost")


def test_reopen_returns_a_lost_prospect_to_the_first_open_stage(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user, stage_id="negotiating")
    path = f"/api/crm/prospects/{prospect.pk}/reopen/"
    not_lost = sales.send("post", path, {"version": 1})
    assert (not_lost.status_code, error_of(not_lost)) == (409, "not_lost")
    sales.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"reason": "timing", "version": 1})
    data = sales.send("post", path, {"version": 2}).json()
    assert (data["stage"], data["lost_reason"], data["lost_at"], data["lost_description"]) == ("new", None, None, "")
    (event,) = _events("crm.prospect_reopened")
    assert event.details == {"to_stage": "new"}


def test_pipeline_writes_need_the_version(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user)
    for suffix, body in (("stage/", {"stage": "contacted"}), ("lost/", {"reason": "price"}), ("reopen/", {})):
        response = sales.send("post", f"/api/crm/prospects/{prospect.pk}/{suffix}", body)
        assert response.status_code == 428, suffix
        stale = sales.send("post", f"/api/crm/prospects/{prospect.pk}/{suffix}", {**body, "version": 7})
        assert (stale.status_code, error_of(stale)) == (409, "stale_version"), suffix


# --- list and options -------------------------------------------------------------------------------------------------


def test_list_filters_search_sort_and_closed_stages(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    other = staff("other@example.test", SALES)
    a = make_prospect(lead.user, name="Prospect Amber", source_id="referral")
    b = make_prospect(other, name="Prospect Basil", brand_name="Basil Classes", stage_id="contacted")
    c = make_prospect(lead.user, assignee=None, name="Prospect Cedar")
    lead.send("post", f"/api/crm/prospects/{c.pk}/lost/", {"reason": "price", "version": 1})

    def ids(query: str = "") -> list[str]:
        response = lead.get(f"/api/crm/prospects/{query}")
        assert response.status_code == 200, response.content
        return [row["id"] for row in response.json()["results"]]

    assert set(ids()) == {str(a.pk), str(b.pk)}  # lost and converted only on request
    assert set(ids("?include_closed=true")) == {str(a.pk), str(b.pk), str(c.pk)}
    assert ids("?stage=lost") == [str(c.pk)]
    assert ids("?stage=contacted") == [str(b.pk)]
    assert ids("?source=referral") == [str(a.pk)]
    assert ids("?search=basil") == [str(b.pk)]
    assert ids("?search=classes") == [str(b.pk)]
    assert ids("?assignee=me") == [str(a.pk)]
    assert ids(f"?assignee={other.pk}") == [str(b.pk)]
    assert ids("?assignee=unassigned&include_closed=true") == [str(c.pk)]
    assert ids("?sort=name") == [str(a.pk), str(b.pk)]
    assert lead.get("/api/crm/prospects/?sort=phone").status_code == 400
    assert lead.get("/api/crm/prospects/?assignee=someone").status_code == 400


def test_list_pages_hold_at_most_50_and_own_cannot_filter_by_person(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    for _ in range(55):
        make_prospect(sales.user)
    page = sales.get("/api/crm/prospects/?page_size=200").json()
    assert (page["count"], len(page["results"])) == (55, 50)
    assert sales.get("/api/crm/prospects/?assignee=unassigned").status_code == 400
    assert sales.get(f"/api/crm/prospects/?assignee={sales.user.pk}").status_code == 400


def test_options_list_the_seeded_pipeline(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    data = sales.get("/api/crm/options/").json()
    assert [s["slug"] for s in data["stages"]] == [
        "new",
        "contacted",
        "qualified",
        "demo_scheduled",
        "demo_done",
        "offer_sent",
        "negotiating",
        "converted",
        "lost",
    ]
    system = {s["slug"]: s["kind"] for s in data["stages"] if s["is_system"]}
    assert system == {"converted": "won", "lost": "lost"}
    assert [r["slug"] for r in data["lost_reasons"] if r["requires_description"]] == ["other"]
    assert len(data["lost_reasons"]) == 7
    assert len(data["sources"]) == 8
