"""The probe cycle (observability O1): streaks, samples, uptime, the down rule and its outages, the TLS and renewal
rules, muting in maintenance, and that a critical alert is opened once and never lost."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from audit import services as audit
from fleet import services as fleet
from fleet.models import Client, MaintenanceWindow, Server
from monitoring import services
from monitoring.models import Outage, ProbeSample, ServerHealth, UptimeDay
from notifications import services as alerts
from notifications.models import Alert, Notification, Severity, Subject

from .conftest import DOMAIN, IP, cert, http, make_client, make_server

pytestmark = pytest.mark.django_db
T0 = datetime(2027, 3, 1, 10, 0, tzinfo=UTC)


def minute(n: int) -> datetime:
    return T0 + timedelta(minutes=n)


@pytest.fixture(autouse=True)
def _pinned(net):
    net.now = T0


@pytest.fixture
def server(db):
    client = make_client(domain=DOMAIN)
    return make_server(client=client, status="ready", address=IP)


def health(server) -> ServerHealth:
    return ServerHealth.objects.get(server=server)  # guard: unscoped-ok: test


def open_alerts(kind=None):
    rows = Alert.objects.filter(resolved_at__isnull=True)  # guard: unscoped-ok: test
    return list(rows.filter(kind=kind) if kind else rows)


def cycles(net, start: int, count: int) -> None:
    for n in range(start, start + count):
        services.run_cycle(minute(n))


def test_a_healthy_server_is_ok_with_a_sample_and_uptime_and_no_alert(net, server):
    net.healthy()
    assert services.run_cycle(minute(0)) == 1
    row = health(server)
    assert (row.state, row.down, row.target_error, row.last_probe_at) == ("ok", False, "", minute(0))
    sample = ProbeSample.objects.get(server=server)  # guard: unscoped-ok: test
    assert sample.api_ok and sample.site_ok and sample.dashboard_ok and sample.api_status == 200
    day = UptimeDay.objects.get(server=server)  # guard: unscoped-ok: test
    assert (day.probed, day.up) == (1, 1)
    assert open_alerts() == []
    assert sorted(net.hosts()) == sorted([f"api.{DOMAIN}", DOMAIN, f"dashboard.{DOMAIN}", f"api.{DOMAIN}"])  # + TLS


def test_flapping_never_reaches_three_in_a_row_and_raises_nothing(net, server):
    net.healthy()
    for n, healthy in enumerate([False, False, True, False, False, True, False, False, True]):
        net.healthy()
        if not healthy:
            net.fail(kinds=("api",))
        services.run_cycle(minute(n))
    assert open_alerts() == [] and not Outage.objects.exists()  # guard: unscoped-ok: test
    day = UptimeDay.objects.get(server=server)  # guard: unscoped-ok: test
    assert (day.probed, day.up) == (9, 3)
    assert ProbeSample.objects.filter(server=server, api_ok=False).count() == 6  # guard: unscoped-ok: test


def test_three_failures_open_one_critical_alert_once_and_two_answers_resolve_it(net, server):
    net.healthy()
    services.run_cycle(minute(0))
    net.fail(kinds=("api",))
    cycles(net, 1, 2)
    assert open_alerts() == [] and health(server).state == "ok"  # two failures: recorded only
    services.run_cycle(minute(3))
    (alert,) = open_alerts("health.down")
    assert (alert.severity, alert.subject_type, alert.subject_id) == ("critical", "server", server.pk)
    assert "API health check has failed 3 checks in a row since 2027-03-01 10:01 UTC (status)" in alert.text
    assert server.label in alert.text and server.client.name in alert.text
    row = health(server)
    assert (row.state, row.down, row.since) == ("down", True, minute(3))
    outage = Outage.objects.get(server=server)  # guard: unscoped-ok: test
    assert (outage.started_at, outage.ended_at, outage.probe) == (minute(1), None, "api")
    queued = Notification.objects.filter(alert=alert).count()  # guard: unscoped-ok: test
    assert queued >= 1  # queued for delivery (3a decides the channels)
    cycles(net, 4, 5)  # still down: no new alert, no new message
    assert open_alerts("health.down") == [alert]
    assert Notification.objects.filter(alert=alert).count() == queued  # guard: unscoped-ok: test
    net.healthy()
    services.run_cycle(minute(9))
    assert open_alerts("health.down") == [alert]  # one answer is not enough
    services.run_cycle(minute(10))
    assert open_alerts("health.down") == []
    alert.refresh_from_db()
    assert alert.resolved_at is not None
    outage.refresh_from_db()
    assert outage.ended_at == minute(10)
    assert health(server).state == "ok"


def test_a_server_that_is_off_is_down_whatever_the_failure(net, server):
    net.connect_error = ConnectionRefusedError("refused")
    cycles(net, 0, 3)
    (alert,) = open_alerts("health.down")
    assert "(connect)" in alert.text
    assert health(server).api_error == "connect"


def test_maintenance_mutes_the_down_alert_and_its_end_brings_it(net, server, clock):
    manager = __import__("tests.rbac.conftest", fromlist=["sign_in"]).sign_in(
        clock, "ops@example.test", {"servers.manage": "all"}
    )
    until = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    response = manager.send(
        "post", f"/api/servers/{server.pk}/maintenance/start/", {"version": 1, "reason": "disk", "until": until}
    )
    assert response.status_code == 200, response.content
    MaintenanceWindow.objects.filter(server=server).update(  # guard: unscoped-ok: test (the window on the test clock)
        started_at=T0 - timedelta(hours=1), planned_end=T0 + timedelta(hours=2)
    )
    net.healthy()
    net.fail()
    cycles(net, 0, 5)
    row = health(server)
    assert (row.state, row.down) == ("maintenance", True)
    assert open_alerts() == []  # muted
    assert Outage.objects.filter(server=server, ended_at__isnull=True).exists()  # guard: unscoped-ok: test
    window = MaintenanceWindow.objects.get(server=server)  # guard: unscoped-ok: test
    assert fleet.end_expired_maintenance(now=window.planned_end + timedelta(seconds=1)) == 1
    server.refresh_from_db()
    assert server.status == "ready"
    services.run_cycle(minute(6))
    (alert,) = open_alerts("health.down")  # the condition is still true: it alerts now
    assert alert.severity == "critical"


def test_an_open_alert_stays_open_in_maintenance_and_recovery_still_resolves_it(net, server):
    net.healthy()
    net.fail()
    cycles(net, 0, 3)
    (alert,) = open_alerts("health.down")
    Server.objects.filter(pk=server.pk).update(status="maintenance")  # guard: unscoped-ok: test
    cycles(net, 3, 2)
    assert open_alerts("health.down") == [alert]
    net.healthy()
    cycles(net, 5, 2)
    assert open_alerts("health.down") == []  # resolving is never muted


def test_tls_expiry_warns_then_escalates_and_a_renewed_certificate_resolves(net, server):
    net.healthy(days=10)
    services.run_cycle(minute(0))
    (alert,) = open_alerts("tls.expiry")
    assert alert.severity == "warning" and "expires in" in alert.text
    services.run_cycle(minute(1))
    assert len([c for c in net.connections if c["host"] == f"api.{DOMAIN}"]) == 3  # TLS read once a day only
    net.certs[f"api.{DOMAIN}"] = cert(DOMAIN, days=2, now=T0 + timedelta(days=1))
    services.run_cycle(T0 + timedelta(days=1, minutes=1))
    (alert,) = open_alerts("tls.expiry")
    assert alert.severity == "critical"  # escalated, the same alert
    net.certs[f"api.{DOMAIN}"] = cert(DOMAIN, days=80, now=T0 + timedelta(days=2))
    services.run_cycle(T0 + timedelta(days=2, minutes=2))
    assert open_alerts("tls.expiry") == []


def test_a_certificate_that_misses_a_name_is_a_warning(net, server):
    net.healthy()
    net.certs[f"api.{DOMAIN}"] = cert(DOMAIN, names=[DOMAIN, f"api.{DOMAIN}", f"dashboard.{DOMAIN}"], now=T0)
    services.run_cycle(minute(0))
    (alert,) = open_alerts("tls.names")
    assert alert.severity == "warning" and f"www.{DOMAIN}" in alert.text
    assert health(server).tls_missing == [f"www.{DOMAIN}"]


def maintenance(server, hours: float = 2) -> MaintenanceWindow:
    Server.objects.filter(pk=server.pk).update(status="maintenance")  # guard: unscoped-ok: test
    return MaintenanceWindow.objects.create(  # guard: unscoped-ok: test
        server=server, started_at=T0 - timedelta(minutes=5), planned_end=T0 + timedelta(hours=hours), reason="x"
    )


def test_tls_alerts_are_muted_in_maintenance(net, server):
    window = maintenance(server)
    net.healthy(days=1)
    services.run_cycle(minute(0))
    assert open_alerts() == []
    MaintenanceWindow.objects.filter(pk=window.pk).update(ended_at=minute(1))  # guard: unscoped-ok: test
    Server.objects.filter(pk=server.pk).update(status="ready")  # guard: unscoped-ok: test
    services.run_cycle(minute(1))
    assert open_alerts("tls.expiry")[0].severity == "critical"


@pytest.mark.parametrize(
    ("days", "severity"), [(30, None), (14, "warning"), (4, "warning"), (3, "critical"), (-2, "critical")]
)
def test_renewal_dates_warn_and_then_turn_critical(net, server, days, severity):
    net.healthy()
    Server.objects.filter(pk=server.pk).update(renewal_date=(T0 + timedelta(days=days)).date())  # guard: unscoped-ok
    services.run_cycle(minute(0))
    found = open_alerts("renewal.due")
    assert [alert.severity for alert in found] == ([severity] if severity else [])
    if days < 0:
        assert "has passed" in found[0].text


def test_renewal_is_watched_for_provisioned_servers_and_cleared_when_the_date_moves(net, db):
    net.healthy()
    server = make_server(status="provisioned", renewal_date=(T0 + timedelta(days=5)).date())
    services.run_cycle(minute(0))
    assert open_alerts("renewal.due")[0].severity == "warning"
    assert net.connections == []  # not probed: only ready and maintenance servers are
    Server.objects.filter(pk=server.pk).update(renewal_date=(T0 + timedelta(days=60)).date())  # guard: unscoped-ok
    services.run_cycle(minute(1))
    assert open_alerts("renewal.due") == []


@pytest.mark.parametrize(
    ("address", "domain", "expected"),
    [(IP, "", "no_domain"), ("10.0.0.5", DOMAIN, "not_public"), ("legacy-host.example.test", DOMAIN, "no_ip")],
)
def test_a_server_without_a_probe_target_is_unknown_and_never_contacted(net, db, address, domain, expected):
    client = make_client(domain=domain)
    server = make_server(client=client, status="ready")
    Server.objects.filter(pk=server.pk).update(address=address)  # guard: unscoped-ok: a row from before O1
    services.run_cycle(minute(0))
    row = health(server)
    assert (row.state, row.target_error) == ("unknown", expected)
    assert net.connections == []
    # a ready server the probe cannot watch is a warning, never a silence (PR #30 note 3)
    (alert,) = open_alerts()
    assert (alert.kind, alert.severity) == (services.NO_TARGET, "warning") and address not in alert.text
    Server.objects.filter(pk=server.pk).update(address=IP)  # guard: unscoped-ok: test
    Client.objects.filter(pk=client.pk).update(domain=DOMAIN)  # guard: unscoped-ok: test
    net.healthy()
    services.run_cycle(minute(1))
    assert open_alerts() == []


def test_a_server_that_leaves_the_probe_set_has_its_alerts_resolved(net, server):
    net.fail()
    net.healthy(days=60)
    net.fail()
    cycles(net, 0, 3)
    assert open_alerts("health.down")
    Server.objects.filter(pk=server.pk).update(archived_at=T0)  # guard: unscoped-ok: test
    services.run_cycle(minute(4))
    assert open_alerts() == []
    assert not Outage.objects.filter(ended_at__isnull=True).exists()  # guard: unscoped-ok: test


def test_a_server_that_leaves_the_probe_set_has_every_kind_of_its_alerts_resolved(net, server):
    """PR #30 note 4: maintenance.excess, the no-target warning, the agent kinds and the report rules too."""
    kinds = [services.MAINTENANCE_EXCESS, services.NO_TARGET, "agent.refused", "clock.skew", "rule.cpu", "backup.stale"]
    for kind in kinds:
        alerts.open_alert(kind, Severity.WARNING, subject_type=Subject.SERVER, subject_id=server.pk, text="x")
    Server.objects.filter(pk=server.pk).update(archived_at=T0)  # guard: unscoped-ok: test
    services.run_cycle(minute(0))
    assert open_alerts() == []


