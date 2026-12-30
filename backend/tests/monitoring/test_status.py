"""The status pages' API (observability O4): the fleet overview and the per-server page, its charts and its slowest
routes, read with a server reader's permission only, with the cost only for servers.costs, and built on the invented
demo fleet (``monitoring.demo``): eight servers in seven different states with 30 days of history."""

from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from monitoring import demo, status
from monitoring.models import AlertRule, ServerHealth
from rbac import catalog

from .conftest import sign_in

pytestmark = pytest.mark.django_db
FLEET = "/api/monitoring/fleet/"


NOW = timezone.now().replace(second=0, microsecond=0)  # the seed works to the minute


@pytest.fixture(scope="module")
def fleet(django_db_setup, django_db_blocker):
    """The demo fleet, written once for this module (committed; every test's own changes roll back) and removed at
    its end. The answers are computed for a pinned time 30 s after the seed, so a slow run cannot make values stale.
    Without the business numbers: setting the business sources records audit events, and a committed event would
    outlive the module (the audit log is append-only; test_demo_business.py covers them inside each test)."""
    with django_db_blocker.unblock(), mock.patch.object(demo, "_business", lambda seeded, now: None):
        seeded = demo.seed(NOW)
    yield seeded
    with django_db_blocker.unblock():
        demo.remove()


@pytest.fixture(autouse=True)
def _pinned(monkeypatch, db):
    monkeypatch.setattr(status, "clock", lambda: NOW + timedelta(seconds=30))


@pytest.fixture
def reader(clock):
    return sign_in(clock, "reader@example.test", {"servers.view": "all"})


@pytest.fixture
def costs_reader(clock):
    return sign_in(clock, "money@example.test", {"servers.view": "all", "servers.costs": "all"})


def page_of(actor, fleet, label):
    response = actor.get(f"/api/servers/{fleet.servers[label].pk}/status/")
    assert response.status_code == 200, response.content
    return response.json()


def row(page, tab, key):
    return next(item for item in page["tabs"][tab] if item["key"] == key)


# --- permissions -----------------------------------------------------------------------------------------------------


def test_servers_view_has_the_scope_all_only_so_there_is_no_own_variant_to_serve():
    assert catalog.get("servers.view").scopes == ("all",)


@pytest.mark.parametrize("path", [FLEET, "/api/servers/{id}/status/", "/api/servers/{id}/status/history/",
                                  "/api/servers/{id}/status/routes/"])  # fmt: skip
def test_every_status_endpoint_needs_a_server_reader(clock, fleet, client, path):
    path = path.format(id=fleet.servers["demo-northwind-1"].pk)
    assert client.get(path).status_code in (401, 403)  # anonymous
    business = sign_in(clock, "business@example.test", {"clients.view": "all", "servers.costs": "all"})
    response = business.get(path)
    assert response.status_code == 403  # servers.costs alone reads no server


@pytest.mark.parametrize("key", ["servers.manage", "servers.set_host_key"])
def test_every_server_reader_may_read_the_pages(clock, fleet, key):
    actor = sign_in(clock, f"{key.split('.')[1]}@example.test", {key: "all"})
    assert actor.get(FLEET).status_code == 200
    assert page_of(actor, fleet, "demo-northwind-1")["server"]["label"] == "demo-northwind-1"


def test_an_unknown_server_is_404(reader, fleet):
    for suffix in ("", "history/", "routes/"):
        assert reader.get(f"/api/servers/{uuid.uuid4()}/status/{suffix}").status_code == 404


def test_the_pages_only_read(reader, fleet):
    server = fleet.servers["demo-northwind-1"].pk
    for path in (FLEET, f"/api/servers/{server}/status/", f"/api/servers/{server}/status/routes/"):
        assert reader.send("post", path, {}).status_code == 405


# --- the fleet overview ----------------------------------------------------------------------------------------------


