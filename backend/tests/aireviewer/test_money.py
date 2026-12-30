"""The Money tab: its arithmetic (no database), then the report and the settings through the API."""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta

import pytest
from django.utils import timezone

from aireviewer import money
from aireviewer.models import AiPlan, AiSettings, AiTenant, AiUsageMonth
from aireviewer.money import Step, accrue, divide, gpu_readiness, margin_bp, split
from audit.models import AuditEvent

from .conftest import ALL_KEYS, API, make_client, sign_in

USD = 1_000_000
MINUTE = 60_000
JAN, FEB, FEB_END = date(2026, 1, 1), date(2026, 2, 1), date(2026, 2, 28)
OFFER = {
    "standard_price_micro": 400 * USD, "standard_minutes": 20_000,
    "default_pack_price_micro": 30 * USD, "default_pack_minutes": 1_000,
}  # fmt: skip
FEBRUARY = "period=custom&from=2026-02-01&to=2026-02-28"
MONEY, SETTINGS = f"{API}money/", f"{API}settings/"


# --- arithmetic -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [(1, 2, 1), (3, 2, 2), (1, 3, 0), (2, 3, 1), (-1, 2, -1), (-1, 3, 0), (0, 5, 0)],
)
def test_a_half_rounds_away_from_zero(numerator, denominator, expected):
    result = divide(numerator, denominator)
    assert result == expected and type(result) is int


@pytest.mark.parametrize(("month", "days"), [((2026, 2), 28), ((2028, 2), 29), ((2026, 4), 30), ((2026, 12), 31)])
def test_a_finished_month_is_exactly_the_whole_fee(month, days):
    first = date(*month, 1)
    assert accrue([Step(JAN, 1, 400 * USD + 1)], first, first.replace(day=days)) == (400 * USD + 1, 0)


def test_part_of_february_is_its_days_of_28():
    assert accrue([Step(JAN, 1, 280 * USD)], FEB, date(2026, 2, 7)) == (70 * USD, 0)


def test_a_change_inside_a_month_counts_from_its_day_and_rounds_once():
    steps = [Step(JAN, 1, 400 * USD), Step(date(2026, 2, 15), 2, 680 * USD)]
    assert accrue(steps, FEB, FEB_END) == (540 * USD, 0)  # 14 days of each
    # 14/28 + 14/28 of one micro-dollar is one: two roundings would give two
    assert accrue([Step(JAN, 1, 1), Step(date(2026, 2, 15), 2, 1)], FEB, FEB_END) == (1, 0)


def test_each_month_of_a_period_rounds_on_its_own():
    # 15 of 31 days (0.48), February whole (1), 15 of 31 days (0.48): 0 + 1 + 0
    assert accrue([Step(JAN, 1, 1)], date(2026, 1, 17), date(2026, 3, 15)) == (1, 0)
    # 16 of 31 days (0.52) at each end: 1 + 1 + 1
    assert accrue([Step(JAN, 1, 1)], date(2026, 1, 16), date(2026, 3, 16)) == (3, 0)


def test_a_correction_of_the_same_day_wins_whatever_the_order():
    steps = [Step(JAN, 3, 100 * USD), Step(JAN, 1, 400 * USD)]
    assert accrue(steps, FEB, FEB_END) == (100 * USD, 0)
    assert money.in_force(steps, FEB).version == 3


def test_days_without_a_known_value_are_counted():
    assert accrue([], FEB, FEB_END) == (0, 28)
    assert accrue([Step(date(2026, 2, 15), 1, 28)], FEB, FEB_END) == (14, 14)
    assert accrue([Step(JAN, 1, 28), Step(date(2026, 2, 22), 2, None)], FEB, FEB_END) == (21, 7)
    assert accrue([Step(date(2026, 3, 1), 1, 28)], FEB, FEB_END) == (0, 28)


@pytest.mark.parametrize(
    ("total", "weights", "parts"),
    [(10, [1, 1, 1], [4, 3, 3]), (100, [2, 1], [67, 33]), (5, [0, 7], [0, 5]), (7, [0, 0], [0, 0]), (7, [], [])],
)
def test_the_parts_add_up_to_the_total(total, weights, parts):
    assert split(total, weights) == parts


