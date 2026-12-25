"""The business numbers (observability O5): ``BusinessDay`` from the business source's reports only, the day as a
rollup of its reports, ``Client.business_source`` (set when a client has one ``ready`` server, changed with
``servers.manage`` on the client's version, audited flat), ``clients.business_metrics`` (scope ``all``), the read API,
and no business value in anything a server permission reads."""

from __future__ import annotations

import copy
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from django.core.cache import cache
from django.utils import timezone

from audit.models import AuditEvent
from core.periods import parse_period
from fleet.models import Client, Server
from monitoring import business, ingest, tokens
from monitoring.models import ACTIVITY_DAILY, BusinessDay, ReportSample, ServerHealth
from monitoring.report_schema import BUSINESS_DETAIL
from rbac import catalog
from tests.fleet.conftest import version_of
from tests.rbac.conftest import sign_in

from .conftest import IP, make_client, make_server

pytestmark = pytest.mark.django_db
T0 = datetime(2027, 3, 1, 10, 0, tzinfo=UTC)  # Cairo is UTC+2 on this date
VECTOR = json.loads((Path(__file__).parents[2] / "monitoring/schema/report-v1.json").read_text())
VECTOR_V4 = json.loads((Path(__file__).parents[2] / "monitoring/schema/report-v4.json").read_text())
OTHER_IP = "11.0.0.2"
BUSINESS_KEYS = ("students_total", "active_7d", "active_30d", "registrations", "watch_hours", "exam_attempts",
                 "interactive_answers", "daily_actions", "orders")  # fmt: skip
SERVER_READ_KEYS = {"servers.view": "all", "servers.manage": "all", "monitoring.limits": "all"}


class Now:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def now(monkeypatch):
    cache.clear()
    clock = Now()
    monkeypatch.setattr(ingest, "_now", clock)
    return clock


def set_source(client: Client, server: Server | None) -> None:
    Client.objects.filter(pk=client.pk).update(business_source=server)  # guard: unscoped-ok: test setup


def rows(client) -> list[BusinessDay]:
    return list(BusinessDay.objects.filter(client=client).order_by("day"))  # guard: unscoped-ok: test


def events(action: str, outcome: str = "success") -> list[AuditEvent]:
    rows = AuditEvent.objects.filter(action=action, outcome=outcome)  # guard: unscoped-ok: test
    return list(rows.order_by("seq"))


def numbers(students=1200, registrations=7, orders=None, **more) -> dict:
    values = copy.deepcopy(VECTOR["business"])
    values.update(students_total=students, registrations_day=registrations, **more)
    if orders is not None:
        values["orders"] = orders
    return values


class Agent:
    """One server's agent: its token, its stream and its sequence."""

    def __init__(self, server, ip=IP):
        self.server, self.ip, self.seq = server, ip, 0
        self.bearer = tokens._new(server, None).bearer

    def send(self, client, now, *, business="vector", age=0, late=False, at=None, vector=VECTOR):
        self.seq += 1
        body = copy.deepcopy(vector)
        sent = at or now.now
        body.update(server=str(self.server.pk), seq=self.seq, stream="stream-aaaaaaaaaaaaaaaa", late=late, age_s=age)
        body["sent_at"] = sent.strftime("%Y-%m-%dT%H:%M:%SZ")
        if business != "vector":
            body["business"] = business
        response = client.generic(
            "POST",
            "/hooks/report/",
            json.dumps(body).encode(),
            content_type="application/json",
            REMOTE_ADDR=self.ip,
            HTTP_AUTHORIZATION=f"Bearer {self.bearer}",
        )
        assert response.status_code == 204, response.content
        return response


@pytest.fixture
def owner_client(db):
    return make_client()


@pytest.fixture
def source(owner_client):
    server = make_server(client=owner_client, status="ready", address=IP)
    set_source(owner_client, server)
    return Agent(server)


# --- only the business source counts ---------------------------------------------------------------------------------


def test_only_the_business_source_values_are_kept(client, owner_client, source, now):
    other = Agent(make_server(client=owner_client, status="ready", address=OTHER_IP), OTHER_IP)
    other.send(client, now, business=numbers(students=999_999))
    assert rows(owner_client) == []  # another server of the same client: ignored
    source.send(client, now, business=numbers(students=1500))
    now.now += timedelta(minutes=1)
    other.send(client, now, business=numbers(students=999_999))
    [row] = rows(owner_client)
    assert row.students_total == 1500 and row.server_id == source.server.pk
    # the other server's report itself was accepted and stored (its business values were not)
    assert ReportSample.objects.filter(server=other.server).count() == 2  # guard: unscoped-ok: test


