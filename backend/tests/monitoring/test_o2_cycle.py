"""What the probe cycle does with the agent's reports (observability O2): the "agent silent" state and alert, the token
sweeps (an unconfirmed rotation, a server out of service), the ingest alerts that clear with quiet, the hourly and daily
summaries and the retention of every table."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from django.core.cache import cache

from audit.models import AuditEvent
from core.security import constant_time_equals
from fleet.models import MaintenanceWindow, Server
from monitoring import services, tokens
from monitoring.models import (
    BackupRun,
    MetricDay,
    MetricHour,
    ReportSample,
    ReportStream,
    ReportToken,
    RouteStatHour,
    ServerHealth,
)
from notifications import services as alerts
from notifications.models import Alert, Severity, Subject

from .conftest import DOMAIN, IP, make_client, make_server

pytestmark = pytest.mark.django_db
T0 = datetime(2027, 3, 1, 10, 0, tzinfo=UTC)


def minute(n: float) -> datetime:
    return T0 + timedelta(minutes=n)


@pytest.fixture(autouse=True)
def _pinned(net):
    net.now = T0
    cache.clear()


@pytest.fixture
def server(db):
    return make_server(client=make_client(domain=DOMAIN), status="ready", address=IP)


def token(server, *, created=T0, replaces=None) -> ReportToken:
    row = tokens._new(server, None, replaces=replaces).token
    ReportToken.objects.filter(pk=row.pk).update(created_at=created)  # guard: unscoped-ok: test
    row.refresh_from_db()
    return row


def health(server) -> ServerHealth:
    return ServerHealth.objects.get(server=server)  # guard: unscoped-ok: test


def reported(server, at) -> None:
    ServerHealth.objects.filter(server=server).update(last_report_at=at)  # guard: unscoped-ok: test


def open_alerts(kind):
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))  # guard: unscoped-ok: test


# --- the agent's silence ---------------------------------------------------------------------------------------------


def test_no_live_token_means_no_report_is_expected(net, server):
    net.healthy()
    services.run_cycle(minute(120))
    assert health(server).state == "ok" and not open_alerts(services.SILENT)


def test_silence_is_counted_from_the_last_report_or_the_token(net, server):
    net.healthy()
    token(server)
    services.run_cycle(minute(4))
    assert health(server).state == "ok"
    services.run_cycle(minute(5))
    assert health(server).state == "silent" and not open_alerts(services.SILENT)
    services.run_cycle(minute(15))
    (alert,) = open_alerts(services.SILENT)
    assert alert.severity == "warning" and "15 minutes" in alert.text
    services.run_cycle(minute(60))
    assert open_alerts(services.SILENT)[0].severity == "critical"
    reported(server, minute(60))
    services.run_cycle(minute(61))
    assert health(server).state == "ok" and not open_alerts(services.SILENT)


def test_a_dead_server_raises_down_not_silent(net, server):
    token(server, created=T0 - timedelta(hours=2))
    net.fail()
    for n in range(5):
        services.run_cycle(minute(n))
    assert health(server).down and health(server).state == "down"
    assert open_alerts(services.DOWN) and not open_alerts(services.SILENT)


def test_silence_is_muted_in_maintenance(net, server):
    token(server, created=T0 - timedelta(hours=2))
    Server.objects.filter(pk=server.pk).update(status="maintenance")  # guard: unscoped-ok: test
    MaintenanceWindow.objects.create(  # guard: unscoped-ok: test
        server=server, started_at=T0 - timedelta(minutes=5), planned_end=T0 + timedelta(hours=2), reason="x"
    )
    net.healthy()
    services.run_cycle(minute(0))
    assert health(server).state == "maintenance" and not open_alerts(services.SILENT)


def test_revoking_the_token_ends_the_silence(net, server):
    net.healthy()
    row = token(server, created=T0 - timedelta(hours=2))
    services.run_cycle(minute(0))
    assert open_alerts(services.SILENT)
    tokens.end([row], ReportToken.End.REVOKED)
    services.run_cycle(minute(1))
    assert health(server).state == "ok" and not open_alerts(services.SILENT)


# --- token sweeps ----------------------------------------------------------------------------------------------------


def test_an_unconfirmed_rotation_warns_at_24_hours_and_is_revoked_at_7_days(net, server):
    net.healthy()
    old = token(server, created=T0 - timedelta(days=30))
    reported(server, T0)
    new = token(server, created=T0, replaces=old)
    services.run_cycle(T0 + timedelta(hours=23))
    assert not open_alerts(services.ROTATION)
    services.run_cycle(T0 + timedelta(hours=24))
    (alert,) = open_alerts(services.ROTATION)
    assert alert.severity == "warning" and "24 hours" in alert.text
    services.run_cycle(T0 + timedelta(days=7))
    new.refresh_from_db()
    old.refresh_from_db()
    assert new.ended == "unconfirmed" and new.revoked_at is not None and old.revoked_at is None
    assert "revoked" in open_alerts(services.ROTATION)[0].text
    event = AuditEvent.objects.get(action="report_token.revoked")  # guard: unscoped-ok: test
    assert event.details == {"public_ids": [new.key_id], "reason": "unconfirmed"} and event.actor_label == "system"


@pytest.mark.parametrize("change", [{"status": "decommissioned"}, {"archived_at": T0}, {"status": "planned"}])
def test_the_tokens_of_a_server_out_of_service_are_retired(net, server, change):
    net.healthy()
    row = token(server)
    Server.objects.filter(pk=server.pk).update(**change)  # guard: unscoped-ok: test
    services.run_cycle(minute(1))
    row.refresh_from_db()
    assert row.ended == "retired" and row.revoked_at is not None
    assert AuditEvent.objects.get(action="report_token.revoked").details["reason"] == "retired"  # guard: unscoped-ok


# --- ingest alerts that clear with quiet -----------------------------------------------------------------------------


def test_the_wrong_source_alert_clears_after_an_hour_without_one(net, server):
    net.healthy()
    ServerHealth.objects.create(server=server, wrong_source_at=T0)  # guard: unscoped-ok: test
    alerts.open_alert(
        services.WRONG_SOURCE, Severity.CRITICAL, subject_type=Subject.SERVER, subject_id=server.pk, text="x"
    )
    services.run_cycle(minute(59))
    assert open_alerts(services.WRONG_SOURCE)
    services.run_cycle(minute(60))
    assert not open_alerts(services.WRONG_SOURCE) and health(server).wrong_source_at is None


def test_the_guessing_alert_clears_when_failures_drop(net, server):
    net.healthy()
    alerts.open_alert(services.GUESSING, Severity.WARNING, subject_type=Subject.PANEL, text="x")
    hour = int(minute(0).timestamp() // 3600)
    cache.set(f"ingest:fail:total:{hour}", 150, 7200)
    services.run_cycle(minute(0))
    assert open_alerts(services.GUESSING)
    cache.clear()
    services.run_cycle(minute(1))
    assert not open_alerts(services.GUESSING)


# --- rollups and retention -------------------------------------------------------------------------------------------


def sample(server, at, **values) -> ReportSample:
    return ReportSample.objects.create(  # guard: unscoped-ok: test
        server=server, sampled_at=at, received_at=at, stream="s" * 16, seq=1, late=False, detail={}, **values
    )


def test_the_hourly_rollup_keeps_min_mean_max_and_late_reports_count(server):
    sample(server, T0, cpu_pct=10.0, load1=1.0)
    sample(server, T0 + timedelta(minutes=30), cpu_pct=30.0)
    assert services.rollup(T0 + timedelta(minutes=59)) == 1
    hour = MetricHour.objects.get(server=server)  # guard: unscoped-ok: test
    assert hour.samples == 2 and hour.stats["cpu_pct"] == [10.0, 20.0, 30.0] and hour.stats["load1"] == [1.0, 1.0, 1.0]
    assert "mem_used" not in hour.stats  # no value reported: no summary
    sample(server, T0 + timedelta(minutes=10), cpu_pct=50.0)  # a late report, arriving after the first rollup
    services.rollup(T0 + timedelta(hours=1, minutes=5))
    hour.refresh_from_db()
    assert hour.samples == 3 and hour.stats["cpu_pct"] == [10.0, 30.0, 50.0]
    day = MetricDay.objects.get(server=server)  # guard: unscoped-ok: test
    assert day.day == T0.date() and day.samples == 3 and day.stats["cpu_pct"] == [10.0, 30.0, 50.0]


def test_the_day_is_weighted_by_samples(server):
    sample(server, T0, cpu_pct=10.0)
    for n in range(3):
        sample(server, T0 + timedelta(hours=1, minutes=n), cpu_pct=50.0)
    services.rollup(T0 + timedelta(hours=1, minutes=30))
    day = MetricDay.objects.get(server=server)  # guard: unscoped-ok: test
    assert day.samples == 4 and day.stats["cpu_pct"] == [10.0, 40.0, 50.0]


def test_the_rollup_catches_up_to_the_last_hour_written_after_an_outage(server):
    """PR #31 note 3: hours the task missed are rebuilt from the kept samples, and every day they touch."""
    sample(server, T0, cpu_pct=10.0)
    services.rollup(T0 + timedelta(minutes=30))
    for n in range(1, 30):
        sample(server, T0 + timedelta(hours=n), cpu_pct=20.0)
    assert services.rollup(T0 + timedelta(hours=29, minutes=5)) == 30  # the last hour written, onwards
    hours = MetricHour.objects.filter(server=server)  # guard: unscoped-ok: test
    assert hours.count() == 30
    days = MetricDay.objects.filter(server=server).order_by("day")  # guard: unscoped-ok: test
    assert [day.day for day in days] == [T0.date(), (T0 + timedelta(days=1)).date()]