def test_the_sweep_rereads_the_status_under_the_lock_and_spares_a_server_just_made_ready(net, server, monkeypatch):
    """PR #32 note 2: the sweep listed the server while it was provisioned; it was made ready before the sweep took
    its health lock. Its alert (opened in that moment) stays open and its health is left to the next cycle."""
    Server.objects.filter(pk=server.pk).update(status="provisioned")  # guard: unscoped-ok: test
    alerts.open_alert("rule.cpu", Severity.WARNING, subject_type=Subject.SERVER, subject_id=server.pk, text="x")
    ServerHealth.objects.create(server=server, state="ok", rules={"cpu": {"level": "warning"}})  # guard: unscoped-ok
    real = services._health

    def promoted_meanwhile(server_id):
        Server.objects.filter(pk=server_id).update(status="ready")  # guard: unscoped-ok: test (another request)
        return real(server_id)

    monkeypatch.setattr(services, "_health", promoted_meanwhile)
    services._sweep_others(set(), minute(0))
    assert [alert.kind for alert in open_alerts()] == ["rule.cpu"]
    row = health(server)
    assert row.state == "ok" and row.rules == {"cpu": {"level": "warning"}}


def test_the_sweep_still_closes_a_server_that_stays_out_of_the_probe_set(net, server):
    Server.objects.filter(pk=server.pk).update(status="provisioned")  # guard: unscoped-ok: test
    alerts.open_alert("rule.cpu", Severity.WARNING, subject_type=Subject.SERVER, subject_id=server.pk, text="x")
    services._sweep_others(set(), minute(0))
    assert open_alerts() == []


