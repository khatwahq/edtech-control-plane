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
    BusinessDay,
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
    BackupRun, Outage, MaintenanceWindow, Alert, StaffUser, BusinessDay,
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
    assert "Seeded 8 demo servers of 6 demo clients, and 150 days of business numbers for 5 of them" in run()
    first = counts()
    assert first["Server"] == 9 and first["Client"] == 6 and first["ReportSample"] > 4 * 1700
    assert first["BusinessDay"] == 150
    run()
    assert counts() == first
    assert first["StaffUser"] == users  # no user, no password
    labels = set(Server.objects.values_list("label", flat=True))  # guard: unscoped-ok: test
    assert labels == {profile.label for profile in demo.PROFILES} | {other.label}  # other servers are left alone
    # one more minute for every reporting server (the down, silent and planned ones do not report)
    before = ReportSample.objects.count()  # guard: unscoped-ok: test
    business = list(BusinessDay.objects.order_by("pk").values())  # guard: unscoped-ok: test
    assert demo.tick() == 5
    assert ReportSample.objects.count() == before + 5  # guard: unscoped-ok: test
    assert list(BusinessDay.objects.order_by("pk").values()) == business  # guard: unscoped-ok: test (tick: static)
    assert demo.remove() == 8 and Server.objects.filter(pk=other.pk).exists()  # guard: unscoped-ok: test
    assert BusinessDay.objects.count() == 0 and Client.objects.count() == 0  # guard: unscoped-ok: test


def test_follow_ticks_once_a_minute_after_seeding(settings, monkeypatch):
    settings.DEBUG = True
    calls = []
    monkeypatch.setattr(demo, "seed", lambda: calls.append("seed") or demo.Seeded())
    monkeypatch.setattr(demo, "tick", lambda: calls.append("tick") or 4)
    monkeypatch.setattr("monitoring.management.commands.seed_status_demo.time.sleep", calls.append)
    out = run("--follow", "--minutes", "2")
    assert "Ctrl-C" in out and calls == ["seed", 0, "tick", 0, "tick"]


# --- demo rows are marked; a row with a demo name but no mark is never overwritten (O4-c) ----------------------------


def _dev(settings):
    settings.DEBUG = True
    settings.SETTINGS_MODULE = "config.settings.dev"


def _snapshot() -> tuple:
    servers = Server.objects.order_by("label").values_list("label", "notes", "status", "client_id", "version")
    clients = Client.objects.order_by("slug").values_list("slug", "name", "notes", "domain", "version")
    return counts(), list(servers), list(clients)  # guard: unscoped-ok: test


def test_it_refuses_a_server_with_a_demo_label_that_is_not_marked_and_writes_nothing(settings):
    from tests.fleet.conftest import make_server

    _dev(settings)
    make_server(label="demo-northwind-1", status="ready", notes="our real server")
    before = _snapshot()
    with pytest.raises(CommandError, match="server demo-northwind-1") as refused:
        run()
    assert "Nothing was written" in str(refused.value)
    assert _snapshot() == before


def test_it_refuses_a_client_with_a_demo_slug_or_domain_that_is_not_marked(settings):
    from tests.fleet.conftest import make_client

    _dev(settings)
    make_client(slug="demo-cedar")
    make_client(domain="orchid.demo.example.test")
    before = _snapshot()
    with pytest.raises(CommandError) as refused:
        run()
    assert "client demo-cedar" in str(refused.value) and "Nothing was written" in str(refused.value)
    assert len(demo.unmarked()) == 2
    assert _snapshot() == before


def test_a_demo_row_whose_mark_was_removed_is_left_alone(settings):
    _dev(settings)
    run()
    Server.objects.filter(label="demo-cedar-1").update(notes="taken over", client=None)  # guard: unscoped-ok: test
    before = _snapshot()
    with pytest.raises(CommandError, match="server demo-cedar-1"):
        run()
    assert _snapshot() == before
    assert demo.remove() == 7  # the teardown also leaves the unmarked row
    assert Server.objects.filter(label="demo-cedar-1").exists()  # guard: unscoped-ok: test


def test_every_demo_row_is_marked_and_a_rerun_on_marked_rows_succeeds(settings):
    _dev(settings)
    run()
    labels = [profile.label for profile in demo.PROFILES]
    servers = Server.objects.filter(label__in=labels)  # guard: unscoped-ok: test
    clients = Client.objects.filter(slug__startswith=demo.PREFIX)  # guard: unscoped-ok: test
    assert servers.count() == 8 and set(servers.values_list("notes", flat=True)) == {demo.MARK}
    assert clients.count() == 6 and set(clients.values_list("notes", flat=True)) == {demo.MARK}
    assert demo.unmarked() == []
    assert "Seeded 8 demo servers of 6 demo clients" in run()


def test_the_mark_check_does_not_replace_the_debug_refusal(settings):
    from tests.fleet.conftest import make_server

    settings.DEBUG = False
    make_server(label="demo-spare-1")
    with pytest.raises(CommandError, match="runs only in development"):
        run()