def test_the_rollup_catch_up_stops_at_the_48_hours_of_samples(server):
    sample(server, T0, cpu_pct=10.0)
    services.rollup(T0 + timedelta(minutes=30))
    sample(server, T0 + timedelta(hours=99), cpu_pct=20.0)
    assert services.rollup(T0 + timedelta(hours=99, minutes=5)) == 1
    assert MetricHour.objects.filter(server=server).count() == 2  # guard: unscoped-ok: test


def test_the_daily_cleanup_deletes_nothing_and_blanks_only_old_revoked_hashes(server):
    now = T0
    sample(server, now - timedelta(hours=49))
    sample(server, now - timedelta(hours=47))
    for hour, route in ((now - timedelta(days=31), "GET /a/"), (now - timedelta(days=29), "GET /b/")):
        RouteStatHour.objects.create(  # guard: unscoped-ok: test
            server=server, hour=hour, route=route, requests=1, p95_ms=1, mean_ms=1, max_ms=1, http_4xx=0, http_5xx=0
        )
    MetricHour.objects.create(server=server, hour=now - timedelta(days=400), samples=1, stats={})  # guard: unscoped-ok
    MetricHour.objects.create(server=server, hour=now - timedelta(days=300), samples=1, stats={})  # guard: unscoped-ok
    BackupRun.objects.create(  # guard: unscoped-ok: test
        server=server, kind="nightly", stamp=now - timedelta(days=400), ok=True, reported_at=now
    )
    old = token(server)
    ReportToken.objects.filter(pk=old.pk).update(  # guard: unscoped-ok: test
        revoked_at=now - timedelta(days=366), ended="revoked"
    )
    stream = ReportStream.objects.create(reporter=old, stream="s" * 16, started_at=now)  # guard: unscoped-ok: test
    recent = token(server)
    ReportToken.objects.filter(pk=recent.pk).update(  # guard: unscoped-ok: test
        revoked_at=now - timedelta(days=364), ended="revoked"
    )
    live = token(server)
    assert services.prune(now, batch=1) == 1
    assert services.prune(now) == 0  # already blanked: not picked again
    assert ReportSample.objects.count() == 2 and RouteStatHour.objects.count() == 2  # guard: unscoped-ok: test
    assert MetricHour.objects.count() == 2 and BackupRun.objects.count() == 1  # guard: unscoped-ok: test
    hashes = dict(ReportToken.objects.values_list("pk", "secret_sha256"))  # guard: unscoped-ok: test
    assert set(hashes) == {old.pk, recent.pk, live.pk}
    assert constant_time_equals(hashes[old.pk], services.BLANK_HASH)
    for row in (recent, live):
        assert constant_time_equals(hashes[row.pk], row.secret_sha256)
    assert ReportStream.objects.get().pk == stream.pk  # guard: unscoped-ok: test


