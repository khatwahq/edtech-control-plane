"""The ingest endpoint (observability O2). The platform agent does not exist yet: every report here is the shared test
vector (monitoring/schema/report-v1.json) with a few fields changed, posted from the server's registered address."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.core.cache import cache

from audit.models import AuditEvent
from core.security import constant_time_equals
from fleet.models import Client
from monitoring import ingest, services, tokens
from monitoring.models import (
    BackupRun,
    BusinessDay,
    ReportSample,
    ReportStream,
    ReportToken,
    RouteStatHour,
    ServerHealth,
)
from monitoring.report_schema import screens
from notifications import services as alerts
from notifications.models import Alert

from .conftest import IP, make_client, make_server

pytestmark = pytest.mark.django_db
T0 = datetime(2027, 3, 1, 10, 0, tzinfo=UTC)
VECTOR = json.loads((Path(__file__).parents[2] / "monitoring/schema/report-v1.json").read_text())
URL = "/hooks/report/"
OTHER_IP = "11.0.0.99"


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def now(monkeypatch):
    cache.clear()
    clock = Clock()
    monkeypatch.setattr(ingest, "_now", clock)
    return clock


@pytest.fixture
def server(db):
    return make_server(client=make_client(), status="ready", address=IP)


@pytest.fixture
def bearer(server):
    return tokens._new(server, None).bearer


def report(server, seq=1, *, at=T0, stream="stream-aaaaaaaaaaaaaaaa", late=False, age=0, **changes) -> dict:
    body = copy.deepcopy(VECTOR)
    body.update(server=str(server.pk), seq=seq, stream=stream, late=late, age_s=age)
    body["sent_at"] = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    body.update(changes)
    return body


def post(client, bearer, body, *, ip=IP, raw=None, content_type="application/json", **headers):
    data = raw if raw is not None else json.dumps(body).encode()
    extra = {"HTTP_AUTHORIZATION": f"Bearer {bearer}"} if bearer else {}
    return client.generic("POST", URL, data, content_type=content_type, REMOTE_ADDR=ip, **extra, **headers)


def health(server) -> ServerHealth:
    return ServerHealth.objects.get(server=server)  # guard: unscoped-ok: test


def open_alerts(kind):
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))  # guard: unscoped-ok: test


def samples(server):
    return ReportSample.objects.filter(server=server)  # guard: unscoped-ok: test


# --- acceptance and storage -----------------------------------------------------------------------------------------


def test_a_valid_report_is_stored_and_answered_204_with_no_body(client, server, bearer):
    response = post(client, bearer, report(server))
    assert response.status_code == 204 and response.content == b""
    sample = samples(server).get()
    assert (sample.sampled_at, sample.received_at, sample.seq, sample.late) == (T0, T0, 1, False)
    assert sample.cpu_pct == VECTOR["host"]["cpu_pct"] and sample.db_connected is True
    assert "business" not in json.dumps(sample.detail)
    row = health(server)
    assert row.last_report_at == T0 and row.current["values"]["cpu_pct"] == VECTOR["host"]["cpu_pct"]
    assert "business" not in json.dumps(row.current)
    routes = RouteStatHour.objects.filter(server=server)  # guard: unscoped-ok: test
    assert routes.count() == len(VECTOR["app"]["routes"])
    assert routes.get(route=VECTOR["app"]["routes"][0]["route"]).requests == VECTOR["app"]["routes"][0]["requests"]
    run = BackupRun.objects.get(server=server)  # guard: unscoped-ok: test
    assert (run.kind, run.ok, run.size_bytes) == ("nightly", True, VECTOR["backups"][0]["size"])
    row = ReportToken.objects.get(server=server)  # guard: unscoped-ok: test
    assert row.first_used_at == T0 and row.last_used_at == T0


@pytest.mark.parametrize("version", [1, 2, 3])
def test_every_accepted_version_is_stored_with_its_release_as_sent(client, server, bearer, version):
    vector = json.loads((Path(__file__).parents[2] / f"monitoring/schema/report-v{version}.json").read_text())
    body = {**vector, **{key: report(server)[key] for key in ("server", "stream", "seq", "sent_at", "age_s", "late")}}
    assert post(client, bearer, body).status_code == 204
    for detail in (samples(server).get().detail, health(server).current["detail"]):
        assert detail["release"] == vector["release"]
        assert screens(detail) == ({"student_v2": True, "staff_v2": False} if version == 3 else None)


def test_the_hours_routes_are_replaced_by_the_latest_report_of_that_hour(client, server, bearer, now):
    post(client, bearer, report(server))
    now.now = T0 + timedelta(minutes=1)
    second = report(server, 2, at=now.now)
    second["app"]["routes"] = second["app"]["routes"][:1]
    second["app"]["routes"][0]["requests"] = 1234
    assert post(client, bearer, second).status_code == 204
    rows = RouteStatHour.objects.filter(server=server)  # guard: unscoped-ok: test
    assert rows.count() == 1 and rows.get().requests == 1234


def test_a_backup_run_reported_twice_is_one_row(client, server, bearer, now):
    post(client, bearer, report(server))
    now.now = T0 + timedelta(minutes=1)
    post(client, bearer, report(server, 2, at=now.now))
    assert BackupRun.objects.filter(server=server).count() == 1  # guard: unscoped-ok: test


def test_nothing_of_the_token_is_stored_logged_or_audited(client, server, bearer, caplog):
    caplog.set_level("DEBUG")
    post(client, bearer, report(server))
    secret = bearer.split(".")[1]
    assert secret not in caplog.text
    for event in AuditEvent.objects.all():  # guard: unscoped-ok: test
        assert secret not in json.dumps(event.details)
    row = ReportToken.objects.get(server=server)  # guard: unscoped-ok: test
    assert constant_time_equals(tokens.digest(secret), row.secret_sha256) and secret not in row.secret_sha256


# --- authentication and the address rule -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "header",
    [None, "", "Bearer", "Basic abc", "Bearer short.secret", "bearer {b}", "Bearer {b} ", "Bearer {b}x"],
)
def test_a_missing_or_malformed_token_is_401_with_no_body(client, server, bearer, header):
    extra = {} if header is None else {"HTTP_AUTHORIZATION": header.format(b=bearer)}
    response = client.generic("POST", URL, json.dumps(report(server)), "application/json", REMOTE_ADDR=IP, **extra)
    assert response.status_code == 401 and response.content == b""
    assert not samples(server).exists()


def test_a_wrong_secret_or_a_revoked_token_is_401(client, server, bearer):
    key_id = bearer.split(".")[0]
    assert post(client, f"{key_id}.{'A' * 43}", report(server)).status_code == 401
    ReportToken.objects.filter(server=server).update(revoked_at=T0, ended="revoked")  # guard: unscoped-ok: test
    assert post(client, bearer, report(server)).status_code == 401


def test_a_token_with_a_blanked_hash_never_authenticates(client, server, bearer):
    key_id, secret = bearer.split(".")
    rows = ReportToken.objects.filter(server=server)  # guard: unscoped-ok: test
    rows.update(revoked_at=T0 - timedelta(days=366), ended="revoked")
    assert services.prune(T0) == 1
    assert post(client, bearer, report(server)).status_code == 401
    # even if the row were live again, neither the old secret nor the blank value as a secret matches
    rows.update(revoked_at=None, ended="")
    for guess in (secret, services.BLANK_HASH[:43]):
        assert post(client, f"{key_id}.{guess}", report(server)).status_code == 401
    assert not samples(server).exists()


@pytest.mark.parametrize("status", ["planned", "decommissioned"])
def test_a_server_not_ready_or_in_maintenance_is_refused(client, server, bearer, status):
    type(server).objects.filter(pk=server.pk).update(status=status)
    assert post(client, bearer, report(server)).status_code == 401
    assert not samples(server).exists()


def test_twenty_failures_block_the_address_for_an_hour_but_never_a_valid_token(client, server, bearer):
    for _ in range(19):
        assert post(client, "AAAAAAAAAAAA." + "A" * 43, None, raw=b"{}", ip=OTHER_IP).status_code == 401
    assert post(client, "AAAAAAAAAAAA." + "A" * 43, None, raw=b"{}", ip=OTHER_IP).status_code == 401  # the 20th
    blocked = post(client, None, None, raw=b"{}", ip=OTHER_IP)
    assert blocked.status_code == 429 and blocked.json() == {"code": "blocked"}
    # failures from the server's own address: blocked too, but its valid token still gets through
    for _ in range(20):
        post(client, None, None, raw=b"{}", ip=IP)
    assert post(client, None, None, raw=b"{}", ip=IP).status_code == 429
    assert post(client, bearer, report(server)).status_code == 204


def test_a_hundred_failures_an_hour_open_one_panel_warning(client, server):
    for n in range(100):
        post(client, None, None, raw=b"{}", ip=f"11.0.1.{n}")
    alerts = open_alerts(ingest.GUESSING)
    assert len(alerts) == 1 and alerts[0].severity == "warning" and alerts[0].subject_type == "panel"
    for n in range(5):
        post(client, None, None, raw=b"{}", ip=f"11.0.2.{n}")
    assert Alert.objects.filter(kind=ingest.GUESSING).count() == 1  # guard: unscoped-ok: test


def test_a_valid_token_from_another_address_is_refused_with_a_critical_alert(client, server, bearer):
    response = post(client, bearer, report(server), ip=OTHER_IP)
    assert response.status_code == 403 and response.json() == {"code": "wrong_source"}
    assert not samples(server).exists()
    alerts = open_alerts(ingest.WRONG_SOURCE)
    assert len(alerts) == 1 and alerts[0].severity == "critical"
    assert OTHER_IP not in alerts[0].text and IP not in alerts[0].text
    assert health(server).wrong_source_at == T0
    post(client, bearer, report(server), ip=OTHER_IP)
    assert Alert.objects.filter(kind=ingest.WRONG_SOURCE).count() == 1  # guard: unscoped-ok: test (deduplicated)


def test_the_address_is_read_under_the_forwarded_header_rules(client, server, bearer, settings):
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
    forged = post(client, bearer, report(server), ip="10.9.0.2", HTTP_X_FORWARDED_FOR=f"{IP}, {OTHER_IP}")
    assert forged.status_code == 403  # the edge's entry (the rightmost) is the client, not the forged one
    ok = post(client, bearer, report(server), ip="10.9.0.2", HTTP_X_FORWARDED_FOR=f"{OTHER_IP}, {IP}")
    assert ok.status_code == 204


# --- size, type and the total rate ----------------------------------------------------------------------------------


def test_body_type_encoding_and_size_are_checked_before_parsing(client, server, bearer):
    assert post(client, bearer, report(server), content_type="text/plain").json() == {"code": "content_type"}
    gz = post(client, bearer, report(server), HTTP_CONTENT_ENCODING="gzip")
    assert gz.status_code == 415 and gz.json() == {"code": "content_encoding"}
    big = post(client, bearer, None, raw=b" " * (64 * 1024 + 1))
    assert big.status_code == 413 and big.json() == {"code": "too_large"}
    assert not samples(server).exists()


def test_a_request_without_a_length_is_411(server, bearer):
    from django.test import RequestFactory

    request = RequestFactory().generic(
        "POST", URL, b"{}", "application/json", REMOTE_ADDR=IP, HTTP_AUTHORIZATION=f"Bearer {bearer}"
    )
    del request.META["CONTENT_LENGTH"]
    assert ingest.receive(request) == ingest.Answer(411, "length_required")


def test_more_than_600_requests_a_minute_without_a_valid_token_are_429_but_a_valid_token_passes(client, server, bearer):
    cache.set(f"ingest:total:{int(T0.timestamp() // 60)}", 600, 120)
    response = post(client, None, None, raw=b"{}", ip=OTHER_IP)
    assert response.status_code == 429 and response.json() == {"code": "busy"}
    assert post(client, bearer, report(server)).status_code == 204  # never counted against the total


def test_a_rotations_first_report_locks_every_live_token_in_created_at_order(client, server, bearer, now):
    """The same order revoke and rotate use (tokens.live_tokens), so the two cannot deadlock."""
    post(client, bearer, report(server))
    old = ReportToken.objects.get(server=server)  # guard: unscoped-ok: test
    new = tokens._new(server, None, replaces=old)
    seen = []
    original = tokens.live_tokens

    def recording(server_id, *, lock=False):
        rows = original(server_id, lock=lock)
        seen.append((lock, [row.pk for row in rows]))
        return rows

    import monitoring.ingest as module

    module.tokens.live_tokens = recording
    try:
        now.now = T0 + timedelta(minutes=1)
        stream = "stream-cccccccccccccccc"
        assert post(client, new.bearer, report(server, 1, at=now.now, stream=stream)).status_code == 204
    finally:
        module.tokens.live_tokens = original
    expected = [(True, [old.pk, new.token.pk])]
    assert seen == expected
    old.refresh_from_db()
    assert old.ended == "rotated"


def test_get_is_not_allowed(client):
    assert client.get(URL).status_code == 405


# --- schema refusals -------------------------------------------------------------------------------------------------


def test_a_malformed_report_is_422_with_a_code_and_ten_in_a_row_open_a_warning(client, server, bearer):
    for _ in range(9):
        response = post(client, bearer, None, raw=b"not json")
        assert response.status_code == 422 and response.json() == {"code": "not_json"}
    assert not open_alerts(ingest.AGENT_REFUSED)
    post(client, bearer, report(server, schema="edtech-report/9"))
    assert health(server).refused_in_row == 10
    assert len(open_alerts(ingest.AGENT_REFUSED)) == 1
    assert post(client, bearer, report(server)).status_code == 204
    assert health(server).refused_in_row == 0 and not open_alerts(ingest.AGENT_REFUSED)


def test_a_report_naming_another_server_is_refused(client, server, bearer):
    other = make_server(status="ready", address="11.0.0.2")
    response = post(client, bearer, report(other))
    assert response.status_code == 422 and response.json() == {"code": "wrong_server"}
    assert not ReportSample.objects.exists()  # guard: unscoped-ok: test


# --- order, replay, streams, rate, skew, late -----------------------------------------------------------------------


def test_a_replayed_or_older_seq_is_ignored_and_five_in_a_row_warn(client, server, bearer, now):
    post(client, bearer, report(server, 5))
    for n in range(4):
        now.now = T0 + timedelta(minutes=n + 1)
        assert post(client, bearer, report(server, 5, at=now.now)).status_code == 204
    assert samples(server).count() == 1 and not open_alerts(ingest.AGENT_IGNORED)
    now.now = T0 + timedelta(minutes=5)
    post(client, bearer, report(server, 3, at=now.now))
    assert len(open_alerts(ingest.AGENT_IGNORED)) == 1
    now.now = T0 + timedelta(minutes=6)
    assert post(client, bearer, report(server, 6, at=now.now)).status_code == 204
    assert samples(server).count() == 2 and not open_alerts(ingest.AGENT_IGNORED)


def test_a_new_stream_retires_the_old_one_with_an_info_alert(client, server, bearer, now):
    post(client, bearer, report(server, 9))
    assert not open_alerts(ingest.AGENT_RESET)  # the token's first stream: no alert
    now.now = T0 + timedelta(minutes=1)
    fresh = "stream-bbbbbbbbbbbbbbbb"
    assert post(client, bearer, report(server, 1, at=now.now, stream=fresh)).status_code == 204
    assert [a.severity for a in open_alerts(ingest.AGENT_RESET)] == ["info"]
    now.now = T0 + timedelta(minutes=2)
    old = post(client, bearer, report(server, 10, at=now.now))
    assert old.status_code == 422 and old.json() == {"code": "stream_retired"}
    rows = ReportStream.objects.order_by("started_at")  # guard: unscoped-ok: test
    assert [(r.stream, r.retired_at is not None) for r in rows] == [(VECTOR["stream"], True), (fresh, False)]


def test_one_live_report_per_50_seconds(client, server, bearer, now):
    post(client, bearer, report(server))
    now.now = T0 + timedelta(seconds=49)
    soon = post(client, bearer, report(server, 2, at=now.now))
    assert soon.status_code == 429 and soon.json() == {"code": "too_soon"}
    now.now = T0 + timedelta(seconds=50)
    assert post(client, bearer, report(server, 2, at=now.now)).status_code == 204


def test_clock_skew_over_10_minutes_is_refused_with_a_critical_alert(client, server, bearer):
    response = post(client, bearer, report(server, at=T0 + timedelta(minutes=11)))
    assert response.status_code == 422 and response.json() == {"code": "clock_skew"}
    assert not samples(server).exists()
    assert [a.severity for a in open_alerts(ingest.CLOCK_SKEW)] == ["critical"]


def test_skew_over_2_minutes_three_reports_in_a_row_warns_and_a_good_clock_clears(client, server, bearer, now):
    for n in range(3):
        now.now = T0 + timedelta(minutes=n)
        assert post(client, bearer, report(server, n + 1, at=now.now - timedelta(minutes=3))).status_code == 204
        assert bool(open_alerts(ingest.CLOCK_SKEW)) == (n == 2)
    assert open_alerts(ingest.CLOCK_SKEW)[0].severity == "warning"
    now.now = T0 + timedelta(minutes=3)
    post(client, bearer, report(server, 4, at=now.now))
    assert not open_alerts(ingest.CLOCK_SKEW) and health(server).skew_in_row == 0


def test_a_late_report_is_charted_but_never_touches_the_live_state(client, server, bearer, now):
    post(client, bearer, report(server, 1))
    now.now = T0 + timedelta(seconds=10)
    late = report(server, 2, at=now.now, late=True, age=1800)
    late["host"]["cpu_pct"] = 99.0
    assert post(client, bearer, late).status_code == 204  # no 50 s limit for late reports
    stored = samples(server).get(seq=2)
    assert stored.late and stored.sampled_at == now.now - timedelta(seconds=1800) and stored.cpu_pct == 99.0
    row = health(server)
    assert row.last_report_at == T0 and row.current["values"]["cpu_pct"] == VECTOR["host"]["cpu_pct"]


def test_a_late_report_older_than_an_hour_is_dropped_but_moves_the_sequence(client, server, bearer, now):
    assert post(client, bearer, report(server, 1, late=True, age=3601)).status_code == 204
    assert not samples(server).exists()
    assert ReportStream.objects.get().last_seq == 1  # guard: unscoped-ok: test


def test_late_reports_are_capped_at_ten_a_minute(client, server, bearer):
    for n in range(10):
        assert post(client, bearer, report(server, n + 1, late=True, age=600)).status_code == 204
    capped = post(client, bearer, report(server, 11, late=True, age=600))
    assert capped.status_code == 429 and capped.json() == {"code": "too_many_late"}


# --- rotation confirmed by the first report ---------------------------------------------------------------------------


def test_the_first_report_with_a_rotated_token_revokes_the_old_one(client, server, bearer, now):
    post(client, bearer, report(server))
    old = ReportToken.objects.get(server=server)  # guard: unscoped-ok: test
    new = tokens._new(server, None, replaces=old)
    now.now = T0 + timedelta(minutes=1)
    assert post(client, bearer, report(server, 2, at=now.now)).status_code == 204  # the old one still works
    now.now = T0 + timedelta(minutes=2)
    assert post(client, new.bearer, report(server, 1, at=now.now, stream="stream-cccccccccccccccc")).status_code == 204
    old.refresh_from_db()
    new.token.refresh_from_db()
    assert old.ended == "rotated" and old.revoked_at is not None and new.token.replaces_id is None
    event = AuditEvent.objects.filter(action="report_token.revoked").get()  # guard: unscoped-ok: test
    assert event.details == {"public_ids": [old.key_id], "reason": "rotated"} and event.actor_label == "system"
    assert post(client, bearer, report(server, 3, at=now.now)).status_code == 401


# --- a provisioned server (decision 54): its first deploy is verified from these reports -----------------------------


def test_a_provisioned_servers_report_is_stored_and_changes_no_status(client, server, bearer):
    type(server).objects.filter(pk=server.pk).update(status="provisioned")
    assert post(client, bearer, report(server)).status_code == 204
    assert samples(server).count() == 1 and health(server).last_report_at == T0
    server.refresh_from_db()
    assert server.status == "provisioned"  # no report ever changes a status


def test_a_provisioned_server_keeps_every_other_check(client, server, bearer):
    type(server).objects.filter(pk=server.pk).update(status="provisioned")
    assert post(client, bearer, report(server), ip=OTHER_IP).status_code == 403
    assert len(open_alerts(ingest.WRONG_SOURCE)) == 1
    type(server).objects.filter(pk=server.pk).update(archived_at=T0)
    assert post(client, bearer, report(server)).status_code == 401
    assert not samples(server).exists()


@pytest.mark.parametrize(("status", "kept"), [("provisioned", False), ("ready", True)])
def test_business_numbers_count_only_from_a_server_in_service(client, server, bearer, status, kept):
    Client.objects.filter(pk=server.client_id).update(business_source=server)  # guard: unscoped-ok: test
    type(server).objects.filter(pk=server.pk).update(status=status)
    assert post(client, bearer, report(server)).status_code == 204
    assert BusinessDay.objects.filter(client_id=server.client_id).exists() is kept  # guard: unscoped-ok: test


def test_the_probe_cycles_sweep_keeps_a_reporting_provisioned_servers_report_alerts(client, server, bearer):
    type(server).objects.filter(pk=server.pk).update(status="provisioned")
    assert post(client, bearer, report(server)).status_code == 204
    ServerHealth.objects.filter(server=server).update(rules={"kept": {}})  # guard: unscoped-ok: test
    alerts.open_alert("agent.reset", "info", subject_type="server", subject_id=server.pk, text="from a report")
    alerts.open_alert("health.down", "critical", subject_type="server", subject_id=server.pk, text="from the probe")
    services._sweep_others(set(), T0)
    assert len(open_alerts("agent.reset")) == 1 and not open_alerts("health.down")
    assert health(server).rules == {"kept": {}}
    ReportToken.objects.filter(server=server).update(revoked_at=T0, ended="revoked")  # guard: unscoped-ok: test
    services._sweep_others(set(), T0)
    assert not open_alerts("agent.reset") and health(server).rules == {}


@pytest.mark.parametrize("name", ["dump_entries", "requests", "http_4xx", "http_5xx"])
def test_a_count_larger_than_its_column_is_refused_and_the_largest_is_stored(client, server, bearer, name):
    """2^53 fits the report's JSON but not a 32-bit column: a 422, never a 500, and nothing is stored."""
    body = report(server)
    row = body["backups"][0] if name == "dump_entries" else body["app"]["routes"][0]
    for value in (2**53, 2**31):
        row[name] = value
        assert post(client, bearer, body).status_code == 422
    assert not samples(server)
    row[name] = 2**31 - 1
    assert post(client, bearer, body).status_code == 204
