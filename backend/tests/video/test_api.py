"""The API: the switch, who may do what, the link's history, plans and cost lists."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from tests.accounts.conftest import new_client
from tests.video.conftest import (
    API,
    CLIENT,
    LISTED,
    MARKUP,
    PACKAGE,
    PASS,
    RATE,
    RATES,
    answer,
    link,
    make_client,
    path,
    plan,
    rates,
    sign_in,
    unlink,
)
from video.models import VideoLibrary, VideoPlan, VideoRate

pytestmark = pytest.mark.django_db
READS = ("clients/", "clients/{}/", "rates/", "prices/")
WRITES = (
    ("put", "clients/{}/library/"),
    ("delete", "clients/{}/library/?version=1"),
    ("post", "clients/{}/plan/"),
    ("post", "rates/"),
    ("post", "prices/"),
)


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def rows(model) -> int:
    return model.objects.count()  # guard: unscoped-ok: test


# --- the switch and the permissions ---------------------------------------------------------------------------------


def test_off_by_default_and_then_every_route_is_404(owner, settings):
    from config.settings import base

    assert base.VIDEO_BILLING_ENABLED is False
    settings.VIDEO_BILLING_ENABLED = False
    pk = make_client().pk
    for method, tail in (*(("get", tail) for tail in READS), *WRITES):
        assert answer(owner.send(method, API + tail.format(pk))) == (404, "not_found"), (method, tail)
        assert new_client().get(API + tail.format(pk)).status_code == 401
    assert events("video.plan_recorded") == []


def test_each_key_opens_its_own_part(viewer, manager, clock):
    client = make_client()
    costs = sign_in(clock, "video.costs@example.test", {"video.costs": "all"})
    nobody = sign_in(clock, "video.nobody@example.test", {"clients.view": "all"})
    seen = {
        name: [actor.get(API + tail.format(client.pk)).status_code for tail in READS]
        for name, actor in (("viewer", viewer), ("manager", manager), ("costs", costs), ("nobody", nobody))
    }
    assert seen == {
        "viewer": [200, 200, 403, 403],
        "manager": [200, 200, 403, 403],
        "costs": [403, 403, 200, 200],
        "nobody": [403, 403, 403, 403],
    }


def test_a_refused_write_is_403_before_the_input_is_read_and_is_audited(viewer):
    for method, tail in WRITES:  # an empty body and a client that does not exist: still 403
        assert answer(viewer.send(method, API + tail.format(uuid.uuid4()))) == (403, "permission_denied")
    for action in ("library_linked", "library_unlinked", "plan_recorded", "rates_recorded", "prices_recorded"):
        (event,) = events(f"video.{action}")
        assert (event.outcome, event.details) == ("refused", {"refusal": "permission_denied"})


def test_every_write_needs_its_step_up(owner, manager, clock):
    client = make_client()
    assert link(manager, clock, client).status_code == 201
    body = {"version": 0, "library_id": str(uuid.uuid4())}
    for actor, method, where, data, purpose in (
        (manager, "put", path(make_client(), "library/"), body, CLIENT),
        (manager, "delete", path(client, "library/?version=1"), None, CLIENT),
        (manager, "post", path(client, "plan/"), {**MARKUP, "version": 0}, CLIENT),
        (owner, "post", f"{API}rates/", {**RATE, "version": 0}, RATES),
    ):
        response = actor.send(method, where, data)
        assert (*answer(response), response.json()["purpose"]) == (403, "step_up_required", purpose)
    assert (rows(VideoLibrary), rows(VideoPlan), rows(VideoRate)) == (1, 0, 0)


# --- the library ----------------------------------------------------------------------------------------------------


def test_link_unlink_and_link_again_keeps_every_row(manager, clock):
    client, other, library = make_client(), make_client(), uuid.uuid4()
    linked = link(manager, clock, client, library)
    assert linked.status_code == 201 and linked.json()["library"]["id"] == str(library)
    assert linked.json()["library_version"] == 1

    assert answer(link(manager, clock, client, version=1)) == (409, "already_linked")
    assert answer(link(manager, clock, other, library)) == (409, "library_taken")

    gone = unlink(manager, clock, client, 1)
    assert (gone.status_code, gone.json()["library"], gone.json()["library_version"]) == (200, None, 1)
    assert answer(unlink(manager, clock, client, 1)) == (404, "not_linked")

    assert link(manager, clock, other, library).status_code == 201
    assert link(manager, clock, client, version=1).json()["library_version"] == 2
    assert rows(VideoLibrary) == 3
    kept = VideoLibrary.objects.get(client=client, version=1)  # guard: unscoped-ok: test
    assert kept.library_uuid == library and kept.unlinked_by == manager.user and kept.unlinked_at

    done = [event for event in events("video.library_unlinked") if event.outcome == "success"]
    assert [event.details for event in done] == [{"library_ref": str(library), "version": 1}]


def test_a_write_names_the_version_it_was_made_on(manager, clock):
    client = make_client()
    body = {"library_id": str(uuid.uuid4())}
    assert answer(manager.send("put", path(client, "library/"), body)) == (428, "version_required")
    assert answer(manager.send("delete", path(client, "library/"))) == (428, "version_required")
    assert answer(manager.send("delete", path(client, "library/?version=x"))) == (400, "invalid_version")
    assert answer(manager.send("post", path(client, "plan/"), MARKUP)) == (428, "version_required")
    stale = plan(manager, clock, client, version=3)
    assert (*answer(stale), stale.json()["version"]) == (409, "stale_version", 0)
    assert answer(link(manager, clock, client, version=1)) == (409, "stale_version")


def test_an_archived_client_can_only_be_unlinked(manager, clock):
    client = make_client()
    assert link(manager, clock, client).status_code == 201
    type(client).objects.filter(pk=client.pk).update(status="archived")  # guard: unscoped-ok: test
    assert answer(plan(manager, clock, client)) == (409, "client_archived")
    assert unlink(manager, clock, client, 1).status_code == 200
    assert answer(link(manager, clock, client, version=1)) == (409, "client_archived")
    assert manager.get(path(client)).status_code == 200


def test_an_unknown_client_is_404(manager, clock):
    missing = make_client()
    where = path(missing)
    missing.delete()
    assert answer(manager.get(where)) == (404, "not_found")
    manager.step_up(clock, CLIENT)
    assert answer(manager.send("post", f"{where}plan/", {**MARKUP, "version": 0})) == (404, "not_found")


# --- the plan -------------------------------------------------------------------------------------------------------


def test_the_plan_in_force_and_its_history(owner, manager, clock):
    rates(owner, clock)
    client, today = make_client(), timezone.localdate()
    later = (today + timedelta(days=30)).isoformat()
    assert plan(manager, clock, client, **MARKUP).status_code == 201
    assert plan(manager, clock, client, 1, **{**PACKAGE, "starts_on": later}).status_code == 201
    body = plan(manager, clock, client, 2, drm_tier="enterprise", gpu_allowed=True).json()  # corrects the first
    assert (body["plan"]["version"], body["plan"]["mode"], body["plan_version"]) == (3, "markup", 3)
    assert [(row["version"], row["mode"]) for row in body["plan_history"]] == [
        (3, "markup"),
        (2, "package"),
        (1, "markup"),
    ]
    assert manager.get(path(client)).json() == body
    (row,) = manager.get(f"{API}clients/").json()["results"]  # the client without a library or a plan is not listed
    assert row == {name: body[name] for name in ("client", "library", "plan")}
    last = events("video.plan_recorded")[-1]
    assert last.details == {
        "version": 3,
        "mode": "markup",
        "drm_tier": "enterprise",
        "gpu_allowed": True,
        "starts_on": "2026-01-01",
    }


def test_the_list_has_the_same_plan_in_force_as_the_page(manager, clock):
    make_client()
    ahead, linked = make_client(name="A"), make_client(name="B")
    later = (timezone.localdate() + timedelta(days=1)).isoformat()
    plan(manager, clock, ahead, starts_on=later)
    link(manager, clock, linked)
    unlink(manager, clock, linked, 1)
    listed = manager.get(f"{API}clients/").json()["results"]
    assert [(row["client"]["name"], row["library"], row["plan"]) for row in listed] == [
        ("A", None, None),
        ("B", None, None),
    ]


@pytest.mark.parametrize("values", [MARKUP, PACKAGE])
def test_a_price_is_hidden_from_a_reader_without_costs(owner, manager, viewer, clock, values):
    rates(owner, clock)
    client = make_client()
    shown = plan(manager, clock, client, **values).json()
    both = sign_in(clock, "video.both@example.test", {"video.view": "all", "video.costs": "all"})
    assert both.get(path(client)).json() == shown and shown["may_see_prices"] is True
    hidden = viewer.get(path(client)).json()
    listed = viewer.get(f"{API}clients/").json()
    assert hidden["may_see_prices"] is listed["may_see_prices"] is False
    for row in (hidden["plan"], *hidden["plan_history"], listed["results"][0]["plan"]):
        assert (row["markup_bp"], row["package_price_micro"]) == (None, None)
        assert row["mode"] == values["mode"] and row["storage_limit_bytes"] == values.get("storage_limit_bytes")


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({**PASS, "markup_bp": 100}, "markup_bp"),
        ({**LISTED, "markup_bp": 100}, "markup_bp"),
        ({**LISTED, "package_price_micro": 0}, "package_price_micro"),
        ({**PASS, "mode": "markup"}, "markup_bp"),
        ({**MARKUP, "markup_bp": 0}, "markup_bp"),
        ({**MARKUP, "markup_bp": 1.5}, "markup_bp"),
        ({**MARKUP, "markup_bp": "100"}, "markup_bp"),
        ({**MARKUP, "package_price_micro": 0}, "package_price_micro"),
        ({**PACKAGE, "storage_limit_bytes": None}, "storage_limit_bytes"),
        ({**PACKAGE, "delivery_limit_bytes": 0}, "delivery_limit_bytes"),
        ({**PACKAGE, "package_price_micro": -1}, "package_price_micro"),
        ({**PASS, "mode": "free"}, "mode"),
        ({**PASS, "drm_tier": "none"}, "drm_tier"),
        ({**PASS, "gpu_allowed": "true"}, "gpu_allowed"),
        ({**PASS, "extra": "x"}, "extra"),
        ({**PASS, "reason": "friend"}, "reason"),
        ({**PASS, "note": "x" * 201}, "note"),
    ],
)
def test_a_plan_of_another_shape_is_400(manager, values, field):
    response = manager.send("post", path(make_client(), "plan/"), {**values, "version": 0})
    assert response.status_code == 400 and list(response.json()["fields"]) == [field]
    assert rows(VideoPlan) == 0


def test_null_for_another_modes_field_is_the_same_as_leaving_it_out(manager, clock):
    unused = dict.fromkeys(("storage_limit_bytes", "package_price_micro", "reason", "note"))
    assert plan(manager, clock, make_client(), **unused).status_code == 201


def test_the_first_day_is_within_bounds(manager, owner, clock):
    client, today = make_client(), timezone.localdate()
    for day in ("1999-12-31", (today + timedelta(days=367)).isoformat()):
        assert answer(plan(manager, clock, client, starts_on=day)) == (400, "invalid_starts_on")
        response = owner.send("post", f"{API}rates/", {**RATE, "starts_on": day, "version": 0})
        assert answer(response) == (400, "invalid_starts_on")
    assert plan(manager, clock, client, starts_on=(today + timedelta(days=366)).isoformat()).status_code == 201


# --- the cost list --------------------------------------------------------------------------------------------------


def test_an_owner_records_the_cost_list(owner, clock):
    assert owner.get(f"{API}rates/").json() == {
        "currency": "USD",
        "exponent": 6,
        "version": 0,
        "current": None,
        "history": [],
    }
    for version, change in enumerate(({}, {"gpu_hour_micro": 0})):
        owner.step_up(clock, RATES)
        response = owner.send("post", f"{API}rates/", {**RATE, **change, "version": version})
        assert response.status_code == 201, response.content
    body = owner.get(f"{API}rates/").json()
    assert body == response.json()
    assert (body["version"], [row["version"] for row in body["history"]]) == (2, [2, 1])
    assert {name: body["history"][1][name] for name in RATE} == RATE
    assert body["current"] == body["history"][0] and body["current"]["gpu_hour_micro"] == 0
    assert [event.details for event in events("video.rates_recorded")] == [
        {"version": 1, "starts_on": "2026-01-01"},
        {"version": 2, "starts_on": "2026-01-01"},
    ]
    assert answer(owner.send("post", f"{API}rates/", {**RATE, "version": 1})) == (409, "stale_version")
    assert answer(owner.send("post", f"{API}rates/", RATE)) == (428, "version_required")


def test_the_cost_list_is_an_owners_to_change(clock):
    costs = sign_in(clock, "video.costs@example.test", {"video.costs": "all", "video.manage": "all"})
    costs.step_up(clock, RATES)
    assert answer(costs.send("post", f"{API}rates/", {**RATE, "version": 0})) == (403, "owner_required")
    assert rows(VideoRate) == 0


@pytest.mark.parametrize("change", [{"gpu_hour_micro": None}, {"gpu_hour_micro": 1.0}, {"extra_micro": 1}])
def test_a_cost_list_is_whole_or_refused(owner, change):
    response = owner.send("post", f"{API}rates/", {**RATE, **change, "version": 0})
    assert response.status_code == 400 and list(response.json()["fields"]) == list(change)