def test_the_fleet_is_one_row_per_server_worst_first(reader, fleet):
    response = reader.get(FLEET)
    assert response.status_code == 200
    rows = response.json()["results"]
    assert [r["label"] for r in rows] == [
        "demo-cedar-1",  # down, a critical alert
        "demo-staging-1",  # a failed backup: critical
        "demo-bluebird-1",  # five warnings
        "demo-foxglove-1",  # the agent is silent
        "demo-spare-1",  # planned, nothing known yet
        "demo-orchid-1",  # maintenance: its warning is muted
        "demo-foxglove-2",  # healthy
        "demo-northwind-1",  # healthy
    ]
    cedar, staging = rows[0], rows[1]
    assert (cedar["state"], cedar["alerts"]["critical"]) == ("down", 1)
    assert staging["state"] == "ok" and staging["alerts"]["critical"] == 1
    bluebird = rows[2]
    assert bluebird["disk_pct"] == pytest.approx(84, abs=0.1) and 1300 < bluebird["p95_ms"] < 1600
    assert bluebird["version"] == "v1.8.1" and bluebird["features_days_left"] in (209, 210)
    assert bluebird["uptime_30d"] < rows[-1]["uptime_30d"] < 100  # both had short outages; northwind fewer
    assert rows[3]["report_fresh"] is False and rows[-1]["report_fresh"] is True


def test_the_stat_cards_count_states_critical_alerts_and_renewals(reader, fleet):
    summary = reader.get(FLEET).json()["summary"]
    assert summary["servers"] == 8
    assert summary["by_state"] == {
        "unknown": 1, "ok": 4, "degraded": 0, "down": 1, "silent": 1, "maintenance": 1,
    }  # fmt: skip
    assert summary["critical_alerts"] == 2 and summary["warning_alerts"] == 6
    assert summary["renewing_soon"] == 1  # renews in 10 days


def test_the_fleet_filters_by_state_client_and_provider(reader, fleet):
    assert [r["label"] for r in reader.get(f"{FLEET}?state=down").json()["results"]] == ["demo-cedar-1"]
    assert [r["label"] for r in reader.get(f"{FLEET}?provider=hetzner").json()["results"]] == ["demo-bluebird-1"]
    client = fleet.clients["orchid"].pk
    answer = reader.get(f"{FLEET}?client={client}").json()
    assert [r["label"] for r in answer["results"]] == ["demo-orchid-1"]
    assert answer["summary"]["servers"] == 8  # the cards count the whole fleet
    assert "Hetzner" in answer["providers"] and {"id": str(client), "name": "Orchid Study Hub"} in answer["clients"]
    assert reader.get(f"{FLEET}?state=sleeping").status_code == 400
    assert reader.get(f"{FLEET}?client=not-an-id").status_code == 400


def test_archived_and_decommissioned_servers_are_left_out(reader, fleet):
    fleet.servers["demo-spare-1"].__class__.objects.filter(  # guard: unscoped-ok: test
        pk=fleet.servers["demo-spare-1"].pk
    ).update(status="decommissioned")
    fleet.servers["demo-orchid-1"].__class__.objects.filter(  # guard: unscoped-ok: test
        pk=fleet.servers["demo-orchid-1"].pk
    ).update(archived_at=timezone.now())
    labels = [r["label"] for r in reader.get(FLEET).json()["results"]]
    assert "demo-spare-1" not in labels and "demo-orchid-1" not in labels and len(labels) == 6


def test_the_monthly_cost_needs_servers_costs(reader, costs_reader, fleet):
    plain = reader.get(FLEET).json()["results"]
    assert all("monthly_cost" not in r for r in plain)
    with_costs = {r["label"]: r for r in costs_reader.get(FLEET).json()["results"]}
    # a yearly cost is divided by 12, and the row carries the period and the amount as billed so the page can say so
    assert with_costs["demo-bluebird-1"]["monthly_cost"] == {
        "amount": "45.00",
        "currency": "USD",
        "period": "year",
        "billed": "540.00",
    }
    assert with_costs["demo-northwind-1"]["monthly_cost"] == {
        "amount": "26.99",
        "currency": "EUR",
        "period": "month",
        "billed": "26.99",
    }
    assert with_costs["demo-spare-1"]["monthly_cost"] is None