def test_a_client_without_a_source_keeps_nothing(client, owner_client, source, now):
    set_source(owner_client, None)
    source.send(client, now)
    assert rows(owner_client) == []


def test_a_server_without_a_client_keeps_nothing(client, now):
    server = make_server(status="ready", address=IP)
    Agent(server).send(client, now)
    assert BusinessDay.objects.count() == 0  # guard: unscoped-ok: test


def test_a_report_without_business_values_changes_nothing(client, owner_client, source, now):
    source.send(client, now, business=numbers(students=10))
    now.now += timedelta(minutes=1)
    source.send(client, now, business=None)
    assert rows(owner_client)[0].students_total == 10


def test_the_row_holds_every_value_of_the_report(client, owner_client, source, now):
    source.send(client, now)
    [row] = rows(owner_client)
    b = VECTOR["business"]
    assert (row.day, row.sampled_at) == (date(2027, 3, 1), T0)
    assert (row.students_total, row.active_7d, row.active_30d) == (b["students_total"], b["active_7d"], b["active_30d"])
    assert (row.registrations, row.watch_hours, row.exam_attempts) == (
        b["registrations_day"],
        b["watch_hours_day"],
        b["exam_attempts_day"],
    )
    assert (row.interactive_answers, row.daily_actions) == (b["interactive_answers_day"], b["daily_actions"])
    assert row.orders == b["orders"]


def test_the_detailed_counts_are_kept_and_read(client, owner_client, source, now, clock):
    source.send(client, now, vector=VECTOR_V4)
    b = VECTOR_V4["business"]
    reader = sign_in(clock, "numbers@example.test", {"clients.business_metrics": "all"})
    data = business.overview(BusinessDay.objects.for_user(reader.user, "clients.business_metrics"), date(2027, 3, 1))
    latest, day, month = data["latest"], data["days"][-1], data["months"][-1]
    speaking = b["speaking"]
    same = {
        **{key: b[key] for key in ("active_1d", "paying_students", "courses_published", "enrollments_total")},
        **{key: b[f"{key}_day"] for key in ("enrollments", "lectures_watched", "lecture_completions")},
        "exam_submissions": b["exam_submissions_day"],
        **{f"speaking_{key}": speaking[key] for key in ("students_30d", "students_month", "students_total")},
        "speaking_students": speaking["students_day"],
        "speaking_attempts": speaking["attempts_day"],
        "speaking_minutes": speaking["minutes_day"],
        "speaking_refused_no_minutes": speaking["refused_no_minutes_day"],
        "speaking_refused_service": speaking["refused_service_day"],
        "speaking_score_avg": speaking["score_avg_day"],
    }
    assert {key: day[key] for key in same} == {key: latest[key] for key in same} == same
    assert (latest["courses"], latest["orders_by"]) == (b["courses"], b["orders_by"])
    assert month["speaking_attempts"] == 96 and month["paying_students"] == 730
    assert not set(ACTIVITY_DAILY) & set(month)


def test_an_older_report_leaves_the_detailed_counts_unknown(client, owner_client, source, now):
    source.send(client, now)
    [row] = rows(owner_client)
    assert row.students_total == 1200
    assert {getattr(row, name) for name in ("active_1d", "enrollments", "speaking_attempts", "courses")} == {None}


def test_speaking_that_is_off_is_unknown_not_zero(client, owner_client, source, now):
    source.send(client, now, vector=VECTOR_V4, business={**VECTOR_V4["business"], "speaking": None})
    [row] = rows(owner_client)
    assert (row.speaking_students, row.speaking_minutes, row.enrollments) == (None, None, 9)


# --- one row per day, a rollup of the day's reports ------------------------------------------------------------------


