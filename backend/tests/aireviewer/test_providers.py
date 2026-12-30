"""The Providers tab: status, this month's cost, budgets, the alert and the connection test."""

from __future__ import annotations

import io
import logging
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError

from aireviewer import client as service
from aireviewer import providers
from aireviewer.models import AiProviderBudget, AiSettings
from audit.models import AuditEvent
from notifications.models import Alert, Notification
from tests.rbac.conftest import sign_in

from .conftest import API, NOW, link, make_client

pytestmark = pytest.mark.django_db
LIST = f"{API}providers/"
CAIRO = ZoneInfo("Africa/Cairo")


def at(monkeypatch, year: int, month: int, day: int, hour: int = 12) -> None:
    """The calendar the month cost uses; sessions and proofs keep the real time."""
    moment = datetime(year, month, day, hour, tzinfo=CAIRO)
    monkeypatch.setattr(providers.timezone, "localdate", lambda *a, **k: moment.date())


@pytest.fixture(autouse=True)
def march(monkeypatch):
    cache.clear()
    at(monkeypatch, 2026, 3, 2)


def provider(name: str = "anthropic", **fields) -> dict:
    return {
        "id": name,
        "configured": True,
        "key_last4": "3f9a",
        "role": "primary",
        "region": None,
        "model": "sample-model",
        "prosody": None,
        "last_ok_at": "2026-03-02T10:00:00Z",
        "last_error_at": None,
        "last_error_code": None,
        **fields,
    }


def budget(user, name: str, micro: int | None) -> None:
    version = AiProviderBudget.objects.filter(provider=name).count() + 1  # guard: unscoped-ok: test
    AiProviderBudget.objects.create(provider=name, version=version, budget_micro=micro, created_by=user)


def shown(actor, name: str) -> dict:
    response = actor.get(LIST)
    assert response.status_code == 200, response.content
    return next(row for row in response.json()["providers"] if row["id"] == name)


def alert_rows() -> list[Alert]:
    return list(Alert.objects.filter(kind=providers.BUDGET_KIND).order_by("opened_at"))  # guard: unscoped-ok: test


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


# --- reading --------------------------------------------------------------------------------------------------------


def test_off_is_empty(operator, monkeypatch):
    monkeypatch.setenv("AI_REVIEWER_BASE_URL", "")
    assert operator.get(LIST).json() == {
        "enabled": False,
        "details_available": False,
        "providers": [],
        "server": None,
    }
    assert operator.send("post", f"{LIST}anthropic/test/").json()["code"] == "ai_reviewer_off"


def test_the_tab_shows_what_the_service_says_and_the_months_cost(fake, operator):
    AiSettings.objects.create(
        version=1,
        server_month_micro=24_000_000,
        break_even_ms=1,
        starts_on="2026-01-01",
        created_by=operator.user,
    )
    fake.providers = [
        provider("azure_speech", region="sampleregion", model=None, prosody=False),
        provider("anthropic"),
        provider("deepseek", role="off"),
    ]
    first, second = fake.add_tenant("bluebird"), fake.add_tenant("redbird")
    fake.add_cost(first, speech=100, anthropic=10, deepseek=4)
    fake.add_cost(second, speech=50, anthropic=5)
    budget(operator.user, "azure_speech", 149)
    body = operator.get(LIST).json()
    assert (body["enabled"], body["details_available"]) == (True, True)
    assert body["server"] == {"status": "healthy", "month_cost_micro": 24_000_000}
    azure, anthropic, deepseek = body["providers"]
    assert azure == {
        "id": "azure_speech",
        "role": "primary",
        "status": "connected",
        "region": "sampleregion",
        "model": None,
        "prosody": False,
        "prosody_locales": None,  # this service does not say
        "price_micro_per_hour": None,
        "prosody_extra_micro_per_hour": None,
        "key": {"configured": True, "last4": "3f9a"},
        "budget_micro": 149,
        "month_cost_micro": 150,
        "month_cost_reason": None,
        "over_budget": True,
        "checked_at": NOW,
        "azure_tier": None,
        "version": 1,
    }
    assert (anthropic["month_cost_micro"], anthropic["over_budget"], anthropic["version"]) == (15, None, 0)
    assert (deepseek["month_cost_micro"], deepseek["role"]) == (4, "off")
    assert fake.queries == [("costs", {"from": "2026-03-01", "to": "2026-03-02", "tz": "Africa/Cairo"})]


def test_the_servers_cost_is_the_one_the_settings_give(fake, operator):
    rows = [(1, 10, "2026-01-01"), (2, 24, "2026-03-01"), (3, 12, "2026-02-01"), (4, 99, "2026-04-01")]
    for version, cost, day in rows:  # a later version for an earlier month, and one not begun yet
        AiSettings.objects.create(
            version=version, server_month_micro=cost, break_even_ms=60_000, starts_on=day, created_by=operator.user
        )
    assert operator.get(f"{API}settings/").json()["server_month_micro"] == 24
    assert operator.get(LIST).json()["server"]["month_cost_micro"] == 24