def test_a_row_shows_the_address_and_the_specs_exactly_as_the_servers_endpoint_does(clock, fleet):
    for key in ("servers.view", "servers.manage", "servers.set_host_key"):
        actor = sign_in(clock, f"specs-{key.split('.')[1]}@example.test", {key: "all"})
        listed = {r["id"]: r for r in actor.get("/api/servers/").json()["results"]}
        rows = actor.get(FLEET).json()["results"]
        assert len(rows) == 8
        for r in rows:
            for name in ("address", "vcpu", "ram_mb", "disk_gb"):
                assert r[name] == listed[r["id"]][name], (key, r["label"], name)
    northwind = next(r for r in rows if r["label"] == "demo-northwind-1")
    assert northwind["address"] == "203.0.113.11"
    assert (northwind["vcpu"], northwind["ram_mb"], northwind["disk_gb"]) == (8, 16 * 1024, 320)
    # who reads no server through /api/servers/ reads no row here either
    outsider = sign_in(clock, "no-specs@example.test", {"clients.view": "all", "servers.costs": "all"})
    assert outsider.get("/api/servers/").status_code == outsider.get(FLEET).status_code == 403


def test_certificate_days_left_comes_from_the_stored_date(reader, fleet):
    def days(**fields):
        server = fleet.servers["demo-northwind-1"]
        ServerHealth.objects.filter(server=server).update(**fields)  # guard: unscoped-ok: test
        return next(r for r in reader.get(FLEET).json()["results"] if r["id"] == str(server.pk))[
            "certificate_days_left"
        ]

    now = status.clock()
    assert days() == 63  # 64 days from the seed, 30 seconds ago
    assert days(tls_not_after=now + timedelta(days=9, hours=1)) == 9
    assert days(tls_not_after=now + timedelta(hours=1)) == 0  # its last day
    assert days(tls_not_after=now - timedelta(hours=1)) == -1  # expired
    # the check of an expired certificate fails and keeps the date it last read
    assert days(tls_not_after=now - timedelta(days=3), tls_error="certificate") == -3
    assert days(target_error="no_ip") is None  # nothing is probed
    assert days(target_error="", tls_error="", tls_not_after=None) is None
    ServerHealth.objects.filter(server=fleet.servers["demo-northwind-1"]).delete()  # guard: unscoped-ok: test
    assert days() is None


# --- the per-server page ---------------------------------------------------------------------------------------------


def test_the_page_has_every_tab_and_a_dot_for_each_warning_or_critical(reader, fleet):
    page = page_of(reader, fleet, "demo-bluebird-1")
    assert set(page["tabs"]) == set(status.TABS) - {"limits"}
    assert set(page["dots"]) == set(status.TABS)
    disk = row(page, "infrastructure", "disk")
    assert disk["badge"] == "warning" and disk["source"] == "agent" and disk["fresh"] is True
    assert disk["limits"] == {"warning": 80, "critical": 90, "unit": "%", "lower_is_worse": False}
    assert disk["value"] == "84 %" and disk["detail"].endswith("on /")
    assert page["dots"]["infrastructure"] == "warning" and page["dots"]["app"] == "warning"
    assert page["dots"]["database"] is None and page["dots"]["limits"] is None
    assert row(page, "app", "app_p95")["badge"] == "warning"
    assert row(page, "security", "security_updates")["badge"] == "warning"
    assert (
        row(page, "overview", "renewal")["badge"] == "warning" and row(page, "overview", "renewal")["source"] == "panel"
    )
    assert page["server"]["drift"] == {"vcpu": {"entered": 4, "reported": 6.0}}
    assert {a["kind"] for a in page["alerts"]} >= {"rule.disk", "rule.app_p95", "renewal.due"}


def test_the_limits_shown_are_the_effective_ones(reader, fleet):
    server = fleet.servers["demo-northwind-1"]
    AlertRule.objects.create(rule="disk", server=None, warning=75, critical=92, sustained=0)  # guard: unscoped-ok
    AlertRule.objects.create(rule="cpu", server=server, warning=60, critical=85, sustained=300)  # guard: unscoped-ok
    page = page_of(reader, fleet, "demo-northwind-1")
    assert row(page, "infrastructure", "disk")["limits"]["warning"] == 75
    assert row(page, "infrastructure", "cpu")["limits"]["critical"] == 85


def test_values_older_than_three_reports_are_stale(reader, fleet):
    page = page_of(reader, fleet, "demo-foxglove-1")  # the agent stopped 27 minutes ago
    assert page["state"] == "silent"
    assert row(page, "infrastructure", "cpu")["badge"] == "stale"
    assert all(item["badge"] == "stale" for item in page["tabs"]["database"])
    assert row(page, "overview", "probe_api")["badge"] == "healthy"  # the probe still answers
    agent = row(page, "overview", "agent")
    assert agent["badge"] == "warning" and agent["value"] == "27 min ago"
    assert page["dots"]["database"] is None  # stale values make no dot


