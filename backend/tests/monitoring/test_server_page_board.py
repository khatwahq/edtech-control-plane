"""The rest of the Server page board: health, security, certificate, storage forecast, the alert log and the activity
feed. Alerts need the alerts page's permission and the feed the audit page's; neither carries free text."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from audit import services as audit
from monitoring import status
from monitoring.models import BackupRun, MetricDay, ProbeSample, ServerHealth
from notifications import services as notifications

from .conftest import DOMAIN, make_client, make_server, sign_in

pytestmark = pytest.mark.django_db
NOW = datetime(2027, 3, 10, 12, 2, 30, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _pinned(monkeypatch):
    monkeypatch.setattr(status, "clock", lambda: NOW)


@pytest.fixture
def server():
    return make_server(client=make_client(domain=DOMAIN))


def read(actor, server, path="page/"):
    response = actor.get(f"/api/servers/{server.pk}/{path}")
    assert response.status_code == 200, response.content
    return response.json()


def reader(clock, **perms):
    return sign_in(clock, "reader@example.test", {"servers.view": "all", **perms})


def test_health_security_and_certificate(clock, server):
    ServerHealth.objects.create(
        server=server,
        last_report_at=NOW,
        current={
            "values": {"ufw_active": True, "sec_updates": 0, "reboot_required": False, "acme_timer": True},
            "detail": {"public_ports": [80, 443], "release": {"version": "v1.3.1"}},
        },
        tls_checked_at=NOW,
        tls_not_after=NOW + timedelta(days=9, hours=1),
    )
    ProbeSample.objects.create(server=server, at=NOW, api_ok=True, api_ms=180, site_ok=True, dashboard_ok=True)
    BackupRun.objects.create(server=server, kind="nightly", stamp=NOW, ok=True, size_bytes=10, reported_at=NOW)
    data = read(reader(clock), server)
    platform = data["health"]["platform"]
    assert (platform["reported_version"], platform["response_ms"], platform["answering"]) == ("v1.3.1", 180, True)
    assert data["health"]["reports"]["fresh"] is True
    assert data["health"]["backup"]["last_ok"]["size_bytes"] == 10
    security = data["security"]
    assert security["firewall_active"] is True and security["public_ports"] == [80, 443]
    assert security["password_login"] is None and security["ssh_keys_count"] is None
    certificate = data["certificate"]
    assert (certificate["domain"], certificate["days_left"], certificate["renewal_timer_enabled"]) == (DOMAIN, 9, True)
    assert certificate["issuer"] is None and certificate["issued_at"] is None
    assert data["resources"]["traffic"] == {"used_bytes": None, "limit_bytes": None, "resets_on": None}
    assert data["server"]["client_stage"] == "uat"


def days(server, values):
    for age, value in enumerate(reversed(values), start=1):
        day = (NOW - timedelta(days=age)).date()
        MetricDay.objects.create(server=server, day=day, samples=1, stats={"disk_pct_max": [value, value, value]})


@pytest.mark.parametrize(
    ("values", "status_code", "left"),
    [
        ([60, 61, 62], "not_enough_data", None),
        ([60 + n for n in range(10)], "growing", 11),  # 1 % a day; the last mean is 69
        ([50] * 10, "not_growing", None),
        ([85] * 10, "passed", None),
    ],
)
def test_the_storage_forecast(clock, server, values, status_code, left):
    days(server, values)
    forecast = read(reader(clock), server)["resources"]["disk"]["forecast"]
    assert (forecast["status"], forecast["days"], forecast["basis_days"]) == (status_code, left, len(values))


def test_the_forecast_window_is_30_days_today_included(clock, server):
    days(server, [50] * 35)  # ages 1..35
    MetricDay.objects.create(server=server, day=NOW.date(), samples=1, stats={"disk_pct_max": [50, 50, 50]})
    assert read(reader(clock), server)["resources"]["disk"]["forecast"]["basis_days"] == 30


def alert(server, kind="health.down"):
    return notifications.open_alert(
        kind, "warning", subject_type="server", subject_id=server.pk, text="secret alert words"
    )


def test_the_alert_log_needs_an_alert_permission_and_holds_no_text(clock, server):
    alert(server)
    alert(make_server(), "agent.silent")
    assert reader(clock).get(f"/api/servers/{server.pk}/page/alerts/").status_code == 403
    only_alerts = sign_in(clock, "alerts@example.test", {"alerts.view": "all"})
    assert only_alerts.get(f"/api/servers/{server.pk}/page/alerts/").status_code == 403
    actor = sign_in(clock, "both@example.test", {"servers.view": "all", "alerts.view": "all"})
    data = read(actor, server, "page/alerts/")
    assert data["count"] == 1
    assert (data["results"][0]["kind"], data["results"][0]["state"]) == ("health.down", "open")
    assert "secret" not in json.dumps(data)


def test_activity_needs_audit_view(clock, server):
    url = f"/api/servers/{server.pk}/page/activity/"
    assert reader(clock).get(url).status_code == 403
    only_audit = sign_in(clock, "audit@example.test", {"audit.view": "all"})
    assert only_audit.get(url).status_code == 403


def test_activity_is_codes_filtered_to_this_server(clock, server):
    actor = reader(clock, **{"audit.view": "all"})
    alert(server)  # records alert.opened
    other = make_server()
    audit.record("servers.archived", actor=audit.SYSTEM, target_type="server", target_id=other.pk)
    audit.record(
        "server.ssh_key_destroyed", actor=audit.SYSTEM, target_type="server", target_id=server.pk,
        details={"reason": "rotated", "kind": "ssh_edtech_ops"},
    )  # fmt: skip
    audit.record(
        "deployment.cancelled", actor=audit.SYSTEM, target_type="deployment", target_id="d-1",
        details={"server_id": str(server.pk), "tag": "v1.3.1"},
    )  # fmt: skip
    BackupRun.objects.create(server=server, kind="nightly", stamp=NOW, ok=True, size_bytes=10, reported_at=NOW)
    data = read(actor, server, "page/activity/")
    names = sorted(item["code"] for item in data["results"])
    assert names == ["alert.opened", "backup.finished", "deployment.cancelled", "server.ssh_key_destroyed"]
    assert data["has_more"] is False
    items = {item["code"]: item for item in data["results"]}
    assert items["deployment.cancelled"]["params"] == {"tag": "v1.3.1", "deployment_id": "d-1"}
    assert "reason" not in items["server.ssh_key_destroyed"]["params"]
    assert "secret" not in json.dumps(data)
    for chosen, expected in (("deploy", "deployment.cancelled"), ("access", "server.ssh_key_destroyed")):
        assert [i["code"] for i in read(actor, server, f"page/activity/?filter={chosen}")["results"]] == [expected]
    assert [i["code"] for i in read(actor, server, "page/activity/?filter=backup")["results"]] == ["backup.finished"]
    assert actor.get(f"/api/servers/{server.pk}/page/activity/?filter=x").status_code == 400


def test_activity_with_own_scope_shows_only_own_events(clock, server):
    actor = reader(clock, **{"audit.view": "own"})
    audit.record("servers.archived", actor=audit.SYSTEM, target_type="server", target_id=server.pk)
    audit.record("servers.restored", actor=actor.user, target_type="server", target_id=server.pk)
    assert [i["code"] for i in read(actor, server, "page/activity/")["results"]] == ["servers.restored"]


def test_activity_pages(clock, server):
    actor = reader(clock, **{"audit.view": "all"})
    for n in range(23):
        at = NOW - timedelta(hours=n)
        BackupRun.objects.create(server=server, kind="nightly", stamp=at, ok=True, reported_at=at)
    first = read(actor, server, "page/activity/")
    second = read(actor, server, "page/activity/?page=2")
    assert (len(first["results"]), first["has_more"], len(second["results"]), second["has_more"]) == (
        20,
        True,
        3,
        False,
    )


def test_response_time_series_and_dump_backups(clock, server):
    actor = reader(clock)
    for seconds, ms, ok in ((20, 100, True), (80, 200, True), (100, 9000, False)):
        ProbeSample.objects.create(
            server=server, at=NOW - timedelta(seconds=seconds), api_ok=ok, api_ms=ms, site_ok=True, dashboard_ok=True
        )
    for query in ("", "?range=7d"):
        series = read(actor, server, f"page/metrics/{query}")["series"]
        assert [v for v in series["response_ms"] if v is not None] == [150.0]
    for kind in ("nightly", "predeploy", "offsite"):
        BackupRun.objects.create(server=server, kind=kind, stamp=NOW, ok=True, reported_at=NOW)
    data = read(actor, server, "page/backups/?kind=dump")
    assert sorted(r["kind"] for r in data["results"]) == ["nightly", "predeploy"]
    assert data["retention_days"] is None and data["results"][0]["trigger"] is None


# --- no N+1 ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["page/alerts/", "page/activity/"])
def test_the_query_count_does_not_grow_with_the_rows(clock, server, path):
    actor = reader(clock, **{"alerts.view": "all", "audit.view": "all"})

    def add(n):
        notifications.open_alert(
            "health.down", "warning", subject_type="server", subject_id=server.pk, text="x", dedupe=f"n1:{n}"
        )
        audit.record("servers.restored", actor=actor.user, target_type="server", target_id=server.pk)
        at = NOW - timedelta(hours=n)
        BackupRun.objects.create(server=server, kind="nightly", stamp=at, ok=True, reported_at=at)

    add(0)
    read(actor, server, path)  # warm: session and permission caches
    with CaptureQueriesContext(connection) as small:
        first = read(actor, server, path)
    for n in range(1, 8):
        add(n)
    with CaptureQueriesContext(connection) as large:
        second = read(actor, server, path)
    assert len(second["results"]) > len(first["results"])
    assert len(large) == len(small)