OLD, NEW = "2026-03-01T10:00:00Z", "2026-03-02T10:00:00Z"


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"last_ok_at": NEW, "last_error_at": OLD, "last_error_code": "timeout"}, "connected"),
        ({"last_ok_at": OLD, "last_error_at": NEW, "last_error_code": "auth"}, "failing"),
        ({"last_ok_at": None, "last_error_at": NEW, "last_error_code": "auth"}, "failing"),
        ({"last_ok_at": None}, "unknown"),
        ({"configured": False, "key_last4": None}, "not_configured"),
        ({"last_ok_at": "2026-03-02T10:00:00", "last_error_at": OLD}, "connected"),  # no zone: UTC
    ],
)
def test_status_comes_from_the_newer_of_success_and_error(fake, viewer, fields, status):
    fake.providers = [provider(**fields)]
    assert shown(viewer, "anthropic")["status"] == status


def test_an_older_service_leaves_everything_unknown_and_raises_nothing(fake, operator):
    budget(operator.user, "anthropic", 1)
    body = operator.get(LIST).json()
    assert body["details_available"] is False and body["server"]["status"] == "healthy"
    for row in body["providers"]:
        assert (row["status"], row["key"], row["role"]) == ("unknown", {"configured": None, "last4": None}, None)
        assert (row["month_cost_micro"], row["month_cost_reason"]) == (None, "not_reported")
        assert row["over_budget"] is None
    assert alert_rows() == []


def test_a_service_that_does_not_answer_is_asked_once(fake, operator):
    fake.fail[("GET", "/admin/providers")] = OSError("unreachable")
    body = operator.get(LIST).json()
    assert body["server"]["status"] == "failing" and body["providers"][0]["month_cost_reason"] == "unavailable"
    assert len(fake.calls) == 1


def test_without_costs_every_amount_is_null(fake, operator, viewer):
    fake.providers = [provider()]
    fake.add_cost(fake.add_tenant("bluebird"), speech=1, anthropic=10)
    budget(operator.user, "anthropic", 5)
    row = shown(viewer, "anthropic")
    for name in ("budget_micro", "month_cost_micro", "month_cost_reason", "over_budget"):
        assert row[name] is None, name
    assert viewer.get(LIST).json()["server"]["month_cost_micro"] is None
    assert len(alert_rows()) == 1  # the check does not depend on who reads


def test_no_permission_reads_nothing(fake, db, clock):
    nobody = sign_in(clock, "nobody@example.test", {"clients.view": "all"})
    assert nobody.get(LIST).status_code == 403 and fake.calls == []


# --- a cost that cannot be split ------------------------------------------------------------------------------------


def test_an_unsplit_cost_is_never_guessed_but_a_known_part_above_the_budget_counts(fake, operator):
    fake.providers = [provider(), provider("deepseek")]
    fake.add_cost(fake.add_tenant("bluebird"), speech=0, anthropic=10, unsplit_micro_usd=90, cost_micro_usd=100)
    budget(operator.user, "anthropic", 50)
    row = shown(operator, "anthropic")
    assert (row["month_cost_micro"], row["month_cost_reason"], row["over_budget"]) == (None, "unsplit", None)
    assert alert_rows() == []

    budget(operator.user, "anthropic", 9)
    row = shown(operator, "anthropic")
    assert (row["month_cost_micro"], row["over_budget"]) == (None, True)
    (alert,) = alert_rows()
    assert alert.resolved_at is None

    budget(operator.user, "anthropic", 50)  # nobody can say any more: the alert is neither closed nor repeated
    shown(operator, "anthropic")
    assert [a.resolved_at for a in alert_rows()] == [None]


# --- the alert ------------------------------------------------------------------------------------------------------


def test_one_alert_a_month_for_owners_without_amounts(fake, owner, operator, monkeypatch):
    fake.providers = [provider()]
    fake.add_cost(fake.add_tenant("bluebird"), speech=1, anthropic=777)
    budget(owner.user, "anthropic", 777)
    shown(owner, "anthropic")
    assert alert_rows() == []  # reached, not passed

    budget(owner.user, "anthropic", 555)
    for _ in range(3):
        shown(owner, "anthropic")
    (alert,) = alert_rows()
    assert (alert.severity, alert.audience, alert.link, alert.times_seen) == ("warning", "owners", "/khatwa-ai", 3)
    assert "Anthropic" in alert.text and "777" not in alert.text and "555" not in alert.text
    # guard: unscoped-ok: test
    messages = Notification.objects.filter(alert=alert)
    assert [(m.channel, m.recipient_id) for m in messages] == [("email", owner.user.pk)]
    assert "777" not in messages[0].body and "555" not in messages[0].body
    assert owner.get("/api/alerts/").json()["results"][0]["kind"] == providers.BUDGET_KIND

    budget(owner.user, "anthropic", 1000)  # raised above the cost: closed
    shown(owner, "anthropic")
    assert alert_rows()[0].resolved_at is not None
    budget(owner.user, "anthropic", 5)  # passed again in the same month: still one a month
    shown(owner, "anthropic")
    assert len(alert_rows()) == 1

    at(monkeypatch, 2026, 4, 1)  # a new month: a new alert
    shown(owner, "anthropic")
    assert [a.resolved_at is None for a in alert_rows()] == [False, True]


