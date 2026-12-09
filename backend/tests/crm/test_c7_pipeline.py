"""The pipeline's settings (phase 4 PR C7; docs/design/crm.md §2.2, §4.2, §4.3, §11 CQ1): stages, lost reasons and
sources added, renamed, reordered, recoloured, deactivated and reactivated by ``pipeline.configure`` holders only.
Nothing is deleted; the system stages are protected; one active open stage always remains; versions on every edit and
on the reorder; the slug is the server's; the colour list is closed; one audit event per row changed, never a name."""

from __future__ import annotations

import pytest

from audit.models import AuditEvent
from crm import pipeline
from crm.models import SYSTEM_ORDER, LostReason, Prospect, Source, Stage

from .conftest import LEAD, error_of, make_prospect, sign_in, staff

pytestmark = pytest.mark.django_db

CONFIGURE = {"pipeline.configure": "all"}
LISTS = ("stages", "lost-reasons", "sources")
MODELS = {"stages": Stage, "lost-reasons": LostReason, "sources": Source}


def _url(name: str, rest: str = "") -> str:
    return f"/api/crm/pipeline/{name}/{rest}"


def _row(model, slug):
    return model.objects.get(slug=slug)  # guard: unscoped-ok: test


def _events(action: str):
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))


def _open_stages():
    return list(Stage.objects.filter(kind="open").order_by("order", "slug"))  # guard: unscoped-ok: test


@pytest.fixture
def admin(clock):
    return sign_in(clock, "pipeline@example.test", CONFIGURE)


# --- permission: pipeline.configure only, checked before the body or the row ---------------------------------------


@pytest.mark.parametrize("held", [None, "crm.view", "crm.manage", "crm.assign", "crm.erase", "clients.manage"])
@pytest.mark.parametrize("name", LISTS)
def test_every_write_is_refused_without_pipeline_configure_before_any_400_or_404(clock, held, name):
    actor = sign_in(clock, f"p-{held or 'none'}-{name}@example.test", {held: "all"} if held else {})
    row = MODELS[name].objects.order_by("order").first()  # guard: unscoped-ok: test
    missing = "00000000-0000-4000-8000-000000000000"
    for method, path, body in [
        ("post", _url(name), {}),  # an invalid body: still 403
        ("post", _url(name), {"name": "x", "nonsense": 1}),
        ("patch", _url(name, f"{row.pk}/"), {"name": ""}),
        ("patch", _url(name, f"{missing}/"), {"version": 1, "name": "x"}),  # a row that does not exist: still 403
        ("post", _url(name, "order/"), {"items": []}),
    ]:
        response = actor.send(method, path, body)
        assert response.status_code == 403, (held, method, path, response.status_code)
    assert not AuditEvent.objects.filter(action__endswith="_saved").exists()


def test_readers_and_configurers_read_the_options_with_ids_and_versions(clock):
    for perms in (CONFIGURE, {"crm.view": "own"}, {"crm.assign": "all"}):
        actor = sign_in(clock, f"r-{next(iter(perms))}@example.test", perms)
        body = actor.get("/api/crm/options/").json()
        stage = body["stages"][0]
        assert {"id", "slug", "version", "is_system", "kind", "color", "is_active"} <= set(stage)
        assert {"id", "version"} <= set(body["lost_reasons"][0]) and {"id", "version"} <= set(body["sources"][0])
    nobody = sign_in(clock, "nobody@example.test", {"clients.view": "all"})
    assert nobody.get("/api/crm/options/").status_code == 403


def test_the_service_checks_the_permission_again_under_the_lock(clock):
    from tests.rbac.conftest import as_request

    user = staff("plain@example.test", LEAD)
    with pytest.raises(pipeline.Forbidden):
        pipeline.create(user, pipeline.SOURCES, data={"name": "Fair"}, request=as_request(user))
    (event,) = _events("crm.source_saved")
    assert event.outcome == "refused" and event.details == {"refusal": "permission_denied"}


def test_no_route_deletes_a_pipeline_row(admin):
    for name in LISTS:
        row = MODELS[name].objects.first()  # guard: unscoped-ok: test
        assert admin.send("delete", _url(name, f"{row.pk}/")).status_code == 405
        assert admin.send("delete", _url(name)).status_code == 405


# --- create: the slug is the server's, the input closed --------------------------------------------------------------