def test_the_latest_report_of_the_day_wins_for_totals_and_counters(client, owner_client, source, now):
    source.send(client, now, business=numbers(students=100, registrations=1))
    now.now += timedelta(minutes=1)
    later = [{"currency": "EUR", "count": 5, "amount": 250.0}, {"currency": "EGP", "count": 1, "amount": 10.5}]
    source.send(client, now, business=numbers(students=101, registrations=4, orders=later, active_7d=None))
    [row] = rows(owner_client)
    assert (row.students_total, row.registrations) == (101, 4)
    assert row.active_7d == VECTOR["business"]["active_7d"]  # not measured this time: the earlier one stays
    assert row.orders == later and row.sampled_at == now.now


def test_what_a_later_report_does_not_know_stays_as_measured_that_day(client, owner_client, source, now):
    full = VECTOR_V4["business"]
    source.send(client, now, vector=VECTOR_V4)
    [before] = rows(owner_client)
    assert before.speaking_minutes and before.enrollments and before.courses and before.orders_by
    names = [*business.FIELDS, "courses", "orders_by"]
    unknown = dict.fromkeys((*BUSINESS_DETAIL, "watch_hours_day", "registrations_day"))
    for later in ({**full, "speaking": None}, {**full, **unknown}):
        now.now += timedelta(minutes=1)
        source.send(client, now, vector=VECTOR_V4, business=later)
        [row] = rows(owner_client)
        assert {name: getattr(row, name) for name in names} == {name: getattr(before, name) for name in names}
    now.now += timedelta(minutes=1)
    source.send(client, now)  # the agent was rolled back to the older schema
    [row] = rows(owner_client)
    assert (row.speaking_minutes, row.enrollments) == (before.speaking_minutes, before.enrollments)


def test_orders_that_could_not_be_read_erase_nothing(client, owner_client, source, now, clock):
    unread = {**VECTOR_V4["business"], "orders": None}
    source.send(client, now, vector=VECTOR_V4, business=unread)
    [row] = rows(owner_client)
    assert row.orders is None
    reader = sign_in(clock, "numbers@example.test", {"clients.business_metrics": "all"})
    latest = reader.get(f"/api/clients/{owner_client.pk}/business/").json()["latest"]
    assert (latest["orders"], latest["orders_known"]) == ([], False)
    for later, expected in (({}, VECTOR_V4["business"]["orders"]), ({"orders": None}, None), ({"orders": []}, [])):
        now.now += timedelta(minutes=1)
        source.send(client, now, vector=VECTOR_V4, business={**VECTOR_V4["business"], **later})
        [row] = rows(owner_client)
        assert row.orders == (VECTOR_V4["business"]["orders"] if expected is None else expected)


def test_a_late_report_adds_only_what_nobody_measured(client, owner_client, source, now):
    source.send(client, now, vector=VECTOR_V4, business={**VECTOR_V4["business"], "speaking": None, "active_1d": 3})
    seen = now.now
    now.now += timedelta(minutes=1)
    source.send(client, now, vector=VECTOR_V4, late=True, age=600, at=now.now - timedelta(minutes=10))
    [row] = rows(owner_client)
    assert (row.speaking_minutes, row.active_1d, row.sampled_at) == (
        VECTOR_V4["business"]["speaking"]["minutes_day"], 3, seen,
    )  # fmt: skip


def test_a_measured_zero_replaces(client, owner_client, source, now):
    source.send(client, now, vector=VECTOR_V4)
    now.now += timedelta(minutes=1)
    zero = {**VECTOR_V4["business"], "enrollments_day": 0, "courses": [], "orders": []}
    zero["speaking"] = {**zero["speaking"], "minutes_day": 0}
    source.send(client, now, vector=VECTOR_V4, business=zero)
    [row] = rows(owner_client)
    assert (row.enrollments, row.speaking_minutes, row.courses, row.orders) == (0, 0, [], [])


def test_an_unknown_number_of_one_currency_stays_too(client, owner_client, source, now):
    first = [{"currency": "EGP", "count": 3, "amount": 90.0}]
    source.send(client, now, business=numbers(orders=first))
    now.now += timedelta(minutes=1)
    later = [{"currency": "EGP", "count": 4, "amount": None}, {"currency": "USD", "count": None, "amount": 5.0}]
    source.send(client, now, business=numbers(orders=later))
    [row] = rows(owner_client)
    assert row.orders == [{**later[0], "amount": 90.0}, later[1]]