def test_a_new_month_closes_last_months_alert_even_if_the_service_is_down(fake, operator, monkeypatch):
    fake.add_cost(fake.add_tenant("bluebird"), speech=9)
    budget(operator.user, "azure_speech", 1)
    providers.check_budgets_quietly()
    at(monkeypatch, 2026, 4, 1)
    fake.fail[("GET", "/admin/reports/costs")] = OSError("unreachable")
    assert providers.check_budgets_quietly() == "network"
    (alert,) = alert_rows()
    assert alert.resolved_at is not None


def test_a_cleared_budget_closes_the_alert(fake, operator, clock):
    fake.add_cost(fake.add_tenant("bluebird"), speech=9)
    budget(operator.user, "azure_speech", 1)
    providers.check_budgets_quietly()
    operator.step_up(clock, "aireviewer.tenant")
    answer = operator.send("patch", f"{LIST}azure_speech/", {"budget_micro": None, "version": 1})
    assert answer.json() == {"id": "azure_speech", "budget_micro": None, "version": 2}
    row = shown(operator, "azure_speech")
    assert (row["budget_micro"], row["over_budget"]) == (None, None)
    assert alert_rows()[0].resolved_at is not None


# --- the hourly command ---------------------------------------------------------------------------------------------


def run() -> tuple[str, str]:
    out, err = io.StringIO(), io.StringIO()
    call_command("aireviewer_usage_snapshot", stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def test_the_hourly_command_checks_the_budgets(fake, operator, clock):
    link(operator, clock, make_client())
    fake.add_cost(next(iter(fake.tenants.values())), speech=9)
    budget(operator.user, "azure_speech", 1)
    assert run() == ("ai usage snapshot: 1 recorded, 0 unchanged, 0 failed\n", "")
    assert len(alert_rows()) == 1


def test_a_failed_budget_check_changes_neither_the_snapshot_nor_its_exit(fake, operator, clock, monkeypatch):
    link(operator, clock, make_client())
    fake.fail[("GET", "/admin/reports/costs")] = OSError("unreachable")
    out, err = run()
    assert out == "ai usage snapshot: 1 recorded, 0 unchanged, 0 failed\n"
    assert err == "ai budget check: failed (network)\n"

    def broken(costs):
        raise RuntimeError("private detail")

    monkeypatch.setattr(providers, "_check_budgets", broken)
    out, err = run()
    assert "0 failed" in out and err == "ai budget check: failed (internal)\n"
    assert operator.get(LIST).status_code == 200


def test_a_failed_snapshot_still_fails_and_the_budgets_are_checked(fake, operator, clock):
    link(operator, clock, make_client())
    (tenant,) = fake.tenants.values()
    fake.add_cost(tenant, speech=9)
    budget(operator.user, "azure_speech", 1)
    fake.fail[("GET", f"/admin/tenants/{tenant['id']}/usage")] = (500, b"{}")
    with pytest.raises(CommandError, match="1 failed"):
        run()
    assert len(alert_rows()) == 1


# --- setting a budget -----------------------------------------------------------------------------------------------


def test_a_budget_is_a_new_version_with_a_step_up_and_no_amount_in_the_log(fake, operator, clock):
    path = f"{LIST}deepseek/"
    refused = operator.send("patch", path, {"budget_micro": 60_000_000, "version": 0})
    assert refused.json()["code"] == "step_up_required"
    for amount, version in ((60_000_000, 0), (70_000_000, 1)):
        operator.step_up(clock, "aireviewer.tenant")
        answer = operator.send("patch", path, {"budget_micro": amount, "version": version})
        assert answer.json() == {"id": "deepseek", "budget_micro": amount, "version": version + 1}
    operator.step_up(clock, "aireviewer.tenant")
    stale = operator.send("patch", path, {"budget_micro": 1, "version": 1})
    assert (stale.status_code, stale.json()["code"], stale.json()["version"]) == (409, "stale_version", 2)
    # guard: unscoped-ok: test
    assert list(AiProviderBudget.objects.values_list("version", "budget_micro")) == [(1, 60_000_000), (2, 70_000_000)]
    done = [e for e in events("aireviewer.budget_set") if e.outcome == "success"]
    assert [e.details for e in done] == [
        {"provider": "deepseek", "budget_version": n, "cleared": False} for n in (1, 2)
    ]
    assert fake.calls == []  # a budget is the panel's own


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"budget_micro": 1}, 428),
        ({"version": 0}, 400),
        ({"budget_micro": 0, "version": 0}, 400),
        ({"budget_micro": 1.5, "version": 0}, 400),
        ({"budget_micro": "1", "version": 0}, 400),
        ({"budget_micro": 1, "version": 0, "key": "x"}, 400),
    ],
)
def test_a_wrong_budget_is_refused(fake, operator, body, status):
    assert operator.send("patch", f"{LIST}anthropic/", body).status_code == status


