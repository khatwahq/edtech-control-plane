"""The margin: the selling price list, the default plan, and no margin only by an Owner's choice with a reason."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from tests.rbac.conftest import as_request
from tests.video.conftest import (
    API,
    CLIENT,
    LISTED,
    MARKUP,
    PACKAGE,
    PASS,
    PRICE,
    RATE,
    RATES,
    answer,
    make_client,
    path,
    plan,
    prices,
    rates,
    sign_in,
)
from tests.video.test_api import events, rows
from video import services
from video.exceptions import StaleVersion
from video.models import PRICED_ITEMS, VideoPlan, VideoPrice

pytestmark = pytest.mark.django_db
FREE = {**PACKAGE, "package_price_micro": 0, "reason": "own_client"}
NOTE = "agreed by phone"


def without(values: dict, *names: str) -> dict:
    return {name: value for name, value in values.items() if name not in names}


def day(ahead: int) -> str:
    return (timezone.localdate() + timedelta(days=ahead)).isoformat()


def other_than(item: str) -> str:
    return next(name for name in PRICED_ITEMS if name != item)


def refusals(action: str) -> list:
    return [event.details for event in events(action) if event.outcome == "refused"]


# --- the selling price list -----------------------------------------------------------------------------------------


def test_an_owner_records_the_selling_prices(owner, clock):
    empty = {"currency": "USD", "exponent": 6, "version": 0, "current": None, "at_or_below_cost": [], "history": []}
    assert owner.get(f"{API}prices/").json() == empty
    assert rates(owner, clock).status_code == 201
    assert prices(owner, clock).status_code == 201
    response = prices(owner, clock, 1, gpu_hour_micro=6_000)
    assert response.status_code == 201, response.content
    body = owner.get(f"{API}prices/").json()
    assert body == response.json()
    assert (body["version"], [row["version"] for row in body["history"]]) == (2, [2, 1])
    assert {name: body["history"][1][name] for name in PRICE} == PRICE
    assert body["current"] == body["history"][0] and body["current"]["gpu_hour_micro"] == 6_000
    assert (body["current"]["reason"], body["current"]["note"], body["at_or_below_cost"]) == (None, None, [])
    assert [event.details for event in events("video.prices_recorded")] == [
        {"version": 1, "starts_on": "2026-01-01"},
        {"version": 2, "starts_on": "2026-01-01"},
    ]
    assert answer(prices(owner, clock, 1)) == (409, "stale_version")
    assert answer(owner.send("post", f"{API}prices/", PRICE)) == (428, "version_required")


def test_the_selling_prices_are_an_owners_to_change_with_a_step_up(owner, clock):
    costs = sign_in(clock, "video.costs@example.test", {"video.costs": "all", "video.manage": "all"})
    assert answer(prices(costs, clock)) == (403, "owner_required")
    assert refusals("video.prices_recorded") == [{"refusal": "owner_required"}]
    rates(owner, clock)
    response = owner.send("post", f"{API}prices/", {**PRICE, "version": 0})
    assert (*answer(response), response.json()["purpose"]) == (403, "step_up_required", RATES)
    assert rows(VideoPrice) == 0


@pytest.mark.parametrize(
    "change",
    [{"gpu_hour_micro": None}, {"gpu_hour_micro": 1.0}, {"account_minimum_month_micro": 1}, {"reason": "friend"}],
)
def test_a_price_list_is_whole_or_refused(owner, change):
    response = owner.send("post", f"{API}prices/", {**PRICE, **change, "version": 0})
    assert response.status_code == 400 and list(response.json()["fields"]) == list(change)


def test_a_price_list_needs_a_cost_list_on_its_first_day(owner, clock):
    assert answer(prices(owner, clock)) == (409, "no_cost_list")
    rates(owner, clock, starts_on="2026-02-01")
    assert answer(prices(owner, clock, starts_on="2026-01-31")) == (409, "no_cost_list")
    assert prices(owner, clock, starts_on="2026-02-01").status_code == 201
    for wrong in ("1999-12-31", day(367)):
        assert answer(prices(owner, clock, 1, starts_on=wrong)) == (400, "invalid_starts_on")


@pytest.mark.parametrize("item", PRICED_ITEMS)
def test_a_price_at_or_below_the_cost_needs_a_reason_and_one_above_refuses_it(owner, clock, item):
    rates(owner, clock)
    for low in (RATE[item], RATE[item] - 1, 0):
        for change in ({}, {"reason": None}, {"note": NOTE}):
            assert answer(prices(owner, clock, **{item: low}, **change)) == (400, "reason_required")
        for named in ({}, {"no_margin_items": None}, {"no_margin_items": [other_than(item)]}):
            unnamed = prices(owner, clock, **{item: low}, reason="other", **named)
            assert answer(unnamed) == (400, "no_margin_items_missing") and item in unnamed.json()["message"]
        more = prices(owner, clock, **{item: low}, reason="other", no_margin_items=[item, other_than(item)])
        assert answer(more) == (400, "no_margin_items_unused")
    for change in ({"reason": "other"}, {"note": NOTE}):
        assert answer(prices(owner, clock, **{item: RATE[item] + 1}, **change)) == (400, "reason_not_used")
    unused = prices(owner, clock, **{item: RATE[item] + 1}, no_margin_items=[item])
    assert answer(unused) == (400, "no_margin_items_unused")
    assert prices(owner, clock, **{item: RATE[item] + 1}).status_code == 201
    kept = prices(owner, clock, 1, **{item: RATE[item]}, reason="agreement", note=NOTE, no_margin_items=[item])
    assert kept.status_code == 201
    body = kept.json()
    assert body["current"]["no_margin_items"] == [item] and body["history"][1]["no_margin_items"] == []
    assert (body["current"]["reason"], body["current"]["note"]) == ("agreement", NOTE)
    assert body["at_or_below_cost"] == [item]
    assert events("video.prices_recorded")[-1].details == {
        "version": 2,
        "starts_on": "2026-01-01",
        "reason": "agreement",
        "no_margin_items": [item],
    }


def test_a_price_is_judged_on_every_day_it_counts(owner, clock):
    """Against a later cost list too, up to the next price list; a corrected cost list replaces the one it corrects."""
    rates(owner, clock)
    rates(owner, clock, 1, gpu_hour_micro=9_000, starts_on="2026-06-01")
    assert answer(prices(owner, clock)) == (400, "reason_required")
    assert prices(owner, clock, starts_on="2026-06-01", gpu_hour_micro=9_001).status_code == 201
    assert prices(owner, clock, 1).status_code == 201  # it now ends where the other begins
    rates(owner, clock, 2, gpu_hour_micro=7_000, starts_on="2026-06-01")
    assert prices(owner, clock, 2, starts_on="2026-06-01", gpu_hour_micro=7_001).status_code == 201


def test_a_risen_cost_is_taken_and_shown_and_stops_new_plans_on_the_list(owner, manager, clock):
    rates(owner, clock)
    prices(owner, clock)
    assert plan(manager, clock, make_client(), mode="price_list").status_code == 201
    assert rates(owner, clock, 1, gpu_hour_micro=5_000, starts_on=day(0)).status_code == 201
    assert owner.get(f"{API}prices/").json()["at_or_below_cost"] == ["gpu_hour_micro"]
    client = make_client()
    refused = plan(manager, clock, client, mode="price_list", starts_on=day(0))
    assert answer(refused) == (409, "price_list_too_low")
    assert prices(owner, clock, 1, starts_on=day(0), gpu_hour_micro=5_001).status_code == 201
    assert plan(manager, clock, client, mode="price_list", starts_on=day(0)).status_code == 201


def test_an_owner_may_keep_a_list_without_margin_and_plans_go_on_it(owner, manager, clock):
    rates(owner, clock)
    prices(owner, clock, gpu_hour_micro=0, reason="other", no_margin_items=["gpu_hour_micro"])
    assert plan(manager, clock, make_client(), mode="price_list").status_code == 201


def test_the_reason_of_one_item_does_not_excuse_another_whose_cost_rises(owner, manager, clock):
    rates(owner, clock)
    prices(owner, clock, gpu_hour_micro=0, reason="other", no_margin_items=["gpu_hour_micro"])
    rates(owner, clock, 1, storage_gb_month_micro=9_000, starts_on=day(0))
    assert owner.get(f"{API}prices/").json()["at_or_below_cost"] == ["storage_gb_month_micro", "gpu_hour_micro"]
    refused = plan(manager, clock, make_client(), mode="price_list", starts_on=day(0))
    assert answer(refused) == (409, "price_list_too_low")


@pytest.mark.parametrize("rise", [-1, 0, 1])
def test_a_plan_is_judged_on_every_day_it_is_on_the_price_list(owner, manager, clock, rise):
    """A plan dated before the cost rose, or before a rise already recorded for later, meets that rise too."""
    rates(owner, clock)
    prices(owner, clock)
    rates(owner, clock, 1, gpu_hour_micro=5_000, starts_on=day(rise))
    client = make_client()
    for starts_on in ("2026-01-01", day(-2), day(0)):
        assert answer(plan(manager, clock, client, mode="price_list", starts_on=starts_on)) == (
            409,
            "price_list_too_low",
        )
    # a price list that covers it from that day on is enough
    assert prices(owner, clock, 1, starts_on=day(rise), gpu_hour_micro=5_001).status_code == 201
    assert plan(manager, clock, client, mode="price_list").status_code == 201


def test_a_plan_is_not_judged_from_the_clients_next_plan_on(owner, manager, clock):
    rates(owner, clock)
    prices(owner, clock)
    client = make_client()
    assert plan(manager, clock, client, **{**MARKUP, "starts_on": day(1)}).status_code == 201
    rates(owner, clock, 1, gpu_hour_micro=5_000, starts_on=day(1))
    assert plan(manager, clock, client, 1, mode="price_list").status_code == 201


# --- the default plan -----------------------------------------------------------------------------------------------


def test_a_plan_without_a_mode_is_on_the_price_list(owner, manager, clock):
    rates(owner, clock)
    prices(owner, clock)
    client = make_client()
    before = manager.get(path(client)).json()
    assert (before["default_mode"], before["plan"]) == ("price_list", None)  # a default is not a plan
    manager.step_up(clock, CLIENT)
    response = manager.send("post", path(client, "plan/"), {**LISTED, "version": 0})
    assert response.status_code == 201, response.content
    row = response.json()["plan"]
    assert (row["mode"], row["reason"], row["note"]) == ("price_list", None, None)
    assert {row[name] for name in without(PACKAGE, *LISTED, "mode")} == {row["markup_bp"]} == {None}
    assert events("video.plan_recorded")[-1].details == {
        "version": 1,
        "mode": "price_list",
        "drm_tier": "basic",
        "gpu_allowed": False,
        "starts_on": "2026-01-01",
    }


def test_the_default_plan_needs_a_price_list_on_its_first_day(owner, manager, clock):
    client = make_client()
    assert answer(plan(manager, clock, client, mode="price_list")) == (409, "no_price_list")
    rates(owner, clock)
    prices(owner, clock, starts_on="2026-02-01")
    assert answer(plan(manager, clock, client, mode="price_list", starts_on="2026-01-31")) == (409, "no_price_list")
    assert plan(manager, clock, client, mode="price_list", starts_on="2026-02-01").status_code == 201
    assert rows(VideoPlan) == 1


# --- a plan with no margin ------------------------------------------------------------------------------------------


# 11 GB kept at 1,111 and 13 GB viewed at 2,222 (basic) or 3,333 (enterprise)
AT_COST = {"basic": 41_107, "enterprise": 55_550}


@pytest.mark.parametrize("tier", ["basic", "enterprise"])
def test_a_package_is_judged_by_what_its_limits_cost(owner, manager, clock, tier):
    values = {**PACKAGE, "drm_tier": tier}
    client = make_client()
    # nobody can tell without a cost list, not even with a reason; 0 is always below the cost
    for more in ({}, {"reason": "other"}):
        assert answer(plan(owner, clock, client, **values, **more)) == (409, "no_cost_list")
    rates(owner, clock)
    above = {**values, "package_price_micro": AT_COST[tier] + 1}
    assert plan(manager, clock, make_client(), **above).status_code == 201
    # the answer tells on which side of the cost a price is: never without a step-up, and never unrecorded
    guess = manager.send("post", path(client, "plan/"), {**values, "package_price_micro": 1, "version": 0})
    assert answer(guess) == (403, "step_up_required")
    for price in (AT_COST[tier], 1):
        low = {**values, "package_price_micro": price}
        assert answer(plan(manager, clock, client, **low)) == (403, "owner_required")
        assert answer(plan(owner, clock, client, **low)) == (400, "reason_required")
    kept = plan(owner, clock, client, **low, reason="agreement")
    assert (kept.status_code, kept.json()["plan"]["reason"]) == (201, "agreement")
    assert refusals("video.plan_recorded").count({"refusal": "owner_required"}) == 2


def test_a_package_is_judged_on_every_day_it_counts(owner, clock):
    rates(owner, clock)
    rates(owner, clock, 1, storage_gb_month_micro=1_000_000, starts_on="2026-06-01")
    client = make_client()
    assert answer(plan(owner, clock, client, **PACKAGE)) == (400, "reason_required")
    assert plan(owner, clock, client, mode="price_list", starts_on="2026-06-01").status_code == 409  # no price list
    assert plan(owner, clock, client, **{**MARKUP, "starts_on": "2026-06-01"}).status_code == 201
    assert plan(owner, clock, client, 1, **PACKAGE).status_code == 201  # it ends where the other plan begins


@pytest.mark.parametrize("values", [PASS, FREE])
def test_no_margin_is_an_owners_choice_with_a_reason(owner, manager, viewer, clock, values):
    client = make_client()
    for sent in (values, without(values, "reason")):  # who asks is judged before the reason
        assert answer(plan(manager, clock, client, **sent)) == (403, "owner_required")
    assert refusals("video.plan_recorded") == [{"refusal": "owner_required"}] * 2
    for change in ({}, {"reason": None}, {"note": NOTE}):
        assert answer(plan(owner, clock, client, **without(values, "reason"), **change)) == (400, "reason_required")
    assert rows(VideoPlan) == 0

    kept = plan(owner, clock, client, **values, note=f" {NOTE} ")
    assert kept.status_code == 201
    row = kept.json()["plan"]
    assert (row["reason"], row["note"]) == (values["reason"], NOTE)
    assert manager.get(path(client)).json()["plan"] == row
    hidden = viewer.get(path(client)).json()["plan"]  # a reason would tell that the package costs 0
    assert (hidden["reason"], hidden["note"], hidden["package_price_micro"]) == (None, None, None)
    assert events("video.plan_recorded")[-1].details == {
        "version": 1,
        "mode": values["mode"],
        "drm_tier": "basic",
        "gpu_allowed": False,
        "starts_on": "2026-01-01",
        "reason": values["reason"],
    }


@pytest.mark.parametrize("values", [{**LISTED, "mode": "price_list"}, MARKUP, PACKAGE])
def test_a_plan_with_a_margin_refuses_a_reason(owner, clock, values):
    rates(owner, clock)
    prices(owner, clock)
    client = make_client()
    for change in ({"reason": "other"}, {"note": NOTE}):
        assert answer(plan(owner, clock, client, **values, **change)) == (400, "reason_not_used")
    assert plan(owner, clock, client, **values, reason=None, note="").status_code == 201


# --- a race ---------------------------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_price_lists_made_on_one_version_only_one_is_kept(owner, clock, monkeypatch):
    rates(owner, clock)
    monkeypatch.setattr(services.accounts, "require_step_up", lambda *args: None)
    values = {**PRICE, "starts_on": timezone.localdate()}
    barrier, results = threading.Barrier(2, timeout=10), []

    def record(user):
        try:
            request = as_request(user)
            barrier.wait()
            services.set_prices(user, values=values, version=0, request=request)
            results.append("kept")
        except StaleVersion:
            results.append("stale")
        finally:
            connection.close()

    second = sign_in(clock, "video.second@example.test", owner=True)  # another person: only the lists' lock is shared
    threads = [threading.Thread(target=record, args=(actor.user,)) for actor in (owner, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(results) == ["kept", "stale"] and rows(VideoPrice) == 1
