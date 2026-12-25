"""The standard plan and the default pack as settings: who they change, and who they do not."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from aireviewer.models import AiSettings
from aireviewer.money import offer_on
from audit.models import AuditEvent

from .conftest import API, client_path, link, make_client, sign_in

pytestmark = pytest.mark.django_db

SETTINGS = f"{API}settings/"
TENANT = "aireviewer.tenant"
USD = 1_000_000
MINUTE = 60_000


def change(actor, clock, **body):
    actor.step_up(clock, TENANT)
    return actor.send("patch", SETTINGS, body)


def set_plan(actor, clock, client, starts_on: date, kind="standard", **body) -> dict:
    actor.step_up(clock, TENANT)
    values = {"kind": kind, "starts_on": starts_on.isoformat(), **body}
    response = actor.send("post", client_path(client, "plan/"), values)
    assert response.status_code == 201, response.content
    return response.json()


def numbers(plan: dict) -> tuple:
    return plan["price"]["amount_micro"], plan["pool_ms"], plan["is_current_standard"]


def test_an_existing_standard_client_keeps_its_price(fake, operator, clock):
    today = timezone.localdate()
    first, second, custom = make_client(), make_client(), make_client()
    for client in (first, second, custom):
        link(operator, clock, client)
    assert numbers(set_plan(operator, clock, first, today)["current"]) == (400 * USD, 20_000 * MINUTE, True)
    same = {"price_micro": 400 * USD, "minutes": 20_000}
    assert numbers(set_plan(operator, clock, custom, today, "custom", **same)["current"])[2] is None

    before = len(fake.writes())
    saved = change(operator, clock, version=0, standard_price_micro=450 * USD, standard_minutes=25_000)
    assert saved.status_code == 200, saved.content
    assert (saved.json()["standard_price_micro"], saved.json()["standard_minutes"]) == (450 * USD, 25_000)
    assert len(fake.writes()) == before  # no client's minutes were touched
    old = operator.get(client_path(first, "plan/")).json()
    assert numbers(old["current"]) == (400 * USD, 20_000 * MINUTE, False)

    assert numbers(set_plan(operator, clock, second, today)["current"]) == (450 * USD, 25_000 * MINUTE, True)
    shown = {row["client"]["id"]: row["plan"] for row in operator.get(f"{API}overview/").json()["clients"]}
    marks = [shown[str(client.pk)]["is_current_standard"] for client in (first, second, custom)]
    assert marks == [False, True, None]
    # only a new plan moves the first client
    moved = set_plan(operator, clock, first, today)
    assert [row["is_current_standard"] for row in moved["history"]] == [True, False]


def test_a_back_dated_standard_plan_takes_the_standard_of_its_day(fake, operator, clock):
    today = timezone.localdate()
    client = make_client()
    link(operator, clock, client)
    change(operator, clock, version=0, standard_price_micro=300 * USD, starts_on=(today - timedelta(60)).isoformat())
    change(operator, clock, version=1, standard_price_micro=500 * USD, standard_minutes=30_000)
    history = []
    for days in (90, 30, 0):
        history = set_plan(operator, clock, client, today - timedelta(days))["history"]
    assert [numbers(row) for row in history] == [
        (500 * USD, 30_000 * MINUTE, True),
        (300 * USD, 20_000 * MINUTE, False),
        (400 * USD, 20_000 * MINUTE, False),
    ]


def test_a_row_that_does_not_say_a_value_leaves_the_one_before():
    def row(version, day, **values):
        return AiSettings(version=version, starts_on=date(2026, 1, day), break_even_ms=1, **values)

    rows = [
        row(1, 10, standard_price_micro=0),
        row(2, 20, default_pack_ms=5 * MINUTE),
        row(3, 5, standard_price_micro=7 * USD, default_pack_ms=9 * MINUTE),
    ]
    found = [offer_on(rows, date(2026, 1, day)) for day in (1, 5, 10, 20)]
    assert [offer.standard_price_micro for offer in found] == [400 * USD, 7 * USD, 0, 0]
    assert [offer.default_pack_ms for offer in found] == [1_000 * MINUTE, 9 * MINUTE, 9 * MINUTE, 5 * MINUTE]


def test_settings_that_never_mention_the_plans_change_nothing_about_them(fake, operator, clock):
    client = make_client()
    link(operator, clock, client)
    before = operator.get(SETTINGS).json()
    after = change(operator, clock, version=0, break_even_minutes=9, server_month_micro=80 * USD).json()
    names = ("standard_price_micro", "standard_minutes", "default_pack_price_micro", "default_pack_minutes")
    assert [after[name] for name in names] == [before[name] for name in names] == [400 * USD, 20_000, 30 * USD, 1_000]
    row = AiSettings.objects.get()  # guard: unscoped-ok: test
    assert (row.standard_price_micro, row.standard_pool_ms, row.default_pack_price_micro, row.default_pack_ms) == (
        (None,) * 4
    )
    current = set_plan(operator, clock, client, timezone.localdate())["current"]
    assert numbers(current) == (400 * USD, 20_000 * MINUTE, True)
    # and a change of the offer keeps the report's own numbers
    kept = change(operator, clock, version=1, default_pack_minutes=500).json()
    assert (kept["break_even_minutes"], kept["server_month_micro"]) == (9, 80 * USD)


def test_the_default_pack_follows_the_settings_and_its_price_the_permission(fake, operator, viewer, clock):
    client = make_client()
    link(operator, clock, client)
    path = client_path(client, "packs/")
    manager = sign_in(clock, "offer.manager@example.test", {"aireviewer.manage": "all"})
    assert change(manager, clock, version=0, default_pack_price_micro=20 * USD, default_pack_minutes=750).json()[
        "default_pack_price_micro"
    ] == (20 * USD)
    money = {"amount_micro": 20 * USD, "currency": "USD", "exponent": 6}
    assert operator.get(path).json()["default"] == {"duration_ms": 750 * MINUTE, "price": money}
    assert viewer.get(path).json()["default"] == {"duration_ms": 750 * MINUTE, "price": None}
    assert viewer.get(SETTINGS).status_code == 403
    # someone who only manages gets the settings' values too, not the ones in code
    manager.step_up(clock, TENANT)
    assert manager.send("put", path, {"version": 0, "packs": []}).json()["default"]["price"] == money


def test_a_stale_or_refused_change_stores_nothing(fake, operator, clock):
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    assert change(operator, clock, version=0, standard_minutes=1, starts_on=tomorrow).status_code == 400
    for bad in (
        {"standard_price_micro": 10_001},
        {"standard_price_micro": -10_000},
        {"standard_price_micro": None},
        {"standard_minutes": 0},
        {"standard_minutes": 1.5},
        {"default_pack_price_micro": 0},
        {"default_pack_price_micro": 10_001},
        {"default_pack_minutes": 10_000_001},
    ):
        assert operator.send("patch", SETTINGS, {"version": 0, **bad}).status_code == 400, bad
    assert AiSettings.objects.count() == 0  # guard: unscoped-ok: test
    assert change(operator, clock, version=0, standard_price_micro=0).json()["standard_price_micro"] == 0
    stale = change(operator, clock, version=0, standard_price_micro=10_000)
    assert (stale.status_code, stale.json()["code"]) == (409, "stale_version")
    assert AiSettings.objects.count() == 1  # guard: unscoped-ok: test


def test_the_audit_names_what_changed_and_no_amount_and_the_row_is_kept(fake, operator, clock):
    change(operator, clock, version=0, standard_price_micro=123_450_000, default_pack_minutes=4_321)
    # guard: unscoped-ok: test
    event = AuditEvent.objects.get(action="aireviewer.settings_changed", outcome="success")
    assert event.details == {
        "version": 1,
        "starts_on": timezone.localdate().isoformat(),
        "changed": ["default_pack_minutes", "standard_price_micro"],
    }
    for statement in ("UPDATE aireviewer_aisettings SET standard_price_micro = 1", "DELETE FROM aireviewer_aisettings"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement)


def test_the_packs_answer_while_the_service_is_off(clock, viewer, monkeypatch):
    """A reader gets ``enabled: false``; whoever may not read gets 403, on or off."""
    monkeypatch.setenv("AI_REVIEWER_BASE_URL", "")
    path = f"{API}clients/{make_client().pk}/packs/"
    body = viewer.get(path).json()
    assert (body["enabled"], body["results"], body["default"]["price"]) == (False, [], None)
    manager = sign_in(clock, "speaking.manager@example.test", {"aireviewer.manage": "all"})
    assert manager.get(path).status_code == 403