def test_unknown_provider(fake, operator):
    assert operator.send("patch", f"{LIST}other/", {"budget_micro": 1, "version": 0}).status_code == 404
    assert operator.send("post", f"{LIST}other/test/").status_code == 404
    assert fake.calls == []


def test_a_viewer_neither_sets_nor_tests(fake, viewer):
    for method, path in (("patch", f"{LIST}anthropic/"), ("post", f"{LIST}anthropic/test/")):
        response = viewer.send(method, path, {})
        assert (response.status_code, response.json()["code"]) == (403, "permission_denied")
    for action in ("aireviewer.budget_set", "aireviewer.provider_tested"):
        assert [e.outcome for e in events(action)] == ["refused"]
    assert fake.calls == []


# --- the connection test --------------------------------------------------------------------------------------------


def test_the_connection_test_needs_no_step_up_and_runs_once_a_minute_per_provider(fake, operator):
    fake.providers = []
    answer = operator.send("post", f"{LIST}anthropic/test/")
    assert answer.json() == {"status": "connected", "code": None, "checked_at": NOW}
    again = operator.send("post", f"{LIST}anthropic/test/")
    assert (again.status_code, again.json()["code"], again["Retry-After"]) == (429, "throttled", "60")
    assert again.json()["retry_after"] == 60
    assert operator.send("post", f"{LIST}deepseek/test/").status_code == 200
    assert fake.tested == ["anthropic", "deepseek"]
    assert [e.details["phase"] for e in events("aireviewer.provider_tested")] == ["started", "done"] * 2


@pytest.mark.parametrize(
    ("forced", "status", "code"),
    [
        (OSError("lost"), 502, "outcome_unknown"),
        ((200, b"not json"), 502, "outcome_unknown"),
        ((409, b"{}"), 409, "provider_not_configured"),
        ((429, b"{}"), 429, "throttled"),
        ((401, b"{}"), 502, "ai_reviewer_unauthorized"),
        ((404, b"{}"), 404, "remote_not_found"),
    ],
)
def test_a_failed_test_call_says_what_happened(fake, operator, forced, status, code):
    fake.fail[("POST", "/admin/providers/anthropic/test")] = forced
    answer = operator.send("post", f"{LIST}anthropic/test/")
    # guard: not-a-secret: compares an API error code to a fixed literal
    assert (answer.status_code, answer.json()["code"]) == (status, code)
    assert answer.json().get("retry_after") == (60 if status == 429 else None)
    last = events("aireviewer.provider_tested")[-1]
    # guard: not-a-secret: compares an API error code to a fixed literal
    assert (last.outcome, last.details["phase"], last.details["refusal"]) == ("refused", "failed", code)


def test_no_key_hint_or_answer_text_leaves_the_service_module(fake, operator, clock, caplog):
    caplog.set_level(logging.DEBUG)
    text = secrets.token_hex(16)  # shaped like a provider key, and like a code
    fake.providers = [provider(key_last4="q7Zx", last_error_code=text)]
    assert text not in operator.get(LIST).content.decode()
    path = "/admin/providers/{}/test"
    answer = b'{"ok": false, "code": "%s", "checked_at": "2026-03-02T10:00:00Z"}' % text.encode()
    fake.fail[("POST", path.format("anthropic"))] = (200, answer)
    fake.fail[("POST", path.format("deepseek"))] = (500, text.encode())
    bodies = [operator.send("post", f"{LIST}{name}/test/") for name in ("anthropic", "deepseek")]
    assert (bodies[0].json()["status"], bodies[0].json()["code"]) == ("failing", "error")
    fake.providers = [provider(key_last4=text)]
    bodies.append(operator.get(LIST))
    assert bodies[-1].json()["server"]["status"] == "failing"
    logged = caplog.text + "".join(str(e.details) for e in events("aireviewer.provider_tested"))
    for hidden in (text, "q7Zx", fake.admin_key):
        assert hidden not in logged
        assert all(hidden not in body.content.decode() for body in bodies)
    assert service.KEY_ENV not in logged