def test_a_wrong_source_report_after_the_sweeps_read_keeps_the_alert_open(net, server, monkeypatch):
    """The sweep reads the quiet servers without a lock; a wrong-source report committed before its conditional
    update moves wrong_source_at forward, and the critical alert must stay open."""
    net.healthy()
    ServerHealth.objects.create(server=server, wrong_source_at=T0)  # guard: unscoped-ok: test
    alerts.open_alert(
        services.WRONG_SOURCE, Severity.CRITICAL, subject_type=Subject.SERVER, subject_id=server.pk, text="x"
    )
    calls = []
    original = ServerHealth.objects.filter

    def racing(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 2:  # the conditional update, after the unlocked read
            ServerHealth._base_manager.filter(server=server).update(wrong_source_at=minute(60))
        return original(*args, **kwargs)

    monkeypatch.setattr(ServerHealth.objects, "filter", racing)
    services._sweep_ingest_alerts(minute(60))
    monkeypatch.undo()
    assert len(calls) == 2
    assert open_alerts(services.WRONG_SOURCE) and health(server).wrong_source_at == minute(60)


# transaction=True: the report and the sweep need real, separate transactions. serialized_rollback=True: the flush
# afterwards restores the rows the migrations made, as the other race tests do.
@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_wrong_source_report_holding_the_row_while_the_sweep_waits_keeps_the_alert_open(server):
    """PR #31 note 7: the report holds the health row; the sweep's UPDATE waits, then re-checks the age against the
    committed row (Postgres READ COMMITTED) and changes nothing."""
    import threading

    from django.db import connection, transaction

    ServerHealth.objects.create(server=server, wrong_source_at=T0)  # guard: unscoped-ok: test
    alerts.open_alert(
        services.WRONG_SOURCE, Severity.CRITICAL, subject_type=Subject.SERVER, subject_id=server.pk, text="x"
    )
    locked, release, failures = threading.Event(), threading.Event(), []

    def report():
        try:
            with transaction.atomic():
                row = ServerHealth.objects.select_for_update().get(server=server)  # guard: unscoped-ok: test
                row.wrong_source_at = minute(60)
                row.save(update_fields=["wrong_source_at"])
                locked.set()
                release.wait(10)
        except Exception as exc:  # pragma: no cover - reported below
            failures.append(exc)
        finally:
            connection.close()

    def sweep():
        try:
            services._sweep_ingest_alerts(minute(60))
        except Exception as exc:  # pragma: no cover
            failures.append(exc)
        finally:
            connection.close()

    holder = threading.Thread(target=report)
    holder.start()
    assert locked.wait(10)
    sweeper = threading.Thread(target=sweep)
    sweeper.start()
    sweeper.join(1)
    assert sweeper.is_alive()  # waiting on the row lock
    release.set()
    holder.join(10)
    sweeper.join(10)
    assert not failures and not sweeper.is_alive()
    assert open_alerts(services.WRONG_SOURCE) and health(server).wrong_source_at == minute(60)