def test_a_margin_needs_a_revenue():
    assert margin_bp(5, 0) is None and margin_bp(None, 5) is None and margin_bp(-5, None) is None
    assert margin_bp(-5, 10) == -5000 and margin_bp(1, 3) == 3333


def test_break_even_is_scaled_to_the_period():
    month = 14_000 * MINUTE
    assert gpu_readiness(month, month, FEB, FEB_END)["break_even_ms"] == month
    assert gpu_readiness(month, month, FEB, FEB_END)["reached"] is True
    week = gpu_readiness(3_499 * MINUTE, month, FEB, date(2026, 2, 7))
    assert (week["break_even_ms"], week["break_even_month_ms"], week["reached"]) == (3_500 * MINUTE, month, False)
    assert gpu_readiness(0, month, JAN, date(2026, 12, 31))["break_even_ms"] == 12 * month
    assert gpu_readiness(None, month, FEB, FEB_END)["reached"] is None


# --- the report -----------------------------------------------------------------------------------------------------


def _plan(user, client, dollars, starts_on=JAN, version=1):
    AiPlan.objects.create(
        client=client, version=version, kind="custom", price_micro=dollars * USD, pool_ms=MINUTE,
        starts_on=starts_on, created_by=user,
    )  # fmt: skip


def _server(user, dollars, starts_on=JAN, version=1):
    AiSettings.objects.create(
        version=version, server_month_micro=dollars * USD, break_even_ms=15_000 * MINUTE,
        starts_on=starts_on, created_by=user,
    )  # fmt: skip


def _linked(user, fake, name):
    client = make_client(name=name)
    tenant = fake.add_tenant(client.slug)
    AiTenant.objects.create(client=client, remote_id=uuid.UUID(tenant["id"]), linked_by=user)
    return client, tenant


def _bought(fake, tenant, cents, decided_at, **fields):
    fields = {"status": "approved", "price_minor": cents, "currency": "USD", "decided_at": decided_at, **fields}
    fake.add_request(tenant, **fields)


def _refuse_float(text):
    raise AssertionError(f"a float in the answer: {text}")


def _read(actor, query=FEBRUARY) -> dict:
    response = actor.get(f"{MONEY}?{query}")
    assert response.status_code == 200, response.content
    return json.loads(response.content, parse_float=_refuse_float)


def _some(row, *names):
    return tuple(row[f"{name}_micro"] for name in names)


@pytest.fixture
def example(fake, operator):
    """February 2026. Bluebird: 400 USD, 680 from the 15th, one pack of 30; Sample: 150. The server: 40."""
    bluebird, first = _linked(operator.user, fake, "Bluebird Tutors")
    sample, second = _linked(operator.user, fake, "Sample Client")
    _plan(operator.user, bluebird, 400)
    _plan(operator.user, bluebird, 680, date(2026, 2, 15), 2)
    _plan(operator.user, sample, 150)
    _server(operator.user, 40)
    _bought(fake, first, 3000, "2026-02-10T10:00:00Z")
    fake.add_cost(
        first, speech=161 * USD, anthropic=10 * USD, deepseek=4 * USD, billed_ms=9_000 * MINUTE, attempts=54_000
    )
    fake.add_cost(second, speech=10 * USD, deepseek=1 * USD, billed_ms=1_000 * MINUTE, attempts=6_000)
    return first, second


def test_a_month_that_adds_up_by_hand(fake, operator, example):
    body = _read(operator)
    names = ("plan_revenue", "packs_revenue", "revenue", "azure", "llm", "server", "cost", "profit")
    bluebird, sample = body["clients"]
    assert _some(bluebird, *names) == tuple(n * USD for n in (540, 30, 570, 161, 14, 36, 211, 359))
    assert _some(sample, *names) == tuple(n * USD for n in (150, 0, 150, 10, 1, 4, 15, 135))
    assert _some(body["totals"], *names) == tuple(n * USD for n in (690, 30, 720, 171, 15, 40, 226, 494))
    assert bluebird["llm"] == {"anthropic_micro": 10 * USD, "deepseek_micro": 4 * USD, "openai_micro": 0}
    assert (bluebird["margin_bp"], sample["margin_bp"], body["totals"]["margin_bp"]) == (6298, 9000, 6861)
    assert body["cost_per_assessment_micro"] == 3767  # 226 USD / 60,000
    assert body["seconds_per_assessment"] == 10
    assert body["gpu"] == {
        "used_ms": 10_000 * MINUTE, "break_even_ms": 15_000 * MINUTE, "break_even_month_ms": 15_000 * MINUTE,
        "reached": False,
    }  # fmt: skip
    assert (body["enabled"], body["costs_available"], body["incomplete"], body["unlinked"]) == (True, True, [], None)
    assert body["period"] == {"name": "custom", "from": "2026-02-01", "to": "2026-02-28"}
    assert (body["currency"], body["exponent"], body["totals"]["server_unassigned_micro"]) == ("USD", 6, 0)
    assert fake.queries == [("costs", {"from": "2026-02-01", "to": "2026-02-28", "tz": "Africa/Cairo"})]
    assert len(fake.calls) == 2


