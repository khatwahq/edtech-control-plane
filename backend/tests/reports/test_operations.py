"""``GET /api/reports/operations/`` (docs/design/reports.md §5). Now is 15 December 2026, 12:00 in Cairo."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from deployments.models import DeployJob, Deployment
from fleet.models import Client
from monitoring.models import MetricDay, Outage, UptimeDay
from notifications.models import Alert
from reports import operations, views
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.fleet.conftest import make_client, make_release, make_server
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db
PATH = "/api/reports/operations/"
NOW = timezone.make_aware(datetime(2026, 12, 15, 12))
TODAY = date(2026, 12, 15)
EVERY = dict.fromkeys(("servers.view", "clients.view", "deploy.uat", "alerts.view"), "all")


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    monkeypatch.setattr(operations, "_now", lambda: NOW)
    real = views.parse_period
    monkeypatch.setattr(views, "parse_period", lambda params: real(params, TODAY))


@pytest.fixture
def reader(db, clock):  # noqa: F811
    return sign_in(clock, "ops.reader@example.test", EVERY)


def at(day: int, hour: int = 12, month: int = 12) -> datetime:
    return timezone.make_aware(datetime(2026, month, day, hour))


def server(name: str, **fields):
    return make_server(label=name, client=make_client(name=f"Client {name}"), status="ready", **fields)


def checks(row, day: date, probed: int, up: int) -> None:
    UptimeDay.objects.create(server=row, day=day, probed=probed, up=up)  # guard: unscoped-ok: test


def went_down(row, start: datetime, minutes: int | None, cause="down") -> None:
    ended = None if minutes is None else start + timedelta(minutes=minutes)
    Outage.objects.create(server=row, started_at=start, ended_at=ended, probe="api", cause=cause)


def deployed(row, who, state: str, started: datetime) -> None:
    release = make_release()
    # guard: unscoped-ok: test
    job = DeployJob.objects.create(
        client=row.client, release=release, requested_by=who.user, reason="Made up.", state="done"
    )
    # guard: unscoped-ok: test
    Deployment.objects.create(
        job=job, client=row.client, server=row, release=release, kind="update", stage="uat", state=state,
        started_at=started, finished_at=started + timedelta(minutes=5),
    )  # fmt: skip


def read(reader, query: str = "") -> dict:
    answer = reader.get(PATH + query)
    assert answer.status_code == 200, answer.content
    assert answer["Cache-Control"] == "no-store"
    return answer.json()


def test_who_may_read_what(clock):  # noqa: F811
    assert sign_in(clock, "none@example.test", {"clients.view": "all"}).get(PATH).status_code == 403
    data = read(sign_in(clock, "servers@example.test", {"servers.view": "all"}))
    assert data["deployments"] == data["alerts"] == {"hidden": True}


def test_uptime_and_the_minutes_down(reader):
    one, two = server("one"), server("two")
    server("unwatched")
    server("gone", archived_at=timezone.now())
    checks(one, date(2026, 12, 1), 100, 100)
    checks(one, date(2026, 12, 2), 100, 90)
    checks(two, TODAY, 200, 200)
    checks(two, date(2026, 11, 3), 100, 50)
    checks(two, date(2026, 11, 29), 100, 0)  # after the 15th: not compared
    went_down(one, at(2), 26)
    went_down(one, at(3), 500, cause="deploy")
    went_down(two, at(30, 23, month=11) + timedelta(minutes=50), 15)  # 5 of its minutes are in December
    went_down(two, NOW - timedelta(minutes=4), None)  # still down
    data = read(reader)
    assert (data["servers"], data["measured"]) == (3, 2)
    up = data["uptime"]
    assert (up["bp"], up["previous_bp"], up["down_minutes"]) == (9_750, 5_000, 35)
    rows = {row["server"]["label"]: row for row in up["rows"]}
    assert (rows["one"]["bp"], rows["one"]["down_minutes"], rows["two"]["down_minutes"]) == (9_500, 26, 9)
    assert rows["one"]["days"][:3] == [10_000, 9_000, None] and len(rows["one"]["days"]) == 15
    assert (rows["unwatched"]["bp"], rows["unwatched"]["down_minutes"]) == (None, None)
    assert rows["one"]["client"]["name"] == "Client one"


def test_a_server_with_a_failed_check_never_reads_100(reader):
    checks(server("one"), date(2026, 12, 1), 525_418, 525_402)
    checks(server("two"), date(2026, 12, 1), 525_418, 525_418)
    up = read(reader)["uptime"]
    rows = {row["server"]["label"]: row for row in up["rows"]}
    assert (up["bp"], rows["one"]["bp"], rows["one"]["days"][0], rows["two"]["bp"]) == (9_999, 9_999, 9_999, 10_000)


def test_just_after_midnight_today_says_when_its_checks_begin(reader, monkeypatch):
    checks(server("one"), date(2026, 12, 14), 100, 100)  # the UTC day that is still running
    monkeypatch.setattr(operations, "_now", lambda: at(15, 1))
    data = read(reader, "?period=custom&from=2026-12-15&to=2026-12-15")
    assert (data["measured"], data["uptime"]["bp"]) == (0, None)
    assert data["uptime"]["starts_at"] == "2026-12-15T02:00:00+02:00"
    assert read(reader)["uptime"]["starts_at"] is None  # the month began long ago
    monkeypatch.setattr(operations, "_now", lambda: at(15, 2))
    assert read(reader, "?period=custom&from=2026-12-15&to=2026-12-15")["uptime"]["starts_at"] is None


def test_only_a_version_seen_running_is_a_success(reader):
    one = server("one")
    for state in ("verified", "verified", "verified", "verified_rolled_back"):
        deployed(one, reader, state, at(5))
    deployed(one, reader, "running", at(6))
    deployed(one, reader, "failed_after_migrate", at(4, month=11))
    found = read(reader)["deployments"]
    assert (found["worked"], found["failed"], found["success_bp"], found["previous_bp"]) == (3, 1, 7_500, 0)
    assert found["by_month"][-2:] == [
        {"month": "2026-11", "worked": 0, "failed": 1}, {"month": "2026-12", "worked": 3, "failed": 1},
    ]  # fmt: skip


def test_the_alerts_of_the_period_that_the_reader_may_see(reader):
    one = server("one")
    for n, (kind, day, month, done, audience) in enumerate(
        (
            ("backup.stale", 2, 12, None, ""),
            ("backup.stale", 3, 12, at(4), ""),
            ("health.down", 4, 12, at(4), ""),
            ("finance.overdue", 4, 12, None, "finance.view"),
            ("health.down", 4, 11, at(5, month=11), ""),
            ("health.down", 28, 11, at(29, month=11), ""),
        )
    ):
        # guard: unscoped-ok: test
        Alert.objects.create(
            kind=kind, severity="warning", subject_type="server", subject_id=one.pk, dedupe=f"d{n}", text="x",
            opened_at=at(day, month=month), resolved_at=done, audience=audience,
        )  # fmt: skip
    found = read(reader)["alerts"]
    assert (found["count"], found["previous"], found["change_bp"], found["open"]) == (3, 1, 20_000, 1)
    assert found["by_kind"][0] == {"kind": "backup.stale", "count": 2, "open": 1}
    other = server("two").client
    assert read(reader, f"?client={other.pk}")["alerts"]["count"] == 0


def test_the_versions_by_number_and_who_is_held(reader):
    old, new = make_release("v1.9.0", published_at=at(1)), make_release("v1.10.0")
    make_release("v2.0.0", withdrawn=True)
    rows = [server(name, installed_release=new, installed_recorded_at=NOW) for name in ("a", "b")]
    server("c", installed_release=old, installed_recorded_at=NOW)
    server("d")
    Client.objects.filter(pk=rows[0].client_id).update(pinned_release=new)  # guard: unscoped-ok: test
    found = read(reader)["versions"]
    assert (found["newest"], found["on_newest"], found["unknown"]) == ("v1.10.0", 2, 1)
    assert [(row["tag"], row["servers"]) for row in found["rows"]] == [("v1.10.0", 2), ("v1.9.0", 1)]
    assert found["pinned"] == [{"client": {"id": str(rows[0].client_id), "name": "Client a"}, "tag": "v1.10.0"}]


def test_disks_response_and_recovery(reader):
    full, calm = server("full"), server("calm")
    server("silent")
    for age in range(10):
        day = TODAY - timedelta(days=age)
        MetricDay.objects.create(  # guard: unscoped-ok: test
            server=full, day=day, samples=1, stats={"disk_pct_max": [0, 70 - age, 0], "app_mean_ms": [0, 400, 0]}
        )
    MetricDay.objects.create(  # guard: unscoped-ok: test
        server=calm, day=TODAY, samples=30, stats={"disk_pct_max": [0, 20.5, 0], "app_mean_ms": [0, 200, 0]}
    )
    went_down(full, at(4, month=11), 10)
    went_down(full, at(5, month=11), 20)
    went_down(full, NOW - timedelta(minutes=4), None)
    data = read(reader)
    assert [(row["server"]["label"], row["used_bp"]) for row in data["disks"]] == [
        ("full", 7_000), ("calm", 2_050), ("silent", None),
    ]  # fmt: skip
    assert (data["disks"][0]["forecast"]["status"], data["disks"][0]["forecast"]["days"]) == ("growing", 10)
    assert data["response"][-1] == {"month": "2026-12", "ms": 250} and data["response"][-2]["ms"] is None
    assert data["recovery"][-2:] == [
        {"month": "2026-11", "minutes": 15, "outages": 2}, {"month": "2026-12", "minutes": None, "outages": 0},
    ]  # fmt: skip


def test_one_client_and_an_unknown_one(reader):
    one, two = server("one"), server("two")
    checks(one, TODAY, 10, 5)
    checks(two, TODAY, 10, 10)
    data = read(reader, f"?client={one.client_id}")
    assert (data["servers"], data["uptime"]["bp"]) == (1, 5_000)
    lonely = make_client(name="No server")
    assert reader.get(f"{PATH}?client={lonely.pk}").status_code == 400


def test_a_long_period_and_an_empty_one(reader):
    checks(server("one"), date(2026, 3, 1), 10, 10)
    data = read(reader, "?period=lifetime")
    assert data["period"]["from"] == "2026-03-01" and data["uptime"]["rows"][0]["days"] == []
    assert read(reader)["uptime"]["bp"] is None


def test_the_queries_do_not_grow(reader):
    def cost() -> int:
        with CaptureQueriesContext(connection) as seen:
            read(reader)
        return len(seen)

    def add(name: str) -> None:
        row = server(name, installed_release=make_release(), installed_recorded_at=NOW)
        checks(row, TODAY, 10, 10)
        went_down(row, at(3), 5)
        deployed(row, reader, "verified", at(3))

    add("one")
    before = cost()
    for name in ("two", "three", "four"):
        add(name)
    assert cost() == before
