"""The Clients tab of the management screen: overview, plans, packs and the new fields of the requests."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.db import DatabaseError
from django.utils import timezone

from aireviewer import clients_tab
from aireviewer.models import AiPlan
from audit.models import AuditEvent
from tests.aireviewer.conftest import API, client_path, link, make_client, sign_in

pytestmark = pytest.mark.django_db

TENANT = "aireviewer.tenant"


def money(amount: int) -> dict:
    return {"amount_micro": amount, "currency": "USD", "exponent": 6}


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def plan_count() -> int:
    return AiPlan.objects.count()  # guard: unscoped-ok: test


@pytest.fixture(autouse=True)
def service_day(monkeypatch):
    monkeypatch.setattr(clients_tab, "service_today", lambda: date(2026, 3, 2))


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "speaking.manager@example.test", {"aireviewer.view": "all", "aireviewer.manage": "all"})


@pytest.fixture
def linked(fake, operator, clock):
    """A client set up on the service, and its tenant there."""
    client = make_client()
    link(operator, clock, client)
    fake.calls.clear()
    return client, next(t for t in fake.tenants.values() if t["slug"] == client.slug)


def set_plan(actor, clock, client, **body):
    actor.step_up(clock, TENANT)
    values = {"kind": "standard", "starts_on": timezone.localdate().isoformat(), **body}
    return actor.send("post", client_path(client, "plan/"), values)


# --- the service's months -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "day", "start", "renews"),
    [
        ((2026, 3, 2), 1, (2026, 3, 1), (2026, 4, 1)),
        ((2026, 3, 2), 14, (2026, 2, 14), (2026, 3, 14)),
        ((2026, 3, 14), 14, (2026, 3, 14), (2026, 4, 14)),
        ((2026, 3, 2), 29, (2026, 2, 28), (2026, 3, 29)),
        ((2026, 3, 2), 31, (2026, 2, 28), (2026, 3, 31)),
        ((2028, 3, 2), 30, (2028, 2, 29), (2028, 3, 30)),
        ((2026, 2, 27), 31, (2026, 1, 31), (2026, 2, 28)),
        ((2026, 4, 30), 31, (2026, 4, 30), (2026, 5, 31)),
        ((2026, 1, 5), 20, (2025, 12, 20), (2026, 1, 20)),
        ((2025, 12, 31), 31, (2025, 12, 31), (2026, 1, 31)),
    ],
)
def test_a_cycle_starts_and_renews_as_the_service_counts_it(today, day, start, renews):
    found = clients_tab.cycle_start(date(*today), day)
    assert (found, clients_tab.renews_on(found, day)) == (date(*start), date(*renews))


# --- overview -------------------------------------------------------------------------------------------------------


def test_the_overview_is_three_calls_however_many_clients(fake, operator, clock):
    rows = {}
    for day in (1, 14, 31):
        client = make_client()
        link(operator, clock, client)
        rows[day] = (client, next(t for t in fake.tenants.values() if t["slug"] == client.slug))
        rows[day][1]["cycle_day"] = day  # 31: set on the service before the panel kept to 28
    fake.add_tenant("nobody-here")
    fake.add_usage(rows[1][1], billed_ms=900_000, extra_ms=2_000_000, grant_ms=1_000_000, pool_ms=1)
    fake.add_usage(rows[14][1], cycle_start="2026-02-28", billed_ms=5)  # not a cycle of this client: ignored
    fake.add_request(rows[1][1])
    fake.add_request(rows[1][1], status="approved")
    fake.calls.clear()

    body = operator.get(f"{API}overview/").json()
    assert [call[1] for call in fake.calls] == ["/admin/tenants", "/admin/reports/usage", "/admin/extra-requests"]
    assert fake.queries[-1] == ("usage", {"from": "2026-02-14", "to": "2026-03-01"})
    lines = {row["client"]["id"]: row for row in body["clients"]}
    assert lines[str(rows[1][0].pk)] == {
        "client": {"id": str(rows[1][0].pk), "name": rows[1][0].name, "slug": rows[1][0].slug},
        "plan": {"kind": None, "price": None, "pool_ms": 6_000_000, "is_current_standard": None},
        "status": "active",
        "prosody_enabled": None,  # this service does not know the option
        "used_ms": 900_000,
        "limit_ms": 9_000_000,  # the pool as it is now, not the one of the last charge
        "used_bp": 1000,
        "cycle_start": "2026-03-01",
        "renews_on": "2026-04-01",
        "cycle_day": 1,
        "pending_requests": 1,
    }
    idle = lines[str(rows[31][0].pk)]
    assert (idle["used_ms"], idle["limit_ms"], idle["used_bp"]) == (0, 6_000_000, 0)
    assert (idle["cycle_start"], idle["renews_on"]) == ("2026-02-28", "2026-03-31")
    assert lines[str(rows[14][0].pk)]["used_ms"] == 0
    assert body["totals"] == {
        "active_clients": 3,
        "used_ms": 900_000,
        "pool_ms": 18_000_000,
        "pending_requests": 1,
    }
    assert (body["enabled"], body["may_see_costs"], body["unlinked_tenants"]) == (True, True, 1)


def test_without_the_usage_report_the_clients_show_with_unknown_usage(fake, operator, linked):
    fake.fail[("GET", "/admin/reports/usage")] = OSError("down")
    body = operator.get(f"{API}overview/").json()
    row = body["clients"][0]
    assert (row["used_ms"], row["limit_ms"], row["used_bp"]) == (None, None, None)
    assert (row["plan"]["pool_ms"], row["renews_on"], row["pending_requests"]) == (6_000_000, "2026-04-01", 0)
    assert body["totals"]["used_ms"] is None and body["totals"]["pool_ms"] == 6_000_000


def test_without_the_requests_their_count_is_unknown(fake, operator, linked):
    fake.fail[("GET", "/admin/extra-requests")] = OSError("down")
    body = operator.get(f"{API}overview/").json()
    assert body["clients"][0]["pending_requests"] is None and body["totals"]["pending_requests"] is None
    assert body["clients"][0]["used_ms"] == 0


def test_a_tenant_the_service_no_longer_has_is_unknown_not_zero(fake, operator, linked):
    fake.tenants.clear()
    row = operator.get(f"{API}overview/").json()["clients"][0]
    unknown = ("status", "used_ms", "limit_ms", "used_bp", "cycle_start", "renews_on")
    assert [row[name] for name in unknown] == [None] * 6 and row["plan"]["pool_ms"] is None


def test_off_answers_empty_everywhere(operator, monkeypatch):
    monkeypatch.setenv("AI_REVIEWER_BASE_URL", "")
    client = make_client()
    body = operator.get(f"{API}overview/").json()
    assert (body["enabled"], body["clients"], body["totals"]["used_ms"]) == (False, [], None)
    off = {"enabled": False, "current": None, "history": []}
    assert operator.get(client_path(client, "plan/")).json() == off
    packs = operator.get(client_path(client, "packs/")).json()
    assert (packs["enabled"], packs["version"], packs["results"]) == (False, None, [])


# --- plans ----------------------------------------------------------------------------------------------------------


def test_a_plan_is_recorded_and_its_minutes_are_set(fake, operator, clock, linked):
    client, tenant = linked
    today = timezone.localdate().isoformat()
    refused = operator.send("post", client_path(client, "plan/"), {"kind": "standard", "starts_on": today})
    assert refused.json()["code"] == "step_up_required" and fake.writes() == [] and plan_count() == 0

    first = set_plan(operator, clock, client, price_micro=1_000_000, minutes=5)  # ignored for the standard plan
    assert first.status_code == 201, first.content
    current = first.json()["current"]
    assert (current["kind"], current["price"], current["pool_ms"]) == ("standard", money(400_000_000), 1_200_000_000)
    sent = {"pool_minutes": 20_000, "changed_by": str(operator.user.pk)}
    assert fake.writes() == [("PATCH", f"/admin/tenants/{tenant['id']}", sent)]

    second = set_plan(operator, clock, client, kind="custom", price_micro=150_000_000, minutes=5_000).json()
    assert second["current"]["price"] == money(150_000_000) and second["current"]["starts_on"] == today
    assert [row["kind"] for row in second["history"]] == ["custom", "standard"]
    assert operator.get(client_path(client, "plan/")).json() == second
    row = operator.get(f"{API}overview/").json()["clients"][0]
    assert row["plan"] == {
        "kind": "custom",
        "price": money(150_000_000),
        "pool_ms": 300_000_000,
        "is_current_standard": None,
    }
    # guard: unscoped-ok: test
    assert list(AiPlan.objects.order_by("version").values_list("version", flat=True)) == [1, 2]

    log = [event for event in events("aireviewer.plan_recorded") if event.outcome == "success"]
    assert [event.details["phase"] for event in log] == ["started", "done"] * 2
    assert "150000000" not in str(log[-1].details) and log[-1].details["minutes_set"] is True


def test_the_renewal_day_changes_with_the_plan_in_one_call(fake, operator, clock, linked):
    client, tenant = linked
    assert set_plan(operator, clock, client, cycle_day=14).status_code == 201
    sent = {"pool_minutes": 20_000, "cycle_day": 14, "changed_by": str(operator.user.pk)}
    assert fake.writes() == [("PATCH", f"/admin/tenants/{tenant['id']}", sent)]
    assert operator.get(f"{API}overview/").json()["clients"][0]["cycle_day"] == 14
    assert events("aireviewer.plan_recorded")[-1].details["cycle_day"] == 14
    fake.calls.clear()
    for day in (0, 29):
        assert set_plan(operator, clock, client, cycle_day=day).status_code == 400
    assert fake.writes() == [] and plan_count() == 1


def test_another_renewal_day_than_asked_is_not_taken_as_done(fake, operator, clock, linked, monkeypatch):
    client, tenant = linked
    original = fake.route

    def ignores_the_day(method, p, query, body):
        return original(method, p, query, {k: v for k, v in body.items() if k != "cycle_day"} if body else body)

    monkeypatch.setattr(fake, "route", ignores_the_day)
    assert tenant["cycle_day"] != 14
    assert set_plan(operator, clock, client, cycle_day=14).json()["code"] == "outcome_unknown" and plan_count() == 0


def test_a_correction_of_an_earlier_month_leaves_todays_minutes(fake, operator, clock, linked):
    client, tenant = linked
    assert set_plan(operator, clock, client).status_code == 201
    fake.calls.clear()
    earlier = (timezone.localdate() - timedelta(days=40)).isoformat()
    body = set_plan(operator, clock, client, kind="custom", price_micro=0, minutes=10, starts_on=earlier).json()
    assert body["current"]["kind"] == "standard" and len(body["history"]) == 2
    assert fake.writes() == [] and tenant["pool_ms"] == 1_200_000_000
    assert events("aireviewer.plan_recorded")[-1].details["minutes_set"] is False


@pytest.mark.parametrize(
    ("answer", "status", "expected"),
    [
        (TimeoutError("lost"), 502, "outcome_unknown"),
        ((200, b"{}"), 502, "outcome_unknown"),
        ((422, b"{}"), 400, "remote_rejected"),
    ],
)
def test_no_plan_is_recorded_unless_the_service_said_yes(fake, operator, clock, linked, answer, status, expected):
    client, tenant = linked
    fake.fail[("PATCH", f"/admin/tenants/{tenant['id']}")] = answer
    response = set_plan(operator, clock, client)
    assert (response.status_code, response.json()["code"]) == (status, expected)
    assert plan_count() == 0 and len(fake.writes()) == 1
    last = events("aireviewer.plan_recorded")[-1]
    assert (last.outcome, last.details["phase"], last.details["refusal"]) == ("refused", "failed", expected)


def test_an_answer_with_other_minutes_is_not_taken_as_done(fake, operator, clock, linked, monkeypatch):
    client, tenant = linked
    original = fake.route

    def ignores_the_change(method, p, query, body):
        return (200, tenant) if method == "PATCH" else original(method, p, query, body)

    monkeypatch.setattr(fake, "route", ignores_the_change)
    assert set_plan(operator, clock, client).json()["code"] == "outcome_unknown" and plan_count() == 0


def test_minutes_set_but_plan_not_stored_says_so(fake, operator, clock, linked, monkeypatch):
    client, tenant = linked

    def broken(self, *args, **kwargs):
        raise DatabaseError("no")

    monkeypatch.setattr(AiPlan, "save", broken)
    response = set_plan(operator, clock, client)
    assert (response.status_code, response.json()["code"]) == (502, "plan_not_recorded")
    assert tenant["pool_ms"] == 1_200_000_000 and plan_count() == 0
    assert events("aireviewer.plan_recorded")[-1].details["refusal"] == "plan_not_recorded"


def test_plans_that_are_refused(fake, operator, clock, linked):
    client, _ = linked
    path = client_path(client, "plan/")
    today = timezone.localdate()
    later = {"kind": "standard", "starts_on": (today + timedelta(days=1)).isoformat()}
    assert (operator.send("post", path, later).status_code, operator.send("post", path, later).json()["code"]) == (
        400,
        "plan_starts_later",
    )
    day = today.isoformat()
    for body in (
        {"kind": "custom", "starts_on": day},
        {"kind": "custom", "starts_on": day, "price_micro": 10_000, "minutes": 1.5},
        {"kind": "custom", "starts_on": day, "price_micro": 10_001, "minutes": 1},
        {"kind": "gift", "starts_on": day},
        {"kind": "standard", "starts_on": day, "note": "x"},
    ):
        assert operator.send("post", path, body).status_code == 400, body
    archived = make_client(status="archived")
    answer = operator.send("post", client_path(archived, "plan/"), {"kind": "standard", "starts_on": day})
    assert answer.json()["code"] == "client_archived"
    unlinked = operator.send("post", client_path(make_client(), "plan/"), {"kind": "standard", "starts_on": day})
    assert unlinked.json()["code"] == "tenant_not_linked"
    assert fake.writes() == [] and plan_count() == 0


# --- who sees a price -----------------------------------------------------------------------------------------------


def test_prices_are_for_costs_or_for_who_edits_them(fake, operator, manager, viewer, clock, linked):
    client, tenant = linked
    assert set_plan(manager, clock, client).json()["current"]["price"] == money(400_000_000)
    fake.packs[tenant["id"]] = {
        "version": 4,
        "currency": "USD",
        "packs": [{"id": "p1", "minutes": 1000, "price_minor": 3000}],
    }
    fake.add_request(tenant, pack_id="p1", price_minor=3000, currency="USD")
    readers = [
        (operator, True, True),
        (manager, False, True),
        (sign_in(clock, "costs@example.test", {"aireviewer.view": "all", "aireviewer.costs": "all"}), True, True),
        (viewer, False, False),
    ]
    for actor, costs, prices in readers:
        overview = actor.get(f"{API}overview/").json()
        packs = actor.get(client_path(client, "packs/")).json()
        asked = actor.get(f"{API}extra-requests/?status=pending").json()["results"][0]
        assert overview["may_see_costs"] is costs
        assert overview["clients"][0]["plan"]["price"] == (money(400_000_000) if prices else None)
        assert packs["results"] == [
            {"id": "p1", "duration_ms": 60_000_000, "price": money(30_000_000) if prices else None}
        ]
        assert packs["default"] == {"duration_ms": 60_000_000, "price": money(30_000_000) if prices else None}
        assert (asked["pack_id"], asked["price"]) == ("p1", money(30_000_000) if prices else None)
        assert actor.get(client_path(client, "plan/")).status_code == (200 if prices else 403)


def test_a_viewer_changes_neither_plan_nor_packs(fake, viewer, linked):
    client, _ = linked
    for method, tail in (("post", "plan/"), ("put", "packs/")):
        answer = viewer.send(method, client_path(client, tail), {})
        assert (answer.status_code, answer.json()["code"]) == (403, "permission_denied")
    assert fake.writes() == []


# --- packs ----------------------------------------------------------------------------------------------------------


def test_the_list_of_packs_is_replaced_at_its_version(fake, operator, clock, linked):
    client, _ = linked
    path = client_path(client, "packs/")
    assert (operator.get(path).json()["version"], operator.get(path).json()["results"]) == (0, [])
    body = {"version": 0, "packs": [{"minutes": 1000, "price_micro": 30_000_000}]}
    assert operator.send("put", path, body).json()["code"] == "step_up_required" and fake.writes() == []
    operator.step_up(clock, TENANT)
    stored = operator.send("put", path, body)
    assert stored.status_code == 200, stored.content
    (first,) = stored.json()["results"]
    assert (stored.json()["version"], first["price"]) == (1, money(30_000_000))

    operator.step_up(clock, TENANT)
    kept = {"id": first["id"], "minutes": 1000, "price_micro": 25_500_000}
    added = {"minutes": 5000, "price_micro": 150_000_000}
    changed = operator.send("put", path, {"version": 1, "packs": [kept, added]}).json()
    assert changed["results"][0] == {"id": first["id"], "duration_ms": 60_000_000, "price": money(25_500_000)}
    assert changed["results"][1]["id"] not in ("", first["id"]) and operator.get(path).json() == changed

    stale = operator.send("put", path, {"version": 1, "packs": []})
    assert (stale.status_code, stale.json()["code"]) == (409, "stale_version")
    done = [event for event in events("aireviewer.packs_replaced") if event.outcome == "success"][-1].details
    assert (done["phase"], done["from_version"], done["pack_count"]) == ("done", 1, 2)
    assert not {"25500000", "2550"} & {str(value) for value in done.values()}


def test_a_list_changed_during_the_call_is_stale_and_a_lost_answer_is_unknown(fake, operator, clock, linked):
    client, tenant = linked
    for answer, status, expected in (
        ((409, b"{}"), 409, "stale_version"),
        (TimeoutError("lost"), 502, "outcome_unknown"),
    ):
        fake.fail[("PUT", f"/admin/tenants/{tenant['id']}/packs")] = answer
        operator.step_up(clock, TENANT)
        response = operator.send("put", client_path(client, "packs/"), {"version": 0, "packs": []})
        assert (response.status_code, response.json()["code"]) == (status, expected)


@pytest.mark.parametrize(
    "packs",
    [
        [{"minutes": 1000, "price_micro": 30_000_001}],
        [{"minutes": 1000, "price_micro": 0}],
        [{"minutes": 0, "price_micro": 10_000}],
        [{"minutes": 1000}],
        [{"minutes": 1000, "price_micro": 10_000, "active": True}],
        [{"minutes": 1000, "price_micro": 10_000}] * 21,
        [{"id": "made-up", "minutes": 1000, "price_micro": 10_000}],
    ],
)
def test_packs_that_are_refused(fake, operator, linked, packs):
    client, _ = linked
    response = operator.send("put", client_path(client, "packs/"), {"version": 0, "packs": packs})
    assert response.status_code == 400 and fake.writes() == []


# --- requests -------------------------------------------------------------------------------------------------------


def test_requests_carry_the_pack_and_the_clients_use(fake, operator, linked):
    _, tenant = linked
    fake.add_request(tenant)
    fake.add_request(tenant)
    fake.add_usage(tenant, extra_ms=60_000)
    row = operator.get(f"{API}extra-requests/?status=pending").json()["results"][1]
    assert (row["pack_id"], row["price"], row["used_ms"], row["limit_ms"]) == (None, None, 90_000, 6_060_000)
    assert len(fake.calls) == 3
    fake.fail[("GET", "/admin/tenants")] = OSError("down")
    row = operator.get(f"{API}extra-requests/?status=pending").json()["results"][0]
    assert (row["duration_ms"], row["used_ms"], row["limit_ms"]) == (60_000_000, None, None)


def test_an_approval_says_what_happened_to_the_invoice(fake, operator, clock, linked):
    _, tenant = linked

    def decide(decision, **fields):
        asked = fake.add_request(tenant, **fields)
        operator.step_up(clock, "aireviewer.extra")
        response = operator.send("post", f"{API}extra-requests/{asked['id']}/{decision}/")
        assert response.status_code == 200, response.content
        return response.json()["invoice_item"]

    priced = {"pack_id": "p1", "price_minor": 3000, "currency": "USD"}
    assert decide("approve") == "no_price"
    assert decide("reject", **priced) is None
    assert decide("approve", **priced) == "waiting_contract"  # this client has no contract (test_minutes_charge.py)
