"""The rules on report data (observability O3): sustained times, escalation, clearing with hysteresis, duration rules,
backups, ports, drift and muting, through the ingest endpoint with faked reports (the platform agent does not exist)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.cache import cache

from fleet.models import MaintenanceWindow, Server
from monitoring import ingest, rules, tokens
from monitoring.models import AlertRule, BackupRun, ServerHealth
from notifications.models import Alert

from .conftest import IP, make_client, make_server
from .test_ingest import T0, Clock, post, report

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def now(monkeypatch):
    cache.clear()
    clock = Clock()
    monkeypatch.setattr(ingest, "_now", clock)
    return clock


@pytest.fixture
def server(db):
    return make_server(client=make_client(), status="ready", address=IP, vcpu=4, ram_mb=8192, disk_gb=80)


@pytest.fixture
def bearer(server):
    return tokens._new(server, None).bearer


class Agent:
    """Posts one live report a minute, like the agent will."""

    def __init__(self, client, server, bearer, now):
        self.client, self.server, self.bearer, self.now, self.seq = client, server, bearer, now, 0

    def send(self, minute: float, change=None):
        self.seq += 1
        self.now.now = T0 + timedelta(minutes=minute)
        body = report(self.server, self.seq, at=self.now.now)
        if change:
            change(body)
        response = post(self.client, self.bearer, body)
        assert response.status_code == 204, response.content
        return response


@pytest.fixture
def agent(client, server, bearer, now):
    return Agent(client, server, bearer, now)


def open_alerts(kind):
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))  # guard: unscoped-ok: test


def severity(kind):
    found = open_alerts(kind)
    return found[0].severity if found else None


def cpu(value):
    return lambda body: body["host"].update(cpu_pct=value)


def state(server, key):
    return ServerHealth.objects.get(server=server).rules[key]  # guard: unscoped-ok: test


# --- the step function -----------------------------------------------------------------------------------------------


def test_a_level_must_hold_for_the_sustained_time():
    rule, limit = rules.RULES["cpu"], rules.default(rules.RULES["cpu"])
    first = T0
    s, sev, clear = rules.step(rule, limit, {}, 90, first)
    assert (s["level"], sev, clear) == ("warning", None, False)
    s, sev, _ = rules.step(rule, limit, s, 90, first + timedelta(minutes=4, seconds=59))
    assert sev is None
    s, sev, _ = rules.step(rule, limit, s, 96, first + timedelta(minutes=5))
    assert sev == "warning"  # warning held 5 min; critical has just begun
    s, sev, _ = rules.step(rule, limit, s, 96, first + timedelta(minutes=10))
    assert sev == "critical"


def test_a_null_value_changes_nothing():
    rule, limit = rules.RULES["cpu"], rules.default(rules.RULES["cpu"])
    s, _, _ = rules.step(rule, limit, {}, 90, T0)
    assert rules.step(rule, limit, s, None, T0 + timedelta(minutes=9)) == (s, None, False)


def test_lower_is_worse_for_the_cache_hit_ratio():
    rule, limit = rules.RULES["db_cache_hit"], rules.default(rules.RULES["db_cache_hit"])
    assert rules.level(rule, limit, 99) == "ok"
    assert rules.level(rule, limit, 94) == "warning"
    assert rules.level(rule, limit, 89) == "critical"


def test_every_default_is_inside_its_own_bounds():
    from monitoring import limits

    for rule in rules.RULES.values():
        default = rules.default(rule)
        limits.check(rule, default.warning, default.critical, default.sustained)


# --- through the endpoint --------------------------------------------------------------------------------------------


def test_cpu_opens_after_5_minutes_escalates_and_clears_after_the_clear_time(agent, server):
    agent.send(0, cpu(90))
    agent.send(4, cpu(90))
    assert severity("rule.cpu") is None  # a spike, not yet sustained
    agent.send(5, cpu(90))
    assert severity("rule.cpu") == "warning"
    for minute in range(6, 11):
        agent.send(minute, cpu(97))
    assert severity("rule.cpu") == "warning"  # critical since minute 6: not yet 5 minutes
    agent.send(11, cpu(97))
    assert severity("rule.cpu") == "critical"
    assert "97" in open_alerts("rule.cpu")[0].text
    agent.send(12, cpu(10))
    agent.send(16, cpu(10))
    assert severity("rule.cpu") == "critical"  # under the warning for 4 minutes: still open
    agent.send(17, cpu(10))
    assert severity("rule.cpu") is None


def test_disk_alerts_on_the_first_report_and_clears_on_the_first_good_one(agent):
    def disk(percent):
        def change(body):
            mount = body["host"]["mounts"][0]
            mount.update(total=100 * 2**30, used=percent * 2**30)

        return change

    agent.send(0, disk(92))
    assert severity("rule.disk") == "critical"
    agent.send(1, disk(10))
    assert severity("rule.disk") is None


def test_a_database_not_connected_is_critical_after_2_minutes(agent):
    down = lambda body: body["database"].update(connected=False)  # noqa: E731
    agent.send(0, down)
    agent.send(1, down)
    assert severity("rule.db_down") is None
    agent.send(2, down)
    assert severity("rule.db_down") == "critical"


def test_an_unexpected_public_port_is_critical_at_once(agent):
    agent.send(0, lambda body: body["security"].update(public_ports=[22, 80, 443, 5432]))
    alert = open_alerts("rule.public_port")[0]
    assert alert.severity == "critical"
    agent.send(1, lambda body: body["security"].update(public_ports=[22, 443]))
    assert severity("rule.public_port") is None


def test_pending_security_updates_warn_after_7_days_and_turn_critical_after_30(agent):
    updates = lambda body: body["security"].update(security_updates=3)  # noqa: E731
    agent.send(0, updates)
    agent.send(7 * 24 * 60 - 1, updates)
    assert severity("rule.security_updates") is None
    agent.send(7 * 24 * 60, updates)
    assert severity("rule.security_updates") == "warning"
    agent.send(30 * 24 * 60, updates)
    assert severity("rule.security_updates") == "critical"
    agent.send(30 * 24 * 60 + 1, lambda body: body["security"].update(security_updates=0))
    assert severity("rule.security_updates") is None


def test_rules_are_muted_in_maintenance_but_a_failed_backup_is_not(agent, server):
    Server.objects.filter(pk=server.pk).update(status="maintenance")  # guard: unscoped-ok: test
    MaintenanceWindow.objects.create(  # guard: unscoped-ok: test
        server=server, started_at=T0 - timedelta(minutes=5), planned_end=T0 + timedelta(hours=2), reason="x"
    )

    def bad(body):
        body["security"]["public_ports"] = [22, 8080]
        body["backups"] = [{**body["backups"][0], "ok": False}]

    agent.send(0, bad)
    assert severity("rule.public_port") is None and state(server, "public_port")["muted"] is True
    assert severity(rules.BACKUP_FAILED) == "critical"  # never muted


def test_a_failed_backup_clears_when_the_newest_run_of_that_kind_is_ok(agent):
    agent.send(0, lambda body: body.update(backups=[{**body["backups"][0], "ok": False}]))
    assert severity(rules.BACKUP_FAILED) == "critical"
    later = lambda body: body.update(backups=[{**body["backups"][0], "stamp": "2027-03-02T02:00:00Z"}])  # noqa: E731
    agent.send(1, later)
    assert severity(rules.BACKUP_FAILED) is None


def test_a_report_that_leaves_out_the_failed_kind_does_not_clear_it(agent):
    agent.send(0, lambda body: body.update(backups=[{**body["backups"][0], "kind": "nightly", "ok": False}]))
    assert severity(rules.BACKUP_FAILED) == "critical"
    offsite = lambda body: body.update(  # noqa: E731
        backups=[{**body["backups"][0], "kind": "offsite", "ok": True, "stamp": "2027-03-02T03:00:00Z"}]
    )
    agent.send(1, offsite)
    assert severity(rules.BACKUP_FAILED) == "critical"  # the nightly's newest run is still the failed one


def test_an_empty_container_list_is_unknown_and_never_clears(agent):
    def down(body):
        body["containers"] = [{**body["containers"][0], "state": "exited"}]

    for minute in (0, 1, 2):
        agent.send(minute, down)
    assert severity("rule.containers_down") == "critical"
    for minute in range(3, 10):
        agent.send(minute, lambda body: body.update(containers=[]))
    assert severity("rule.containers_down") == "critical"


def test_no_ok_nightly_backup_for_26_hours_is_critical_after_the_first_26_hours(agent, server):
    no_backups = lambda body: body.update(backups=[])  # noqa: E731
    agent.send(0, no_backups)
    agent.send(25 * 60, no_backups)
    assert severity(rules.BACKUP_STALE) is None  # grace: the first 26 h after the first report
    agent.send(26 * 60, no_backups)
    assert severity(rules.BACKUP_STALE) == "critical"
    BackupRun.objects.create(  # guard: unscoped-ok: test
        server=server, kind="nightly", stamp=T0 + timedelta(hours=26), ok=True, reported_at=T0
    )
    agent.send(26 * 60 + 1, no_backups)
    assert severity(rules.BACKUP_STALE) is None


def test_drift_marks_entered_and_reported_inventory_apart_by_more_than_10_percent(agent, server):
    def reported(body):
        body["host"].update(cores=8, mem_total=8192 * 2**20)
        body["host"]["mounts"][0].update(path="/", total=79 * 2**30)

    agent.send(0, reported)
    drift = ServerHealth.objects.get(server=server).drift  # guard: unscoped-ok: test
    assert drift == {"vcpu": {"entered": 4, "reported": 8}}


def test_a_late_report_is_never_evaluated(agent, client, bearer, server, now):
    agent.send(0)
    now.now = T0 + timedelta(minutes=1)
    late = report(server, 2, at=now.now, late=True, age=60)
    late["security"]["public_ports"] = [9999]
    assert post(client, bearer, late).status_code == 204
    assert severity("rule.public_port") is None


def test_a_server_override_wins_over_the_fleet_value_and_the_default(agent, server):
    AlertRule.objects.create(rule="cpu", warning=60, critical=70, sustained=0)  # guard: unscoped-ok: test
    agent.send(0, cpu(65))
    assert severity("rule.cpu") == "warning"
    AlertRule.objects.create(rule="cpu", server=server, warning=90, critical=99, sustained=0)  # guard: unscoped-ok
    agent.send(1, cpu(65))
    assert severity("rule.cpu") is None


# --- edtech-report/2: backup-session rules and unknown ports ---------------------------------------------------------


def v2(**database):
    """The report as edtech-report/2: the three backup values (null unless given) and any other change."""

    def change(body):
        body["schema"] = "edtech-report/2"
        body["database"].update(backup_role_dedicated=None, backup_session_s=None, backup_overdue=None)
        body["database"].update(database)

    return change


def v2_ports(ports):
    def change(body):
        v2()(body)
        body["security"]["public_ports"] = ports

    return change


BACKUP_RULES = [
    ("backup_role", {"backup_role_dedicated": False}, {"backup_role_dedicated": True}),
    ("backup_overdue", {"backup_role_dedicated": True, "backup_overdue": True}, {"backup_overdue": False}),
    (
        "backup_session",
        {"backup_role_dedicated": True, "backup_session_s": 6 * 3600},
        {"backup_role_dedicated": True, "backup_session_s": 600},
    ),
]


@pytest.mark.parametrize(("key", "bad", "good"), BACKUP_RULES, ids=[row[0] for row in BACKUP_RULES])
def test_a_backup_rule_warns_after_5_minutes_and_clears_after_5_good_minutes(agent, key, bad, good):
    kind = f"rule.{key}"
    for minute in range(5):
        agent.send(minute, v2(**bad))
    assert severity(kind) is None  # not yet sustained: a spike opens nothing
    agent.send(5, v2(**bad))
    assert severity(kind) == "warning"  # warning only: there is no critical level
    agent.send(30, v2(**bad))
    assert severity(kind) == "warning"
    agent.send(31, v2(**good))
    agent.send(35, v2(**good))
    assert severity(kind) == "warning"  # good for 4 minutes: still open
    agent.send(36, v2(**good))
    assert severity(kind) is None


@pytest.mark.parametrize(("key", "bad", "good"), BACKUP_RULES, ids=[row[0] for row in BACKUP_RULES])
def test_a_null_backup_value_neither_clears_nor_raises(agent, server, key, bad, good):
    kind = f"rule.{key}"
    for minute in range(6):
        agent.send(minute, v2(**bad))
    assert severity(kind) == "warning"
    for minute in range(6, 20):
        agent.send(minute, v2())  # every backup value null: unknown
    assert severity(kind) == "warning"
    for minute in range(20, 30):
        agent.send(minute)  # an edtech-report/1 report: the values are absent, read as null
    assert severity(kind) == "warning"
    assert state(server, key)["level"] == "warning"


def test_a_null_backup_value_never_opens_a_backup_alert(agent):
    for minute in range(10):
        agent.send(minute, v2())
    for minute in range(10, 20):
        agent.send(minute)
    assert [severity(f"rule.{key}") for key, _, _ in BACKUP_RULES] == [None, None, None]


def test_a_backup_role_that_is_dedicated_is_fine(agent):
    for minute in range(10):
        agent.send(minute, v2(backup_role_dedicated=True, backup_session_s=None, backup_overdue=False))
    assert [severity(f"rule.{key}") for key, _, _ in BACKUP_RULES] == [None, None, None]


def test_a_backup_session_under_6_hours_is_fine_and_6_hours_is_the_line():
    rule, limit = rules.RULES["backup_session"], rules.default(rules.RULES["backup_session"])
    assert rules.level(rule, limit, 6 * 3600 - 1) == "ok"
    assert rules.level(rule, limit, 6 * 3600) == "warning"
    assert rules.level(rule, limit, 10**9) == "warning"  # no critical level


def test_a_backup_session_alert_clears_when_the_session_ends(agent):
    """The platform sends a null session when none is open; with the role known as dedicated that reads as 0."""
    for minute in range(6):
        agent.send(minute, v2(backup_role_dedicated=True, backup_session_s=7 * 3600))
    assert severity("rule.backup_session") == "warning"
    for minute in range(6, 12):
        agent.send(minute, v2(backup_role_dedicated=True, backup_session_s=None, backup_overdue=False))
    assert severity("rule.backup_session") is None


def test_a_null_backup_session_is_unknown_unless_the_role_is_known_dedicated():
    value = rules.RULES["backup_session"].value
    assert value({}, {"backup_session_s": None, "backup_role_dedicated": True}) == 0
    assert value({}, {"backup_session_s": None, "backup_role_dedicated": False}) is None
    assert value({}, {"backup_session_s": None, "backup_role_dedicated": None}) is None
    assert value({}, {}) is None
    assert value({}, {"backup_session_s": 90, "backup_role_dedicated": None}) == 90


def test_backup_session_sustained_time_follows_the_limits(agent, server):
    AlertRule.objects.create(  # guard: unscoped-ok: test
        rule="backup_session", server=server, warning=3600, critical=None, sustained=60
    )
    long = v2(backup_role_dedicated=True, backup_session_s=2 * 3600)
    agent.send(0, long)
    assert severity("rule.backup_session") is None
    agent.send(1, long)
    assert severity("rule.backup_session") == "warning"
    assert "7200 s" in open_alerts("rule.backup_session")[0].text


def test_backup_alerts_name_the_server_and_the_condition(agent):
    for minute in range(6):
        agent.send(minute, v2(backup_role_dedicated=False))
    assert open_alerts("rule.backup_role")[0].text.startswith("Backup role not dedicated on server ")


def test_backup_rules_are_muted_in_maintenance(agent, server):
    Server.objects.filter(pk=server.pk).update(status="maintenance")  # guard: unscoped-ok: test
    MaintenanceWindow.objects.create(  # guard: unscoped-ok: test
        server=server, started_at=T0 - timedelta(minutes=5), planned_end=T0 + timedelta(hours=2), reason="x"
    )
    for minute in range(6):
        agent.send(minute, v2(backup_role_dedicated=False))
    assert severity("rule.backup_role") is None and state(server, "backup_role")["muted"] is True


def test_null_ports_never_clear_an_open_port_alert(agent):
    agent.send(0, v2_ports([22, 80, 443, 5432]))
    assert severity("rule.public_port") == "critical"
    for minute in range(1, 10):
        agent.send(minute, v2_ports(None))
    assert severity("rule.public_port") == "critical"
    agent.send(10, v2_ports([22, 443]))
    assert severity("rule.public_port") is None


def test_null_ports_never_raise_the_port_alert(agent, server):
    for minute in range(5):
        agent.send(minute, v2_ports(None))
    assert severity("rule.public_port") is None
    assert "public_port" not in ServerHealth.objects.get(server=server).rules or (  # guard: unscoped-ok: test
        state(server, "public_port").get("level") is None
    )