def test_a_new_stage_gets_a_slug_made_by_the_server_and_goes_last_among_the_open_stages(admin):
    response = admin.send("post", _url("stages"), {"name": "  Trial   week ", "color": "info"})
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["slug"] == "trial_week" and body["name"] == "Trial week" and body["kind"] == "open"
    assert body["version"] == 1 and body["is_system"] is False and body["is_active"] is True
    assert [stage.slug for stage in _open_stages()][-1] == "trial_week"
    assert body["order"] < SYSTEM_ORDER["converted"]
    (event,) = _events("crm.stage_saved")
    assert event.details == {"slug": "trial_week", "fields": ["color", "name"], "created": True}
    assert event.target_type == "stage" and event.target_id == body["id"]
    assert "Trial" not in str(event.details)


def test_a_slug_is_never_reused_and_never_taken_from_the_client(admin):
    first = admin.send("post", _url("sources"), {"name": "Trade fair"}).json()
    _row(Source, first["slug"])
    admin.send("patch", _url("sources", f"{first['id']}/"), {"version": 1, "name": "Old fair", "is_active": False})
    second = admin.send("post", _url("sources"), {"name": "Trade fair"}).json()
    assert (first["slug"], second["slug"]) == ("trade_fair", "trade_fair_2")
    # a slug, kind, order or is_system in the body is refused (closed input)
    for extra in ({"slug": "mine"}, {"kind": "won"}, {"order": 1}, {"is_system": True}):
        response = admin.send("post", _url("stages"), {"name": "Another", **extra})
        assert response.status_code == 400 and next(iter(extra)) in response.json()["fields"], extra


def test_a_name_without_ascii_letters_gets_the_lists_stem():
    assert pipeline.make_slug(pipeline.STAGES, "متابعة", set()) == "stage"
    assert pipeline.make_slug(pipeline.STAGES, "متابعة", {"stage"}) == "stage_2"
    assert pipeline.make_slug(pipeline.LOST_REASONS, "2026 budget", set()) == "reason_2026_budget"
    assert pipeline.make_slug(pipeline.SOURCES, "x" * 80, set()) == "x" * 36
    # the system stages' slugs exist, so a stage named after them gets another one
    assert pipeline.make_slug(pipeline.STAGES, "Lost", {"lost", "converted"}) == "lost_2"


def test_a_stage_named_lost_or_converted_is_an_open_stage_with_another_slug(admin):
    Stage.objects.filter(slug="lost").update(name="Closed lost")  # guard: unscoped-ok: test
    body = admin.send("post", _url("stages"), {"name": "Lost"}).json()
    assert body["slug"] == "lost_2" and body["kind"] == "open"


@pytest.mark.parametrize("color", ["#ff0000", "red", "purple", "", None, 3])
def test_the_colour_is_one_of_the_closed_list(admin, color):
    response = admin.send("post", _url("stages"), {"name": "Painted", "color": color})
    assert response.status_code == 400 and "color" in response.json()["fields"]
    stage = _row(Stage, "new")
    response = admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 1, "color": color})
    assert response.status_code == 400 and "color" in response.json()["fields"]
    assert _row(Stage, "new").color == "neutral"


def test_names_are_checked_unique_in_their_list_and_sized(admin):
    taken = admin.send("post", _url("stages"), {"name": "  contacted "})
    assert taken.status_code == 400 and error_of(taken) == "name_taken"
    assert admin.send("post", _url("sources"), {"name": "Contacted"}).status_code == 201  # another list
    long = admin.send("post", _url("stages"), {"name": "x" * 61})
    assert long.status_code == 400 and error_of(long) == "invalid_name"
    assert admin.send("post", _url("lost-reasons"), {"name": "x" * 80}).status_code == 201
    blank = admin.send("post", _url("sources"), {"name": "   "})
    assert blank.status_code == 400


def test_a_list_holds_at_most_fifty_rows(admin):
    for n in range(pipeline.LIST_MAX - Source.objects.count()):  # guard: unscoped-ok: test
        assert admin.send("post", _url("sources"), {"name": f"Source {n}"}).status_code == 201
    full = admin.send("post", _url("sources"), {"name": "One more"})
    assert full.status_code == 400 and error_of(full) == "list_full"


def test_booleans_are_json_booleans_only(admin):
    reason = _row(LostReason, "price")
    for value in ("true", 1, "yes"):
        response = admin.send(
            "patch", _url("lost-reasons", f"{reason.pk}/"), {"version": 1, "requires_description": value}
        )
        assert response.status_code == 400, value