def test_the_day_is_the_cairo_date_of_the_sample_time(client, owner_client, source, now):
    now.now = datetime(2027, 3, 1, 21, 59, tzinfo=UTC)  # 23:59 in Cairo
    source.send(client, now, business=numbers(registrations=40))
    now.now = datetime(2027, 3, 1, 22, 1, tzinfo=UTC)  # 00:01 on 2 March in Cairo
    source.send(client, now, business=numbers(registrations=1))
    assert [(row.day, row.registrations) for row in rows(owner_client)] == [
        (date(2027, 3, 1), 40),
        (date(2027, 3, 2), 1),
    ]
    assert business.day_of(datetime(2027, 7, 1, 21, 30, tzinfo=UTC)) == date(2027, 7, 2)  # summer time: UTC+3


def test_a_late_report_never_overwrites_a_newer_one(client, owner_client, source, now):
    source.send(client, now, business=numbers(students=200))
    now.now += timedelta(minutes=2)
    # a spooled report captured 30 minutes ago arrives after the live one
    source.send(client, now, business=numbers(students=150), late=True, age=1800, at=now.now - timedelta(minutes=30))
    [row] = rows(owner_client)
    assert row.students_total == 200 and row.sampled_at == T0


def test_a_late_report_fills_a_day_without_a_row(client, owner_client, source, now):
    now.now = datetime(2027, 3, 1, 22, 20, tzinfo=UTC)  # 00:20 on 2 March in Cairo; the panel was down at midnight
    sampled = now.now - timedelta(minutes=40)  # 23:40 on 1 March in Cairo
    source.send(client, now, business=numbers(registrations=33), late=True, age=2400, at=sampled)
    [row] = rows(owner_client)
    assert (row.day, row.registrations, row.sampled_at) == (date(2027, 3, 1), 33, sampled)


def test_a_late_report_older_than_an_hour_is_dropped(client, owner_client, source, now):
    source.send(client, now, business=numbers(), late=True, age=3601, at=now.now - timedelta(seconds=3601))
    assert rows(owner_client) == []


def test_a_newer_late_report_still_replaces_an_older_row(client, owner_client, source, now):
    source.send(client, now, business=numbers(students=1), late=True, age=600, at=now.now - timedelta(minutes=10))
    now.now += timedelta(seconds=10)
    source.send(client, now, business=numbers(students=2), late=True, age=300, at=now.now - timedelta(minutes=5))
    assert rows(owner_client)[0].students_total == 2


def test_a_row_from_the_previous_source_is_replaced_by_the_new_source(client, owner_client, source, now):
    source.send(client, now, business=numbers(students=1))
    other = Agent(make_server(client=owner_client, status="ready", address=OTHER_IP), OTHER_IP)
    set_source(owner_client, other.server)
    now.now += timedelta(minutes=1)
    other.send(client, now, business=numbers(students=2, active_7d=None))
    [row] = rows(owner_client)
    assert (row.students_total, row.server_id) == (2, other.server.pk)
    assert row.active_7d is None  # another server's figure is not mixed in


# --- no business value where a server permission reads ---------------------------------------------------------------


def _no_business(text: str) -> None:
    for key in ("students_total", "active_30d", "watch_hours", "exam_attempts", "interactive_answers", "orders"):
        assert key not in text, key


def test_no_business_value_in_server_health_samples_or_server_answers(client, owner_client, source, now, clock):
    source.send(client, now, business=numbers(students=424_242))
    health = ServerHealth.objects.get(server=source.server)  # guard: unscoped-ok: test
    _no_business(json.dumps(health.current))
    for sample in ReportSample.objects.filter(server=source.server):  # guard: unscoped-ok: test
        _no_business(json.dumps(sample.detail))
    reader = sign_in(clock, "server.reader@example.test", SERVER_READ_KEYS)
    for path in (
        "/api/servers/",
        f"/api/servers/{source.server.pk}/",
        f"/api/servers/{source.server.pk}/limits/",
        f"/api/servers/{source.server.pk}/report-tokens/",
        "/api/monitoring/limits/",
        "/api/clients/choices/",
    ):
        response = reader.get(path)
        assert response.status_code == 200, path
        _no_business(response.content.decode())
        assert "424242" not in response.content.decode(), path


# --- clients.business_metrics and the read API ----------------------------------------------------------------------


