"""Azure's free tier on the Providers tab: what is shown, and the two alerts."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone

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
        "waiting_count": None,
        "waiting_since": None,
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
    assert shown(operator, "azure_speech")["azure_tier"] == {
        "tier": "S0", "setting": "S0", "waiting_count": None, "waiting_since": None, "free": None,
    }  # fmt: skip
    assert alerts() == []


def test_one_warning_a_month_that_does_not_flap(fake, operator):
    for used in (160, 200, 150, 170):  # at the guard "auto" goes on with the paid tier; reserved minutes come back
        azure(fake, used)
        operator.get(LIST)
        assert alerts() == [("warning", True)]
    text = Alert.objects.get(kind=free_tier.LOW_KIND)  # guard: unscoped-ok: test
    assert (text.audience, "More than 80%" in text.text) == ("owners", True)
    azure(fake, 3)  # the new month
    operator.get(LIST)
    assert alerts() == [("warning", False)]
    azure(fake, 165)
    operator.get(LIST)
    assert alerts() == [("warning", False), ("warning", True)]


def ago(minutes: int) -> str:
    return (timezone.now() - timedelta(minutes=minutes)).isoformat()


@pytest.mark.parametrize("setting", ["F0", "auto", "S0"])
def test_recordings_that_wait_are_critical_whatever_the_reason(fake, operator, setting):
    azure(fake, 166, setting=setting, waiting=2, waiting_since=ago(3))
    tier = shown(operator, "azure_speech")["azure_tier"]
    assert (tier["waiting_count"], tier["free"]["waiting"]) == (2, True)
    assert alerts(free_tier.WAITING_KIND) == []  # not for a moment's wait
    azure(fake, 166, setting=setting, waiting=2, waiting_since=ago(11))
    operator.get(LIST)
    assert alerts(free_tier.WAITING_KIND) == [("critical", True)]
    azure(fake, 166, setting=setting, waiting=0, waiting_since=None)
    operator.get(LIST)
    assert alerts(free_tier.WAITING_KIND) == [("critical", False)]
    assert alerts() == [("warning", True)]


def test_a_recording_that_only_queues_behind_others_is_no_alert(fake, operator):
    for last_ok, expected in ((1, []), (11, [("critical", True)]), (1, [("critical", False)])):
        azure(fake, 166, waiting=1, waiting_since=ago(20), last_ok_at=ago(last_ok))
        operator.get(LIST)
        assert alerts(free_tier.WAITING_KIND) == expected


def test_a_waiting_count_that_cannot_be_read_ends_no_alert(fake, operator):
    azure(fake, 166, waiting=1, waiting_since=ago(20))
    operator.get(LIST)
    azure(fake, 166, waiting="2")
    operator.get(LIST)
    assert alerts(free_tier.WAITING_KIND) == [("critical", True)]


def test_a_service_that_does_not_count_them_waits_at_the_guard(fake, operator):
    azure(fake, 200, setting="F0")
    assert shown(operator, "azure_speech")["azure_tier"]["free"]["waiting"] is True
    assert alerts(free_tier.WAITING_KIND) == [("critical", True)]
    azure(fake, 200)  # the setting changed to auto: the paid tier goes on
    operator.get(LIST)
    assert alerts(free_tier.WAITING_KIND) == [("critical", False)]


def test_a_refused_free_key_warns_when_it_lasts(fake, operator, monkeypatch):
    kind, start = free_tier.KEY_KIND, timezone.now()
    for minutes, code, expected in (
        (0, "auth", []),
        (11, "auth", [("warning", True)]),
        (12, None, [("warning", False)]),
        (13, "timeout", [("warning", False)]),
        (60, "timeout", [("warning", False)]),  # nothing a person has to mend
    ):
        monkeypatch.setattr(free_tier.timezone, "now", lambda m=minutes: start + timedelta(minutes=m))
        azure(fake, 1, free_error_code=code)
        assert free_tier.check_quietly() is None
        assert alerts(kind) == expected


@pytest.mark.parametrize(
    "odd",
    [{"free_used_ms": -1}, {"free_used_ms": "5"}, {"free_guard_ms": 1.5}, {"tier": "F1"}, {"free_error_at": "x"},
     {"free_error_code": "!"}, {"waiting": "2"}, {"waiting_since": 5}],
)  # fmt: skip
def test_an_odd_field_is_dropped_alone_and_ends_no_alert(fake, operator, odd):
    azure(fake, 170, throttled=6)
    operator.get(LIST)
    azure(fake, 170, **{"throttled": 6, **odd})
    body = operator.get(LIST).json()
    assert body["details_available"] is True
    assert [row["status"] for row in body["providers"]] == ["connected"] * 3
    assert alerts() == [("warning", True)] and alerts(free_tier.THROTTLED_KIND) == [("warning", True)]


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
    fake.providers += [provider("google-tts"), provider(None), "x", provider("a_newer_one")]
    body = operator.get(LIST).json()
    assert body["details_available"] is True
    assert [row["id"] for row in body["providers"]] == ["azure_speech", "anthropic", "deepseek"]
    fake.providers[1]["configured"] = "maybe"  # a row that cannot be read
    assert [row["status"] for row in operator.get(LIST).json()["providers"]] == ["connected", "unknown", "connected"]
    fake.providers = [provider(None)]
    assert operator.get(LIST).json()["details_available"] is False