# --- edit: rename, recolour, (de)activate, with the version ---------------------------------------------------------


def test_rename_and_recolour_a_stage_with_its_version(admin):
    stage = _row(Stage, "contacted")
    body = {"version": 1, "name": "Reached", "color": "danger"}
    response = admin.send("patch", _url("stages", f"{stage.pk}/"), body)
    assert response.status_code == 200, response.content
    assert response.json()["name"] == "Reached" and response.json()["version"] == 2
    stage = _row(Stage, "contacted")
    assert (stage.slug, stage.name, stage.color, stage.version) == ("contacted", "Reached", "danger", 2)
    (event,) = _events("crm.stage_saved")
    assert event.details == {"slug": "contacted", "fields": ["color", "name"], "created": False}
    # nothing changed: no new version, no event
    same = admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 2, "name": "Reached"})
    assert same.json()["version"] == 2 and len(_events("crm.stage_saved")) == 1


def test_an_edit_without_a_version_is_428_and_a_stale_one_409_with_the_current_row(admin):
    stage = _row(Stage, "qualified")
    missing = admin.send("patch", _url("stages", f"{stage.pk}/"), {"name": "Fit"})
    assert missing.status_code == 428 and error_of(missing) == "version_required"
    admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 1, "name": "Fit"})
    stale = admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 1, "color": "info"})
    assert stale.status_code == 409 and error_of(stale) == "stale_version"
    assert stale.json()["version"] == 2 and stale.json()["current"]["name"] == "Fit"
    assert _row(Stage, "qualified").color == "primary"
    refused = [event for event in _events("crm.stage_saved") if event.outcome == "refused"]
    assert [event.details for event in refused] == [{"refusal": "stale_version"}]
    assert refused[0].target_id == str(stage.pk)


def test_a_missing_row_answers_404_to_a_holder(admin):
    response = admin.send("patch", _url("sources", "00000000-0000-4000-8000-000000000000/"), {"version": 1})
    assert response.status_code == 404
    # a stage's id under another list's URL is not found there either
    stage = _row(Stage, "new")
    assert admin.send("patch", _url("sources", f"{stage.pk}/"), {"version": 1, "name": "x"}).status_code == 404


def test_the_system_stages_may_be_renamed_and_recoloured_never_deactivated(admin):
    for slug in ("converted", "lost"):
        stage = _row(Stage, slug)
        body = {"version": 1, "name": f"{slug} (sys)", "color": "info"}
        renamed = admin.send("patch", _url("stages", f"{stage.pk}/"), body)
        assert renamed.status_code == 200, renamed.content
        refused = admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 2, "is_active": False})
        assert refused.status_code == 409 and error_of(refused) == "system_stage"
        stage = _row(Stage, slug)
        assert (stage.slug, stage.kind, stage.is_active, stage.is_system, stage.version) == (
            slug,
            {"converted": "won", "lost": "lost"}[slug],
            True,
            True,
            2,
        )
        # neither kind nor slug can be named; reactivating an active one changes nothing
        for extra in ({"kind": "open"}, {"slug": "won"}, {"is_system": False}):
            assert admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 2, **extra}).status_code == 400
        assert admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 2, "is_active": True}).status_code == 200


def test_the_last_active_open_stage_cannot_be_deactivated(admin):
    stages = _open_stages()
    for stage in stages[:-1]:
        response = admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": stage.version, "is_active": False})
        assert response.status_code == 200, response.content
    last = stages[-1]
    refused = admin.send("patch", _url("stages", f"{last.pk}/"), {"version": last.version, "is_active": False})
    assert refused.status_code == 409 and error_of(refused) == "last_open_stage"
    assert _row(Stage, last.slug).is_active
    # reactivating one makes the last deactivatable again
    first = _row(Stage, stages[0].slug)
    admin.send("patch", _url("stages", f"{first.pk}/"), {"version": first.version, "is_active": True})
    assert admin.send("patch", _url("stages", f"{last.pk}/"), {"version": 1, "is_active": False}).status_code == 200


def test_the_last_active_lost_reason_cannot_be_deactivated(admin):
    reasons = list(LostReason.objects.order_by("order"))  # guard: unscoped-ok: test
    for reason in reasons[:-1]:
        response = admin.send("patch", _url("lost-reasons", f"{reason.pk}/"), {"version": 1, "is_active": False})
        assert response.status_code == 200
    refused = admin.send("patch", _url("lost-reasons", f"{reasons[-1].pk}/"), {"version": 1, "is_active": False})
    assert refused.status_code == 409 and error_of(refused) == "last_lost_reason"