def test_the_permission_is_in_the_catalog_with_scope_all_and_not_dangerous():
    permission = catalog.get("clients.business_metrics")
    assert permission.scopes == ("all",) and permission.dangerous is False  # own: deferred (no account manager yet)


def test_a_business_role_without_any_server_access_reads_the_numbers(owner_client, source, clock):
    today = timezone.localdate()
    BusinessDay.objects.create(  # guard: unscoped-ok: test setup
        client=owner_client,
        day=today,
        server=source.server,
        sampled_at=timezone.now(),
        students_total=321,
        registrations=4,
        orders=[{"currency": "EUR", "count": 2, "amount": 19.999}],
    )
    reader = sign_in(clock, "business@example.test", {"clients.business_metrics": "all"})
    assert reader.get("/api/servers/").status_code == 403  # no server access at all
    assert reader.get("/api/clients/").status_code == 403
    listed = reader.get("/api/business/clients/").json()["results"]
    assert {"id": str(owner_client.pk), "name": owner_client.name, "status": "active"} | {
        "latest_day": today.isoformat()
    } in listed
    data = reader.get(f"/api/clients/{owner_client.pk}/business/").json()
    assert data["client"] == {"id": str(owner_client.pk), "name": owner_client.name, "status": "active"}
    assert data["source_set"] is True
    assert data["latest"]["students_total"] == 321 and data["latest"]["day"] == today.isoformat()
    assert data["latest"]["orders"] == [{"currency": "EUR", "count": 2, "amount": 20.0}]
    assert len(data["days"]) == 30 and data["days"][-1]["registrations"] == 4
    assert data["days"][0]["registrations"] is None  # a day without a row
    assert len(data["months"]) == 12 and data["months"][-1]["registrations"] == 4
    assert "server" not in json.dumps(data["latest"]) and str(source.server.pk) not in json.dumps(data)


def test_a_server_role_without_the_permission_gets_403(owner_client, source, clock):
    for perms in (SERVER_READ_KEYS, {"clients.view": "all", "clients.manage": "all", **SERVER_READ_KEYS}):
        reader = sign_in(clock, f"reader{len(perms)}@example.test", perms)
        assert reader.get(f"/api/clients/{owner_client.pk}/business/").status_code == 403
        assert reader.get("/api/business/clients/").status_code == 403


def test_an_unknown_client_is_404_and_writes_are_refused(owner_client, clock):
    reader = sign_in(clock, "business@example.test", {"clients.business_metrics": "all"})
    assert reader.get("/api/clients/00000000-0000-4000-8000-000000000000/business/").status_code == 404
    assert reader.send("post", f"/api/clients/{owner_client.pk}/business/").status_code == 405


def test_an_anonymous_caller_gets_401(client, owner_client):
    assert client.get(f"/api/clients/{owner_client.pk}/business/").status_code == 401


def test_a_client_with_no_numbers_has_empty_series(owner_client, clock):
    reader = sign_in(clock, "business@example.test", {"clients.business_metrics": "all"})
    data = reader.get(f"/api/clients/{owner_client.pk}/business/").json()
    assert data["latest"] is None and data["source_set"] is False
    assert all(day["students_total"] is None for day in data["days"])
    assert all(month["days"] == 0 and month["registrations"] is None for month in data["months"])


def test_months_sum_counters_and_keep_the_last_totals(owner_client, source):
    for day, students, regs, orders in (
        (date(2027, 1, 31), 90, 3, [{"currency": "EUR", "count": 1, "amount": 10.0}]),
        (date(2027, 2, 1), 100, 5, [{"currency": "EUR", "count": 2, "amount": 20.5}]),
        (date(2027, 2, 2), 110, 6, [{"currency": "EUR", "count": 1, "amount": 1.25},
                                    {"currency": "EGP", "count": 3, "amount": 300.0}]),
    ):  # fmt: skip
        BusinessDay.objects.create(  # guard: unscoped-ok: test setup
            client=owner_client,
            day=day,
            server=source.server,
            sampled_at=T0,
            students_total=students,
            registrations=regs,
            watch_hours=1.5,
            orders=orders,
        )
    days = BusinessDay.objects.filter(client=owner_client)  # guard: unscoped-ok: test
    data = business.overview(days, date(2027, 2, 2))
    feb, jan = data["months"][-1], data["months"][-2]
    assert (feb["month"], feb["days"], feb["students_total"], feb["registrations"], feb["watch_hours"]) == (
        "2027-02",
        2,
        110,
        11,
        3.0,
    )
    assert feb["orders"] == [
        {"currency": "EGP", "count": 3, "amount": 300.0},
        {"currency": "EUR", "count": 3, "amount": 21.75},
    ]
    assert (jan["month"], jan["students_total"], jan["registrations"]) == ("2027-01", 90, 3)
    assert data["months"][0]["month"] == "2026-03" and data["latest"]["day"] == "2027-02-02"
    assert data["days"][-1]["day"] == "2027-02-02" and data["days"][0]["day"] == "2027-01-04"