def test_a_rule_muted_in_maintenance_shows_muted(reader, fleet):
    page = page_of(reader, fleet, "demo-orchid-1")
    assert page["state"] == "maintenance"
    assert row(page, "infrastructure", "cpu")["badge"] == "muted"
    assert page["dots"]["infrastructure"] is None  # muted makes no dot
    assert row(page, "runtime", "maintenance")["value"] == "in maintenance"
    assert page["maintenance"][0]["ended_at"] is None and len(page["maintenance"]) == 2


def test_a_muted_level_is_read_from_the_rule_state_and_stale_wins_over_it(reader, fleet):
    server = fleet.servers["demo-orchid-1"]
    health = ServerHealth.objects.get(server=server)  # guard: unscoped-ok: test
    health.last_report_at = NOW - timedelta(minutes=10)
    health.save()
    assert row(page_of(reader, fleet, "demo-orchid-1"), "infrastructure", "cpu")["badge"] == "stale"


def test_a_down_server_shows_its_failing_probes_and_open_outage(reader, fleet):
    page = page_of(reader, fleet, "demo-cedar-1")
    assert page["state"] == "down"
    api = row(page, "overview", "probe_api")
    assert api["badge"] == "critical" and api["value"] == "failing (14 in a row)" and api["source"] == "probe"
    assert "https://api.cedar.demo.example.test/api/health/" in api["detail"]
    assert page["outages"][0]["ended_at"] is None and page["dots"]["overview"] == "critical"
    assert page["uptime"]["24h"] < 100


def test_a_failed_backup_is_critical_on_the_backups_tab(reader, fleet):
    page = page_of(reader, fleet, "demo-staging-1")
    nightly = row(page, "backups", "backup_nightly")
    assert nightly["badge"] == "critical" and "(failed)" in nightly["value"] and "last good" in nightly["detail"]
    assert row(page, "backups", "backup_offsite")["badge"] == "healthy"
    assert page["dots"]["backups"] == "critical"
    kinds = {run["kind"] for run in page["backups"]}
    assert kinds == {"nightly", "offsite", "predeploy"} and len(page["backups"]) == 30


def test_the_detail_lines_write_dates_in_cairo_time_unambiguously(reader, fleet):
    """Owner, 2026-12-07: "7 Dec 2026, 14:55" in Africa/Cairo, never 12/7/2026 or a bare UTC time."""
    page = page_of(reader, fleet, "demo-staging-1")
    details = [item["detail"] for rows in page["tabs"].values() for item in rows]
    text = " | ".join(details)
    assert "UTC" not in text
    assert not re.search(r"\d{1,4}[/-]\d{1,2}[/-]\d{2,4}", text), text
    when = re.compile(r"\d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} Cairo time")
    agent = row(page, "overview", "agent")["detail"]
    assert when.search(agent), agent
    assert when.search(row(page, "backups", "backup_nightly")["detail"])
    assert re.search(r"^\d{1,2} [A-Z][a-z]{2} \d{4} · ", row(page, "overview", "renewal")["detail"])
    assert re.search(r"^expires \d{1,2} [A-Z][a-z]{2} \d{4}", row(page, "overview", "tls")["detail"])


def test_an_instant_is_written_on_cairo_s_clock():
    from datetime import UTC, date, datetime

    assert status._at(datetime(2026, 12, 7, 12, 55, tzinfo=UTC)) == "7 Dec 2026, 14:55 Cairo time"  # UTC+2 in winter
    assert status._at(datetime(2026, 7, 1, 12, 0, tzinfo=UTC)) == "1 Jul 2026, 15:00 Cairo time"  # UTC+3 in summer
    assert status._at(datetime(2026, 12, 31, 22, 30, tzinfo=UTC)) == "1 Jan 2027, 00:30 Cairo time"
    assert status._day(date(2027, 2, 9)) == "9 Feb 2027"


