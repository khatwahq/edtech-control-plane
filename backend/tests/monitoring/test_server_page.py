"""The Server page's read-only data (``monitoring.server_page``): who may read it, what is left out without
``servers.costs`` and ``servers.provider``, null for what is not stored, and bounded series."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from monitoring import status
from monitoring.models import BackupRun, MetricHour, ProviderInstance, ProviderSync, ReportSample, ServerHealth

from .conftest import DOMAIN, IP, make_client, make_server, sign_in

pytestmark = pytest.mark.django_db
NOW = datetime(2027, 3, 10, 12, 2, 30, tzinfo=UTC)
PATHS = ("page/", "page/backups/", "page/metrics/")


@pytest.fixture(autouse=True)
def _pinned(monkeypatch):
    monkeypatch.setattr(status, "clock", lambda: NOW)


def url(server, path="page/"):
    return f"/api/servers/{server.pk}/{path}"


def read(actor, server, path="page/"):
    response = actor.get(url(server, path))
    assert response.status_code == 200, response.content
    return response.json()


@pytest.fixture
def server():
    return make_server(
        client=make_client(domain=DOMAIN, notes="client note text"),
        address=IP,
        provider="Contabo",
        provider_ref="1001",
        plan="VPS S",
        os="Ubuntu 24.04",
        vcpu=4,
        ram_mb=8192,
        disk_gb=200,
        cost_amount="120.00",
        cost_currency="EUR",
        cost_period="year",
        notes="server note text",
    )


def report(server, at=NOW):
    ServerHealth.objects.create(
        server=server,
        last_report_at=at,
        current={
            "values": {"uptime_s": 86400, "cpu_pct": 12.5, "cores": 4, "mem_used": 2, "mem_total": 8},
            "detail": {
                "os": "Ubuntu 24.04.1 LTS",
                "mounts": [{"path": "/secret-path", "used": 30, "total": 100}],
                "containers": [{"name": "secret-container", "state": "running"}, {"name": "b", "state": "exited"}],
                "errors": [{"exception": "SecretError"}],
            },
        },
    )


def instance(**fields):
    ProviderSync.objects.create(pk=1, outcome="ok", succeeded_at=NOW)
    return ProviderInstance.objects.create(
        instance_id=1001, status="running", product_name="VPS S", vcpu=4, ram_mb=8192, disk_mb=204800,
        created_date="2026-01-05T10:00:00Z", fetched_at=NOW, **fields,
    )  # fmt: skip


# --- who may read ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", PATHS)
def test_denied_without_a_server_reader(clock, server, client, path):
    assert client.get(url(server, path)).status_code in (401, 403)  # anonymous
    other = sign_in(
        clock,
        "other@example.test",
        {"clients.view": "all", "servers.costs": "all", "servers.provider": "all", "finance.view": "all"},
    )
    assert other.get(url(server, path)).status_code == 403


@pytest.mark.parametrize("path", PATHS)
def test_unknown_server_is_404_and_writing_is_refused(clock, server, path):
    reader = sign_in(clock, "reader@example.test", {"servers.view": "all"})
    assert reader.get(f"/api/servers/{uuid.uuid4()}/{path}").status_code == 404
    assert reader.client.delete(url(server, path)).status_code in (403, 405)


# --- identity and resources ------------------------------------------------------------------------------------------


def test_a_plain_reader_gets_no_cost_and_no_provider_values(clock, server):
    report(server)
    instance()
    data = read(sign_in(clock, "reader@example.test", {"servers.view": "all"}), server)
    assert "cost" not in data
    assert data["provider_access"] is False and data["provider"] is None
    identity = data["server"]
    assert identity["hostname"] is None and identity["agent_version"] is None
    assert data["not_collected"] == ["hostname", "agent_version"]
    assert (identity["vcpu"], identity["ram_mb"], identity["disk_gb"]) == (4, 8192, 200)
    assert identity["domains"] == [DOMAIN]
    assert identity["reported_os"] == "Ubuntu 24.04.1 LTS"
    assert identity["uptime_s"] == 86400
    resources = data["resources"]
    assert resources["fresh"] is True
    assert resources["cpu"]["used_pct"] == 12.5
    assert resources["memory"] == {"used_bytes": 2, "total_bytes": 8}
    assert resources["disk"]["fullest_total_bytes"] == 100
    assert resources["containers"] == {"running": 1, "total": 2}
    text = json.dumps(data)
    for hidden in ("note text", "secret-path", "secret-container", "SecretError", "120.00", "204800"):
        assert hidden not in text


def test_cost_and_provider_values_for_their_holders(clock, server):
    instance()
    actor = sign_in(
        clock, "money@example.test", {"servers.view": "all", "servers.costs": "all", "servers.provider": "all"}
    )
    data = read(actor, server)
    assert data["cost"] == {"amount": "120.00", "currency": "EUR", "period": "year", "monthly": "10.00"}
    assert data["provider"]["instance_id"] == 1001
    assert data["provider"]["disk_mb"] == 204800
    assert data["provider"]["created_date"] == "2026-01-05T10:00:00Z"
    assert data["provider"]["matched_by"] == "provider_ref"


def test_the_provider_part_reads_neither_the_sync_state_nor_the_usage(clock, server):
    instance()
    actor = sign_in(clock, "p@example.test", {"servers.view": "all", "servers.provider": "all"})
    with CaptureQueriesContext(connection) as queries:
        data = read(actor, server)
    assert data["provider"]["instance_id"] == 1001
    sql = [query["sql"] for query in queries.captured_queries]
    assert not any("monitoring_providersync" in s for s in sql)
    assert sum('FROM "monitoring_serverhealth"' in s for s in sql) == 1  # the page's own, no second one for usage


def test_nothing_reported_and_nothing_recorded_is_null(clock):
    bare = make_server()
    actor = sign_in(clock, "all@example.test", {"servers.view": "all", "servers.provider": "all"})
    data = read(actor, bare)
    assert data["server"]["domains"] == []
    for name in ("os", "region", "plan", "vcpu", "ssh_host_key_fingerprint", "uptime_s", "reported_os"):
        assert data["server"][name] is None
    assert data["provider"]["instance_id"] is None
    assert data["resources"]["reported_at"] is None and data["resources"]["fresh"] is False
    assert data["resources"]["containers"] == {"running": None, "total": None}
    assert set(data["resources"]["memory"].values()) == {None}


# --- backups ---------------------------------------------------------------------------------------------------------


def backup(server, hours, ok=True, kind="nightly"):
    at = NOW - timedelta(hours=hours)
    BackupRun.objects.create(server=server, kind=kind, stamp=at, ok=ok, size_bytes=10, reported_at=at)


def test_backups_are_paged_with_the_newest_and_newest_good_run(clock, server):
    reader = sign_in(clock, "reader@example.test", {"servers.view": "all"})
    for n in range(35):
        backup(server, 24 * n + 1, ok=n > 0)
    backup(server, 2, kind="offsite", ok=False)
    backup(make_server(), 1)  # another server's run
    data = read(reader, server, "page/backups/")
    assert (data["count"], data["pages"], len(data["results"])) == (36, 2, 30)
    nightly = data["latest"]["nightly"]
    assert nightly["run"]["ok"] is False and nightly["last_ok"]["stamp"] < nightly["run"]["stamp"]
    assert data["latest"]["offsite"]["last_ok"] is None
    assert data["latest"]["predeploy"] == {"run": None, "last_ok": None}
    assert read(reader, server, "page/backups/?kind=offsite")["count"] == 1
    for query in ("kind=x", "page=0", "page=x"):
        assert reader.get(url(server, f"page/backups/?{query}")).status_code == 400


# --- series ----------------------------------------------------------------------------------------------------------


def sample(server, at, cpu, used=None):
    ReportSample.objects.create(
        server=server, sampled_at=at, received_at=at, stream="s", seq=1, cpu_pct=cpu, mem_used=used,
        mem_total=None if used is None else 100,
    )  # fmt: skip


def test_24h_is_averaged_into_a_fixed_grid_of_five_minutes(clock, server):
    reader = sign_in(clock, "reader@example.test", {"servers.view": "all"})
    sample(server, NOW - timedelta(seconds=20), 10, used=20)
    sample(server, NOW - timedelta(seconds=80), 30, used=40)
    sample(server, NOW - timedelta(hours=25), 99)
    sample(make_server(), NOW, 99)
    data = read(reader, server, "page/metrics/")
    assert data["bucket_seconds"] == 300
    assert len(data["at"]) == 288 == len(data["series"]["cpu_pct"])
    assert data["at"][-1] == "2027-03-10T12:00:00+00:00"
    assert data["series"]["cpu_pct"][-1] == 20.0
    assert data["series"]["mem_pct"][-1] == 30.0
    assert [v for v in data["series"]["cpu_pct"] if v is not None] == [20.0]


def test_7d_reads_the_hourly_rollups(clock, server):
    reader = sign_in(clock, "reader@example.test", {"servers.view": "all"})
    hour = NOW.replace(minute=0, second=0, microsecond=0)
    MetricHour.objects.create(server=server, hour=hour, samples=1, stats={"cpu_pct": [1, 5, 9]})
    MetricHour.objects.create(server=server, hour=hour - timedelta(days=8), samples=1, stats={"cpu_pct": [1, 7, 9]})
    data = read(reader, server, "page/metrics/?range=7d")
    assert len(data["at"]) == 168 and data["bucket_seconds"] == 3600
    assert [v for v in data["series"]["cpu_pct"] if v is not None] == [5.0]
    assert data["series"]["cpu_pct"][-1] == 5.0
    assert reader.get(url(server, "page/metrics/?range=30d")).status_code == 400


# --- no N+1 ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", PATHS)
def test_the_query_count_does_not_grow_with_the_data(clock, server, path):
    actor = sign_in(
        clock, "all@example.test", {"servers.view": "all", "servers.costs": "all", "servers.provider": "all"}
    )
    report(server, timezone.now())
    instance()
    backup(server, 1)
    sample(server, NOW, 1)
    read(actor, server, path)  # warm: session and permission caches
    with CaptureQueriesContext(connection) as small:
        read(actor, server, path)
    for n in range(2, 12):
        make_server(address=f"11.0.1.{n}")
        backup(server, n)
        sample(server, NOW - timedelta(minutes=10 * n), n)
    with CaptureQueriesContext(connection) as large:
        read(actor, server, path)
    assert len(large) == len(small)
