"""Monthly exchange rates (design/finance.md §1.7, §6.3, §7.2, §7.3; PR F8): entered by hand with ``finance.manage``
and a fresh step-up (``finance.fx``), naming the rate they replace; append-only (the model, its queryset and database
triggers); audited with ids, the month and the currencies, never the rate. Made-up rates and ISO test codes only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, transaction

from accounts.services import STEP_UP_PURPOSES
from finance import revenue
from finance.models import AppendOnlyError, FxRate
from finance.server_costs import cairo_today, last_closed_month

from .conftest import events, sign_in

pytestmark = pytest.mark.django_db
URL = "/api/finance/fx-rates/"
PURPOSE = "finance.fx"
MONTH = f"{last_closed_month():%Y-%m}"


def body(**extra) -> dict:
    return {"month": MONTH, "from_currency": "XXX", "to_currency": "XTS", "rate": "48.125", "replaces": None, **extra}


def post(actor, clock, data: dict, *, step_up: bool = True):
    if step_up:
        actor.step_up(clock, PURPOSE)
    return actor.send("post", URL, data)


def test_the_purpose_is_registered():
    assert PURPOSE in STEP_UP_PURPOSES


def test_the_manager_enters_a_rate_with_a_fresh_step_up_and_the_audit_has_no_rate(manager, clock):
    refused = post(manager, clock, body(), step_up=False)
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"
    assert refused.json()["purpose"] == PURPOSE
    response = post(manager, clock, body(source_note="Made-up bank sheet"))
    assert response.status_code == 201, response.content
    data = response.json()
    assert (data["month"], data["from_currency"], data["to_currency"], data["rate"]) == (MONTH, "XXX", "XTS", "48.125")
    assert data["current"] is True and data["source_note"] == "Made-up bank sheet"
    (event,) = [e for e in events("finance.fx_rate_set") if e.outcome == "success"]
    assert event.details == {
        "fx_rate_id": data["id"],
        "replaced_id": None,
        "month": MONTH,
        "from_currency": "XXX",
        "to_currency": "XTS",
    }
    # the rate itself is never audited: no value but the ids (random uuids may contain any digits) holds its digits
    plain = {key: value for key, value in event.details.items() if not key.endswith("_id")}
    assert "48" not in str(plain) and "125" not in str(plain)
    again = manager.send("post", URL, body(replaces=data["id"], rate="49"))
    assert again.status_code == 403 and again.json()["code"] == "step_up_required"  # the proof was used once
    assert FxRate.objects.count() == 1  # guard: unscoped-ok: test


def test_a_new_rate_names_the_one_it_replaces_and_the_newest_wins(manager, clock):
    first = post(manager, clock, body()).json()
    missing = {k: v for k, v in body(rate="50").items() if k != "replaces"}
    assert post(manager, clock, missing).status_code == 428
    stale = post(manager, clock, body(rate="50"))  # names none, but one exists
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert stale.json()["replaces"] == first["id"]
    second = post(manager, clock, body(rate="50", replaces=first["id"]))
    assert second.status_code == 201, second.content
    old = post(manager, clock, body(rate="51", replaces=first["id"]))  # someone replaced it meanwhile
    assert old.status_code == 409 and old.json()["code"] == "stale_version"
    listed = manager.get(URL).json()["results"]
    assert [(r["rate"], r["current"]) for r in listed] == [("50", True), ("48.125", False)]
    (event,) = [e for e in events("finance.fx_rate_set") if e.details.get("fx_rate_id") == second.json()["id"]]
    assert event.details["replaced_id"] == first["id"]
    dashboard = sign_in(clock, "dashboard@example.test", {"finance.revenue": "all"})
    known = revenue.rates(dashboard.user, revenue.window())
    assert known[(last_closed_month(), "XXX", "XTS")] == Decimal(50)


def test_a_pair_the_other_way_round_is_its_own_rate(manager, clock):
    post(manager, clock, body())
    other = post(manager, clock, body(from_currency="XTS", to_currency="XXX", rate="0.02"))
    assert other.status_code == 201, other.content


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"rate": "0"}, "invalid_rate"),
        ({"rate": "-1"}, "invalid_rate"),
        ({"rate": "1e3"}, "invalid_rate"),
        ({"rate": "12345678901"}, "invalid_rate"),  # 11 digits before the dot
        ({"rate": "1.23456789012"}, "invalid_rate"),  # 12 significant digits
        ({"rate": "0.00000000001"}, "invalid_rate"),  # 11 decimals
        ({"to_currency": "XXX"}, "same_currency"),
        ({"month": "2999-01"}, "month_in_future"),
    ],
)
def test_bad_rates_are_refused_and_nothing_is_written(manager, clock, change, refusal):
    response = post(manager, clock, body(**change))
    assert response.status_code == 400 and response.json()["code"] in (refusal,), response.content
    assert FxRate.objects.count() == 0  # guard: unscoped-ok: test


@pytest.mark.parametrize(
    "change",
    [{"rate": 48.125}, {"rate": 48}, {"month": "2026-13"}, {"from_currency": "xxx"}, {"surprise": 1}],
)
def test_a_json_number_or_a_malformed_field_is_a_400(manager, clock, change):
    response = post(manager, clock, body(**change))
    assert response.status_code == 400, response.content
    assert FxRate.objects.count() == 0  # guard: unscoped-ok: test


def test_this_months_rate_is_allowed(manager, clock):
    assert post(manager, clock, body(month=f"{cairo_today():%Y-%m}")).status_code == 201


@pytest.mark.parametrize(
    "keys",
    [
        {"finance.view": "all"},
        {"finance.revenue": "all", "clients.business_metrics": "all", "servers.costs": "all"},
        {"finance.record_payment": "all"},
    ],
)
def test_without_finance_manage_the_write_is_refused_first_and_audited(clock, keys):
    actor = sign_in(clock, "not.manager@example.test", keys)
    response = actor.send("post", URL, {"rate": 1})  # malformed: still 403, never a 400
    assert response.status_code == 403 and response.json()["code"] == "permission_denied"
    (event,) = events("finance.fx_rate_set")
    assert event.outcome == "refused" and event.details == {"refusal": "permission_denied"}
    assert FxRate.objects.count() == 0  # guard: unscoped-ok: test


def test_rates_are_read_with_finance_view_or_manage_only(clock, manager, viewer):
    post(manager, clock, body())
    assert viewer.get(URL).status_code == 200 and len(viewer.get(URL).json()["results"]) == 1
    assert viewer.get(f"{URL}?month={MONTH}").json()["results"][0]["rate"] == "48.125"
    assert viewer.get(f"{URL}?month=2020-01").json()["results"] == []
    assert viewer.get(f"{URL}?month=bad").status_code == 400
    for number, keys in enumerate(
        (
            {"finance.revenue": "all", "clients.business_metrics": "all", "servers.costs": "all"},
            {"finance.record_payment": "all"},
            {"servers.costs": "all"},
        )
    ):
        other = sign_in(clock, f"other{number}@example.test", keys)
        refused = other.get(URL)
        assert refused.status_code == 403 and "48.125" not in refused.content.decode()


def test_a_rate_is_never_changed_or_deleted(manager, clock):
    post(manager, clock, body())
    row = FxRate.objects.get()  # guard: unscoped-ok: test
    row.rate = Decimal(2)
    with pytest.raises(AppendOnlyError):
        row.save()
    with pytest.raises(AppendOnlyError):
        row.delete()
    with pytest.raises(AppendOnlyError):
        FxRate.objects.all().update(rate=3)  # guard: unscoped-ok: test
    with pytest.raises(AppendOnlyError):
        FxRate.objects.all().delete()  # guard: unscoped-ok: test
    for sql in (
        "UPDATE finance_fxrate SET rate = 3",
        "DELETE FROM finance_fxrate",
        "TRUNCATE finance_fxrate",
    ):
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(sql)
    assert str(FxRate.objects.get().rate).startswith("48.125")  # guard: unscoped-ok: test


def test_the_month_is_stored_as_its_first_day(manager, clock):
    post(manager, clock, body())
    assert FxRate.objects.get().month == date.fromisoformat(f"{MONTH}-01")  # guard: unscoped-ok: test
