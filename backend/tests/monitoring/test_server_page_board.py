"""The rest of the Server page board: health, security, certificate, storage forecast, the alert log and the activity
feed. Alerts need the alerts page's permission and the feed the audit page's; neither carries free text."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from audit import services as audit
from monitoring import server_activity, status
from monitoring.models import BackupRun, MetricDay, ProbeSample, ServerHealth
from notifications import services as notifications
from tests.deployments.test_server_page import deployment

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
        ([60 + n for n in range(10)], "growing", 10),  # 1 % a day; the last mean, 69, is yesterday's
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


def test_the_forecast_of_a_silent_server_counts_from_its_last_value(clock, server):
    actor = reader(clock)

    def means(ages, value):
        MetricDay.objects.filter(server=server).delete()
        for age in ages:
            day = (NOW - timedelta(days=age)).date()
            MetricDay.objects.create(server=server, day=day, samples=1, stats={"disk_pct_max": [0, value(age), 0]})
        return read(actor, server)["resources"]["disk"]["forecast"]

    assert means(range(10, 20), lambda age: 79 - age)["days"] == 1  # 69 % ten days ago, 1 % a day
    gone = means(range(12, 22), lambda age: 81 - age)  # 69 % twelve days ago: over it by now, or not; nobody knows
    assert (gone["status"], gone["days"]) == ("not_enough_data", None)
    assert means(range(0, 40), lambda age: 50)["basis_days"] == 30  # today included


@pytest.mark.parametrize(("left", "error"), [(-2, "tls_verify"), (5, "timeout"), (0, "")])
def test_the_certificate_card_says_what_the_fleet_list_says(clock, server, left, error):
    """An expired certificate is itself a failed check: its date stays, and the days are negative."""
    health = ServerHealth.objects.create(
        server=server, tls_checked_at=NOW, tls_error=error, tls_not_after=NOW + timedelta(days=left, hours=1)
    )
    actor = reader(clock)
    card = read(actor, server)["certificate"]
    assert (card["days_left"], card["error"]) == (left, error or None) and card["expires_at"]
    health.target_error = "no_domain"  # the domain was cleared: the date is no longer this server's
    health.save()
    card = read(actor, server)["certificate"]
    assert (card["days_left"], card["expires_at"]) == (None, None)


def test_activity_has_the_acknowledgement_of_the_servers_own_alert(clock, server):
    actor = reader(clock, **{"audit.view": "all"})
    for row in (alert(server), alert(make_server())):
        audit.record(
            "alert.acknowledged", actor=actor.user, target_type="alert", target_id=row.pk,
            details={"kind": row.kind, "severity": row.severity},
        )  # fmt: skip
    codes = [item["code"] for item in read(actor, server, "page/activity/")["results"]]
    assert sorted(codes) == ["alert.acknowledged", "alert.opened"]


def test_activity_says_when_it_ends_before_the_oldest(clock, server, monkeypatch):
    monkeypatch.setattr(server_activity, "LAST_PAGE", 2)
    actor = reader(clock, **{"audit.view": "all"})
    for n in range(41):
        at = NOW - timedelta(hours=n)
        BackupRun.objects.create(server=server, kind="nightly", stamp=at, ok=True, reported_at=at)
    pages = [read(actor, server, f"page/activity/?page={page}") for page in (1, 2)]
    assert [(page["has_more"], page["ended_early"]) for page in pages] == [(True, False), (False, True)]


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
    server.client = make_client()
    server.save(update_fields=["client"])
    run = deployment(server, actor)
    audit.record(
        "deployment.cancelled", actor=audit.SYSTEM, target_type="deployment", target_id=run.pk,
        details={"server_id": str(server.pk), "tag": "v1.3.1"},
    )  # fmt: skip
    audit.record(  # its details name no server
        "deployment.approved", actor=actor.user, target_type="deployment", target_id=run.pk, outcome=audit.REFUSED,
        details={"refusal": "self_approval"},
    )  # fmt: skip
    BackupRun.objects.create(server=server, kind="nightly", stamp=NOW, ok=True, size_bytes=10, reported_at=NOW)
    data = read(actor, server, "page/activity/")
    names = sorted(item["code"] for item in data["results"])
    assert names == [
        "alert.opened",
        "backup.finished",
        "deployment.approved",
        "deployment.cancelled",
        "server.ssh_key_destroyed",
    ]
    assert data["has_more"] is False
    items = {item["code"]: item for item in data["results"]}
    assert items["deployment.cancelled"]["params"] == {"tag": "v1.3.1", "deployment_id": str(run.pk)}
    assert items["deployment.approved"]["outcome"] == "refused"
    assert "reason" not in items["server.ssh_key_destroyed"]["params"]
    assert "secret" not in json.dumps(data)
    deploys = ["deployment.approved", "deployment.cancelled"]  # the newest first
    for chosen, expected in (("deploy", deploys), ("access", ["server.ssh_key_destroyed"])):
        assert [i["code"] for i in read(actor, server, f"page/activity/?filter={chosen}")["results"]] == expected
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


def test_a_message_that_work_is_done_is_no_alert_of_the_server(clock, server):
    """The inbox's news about a server (``notifications.services.tell``) is not in its alerts, nor in their count."""
    alert(server)
    assert notifications.tell(
        "server.prepared", subject_type="server", subject_id=server.pk, text="Work done.", dedupe="server.prepared:x"
    )
    actor = sign_in(clock, "both@example.test", {"servers.view": "all", "alerts.view": "all"})
    data = read(actor, server, "page/alerts/")
    assert data["count"] == 1 and [row["kind"] for row in data["results"]] == ["health.down"]


def test_the_page_and_the_list_count_the_same_open_alerts(clock, server):
    row = alert(server)
    other = alert(make_server())
    actor = reader(clock)
    page = read(actor, server)["alerts"]
    assert page == {"critical": 0, "warning": 0, "info": 0, row.severity: 1}
    listed = {item["id"]: item for item in actor.get("/api/monitoring/fleet/").json()["results"]}
    assert listed[str(server.pk)]["alerts"] == page
    type(row).objects.filter(pk=row.pk).update(resolved_at=NOW)  # guard: unscoped-ok: test
    assert sum(read(actor, server)["alerts"].values()) == 0 and other.resolved_at is None


@pytest.mark.parametrize(("ago", "fresh"), [(None, False), (0, True), (180, True), (181, False)])
def test_the_list_says_whether_the_outside_probe_is_fresh(clock, server, ago, fresh):
    if ago is not None:
        ServerHealth.objects.create(server=server, last_probe_at=NOW - timedelta(seconds=ago))
    [row] = reader(clock).get("/api/monitoring/fleet/").json()["results"]
    assert row["probe_fresh"] is fresh


def test_each_activity_has_words(clock, server):
    actor = reader(clock, **{"audit.view": "all"})
    alert(server)
    BackupRun.objects.create(server=server, kind="nightly", stamp=NOW, ok=True, size_bytes=1, reported_at=NOW)
    labels = {item["code"]: item["action_label"] for item in read(actor, server, "page/activity/")["results"]}
    assert labels == {"alert.opened": audit.label_of("alert.opened"), "backup.finished": "Server backup finished"}
    assert labels["alert.opened"] != "alert.opened" and audit.label_of("gone.action") == "gone.action"
