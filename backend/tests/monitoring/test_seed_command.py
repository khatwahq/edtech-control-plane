"""The dev fixture ``seed_status_demo`` (observability O4): refused outside development, idempotent, no users."""

from __future__ import annotations

import io

import pytest
from django.core.management import CommandError, call_command

from accounts.models import StaffUser
from fleet.models import Client, MaintenanceWindow, Server
from monitoring import demo
from monitoring.models import (
    BackupRun,
    MetricDay,
    MetricHour,
    Outage,
    ProbeSample,
    ReportSample,
    RouteStatHour,
    ServerHealth,
    UptimeDay,
)
from notifications.models import Alert

pytestmark = pytest.mark.django_db
TABLES = (
    Client, Server, ServerHealth, ReportSample, ProbeSample, MetricHour, MetricDay, RouteStatHour, UptimeDay,
    BackupRun, Outage, MaintenanceWindow, Alert, StaffUser,
)  # fmt: skip


def counts() -> dict:
    return {model.__name__: model.objects.count() for model in TABLES}  # guard: unscoped-ok: test


def run(*args) -> str:
    out = io.StringIO()
    call_command("seed_status_demo", *args, stdout=out)
    return out.getvalue()


def test_it_refuses_without_debug_and_writes_nothing(settings):
    settings.DEBUG = False
    before = counts()
    with pytest.raises(CommandError, match="runs only in development"):
        run()
    assert counts() == before


def test_it_refuses_the_production_settings_even_with_debug(settings):
    settings.DEBUG = True
    settings.SETTINGS_MODULE = "config.settings.prod"
    before = counts()
    with pytest.raises(CommandError, match="runs only in development"):
        run()
    assert counts() == before


def test_it_seeds_the_demo_and_running_it_again_duplicates_nothing(settings, monkeypatch):
    from django.utils import timezone

    from tests.fleet.conftest import make_server

    pinned = timezone.now().replace(second=30, microsecond=0)
    monkeypatch.setattr(demo.timezone, "now", lambda: pinned)  # both runs in the same minute, whatever the load

    settings.DEBUG = True
    settings.SETTINGS_MODULE = "config.settings.dev"
    other = make_server(status="planned")
    users = StaffUser.objects.count()  # guard: unscoped-ok: test
    assert "Seeded 7 demo servers of 6 demo clients" in run()
    first = counts()
    assert first["Server"] == 8 and first["Client"] == 6 and first["ReportSample"] > 4 * 1700
    run()
    assert counts() == first
    assert first["StaffUser"] == users  # no user, no password
    labels = set(Server.objects.values_list("label", flat=True))  # guard: unscoped-ok: test
    assert labels == {profile.label for profile in demo.PROFILES} | {other.label}  # other servers are left alone
    # one more minute for every reporting server (the down, silent and planned ones do not report)
    before = ReportSample.objects.count()  # guard: unscoped-ok: test
    assert demo.tick() == 4
    assert ReportSample.objects.count() == before + 4  # guard: unscoped-ok: test
    assert demo.remove() == 7 and Server.objects.filter(pk=other.pk).exists()  # guard: unscoped-ok: test


def test_follow_ticks_once_a_minute_after_seeding(settings, monkeypatch):
    settings.DEBUG = True
    calls = []
    monkeypatch.setattr(demo, "seed", lambda: calls.append("seed") or demo.Seeded())
    monkeypatch.setattr(demo, "tick", lambda: calls.append("tick") or 4)
    monkeypatch.setattr("monitoring.management.commands.seed_status_demo.time.sleep", calls.append)
    out = run("--follow", "--minutes", "2")
    assert "Ctrl-C" in out and calls == ["seed", 0, "tick", 0, "tick"]