def test_the_sweep_resets_the_rule_state_with_the_alerts(net, server):
    """PR #32 note 7: a server back after a long absence starts every rule afresh: its first report cannot open
    critical on a level (and a 'since') it held before it left."""
    held = {"level": "critical", "value": 99.0, "warn_since": "2027-01-01T00:00:00+00:00"}
    ServerHealth.objects.create(server=server, state="ok", rules={"cpu": held})  # guard: unscoped-ok: test
    alerts.open_alert("rule.cpu", Severity.CRITICAL, subject_type=Subject.SERVER, subject_id=server.pk, text="x")
    Server.objects.filter(pk=server.pk).update(status="provisioned")  # guard: unscoped-ok: test
    services.run_cycle(minute(0))
    row = health(server)
    assert open_alerts() == [] and row.rules == {} and row.state == "unknown"


def test_the_probe_queue_starts_one_place_further_each_minute(net, db, monkeypatch):
    """PR #30 note 1: when the budget runs out, it is not always the same servers at the end of the queue."""
    for n in range(3):
        make_server(client=make_client(domain=f"c{n}.example.test"), status="ready", address=f"11.0.0.{n + 2}")
    orders = []

    def record(probed, due):
        orders.append([target.server_id for target in probed])
        return {}, {target.server_id for target in probed}

    monkeypatch.setattr(services, "_probe_all", record)
    services.run_cycle(minute(0))
    services.run_cycle(minute(1))
    first, second = orders
    assert sorted(first) == sorted(second) and second == first[1:] + first[:1]


