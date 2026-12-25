"""The client hub's students count (``GET /api/clients/<id>/students/``): the business page's permission only."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from monitoring import status
from monitoring.models import BusinessDay
from tests.rbac.conftest import sign_in

from .conftest import IP, make_client, make_server

pytestmark = pytest.mark.django_db
BUSINESS = {"clients.business_metrics": "all"}


def url(client) -> str:
    return f"/api/clients/{client.pk}/students/"


def add_day(client, server, days_ago: int, students: int | None) -> None:
    BusinessDay.objects.create(  # guard: unscoped-ok: test setup
        client=client,
        day=timezone.localdate() - timedelta(days=days_ago),
        server=server,
        sampled_at=timezone.now() - timedelta(days=days_ago),
        students_total=students,
    )


def test_the_last_measured_count_of_this_client_only(clock):
    client, other = make_client(), make_client()
    server = make_server(client=client, status="ready", address=IP)
    add_day(client, server, 2, 100)
    add_day(client, server, 1, 321)
    add_day(client, server, 0, None)  # today's report measured nothing
    add_day(other, server, 0, 999)
    reader = sign_in(clock, "business@example.test", BUSINESS)
    data = reader.get(url(client)).json()
    assert set(data) == {"students_total", "day", "sampled_at", "fresh", "source_set", "source_missing"}
    assert data["students_total"] == 321
    assert data["day"] == (timezone.localdate() - timedelta(days=1)).isoformat()
    assert data["source_set"] is False and data["source_missing"] is False


def test_no_numbers_is_null_not_zero(clock):
    reader = sign_in(clock, "business@example.test", BUSINESS)
    data = reader.get(url(make_client())).json()
    assert data["students_total"] is None and data["day"] is None and data["sampled_at"] is None
    assert data["fresh"] is False


@pytest.mark.parametrize(("age_s", "fresh"), [(0, True), (180, True), (181, False), (86400, False)])
def test_fresh_within_three_report_intervals(clock, monkeypatch, age_s, fresh):
    client = make_client()
    server = make_server(client=client, status="ready", address=IP)
    add_day(client, server, 0, 5)
    sampled_at = BusinessDay.objects.get(client=client).sampled_at  # guard: unscoped-ok: test read
    monkeypatch.setattr(status, "clock", lambda: sampled_at + timedelta(seconds=age_s))
    reader = sign_in(clock, "business@example.test", BUSINESS)
    assert reader.get(url(client)).json()["fresh"] is fresh


def test_the_query_count_does_not_grow_with_the_history(clock):
    client = make_client()
    server = make_server(client=client, status="ready", address=IP)
    add_day(client, server, 0, 1)
    reader = sign_in(clock, "business@example.test", BUSINESS)
    reader.get(url(client))  # the session's own first-request writes
    with CaptureQueriesContext(connection) as one:
        reader.get(url(client))
    for days_ago in range(1, 20):
        add_day(client, server, days_ago, days_ago)
    with CaptureQueriesContext(connection) as many:
        reader.get(url(client))
    assert len(many) == len(one)


def test_client_and_server_permissions_alone_are_refused(clock):
    client = make_client()
    perms = {"clients.view": "all", "clients.manage": "all", "servers.view": "all", "servers.manage": "all"}
    reader = sign_in(clock, "reader@example.test", perms)
    assert reader.get(url(client)).status_code == 403


def test_anonymous_unknown_and_write_requests(client, clock):
    customer = make_client()
    assert client.get(url(customer)).status_code == 401
    reader = sign_in(clock, "business@example.test", BUSINESS)
    assert reader.get("/api/clients/00000000-0000-4000-8000-000000000000/students/").status_code == 404
    assert reader.send("post", url(customer)).status_code == 405