# --- the business source: automatic, changed by hand, audited --------------------------------------------------------


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "fleet.manager@example.test", {"clients.manage": "all", "servers.manage": "all"})


def _to_ready(actor, server):
    server.refresh_from_db()
    response = actor.send("patch", f"/api/servers/{server.pk}/", {"status": "ready", "version": server.version})
    assert response.status_code == 200, response.content
    return response


def test_the_first_server_to_reach_ready_becomes_the_source(manager, owner_client):
    first = make_server(client=owner_client, status="provisioned")
    second = make_server(client=owner_client, status="provisioned")
    before = version_of(owner_client)
    answer = _to_ready(manager, first).json()
    assert answer["business_source"] is True and answer["client_version"] == before + 1
    owner_client.refresh_from_db()
    assert owner_client.business_source_id == first.pk and owner_client.version == before + 1
    _to_ready(manager, second)
    owner_client.refresh_from_db()
    assert owner_client.business_source_id == first.pk  # only the first
    [event] = events("client.business_source_changed")
    assert event.details == {"server_id": str(first.pk), "previous_server_id": None, "automatic": True}
    assert event.target_id == str(owner_client.pk)
    assert (event.actor_id, event.actor_label) == (None, "system")  # the rule's change, not the person's
    assert all(isinstance(value, (str, int, bool, type(None))) for value in event.details.values())  # flat


def test_a_ready_server_assigned_to_a_client_without_a_source_becomes_it(manager, owner_client):
    server = make_server(status="ready")
    response = manager.send("patch", f"/api/servers/{server.pk}/", {"client": str(owner_client.pk), "version": 1})
    assert response.status_code == 200
    owner_client.refresh_from_db()
    assert owner_client.business_source_id == server.pk


def test_taking_the_source_off_its_client_clears_it(manager, owner_client):
    server = make_server(client=owner_client, status="provisioned")
    _to_ready(manager, server)
    server.refresh_from_db()
    response = manager.send("patch", f"/api/servers/{server.pk}/", {"client": None, "version": server.version})
    assert response.status_code == 200
    owner_client.refresh_from_db()
    assert owner_client.business_source_id is None
    cleared = events("client.business_source_changed")[-1]
    assert cleared.details == {"server_id": None, "previous_server_id": str(server.pk), "automatic": True}


def test_changing_the_source_needs_servers_manage_and_the_clients_version(manager, owner_client, clock):
    first = make_server(client=owner_client, status="ready")
    second = make_server(client=owner_client, status="ready")
    set_source(owner_client, first)
    url = f"/api/clients/{owner_client.pk}/business-source/"
    for perms in ({"servers.view": "all", "clients.manage": "all"}, {"clients.business_metrics": "all"}):
        other = sign_in(clock, f"other{len(perms)}@example.test", perms)
        assert other.send("post", url, {"server": str(second.pk), "version": 1}).status_code == 403
    missing = manager.send("post", url, {"server": str(second.pk)})
    assert missing.status_code == 428 and missing.json()["code"] == "version_required"
    stale = manager.send("post", url, {"server": str(second.pk), "version": 99})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    owner_client.refresh_from_db()
    assert owner_client.business_source_id == first.pk
    done = manager.send("post", url, {"server": str(second.pk), "version": owner_client.version})
    assert done.status_code == 200
    expected = {"id": str(owner_client.pk), "version": owner_client.version + 1, "business_source": str(second.pk)}
    assert done.json() == expected
    [event] = events("client.business_source_changed")
    assert event.details == {"server_id": str(second.pk), "previous_server_id": str(first.pk), "automatic": False}
    assert all(isinstance(value, (str, int, bool, type(None))) for value in event.details.values())  # flat
    again = manager.send("post", url, {"server": str(first.pk), "version": owner_client.version})
    assert again.status_code == 409  # the version the person saw is stale now