def test_a_request_counts_on_its_cairo_day_and_without_a_price_adds_nothing(fake, operator, example):
    tenant, _ = example
    _bought(fake, tenant, 100, "2026-01-31T22:30:00Z")  # 1 February, 00:30 in Cairo
    _bought(fake, tenant, 100_000, "2026-02-28T22:30:00Z")  # 1 March in Cairo
    _bought(fake, tenant, None, "2026-02-11T10:00:00Z", currency=None)
    _bought(fake, tenant, 100_000, "2026-02-11T10:00:00Z", status="rejected")
    assert _read(operator)["totals"]["packs_revenue_micro"] == 31 * USD
    _bought(fake, tenant, 100, None)
    assert _read(operator)["incomplete"] == ["undated_request"]


def test_a_client_without_a_plan_is_unknown_and_the_total_says_so(fake, operator, example):
    _client, tenant = _linked(operator.user, fake, "Third Client")
    _bought(fake, tenant, 500, "2026-02-10T10:00:00Z")
    body = _read(operator)
    row = body["clients"][-1]
    assert _some(row, "plan_revenue", "packs_revenue", "revenue", "profit") == (None, 5 * USD, None, None)
    assert row["margin_bp"] is None and row["cost_micro"] == 0
    assert _some(body["totals"], "plan_revenue", "packs_revenue", "revenue") == (690 * USD, 35 * USD, 725 * USD)
    totals = body["totals"]
    assert (totals["cost_micro"], totals["profit_micro"], totals["margin_bp"]) == (226 * USD, None, None)
    assert body["clients"][0]["profit_micro"] == 359 * USD  # the others keep theirs
    assert body["incomplete"] == ["no_plan"]


def test_an_older_service_gives_revenue_and_no_cost(fake, operator, example):
    fake.cost_rows = None
    body = _read(operator)
    assert body["costs_available"] is False and body["incomplete"] == ["costs_unavailable"]
    for row in (*body["clients"], body["totals"]):
        assert row["revenue_micro"] is not None
        assert set(_some(row, "azure", "llm", "provider", "unsplit", "server", "cost", "profit")) == {None}
        assert (row["margin_bp"], row["used_ms"], row["assessments"]) == (None, None, None)
        assert set(row["llm"].values()) == {None}
    assert body["gpu"]["reached"] is None and body["cost_per_assessment_micro"] is None


@pytest.mark.parametrize(
    ("path", "answer", "expected"),
    [
        ("/admin/reports/costs", (500, b"{}"), "ai_reviewer_bad_response"),
        ("/admin/reports/costs", OSError(), "ai_reviewer_network"),
        ("/admin/extra-requests", (401, b"{}"), "ai_reviewer_unauthorized"),
    ],
)
def test_any_other_failure_is_an_error(fake, operator, example, path, answer, expected):
    fake.fail[("GET", path)] = answer
    response = operator.get(f"{MONEY}?{FEBRUARY}")
    assert (response.status_code, response.json()["code"]) == (502, expected)


def test_a_cost_without_its_parts_keeps_the_total_and_hides_the_split(fake, operator, example):
    fake.cost_rows[1].update(unsplit_micro_usd=2 * USD, cost_micro_usd=13 * USD)
    body = _read(operator)
    row = body["clients"][1]
    assert _some(row, "azure", "llm", "unsplit", "provider", "cost", "profit") == (
        None, None, 2 * USD, 13 * USD, 17 * USD, 133 * USD,
    )  # fmt: skip
    assert set(row["llm"].values()) == {None} and row["margin_bp"] == 8867
    assert _some(body["totals"], "azure", "llm", "unsplit", "cost") == (161 * USD, 14 * USD, 2 * USD, 228 * USD)
    assert body["incomplete"] == ["provider_split_unknown"]