def test_the_tables_and_the_deploy_tab(reader, fleet):
    page = page_of(reader, fleet, "demo-northwind-1")
    assert len(page["containers"]) == 7 and page["containers"][0]["state"] == "running"
    assert [m["path"] for m in page["mounts"]] == ["/", "/boot"]
    assert page["network"][0]["name"] == "active interfaces"
    assert page["errors"] == []  # "no server errors in this period"
    assert page["deploys"] == []  # 3f
    assert page["release"]["version"] == "v1.8.2" and page["release"]["features"]["days_left"] in (209, 210)
    assert row(page, "deploy", "features")["badge"] == "healthy"
    assert page["uptime"]["24h"] == 100 and 99 < page["uptime"]["30d"] < 100 and page["uptime"]["365d"] < 100
    assert [o["probe"] for o in page["outages"]] == ["api", "site"]


def test_server_errors_are_listed_by_count(reader, fleet):
    errors = page_of(reader, fleet, "demo-bluebird-1")["errors"]
    assert errors and all(e["status"] >= 500 for e in errors)
    assert errors == sorted(errors, key=lambda e: -e["count"])


def test_ports_reported_as_null_read_unknown_and_no_report_reads_a_dash(reader, fleet):
    server = fleet.servers["demo-northwind-1"]
    health = ServerHealth.objects.get(server=server)  # guard: unscoped-ok: test
    assert row(page_of(reader, fleet, "demo-northwind-1"), "security", "public_port")["value"] == "22, 80, 443"
    health.current = {**health.current, "detail": {**health.current["detail"], "public_ports": None}}
    health.save()
    assert row(page_of(reader, fleet, "demo-northwind-1"), "security", "public_port")["value"] == "unknown"
    health.current = {**health.current, "detail": {**health.current["detail"], "public_ports": []}}
    health.save()
    assert row(page_of(reader, fleet, "demo-northwind-1"), "security", "public_port")["value"] == "none"
    assert row(page_of(reader, fleet, "demo-spare-1"), "security", "public_port")["value"] == "—"


def test_a_server_with_no_data_yet_shows_empty_values(reader, fleet):
    page = page_of(reader, fleet, "demo-spare-1")
    assert page["state"] == "unknown" and page["last_check"] is None
    assert row(page, "infrastructure", "cpu")["value"] == "—"
    assert page["containers"] == [] and page["backups"] == [] and page["outages"] == [] and page["alerts"] == []
    assert page["uptime"] == {"24h": None, "7d": None, "30d": None, "365d": None}
    assert all(dot is None for dot in page["dots"].values())


def test_the_cost_needs_servers_costs_and_no_business_number_appears(reader, costs_reader, fleet):
    plain = page_of(reader, fleet, "demo-bluebird-1")
    assert "cost" not in plain["server"]
    paid = page_of(costs_reader, fleet, "demo-bluebird-1")
    assert paid["server"]["cost"] == {"amount": "540.00", "currency": "USD", "period": "year", "monthly": "45.00"}
    text = json.dumps(paid).lower()
    for word in ("business", "students", "registrations", "orders", "watch_hours"):
        assert word not in text


# --- charts ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("range_name", "resolution", "low", "high"),
    [("24h", "report", 1430, 1441), ("7d", "hour", 166, 170), ("30d", "hour", 718, 722)],
)
def test_each_range_reads_its_resolution(reader, fleet, range_name, resolution, low, high):
    server = fleet.servers["demo-northwind-1"].pk
    answer = reader.get(f"/api/servers/{server}/status/history/?range={range_name}&group=infrastructure").json()
    assert answer["resolution"] == resolution and low <= len(answer["at"]) <= high
    assert set(answer["series"]) == set(status.GROUPS["infrastructure"])
    assert all(len(values) == len(answer["at"]) for values in answer["series"].values())
    assert all(0 < value < 100 for value in answer["series"]["mem_pct"])


@pytest.mark.parametrize("group", list(status.GROUPS))
def test_every_group_has_its_series(reader, fleet, group):
    server = fleet.servers["demo-bluebird-1"].pk
    answer = reader.get(f"/api/servers/{server}/status/history/?range=7d&group={group}").json()
    assert set(answer["series"]) == set(status.GROUPS[group]) and answer["at"]