def test_a_refused_change_is_audited_as_refused(manager, owner_client):
    server = make_server(client=owner_client, status="ready")
    url = f"/api/clients/{owner_client.pk}/business-source/"
    manager.send("post", url, {"server": str(server.pk), "version": 42})
    [event] = events("client.business_source_changed", "refused")
    assert event.details == {"refusal": "stale_version"}


def test_the_source_must_be_a_usable_server_of_the_client(manager, owner_client):
    url = f"/api/clients/{owner_client.pk}/business-source/"
    elsewhere = make_server(client=make_client(), status="ready")
    response = manager.send("post", url, {"server": str(elsewhere.pk), "version": 1})
    assert response.status_code == 404 and response.json()["code"] == "server_not_found"
    retired = make_server(client=owner_client, status="decommissioned")
    response = manager.send("post", url, {"server": str(retired.pk), "version": 1})
    assert response.status_code == 409 and response.json()["code"] == "server_retired"
    assert manager.send("post", url, {"server": str(retired.pk), "version": 1, "x": 1}).status_code == 400
    assert manager.send("post", "/api/clients/00000000-0000-4000-8000-000000000000/business-source/",
                        {"server": str(retired.pk), "version": 1}).status_code == 404  # fmt: skip
    assert events("client.business_source_changed") == []


# --- ?period= ---------------------------------------------------------------------------------------------------------


def test_a_period_sums_in_the_database_and_lifetime_reaches_the_first_day(owner_client, source, clock):
    for day, students, regs, orders in (
        (date(2024, 5, 3), 10, 1, [{"currency": "EUR", "count": 1, "amount": 5.0}]),
        (date(2027, 1, 31), 90, 3, [{"currency": "EUR", "count": None, "amount": None}]),
        (date(2027, 2, 1), 100, 5, [{"currency": "EUR", "count": 2, "amount": 20.5}]),
        (date(2027, 2, 2), 110, None, [{"currency": "EUR", "count": 1, "amount": 1.25},
                                       {"currency": "EGP", "count": 3, "amount": 300.0}]),
    ):  # fmt: skip
        BusinessDay.objects.create(  # guard: unscoped-ok: test setup
            client=owner_client, day=day, server=source.server, sampled_at=T0, students_total=students,
            registrations=regs, watch_hours=1.5, orders=orders,
        )  # fmt: skip
    days = BusinessDay.objects.filter(client=owner_client)  # guard: unscoped-ok: test
    today = date(2027, 2, 2)
    data = business.overview(days, today, parse_period({"period": "lifetime"}, today))
    assert data["period"] == {"name": "lifetime", "from": "2024-05-03", "to": "2027-02-02"}
    assert data["days"] == [] and data["series_truncated"] is False
    assert [data["months"][0]["month"], data["months"][-1]["month"]] == ["2024-05", "2027-02"]
    assert len(data["months"]) == 34 and data["months"][1]["days"] == 0
    feb = data["months"][-1]
    assert (feb["days"], feb["students_total"], feb["registrations"], feb["watch_hours"]) == (2, 110, 5, 3.0)
    assert feb["orders"] == [
        {"currency": "EGP", "count": 3, "amount": 300.0},
        {"currency": "EUR", "count": 3, "amount": 21.75},
    ]
    assert data["months"][-2]["orders"] == [{"currency": "EUR", "count": None, "amount": None}]
    # the same months as the default answer works out row by row
    assert data["months"][-12:] == business.overview(days, today)["months"]
    short = business.overview(
        days, today, parse_period({"period": "custom", "from": "2027-02-01", "to": "2027-02-01"}, today)
    )
    assert [d["day"] for d in short["days"]] == ["2027-02-01"] and short["months"][0]["registrations"] == 5

    reader = sign_in(clock, "business@example.test", {"clients.business_metrics": "all"})
    url = f"/api/clients/{owner_client.pk}/business/"
    assert reader.get(f"{url}?period=7d").json()["period"]["name"] == "7d"
    assert reader.get(f"{url}?period=week").status_code == 400