def test_a_template_cost_is_in_the_llm_figure(fake, operator, example):
    fake.cost_rows[1]["feedback"].append({"provider": "template", "micro_usd": 7})
    fake.cost_rows[1]["cost_micro_usd"] += 7
    row = _read(operator)["clients"][1]
    assert row["llm_micro"] == USD + 7 and row["azure_micro"] + row["llm_micro"] == row["provider_micro"]


def test_a_server_cost_unknown_for_a_day_is_unknown(fake, operator, example):
    AiSettings.objects.create(
        version=2, server_month_micro=None, break_even_ms=MINUTE, starts_on=FEB_END, created_by=operator.user
    )
    body = _read(operator)
    for row in (*body["clients"], body["totals"]):
        assert _some(row, "server", "cost", "profit") == (None, None, None) and row["azure_micro"] is not None
    assert body["incomplete"] == ["server_cost_unknown"] and body["cost_per_assessment_micro"] is None


def test_with_no_minute_used_the_server_cost_is_nobodys(fake, operator, example):
    fake.cost_rows = []
    body = _read(operator)
    assert [row["server_micro"] for row in body["clients"]] == [0, 0]
    assert _some(body["totals"], "server", "server_unassigned", "cost", "profit") == tuple(
        n * USD for n in (40, 40, 40, 680)
    )
    assert body["cost_per_assessment_micro"] is None and body["seconds_per_assessment"] is None


def test_an_average_leaves_out_the_teachers_recordings(fake, operator, example):
    assert _read(operator)["teacher_recordings"] == {"count": 0, "used_ms": 0, "cost_micro": 0}  # an older service
    taught = {"count": 7, "billed_ms": 2_000 * MINUTE, "cost_micro_usd": 20 * USD}
    fake.cost_rows[0].update(references=taught, attempts=42_000)
    body = _read(operator)
    # still in the totals
    assert _some(body["totals"], "provider", "server", "cost") == (186 * USD, 40 * USD, 226 * USD)
    assert body["totals"]["used_ms"] == 10_000 * MINUTE
    # a fifth of the minutes: 20 USD of their own and 8 of the server
    assert body["teacher_recordings"] == {"count": 7, "used_ms": 2_000 * MINUTE, "cost_micro": 28 * USD}
    assert body["cost_per_assessment_micro"] == 4125  # 198 USD / 48,000
    assert body["seconds_per_assessment"] == 10


def test_recordings_with_no_assessment_have_a_cost_and_no_average(fake, operator, example):
    fake.cost_rows = []
    taught = {"count": 1, "billed_ms": MINUTE, "cost_micro_usd": USD}
    fake.add_cost(example[0], speech=USD, billed_ms=MINUTE, attempts=0, references=taught)
    body = _read(operator)
    assert body["teacher_recordings"]["cost_micro"] == body["totals"]["cost_micro"] == 41 * USD
    assert body["cost_per_assessment_micro"] is None and body["seconds_per_assessment"] is None


@pytest.mark.parametrize(
    "references",
    [
        None,
        {},
        {"count": 1, "billed_ms": -1, "cost_micro_usd": 0},
        {"count": 1, "billed_ms": 9_001 * MINUTE, "cost_micro_usd": 0},
        {"count": 1, "billed_ms": 0, "cost_micro_usd": 176 * USD},
    ],
)
def test_recordings_that_cannot_be_right_are_refused_not_averaged(fake, operator, example, references):
    fake.cost_rows[0]["references"] = references
    answer = operator.get(f"{MONEY}?{FEBRUARY}")
    assert (answer.status_code, answer.json()["code"]) == (502, "ai_reviewer_bad_response")


