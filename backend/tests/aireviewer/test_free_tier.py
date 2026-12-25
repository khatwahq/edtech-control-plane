"""Azure's free tier on the Providers tab: what is shown, and the two alerts."""

from __future__ import annotations

import pytest
from django.core.cache import cache

from aireviewer import free_tier
from notifications.models import Alert

from .conftest import API
from .test_providers import LIST, provider, run, shown

pytestmark = pytest.mark.django_db
MINUTE = 60_000


@pytest.fixture(autouse=True)
def fresh():
    cache.clear()


def azure(fake, used: int, *, setting="auto", throttled=0, **fields) -> None:
    """``used`` minutes of a guard of 200 and a cap of 250."""
    row = {
        "tier": "F0",
        "tier_setting": setting,
        "free_used_ms": used * MINUTE,
        "free_guard_ms": 200 * MINUTE,
        "free_cap_ms": 250 * MINUTE,
        "throttled_24h": throttled,
        **fields,
    }
    fake.providers = [provider("azure_speech", **row), provider("anthropic"), provider("deepseek")]


def alerts(kind: str = free_tier.LOW_KIND) -> list[tuple[str, bool]]:
    rows = Alert.objects.filter(kind=kind).order_by("opened_at")  # guard: unscoped-ok: test
    return [(row.severity, row.resolved_at is None) for row in rows]


def test_the_tab_counts_against_the_guard(fake, operator):
    azure(fake, 159, throttled=2)
    assert shown(operator, "azure_speech")["azure_tier"] == {
        "tier": "F0",
        "setting": "auto",
        "free": {
            "used_ms": 159 * MINUTE,
            "guard_ms": 200 * MINUTE,
            "cap_ms": 250 * MINUTE,
            "used_percent": 79,
            "near": False,
            "waiting": False,
            "throttled_24h": 2,
            "error_code": None,
            "error_at": None,
        },
    }
    assert shown(operator, "anthropic")["azure_tier"] is None
    assert alerts() == [] and alerts(free_tier.THROTTLED_KIND) == []


def test_the_paid_tier_alone_has_no_free_minutes_and_no_alert(fake, operator):
    none = dict.fromkeys(("free_used_ms", "free_guard_ms", "free_cap_ms", "throttled_24h"))
    azure(fake, 0, tier="S0", setting="S0", **none)
    assert shown(operator, "azure_speech")["azure_tier"] == {"tier": "S0", "setting": "S0", "free": None}
    assert alerts() == []


def test_one_warning_a_month_that_does_not_flap(fake, operator):
    for used in (160, 200, 150, 170):  # at the guard "auto" goes on with the paid tier; reserved minutes come back
        azure(fake, used)
        operator.get(LIST)
        assert alerts() == [("warning", True)]
    text = Alert.objects.get(kind=free_tier.LOW_KIND)  # guard: unscoped-ok: test
    assert (text.audience, "the paid tier is used" in text.text) == ("owners", True)
    azure(fake, 3)  # the new month
    operator.get(LIST)
    assert alerts() == [("warning", False)]
    azure(fake, 165)
    operator.get(LIST)
    assert alerts() == [("warning", False), ("warning", True)]


def test_recordings_that_wait_are_critical(fake, operator):
    azure(fake, 160, setting="F0")
    operator.get(LIST)
    assert alerts() == [("warning", True)]
    azure(fake, 200, setting="F0")
    assert shown(operator, "azure_speech")["azure_tier"]["free"]["waiting"] is True
    assert alerts() == [("critical", True)]
    assert "used up" in Alert.objects.get(kind=free_tier.LOW_KIND).text  # guard: unscoped-ok: test


def test_repeated_refusals_warn_until_a_day_without_one(fake, operator):
    for throttled, expected in ((4, []), (5, [True]), (2, [True]), (0, [False])):
        azure(fake, 1, throttled=throttled)
        operator.get(LIST)
        assert [is_open for _, is_open in alerts(free_tier.THROTTLED_KIND)] == expected


def test_the_hourly_command_checks_it_and_a_failure_changes_nothing(fake, operator):
    azure(fake, 180)
    out, err = run()
    assert (err, alerts()) == ("", [("warning", True)])
    fake.fail[("GET", "/admin/providers")] = OSError("unreachable")
    failed_out, err = run()
    assert (failed_out, err) == (out, "ai free tier check: failed (network)\n")
    assert alerts() == [("warning", True)]


def test_the_wallets_answer_has_the_same_line(fake, operator):
    azure(fake, 170)
    same = shown(operator, "azure_speech")["azure_tier"]
    rows = operator.get(f"{API}wallets/").json()["providers"]
    assert {row["id"]: row["azure_tier"] for row in rows} == {
        "azure_speech": same,
        "anthropic": None,
        "deepseek": None,
    }
    azure(fake, 171)
    assert operator.get(f"{API}wallets/").json()["providers"][0]["azure_tier"] == same  # kept for a minute


def test_the_wallets_answer_does_not_wait_for_a_service_that_is_down(fake, operator):
    for path in ("/admin/reports/provider-spend", "/admin/providers"):
        fake.fail[("GET", path)] = OSError("unreachable")
    before = len(fake.calls)
    rows = operator.get(f"{API}wallets/").json()["providers"]
    assert [row["azure_tier"] for row in rows] == [None] * 3 and len(fake.calls) == before + 1


@pytest.mark.parametrize(("sent", "said"), [("auth", "auth"), ("something_new", "error")])
def test_a_free_key_that_fails_is_shown(fake, operator, sent, said):
    azure(fake, 1, free_error_code=sent, free_error_at="2026-03-02T10:00:00Z")
    free = shown(operator, "azure_speech")["azure_tier"]["free"]
    assert (free["error_code"], free["error_at"]) == (said, "2026-03-02T10:00:00Z")


def test_a_free_tier_without_a_place_now_is_not_a_failure(fake, operator):
    answer = b'{"ok": false, "code": "waiting", "checked_at": "2026-03-02T10:00:00Z"}'
    fake.fail[("POST", "/admin/providers/azure_speech/test")] = (200, answer)
    body = operator.send("post", f"{LIST}azure_speech/test/").json()
    assert (body["status"], body["code"]) == ("unknown", "waiting")


def test_a_provider_the_panel_does_not_know_hides_none_of_the_others(fake, operator):
    azure(fake, 1)
    fake.providers.append(provider("a_newer_one"))
    body = operator.get(LIST).json()
    assert body["details_available"] is True
    assert [row["id"] for row in body["providers"]] == ["azure_speech", "anthropic", "deepseek"]
    fake.providers.append(provider(None))
    assert operator.get(LIST).json()["details_available"] is False