def test_one_failing_server_does_not_stop_the_others(net, db, monkeypatch):
    first = make_server(client=make_client(domain=DOMAIN), status="ready", address=IP)
    other_domain = "client-b.example.test"
    second = make_server(client=make_client(domain=other_domain), status="ready", address="11.0.0.2")
    net.healthy()
    net.healthy(other_domain)
    real = services._record

    def broken(target, outcome, now):
        if target.server_id == first.pk:
            raise RuntimeError("boom")
        return real(target, outcome, now)

    monkeypatch.setattr(services, "_record", broken)
    services.run_cycle(minute(0))
    assert health(second).state == "ok"
    assert not ServerHealth.objects.filter(server=first).exists()  # guard: unscoped-ok: test (rolled back)


def test_more_than_48_hours_of_maintenance_in_a_week_warns_and_is_never_muted(net, server):
    net.healthy()
    for day in range(3):
        start = T0 - timedelta(days=day + 1)
        MaintenanceWindow.objects.create(  # guard: unscoped-ok: test
            server=server,
            started_at=start,
            planned_end=start + timedelta(hours=20),
            ended_at=start + timedelta(hours=20),
            reason="x",
        )
    Server.objects.filter(pk=server.pk).update(status="maintenance")  # guard: unscoped-ok: test
    services.run_cycle(minute(0))
    (alert,) = open_alerts("maintenance.excess")
    assert alert.severity == "warning" and "60 hours" in alert.text