def test_usage_of_a_tenant_linked_to_nobody_is_in_the_total(fake, operator, example):
    fake.add_cost(fake.add_tenant("stray"), speech=5 * USD, billed_ms=10_000 * MINUTE, attempts=1)
    body = _read(operator)
    assert len(body["clients"]) == 2 and body["incomplete"] == ["unlinked_usage"]
    assert _some(body["unlinked"], "azure", "server", "cost", "revenue") == (5 * USD, 20 * USD, 25 * USD, None)
    assert _some(body["totals"], "azure", "server", "cost", "profit") == (176 * USD, 40 * USD, 231 * USD, 489 * USD)
    assert body["totals"]["margin_bp"] == 6792  # a cost without a payer: the total stays known


def test_lifetime_starts_with_the_earliest_record_and_asks_the_service_twice(fake, operator, example):
    tenant, _ = example
    body = _read(operator, "period=lifetime")
    assert body["period"]["from"] == "2026-01-01" and len(fake.calls) == 2
    assert "from" not in fake.queries[-1][1]
    _bought(fake, tenant, 100, "2025-12-20T10:00:00Z")
    assert _read(operator, "period=lifetime")["period"]["from"] == "2025-12-20"
    client = AiTenant.objects.get(remote_id=tenant["id"]).client  # guard: unscoped-ok: test
    AiUsageMonth.objects.create(
        client=client, period_start=date(2025, 11, 5), attempts=1, billed_ms=1, cost_micro_usd=1, storage_bytes=0,
        read_at=timezone.now(),
    )  # fmt: skip
    assert _read(operator, "period=lifetime")["period"]["from"] == "2025-11-05"


def test_lifetime_has_the_server_cost_from_before_the_first_client(fake, operator, clock, example):
    before = _read(operator, "period=lifetime")["totals"]["server_micro"]
    version = operator.get(SETTINGS).json()["version"]
    assert (
        _patch(operator, clock, version=version, server_month_micro=31_000_000, starts_on="2025-10-01").status_code
        == 200
    )
    body = _read(operator, "period=lifetime")
    assert body["period"]["from"] == "2025-10-01"
    assert body["totals"]["server_micro"] >= before + 3 * 31_000_000  # October to December, whole months
    assert body["totals"]["server_micro"] >= _read(operator, "period=this_year")["totals"]["server_micro"]


@pytest.mark.parametrize("name", ["7d", "30d", "this_month", "last_month", "this_year", "lifetime"])
def test_every_period_adds_up(fake, operator, example, name):
    body = _read(operator, f"period={name}")
    for column in ("revenue", "server", "cost", "profit"):
        assert sum(_some(row, column)[0] for row in body["clients"]) == _some(body["totals"], column)[0], column


def test_this_month_without_a_period_and_a_bad_one(fake, operator, example):
    assert operator.get(MONEY).json()["period"]["name"] == "this_month"
    assert operator.get(f"{MONEY}?period=weekly").status_code == 400


def test_nothing_recorded_is_an_empty_report(fake, operator):
    fake.cost_rows = []
    body = _read(operator, "period=lifetime")
    assert body["clients"] == [] and body["totals"]["revenue_micro"] == 0 and body["totals"]["margin_bp"] is None
    assert body["totals"]["cost_micro"] is None and body["incomplete"] == ["server_cost_unknown"]


def test_who_may_read(fake, clock, viewer, example):
    costs_only = sign_in(clock, "speaking.costs@example.test", {"aireviewer.costs": "all"})
    manager = sign_in(clock, "speaking.manager@example.test", {"aireviewer.view": "all", "aireviewer.manage": "all"})
    for actor in (viewer, costs_only, manager):
        response = actor.get(f"{MONEY}?{FEBRUARY}")
        assert response.status_code == 403 and "micro" not in response.content.decode()
    assert fake.calls == []
    assert [actor.get(SETTINGS).status_code for actor in (viewer, costs_only, manager)] == [403, 403, 200]


def test_off(operator, monkeypatch):
    monkeypatch.setenv("AI_REVIEWER_BASE_URL", "")
    body = operator.get(MONEY).json()
    assert (body["enabled"], body["clients"], body["totals"], body["costs_available"]) == (False, [], None, False)
    assert operator.get(SETTINGS).json() == {
        "enabled": False, "break_even_minutes": None, "server_month_micro": None, "starts_on": None, "version": 0,
        **dict.fromkeys(OFFER),
    }  # fmt: skip


# --- the settings ---------------------------------------------------------------------------------------------------