def test_a_deactivated_stage_keeps_its_prospects_shows_on_them_and_is_no_longer_a_target(clock, admin):
    lead = sign_in(clock, "lead@example.test", LEAD)
    held = make_prospect(lead.user, stage_id="qualified")
    other = make_prospect(lead.user, stage_id="new")
    stage = _row(Stage, "qualified")
    response = admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 1, "is_active": False})
    assert response.status_code == 200
    (event,) = _events("crm.stage_saved")
    assert event.details == {"slug": "qualified", "fields": ["is_active"], "created": False}
    assert Prospect.objects.get(pk=held.pk).stage_id == "qualified"  # guard: unscoped-ok: test
    detail = lead.get(f"/api/crm/prospects/{held.pk}/").json()
    assert detail["stage"] == "qualified"
    options = lead.get("/api/crm/options/").json()["stages"]
    assert next(stage for stage in options if stage["slug"] == "qualified")["is_active"] is False
    # still listed and counted under it (the board keeps its column while it holds prospects)
    assert lead.get("/api/crm/prospects/?stage=qualified").json()["count"] == 1
    assert lead.get("/api/crm/prospects/counts/?board=true").json()["stages"]["qualified"] == 1
    # no longer a target: a move into it is refused; out of it is allowed
    into = lead.send("post", f"/api/crm/prospects/{other.pk}/stage/", {"version": 1, "stage": "qualified"})
    assert into.status_code == 400
    out = lead.send("post", f"/api/crm/prospects/{held.pk}/stage/", {"version": 1, "stage": "contacted"})
    assert out.status_code == 200


def test_a_deactivated_source_or_reason_stays_on_its_prospects_and_is_no_longer_offered(clock, admin):
    lead = sign_in(clock, "lead2@example.test", LEAD)
    prospect = make_prospect(lead.user, source_id="event")
    source = _row(Source, "event")
    admin.send("patch", _url("sources", f"{source.pk}/"), {"version": 1, "is_active": False})
    assert lead.get(f"/api/crm/prospects/{prospect.pk}/").json()["source"] == "event"
    refused = lead.send("post", "/api/crm/prospects/", {"name": "Prospect New", "source": "event"})
    assert refused.status_code == 400
    reason = _row(LostReason, "timing")
    admin.send("patch", _url("lost-reasons", f"{reason.pk}/"), {"version": 1, "is_active": False})
    lost = lead.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"version": 1, "reason": "timing"})
    assert lost.status_code == 400


def test_a_lost_reason_may_require_a_description(clock, admin):
    lead = sign_in(clock, "lead3@example.test", LEAD)
    prospect = make_prospect(lead.user)
    reason = _row(LostReason, "price")
    body = {"version": 1, "requires_description": True}
    response = admin.send("patch", _url("lost-reasons", f"{reason.pk}/"), body)
    assert response.status_code == 200
    (event,) = _events("crm.lost_reason_saved")
    assert event.details == {"slug": "price", "fields": ["requires_description"], "created": False}
    refused = lead.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"version": 1, "reason": "price"})
    assert refused.status_code == 400 and "description" in refused.json()["fields"]


# --- reorder: the full order with every version, in one request ------------------------------------------------------


def _order(name: str, rows) -> dict:
    return {"items": [{"id": str(row.pk), "version": row.version} for row in rows]}


def test_reorder_the_open_stages_keeps_the_system_stages_last(clock, admin):
    stages = _open_stages()
    wanted = [stages[2], stages[0], stages[1], *stages[3:]]
    response = admin.send("post", _url("stages", "order/"), _order("stages", wanted))
    assert response.status_code == 200, response.content
    assert [row["slug"] for row in response.json()["results"]][: len(wanted)] == [stage.slug for stage in wanted]
    assert [stage.slug for stage in _open_stages()] == [stage.slug for stage in wanted]
    assert [row["slug"] for row in response.json()["results"]][-2:] == ["converted", "lost"]
    # only the rows whose place changed get a new version and an event
    moved = {event.details["slug"] for event in _events("crm.stage_saved")}
    assert moved == {stages[0].slug, stages[1].slug, stages[2].slug}
    assert all(event.details["fields"] == ["order"] for event in _events("crm.stage_saved"))
    assert _row(Stage, stages[3].slug).version == 1 and _row(Stage, stages[0].slug).version == 2
    # the board and the pills read the new order
    lead = sign_in(clock, "reader@example.test", LEAD)
    slugs = [stage["slug"] for stage in lead.get("/api/crm/options/").json()["stages"]]
    assert slugs == [stage.slug for stage in wanted] + ["converted", "lost"]