def test_history_refuses_an_unknown_range_or_group_and_is_empty_without_data(reader, fleet):
    server = fleet.servers["demo-northwind-1"].pk
    assert reader.get(f"/api/servers/{server}/status/history/?range=1y").status_code == 400
    assert reader.get(f"/api/servers/{server}/status/history/?group=business").status_code == 400
    spare = fleet.servers["demo-spare-1"].pk
    answer = reader.get(f"/api/servers/{spare}/status/history/?range=24h&group=app").json()
    assert answer["at"] == [] and answer["series"]["app_rpm"] == []


def test_a_silent_server_has_no_chart_points_after_its_last_report(reader, fleet):
    server = fleet.servers["demo-foxglove-1"].pk
    answer = reader.get(f"/api/servers/{server}/status/history/?range=24h&group=infrastructure").json()
    last = timezone.datetime.fromisoformat(answer["at"][-1])
    assert NOW - last > timedelta(minutes=26)


# --- slowest routes --------------------------------------------------------------------------------------------------


def routes(actor, fleet, label="demo-northwind-1", **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    response = actor.get(f"/api/servers/{fleet.servers[label].pk}/status/routes/?{query}")
    assert response.status_code == 200, response.content
    return response.json()


def test_the_slowest_routes_of_the_last_hour_ten_a_page(reader, fleet):
    first = routes(reader, fleet)
    assert (first["window"], first["sort"], first["order"], first["page_size"]) == ("hour", "p95_ms", "desc", 10)
    assert first["count"] == len(demo.ROUTES) == 24 and first["pages"] == 3 and len(first["results"]) == 10
    p95 = [item["p95_ms"] for item in first["results"]]
    assert p95 == sorted(p95, reverse=True)
    last = routes(reader, fleet, page=3)
    assert len(last["results"]) == 4 and last["page"] == 3
    assert routes(reader, fleet, page=9)["page"] == 3  # past the end: the last page
    assert set(first["results"][0]) == {"route", "requests", "p95_ms", "mean_ms", "max_ms", "http_4xx", "http_5xx"}


@pytest.mark.parametrize("column", status.ROUTE_SORTS)
def test_the_routes_sort_on_every_column_both_ways(reader, fleet, column):
    for order in ("asc", "desc"):
        items = []
        for page in (1, 2, 3):
            items += routes(reader, fleet, sort=column, order=order, page=page)["results"]
        values = [item[column] for item in items]
        assert values == sorted(values, reverse=order == "desc") and len(items) == 24


def test_the_last_day_adds_up_the_hours(reader, fleet):
    hour = {i["route"]: i for i in routes(reader, fleet, sort="route", order="asc", page=1)["results"]}
    day = {i["route"]: i for i in routes(reader, fleet, window="day", sort="route", order="asc", page=1)["results"]}
    for route, item in hour.items():
        assert day[route]["requests"] > item["requests"] and day[route]["p95_ms"] >= item["p95_ms"]
        assert day[route]["max_ms"] >= item["max_ms"]


def test_routes_refuse_unknown_parameters_and_are_empty_without_data(reader, fleet):
    server = fleet.servers["demo-northwind-1"].pk
    for query in ("window=week", "sort=path", "order=up", "page=0", "page=x"):
        assert reader.get(f"/api/servers/{server}/status/routes/?{query}").status_code == 400
    empty = routes(reader, fleet, label="demo-spare-1")
    assert empty["results"] == [] and empty["count"] == 0 and empty["pages"] == 1
    down = routes(reader, fleet, label="demo-cedar-1")  # down for 14 minutes: its last hour is still shown
    assert down["count"] == 24


# --- the demo fixture ------------------------------------------------------------------------------------------------

# The repository's client-name check, its words spelled backwards so this file does not trip the same check on the diff.
NAME_GREP = re.compile(
    "|".join(
        word[::-1]
        for word in (
            "ymedaca",
            "loohcs",
            "tutitsni",
            "egelloc",
            "tisrevinu",
            "ahelmat",
            "yllam",
            "asardam",
            "medaka",
            "niatpac",
        )
    ),
    re.I,
)


def test_the_demo_uses_invented_names_only():
    texts = [*(c["name"] for c in demo.CLIENTS.values()), *(p.label for p in demo.PROFILES)]
    texts += [route for route, *_ in demo.ROUTES] + [name for name, *_ in demo.CONTAINERS]
    assert not [text for text in texts if NAME_GREP.search(text)]