def _patch(actor, clock, **body):
    actor.step_up(clock, "aireviewer.tenant")
    return actor.send("patch", SETTINGS, body)


def _rows():
    return list(AiSettings.objects.order_by("version"))  # guard: unscoped-ok: test


def test_settings_are_new_rows_and_the_audit_names_no_amount(fake, operator, clock):
    today = timezone.localdate()
    assert operator.get(SETTINGS).json() == {
        "enabled": True, "break_even_minutes": 15_000, "server_month_micro": None, "starts_on": None, "version": 0,
        **OFFER,
    }  # fmt: skip
    refused = operator.send("patch", SETTINGS, {"version": 0, "server_month_micro": 24_123_456})
    assert refused.json()["code"] == "step_up_required" and _rows() == []

    saved = _patch(operator, clock, version=0, server_month_micro=24_123_456)
    assert saved.status_code == 200, saved.content
    assert saved.json() == {
        "enabled": True, "break_even_minutes": 15_000, "server_month_micro": 24_123_456,
        "starts_on": today.isoformat(), "version": 1, **OFFER,
    }  # fmt: skip
    assert _patch(operator, clock, version=1, break_even_minutes=12_345).json()["server_month_micro"] == 24_123_456
    assert operator.get(SETTINGS).json()["break_even_minutes"] == 12_345
    assert [row.version for row in _rows()] == [1, 2] and _rows()[0].break_even_ms == 15_000 * MINUTE

    # guard: unscoped-ok: test
    events = AuditEvent.objects.filter(action="aireviewer.settings_changed", outcome="success").order_by("seq")
    assert [event.details["changed"] for event in events] == [["server_month_micro"], ["break_even_minutes"]]
    assert not any(amount in str(event.details) for event in events for amount in ("24123456", "12345"))


def test_a_stale_version_changes_nothing(fake, operator, clock):
    assert _patch(operator, clock, version=0, break_even_minutes=1).status_code == 200
    stale = _patch(operator, clock, version=0, break_even_minutes=2)
    assert (stale.status_code, stale.json()["code"]) == (409, "stale_version")
    assert len(_rows()) == 1


def test_an_earlier_first_day_fills_the_days_before(fake, operator, clock, example):
    today = timezone.localdate()
    body = _patch(operator, clock, version=1, server_month_micro=80 * USD, starts_on="2026-02-15").json()
    assert (body["server_month_micro"], body["version"]) == (80 * USD, 2)
    assert _read(operator)["totals"]["server_micro"] == 60 * USD
    # a row for days before the newest one does not change today's values
    body = _patch(operator, clock, version=2, server_month_micro=0, starts_on="2026-02-01").json()
    assert (body["server_month_micro"], body["version"]) == (80 * USD, 3)
    later = _patch(operator, clock, version=3, server_month_micro=1, starts_on=(today + timedelta(days=1)).isoformat())
    assert later.json()["code"] == "invalid_starts_on" and len(_rows()) == 3


@pytest.mark.parametrize(
    "body",
    [
        {"break_even_minutes": 5},
        {"version": 0},
        {"version": 0, "break_even_minutes": 0},
        {"version": 0, "break_even_minutes": None},
        {"version": 0, "server_month_micro": 1.5},
        {"version": 0, "server_month_micro": "24"},
        {"version": 0, "server_month_micro": -1},
        {"version": 0, "server_month_micro": 1, "currency": "EGP"},
        {"version": 0, "server_month_micro": 1, "starts_on": "soon"},
    ],
)
def test_bad_settings_are_refused(fake, operator, clock, body):
    assert _patch(operator, clock, **body).status_code == 400 and _rows() == []


def test_changing_needs_manage_and_the_refusal_is_recorded(fake, db, clock):
    reader = sign_in(
        clock, "speaking.reader@example.test", {k: v for k, v in ALL_KEYS.items() if k != "aireviewer.manage"}
    )
    response = reader.send("patch", SETTINGS, {"version": 0, "break_even_minutes": 5})
    assert (response.status_code, response.json()["code"]) == (403, "permission_denied") and _rows() == []
    # guard: unscoped-ok: test
    assert AuditEvent.objects.filter(action="aireviewer.settings_changed", outcome="refused").count() == 1