def test_old_samples_are_pruned_after_thirty_days(net, server):
    net.healthy()
    services.run_cycle(T0 - timedelta(days=31))
    services.run_cycle(T0 - timedelta(days=29))
    assert services.prune(now=T0) == 1
    assert ProbeSample.objects.count() == 1  # guard: unscoped-ok: test


def test_the_alert_text_never_holds_a_credential_or_an_address(net, server):
    net.fail(answer=http(500, b"secret-looking body"))
    net.healthy(days=60)
    net.fail(answer=http(500, b"secret-looking body"))
    cycles(net, 0, 3)
    (alert,) = open_alerts("health.down")
    assert IP not in alert.text and "secret-looking" not in alert.text
    assert audit.SYSTEM  # alert events are recorded by the system actor (3a)


def test_a_stalled_probe_never_holds_the_cycle_or_the_other_servers(net, db, monkeypatch):
    """The cycle waits CYCLE_BUDGET at most: a probe still running then counts as a timeout, and every other server is
    recorded and alerted as usual."""
    import threading
    import time as _time

    slow = make_server(client=make_client(domain=DOMAIN), status="ready", address=IP)
    other_domain = "client-b.example.test"
    fast = make_server(client=make_client(domain=other_domain), status="ready", address="11.0.0.2")
    net.healthy()
    net.healthy(other_domain)
    release = threading.Event()
    real = services.probes.probe

    def probe(address, domain, kind):
        if address == IP:
            release.wait(5)  # stalls past the budget
        return real(address, domain, kind)

    monkeypatch.setattr(services.probes, "probe", probe)
    monkeypatch.setattr(services, "CYCLE_BUDGET", timedelta(seconds=0.3))
    started = _time.monotonic()
    for n in range(3):
        services.run_cycle(minute(n))
    release.set()
    assert _time.monotonic() - started < 4
    assert health(fast).state == "ok"
    row = health(slow)
    assert (row.api_error, row.state) == ("timeout", "down")
    assert [a.subject_id for a in open_alerts("health.down")] == [slow.pk]


def test_a_window_past_its_end_mutes_nothing_even_if_the_expiry_sweep_did_not_run(net, server):
    """Defence in depth: muting follows the window's planned end, not only the server's status."""
    net.healthy()
    net.fail()
    start = T0 - timedelta(hours=3)
    MaintenanceWindow.objects.create(  # guard: unscoped-ok: test
        server=server, started_at=start, planned_end=T0 - timedelta(minutes=1), reason="x"
    )
    Server.objects.filter(pk=server.pk).update(status="maintenance")  # guard: unscoped-ok: test (sweep never ran)
    cycles(net, 0, 3)
    assert open_alerts("health.down")[0].severity == "critical"