def test_reorder_includes_the_inactive_open_stages(admin):
    stage = _row(Stage, "demo_done")
    admin.send("patch", _url("stages", f"{stage.pk}/"), {"version": 1, "is_active": False})
    active_only = [stage for stage in _open_stages() if stage.is_active]
    response = admin.send("post", _url("stages", "order/"), _order("stages", active_only))
    assert response.status_code == 400 and error_of(response) == "order_mismatch"


@pytest.mark.parametrize("case", ["missing", "extra_system", "extra_unknown", "repeated", "other_list"])
def test_a_reorder_with_a_missing_or_extra_id_is_refused_and_nothing_moves(admin, case):
    stages = _open_stages()
    items = _order("stages", stages)["items"]
    if case == "missing":
        items = items[1:]
    elif case == "extra_system":
        system = _row(Stage, "lost")
        items = [*items, {"id": str(system.pk), "version": 1}]
    elif case == "extra_unknown":
        items = [*items, {"id": "00000000-0000-4000-8000-000000000000", "version": 1}]
    elif case == "repeated":
        items = [items[1], *items[1:]]
    else:
        source = Source.objects.first()  # guard: unscoped-ok: test
        items = [*items[1:], {"id": str(source.pk), "version": 1}]
    response = admin.send("post", _url("stages", "order/"), {"items": list(reversed(items))})
    assert response.status_code == 400 and error_of(response) == "order_mismatch", response.content
    assert [stage.slug for stage in _open_stages()] == [stage.slug for stage in stages]
    assert not _events("crm.stage_saved")


def test_a_reorder_with_a_stale_or_missing_version_is_refused_and_nothing_moves(admin):
    stages = _open_stages()
    renamed = stages[4]
    admin.send("patch", _url("stages", f"{renamed.pk}/"), {"version": 1, "name": "Renamed meanwhile"})
    stale = admin.send("post", _url("stages", "order/"), _order("stages", list(reversed(stages))))
    assert stale.status_code == 409 and error_of(stale) == "stale_version"
    current = stale.json()["current"]
    assert next(row for row in current if row["slug"] == renamed.slug)["version"] == 2
    assert [stage.slug for stage in _open_stages()] == [stage.slug for stage in stages]
    items = _order("stages", _open_stages())["items"]
    del items[0]["version"]
    missing = admin.send("post", _url("stages", "order/"), {"items": items})
    assert missing.status_code == 428 and error_of(missing) == "version_required"


def test_reorder_lost_reasons_and_sources(admin):
    for name, model, action in (
        ("lost-reasons", LostReason, "crm.lost_reason_saved"),
        ("sources", Source, "crm.source_saved"),
    ):
        rows = list(model.objects.order_by("order"))  # guard: unscoped-ok: test
        response = admin.send("post", _url(name, "order/"), _order(name, list(reversed(rows))))
        assert response.status_code == 200, response.content
        assert [row["slug"] for row in response.json()["results"]] == [row.slug for row in reversed(rows)]
        assert {event.details["slug"] for event in _events(action)} == {row.slug for row in rows} - (
            {rows[len(rows) // 2].slug} if len(rows) % 2 else set()
        )
        assert action and _events(action)[0].target_type == name.replace("-", "_").rstrip("s")


def test_the_audit_log_never_holds_a_name(admin):
    created = admin.send("post", _url("lost-reasons"), {"name": "Moved abroad", "requires_description": True}).json()
    admin.send("patch", _url("lost-reasons", f"{created['id']}/"), {"version": 1, "name": "Left the area"})
    events = _events("crm.lost_reason_saved")
    assert [event.details for event in events] == [
        {"slug": "moved_abroad", "fields": ["name", "requires_description"], "created": True},
        {"slug": "moved_abroad", "fields": ["name"], "created": False},
    ]
    assert all("abroad" not in str(event.details).replace("moved_abroad", "") for event in events)
    assert all("area" not in str(event.details) for event in events)
