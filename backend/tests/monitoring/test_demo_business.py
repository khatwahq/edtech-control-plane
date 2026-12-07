"""The demo's business numbers (``seed_status_demo``, owner's review of 2026-12-07): every demo client with a business
source has 30 Africa/Cairo days of plausible ``BusinessDay`` rows from that source, the source set by the app's own rule
(audited as the system), and one client (two servers in service, none chosen) shows the "no business source" warning
and no numbers. Re-running the seed changes nothing and records nothing."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from fleet.models import Client, Server, business_source_missing
from monitoring import demo
from monitoring.business import day_of
from monitoring.models import BusinessDay

from .conftest import sign_in

pytestmark = pytest.mark.django_db

# 22:30 UTC on 6 Dec is 00:30 in Cairo on 7 Dec (UTC+2 in winter): the newest business day is the Cairo date, 7 Dec,
# not the UTC one
NOW = datetime(2026, 12, 6, 22, 30, tzinfo=UTC)
NEWEST = date(2026, 12, 7)
WITH_SOURCE = {
    "northwind": "demo-northwind-1",
    "bluebird": "demo-bluebird-1",
    "cedar": "demo-cedar-1",
    "orchid": "demo-orchid-1",
    "staging": "demo-staging-1",
}


@pytest.fixture(scope="module")
def fleet(django_db_setup, django_db_blocker):
    """The demo fleet, written once for this module (committed; every test's own changes roll back) and removed at
    its end."""
    with django_db_blocker.unblock():
        seeded = demo.seed(NOW)
    yield seeded
    with django_db_blocker.unblock():
        demo.remove()


def rows_of(client: Client) -> list[BusinessDay]:
    return list(BusinessDay.objects.filter(client=client).order_by("day"))  # guard: unscoped-ok: test


def source_events() -> list[AuditEvent]:
    events = AuditEvent.objects.filter(action="client.business_source_changed")  # guard: unscoped-ok: test
    return list(events.order_by("seq"))


def snapshot() -> list[tuple]:
    rows = BusinessDay.objects.order_by("client_id", "day")  # guard: unscoped-ok: test
    return list(rows.values_list(*[f.attname for f in BusinessDay._meta.concrete_fields if f.name != "id"]))


def test_every_client_with_a_source_has_30_cairo_days_from_that_source(fleet):
    assert fleet.business == dict.fromkeys(WITH_SOURCE, 30)
    for key, label in WITH_SOURCE.items():
        client = Client.objects.get(pk=fleet.clients[key].pk)  # guard: unscoped-ok: test
        server = fleet.servers[label]
        assert client.business_source_id == server.pk
        rows = rows_of(client)
        assert [row.day for row in rows] == [NEWEST - timedelta(days=back) for back in range(29, -1, -1)]
        assert {row.server_id for row in rows} == {server.pk}
        # every row's day is the Cairo date of its sample time, as the ingest stores it
        assert all(day_of(row.sampled_at) == row.day for row in rows)
        # the newest day holds the source's last report so far; it is past Cairo midnight but not UTC midnight
        last = rows[-1].sampled_at
        assert last <= NOW and last.astimezone(UTC).date() == NEWEST - timedelta(days=1)


def test_the_numbers_are_plausible_and_consistent(fleet):
    for key in WITH_SOURCE:
        rows = rows_of(fleet.clients[key])
        for previous, row in pairwise(rows):
            # the total grows by each day's new students, and never shrinks
            assert row.students_total == previous.students_total + row.registrations
        for row in rows:
            assert 0 <= row.active_7d <= row.active_30d <= row.students_total
            assert row.registrations >= 0 and row.exam_attempts >= 0 and row.watch_hours >= 0
            assert row.daily_actions >= row.interactive_answers + row.exam_attempts + row.registrations
            currencies = [order["currency"] for order in row.orders]
            assert len(currencies) == len(set(currencies)) <= 10
            for order in row.orders:
                assert set(order) == {"currency", "count", "amount"}
                assert isinstance(order["count"], int) and order["count"] > 0 and order["amount"] > 0
                assert order["amount"] == round(order["amount"], 2)
        assert rows[-1].students_total > rows[0].students_total  # a growing platform
        assert sum(len(row.orders) for row in rows) > 0
        # an active platform has activity on every full day
        assert all(row.daily_actions > 0 for row in rows[:-1])
    # the bigger client really is bigger
    big, small = rows_of(fleet.clients["northwind"]), rows_of(fleet.clients["staging"])
    assert big[-1].students_total > 50 * small[-1].students_total


def test_the_newest_day_is_the_day_so_far(fleet):
    """At 00:30 in Cairo the day has barely begun: its counters are a small part of a full day's."""
    rows = rows_of(fleet.clients["northwind"])
    full = sorted(row.daily_actions for row in rows[:-1])
    assert rows[-1].daily_actions < full[0]


def test_the_source_was_set_by_the_rule_and_audited_as_the_system(fleet):
    events = [e for e in source_events() if e.target_id in {str(c.pk) for c in fleet.clients.values()}]
    assert {e.target_id for e in events} == {str(fleet.clients[key].pk) for key in WITH_SOURCE}
    for event in events:
        assert (event.actor_id, event.actor_label, event.outcome) == (None, "system", "success")
        assert event.details["automatic"] is True and event.details["previous_server_id"] is None


def test_one_client_has_two_servers_in_service_no_source_and_the_warning(fleet, clock):
    foxglove = Client.objects.get(pk=fleet.clients["foxglove"].pk)  # guard: unscoped-ok: test
    servers = Server.objects.filter(client=foxglove, status__in=["ready", "maintenance"])  # guard: unscoped-ok: test
    assert sorted(servers.values_list("label", flat=True)) == ["demo-foxglove-1", "demo-foxglove-2"]
    assert set(servers.values_list("notes", flat=True)) == {demo.MARK}  # the second server is a marked demo row too
    assert foxglove.business_source_id is None and business_source_missing(foxglove)
    assert rows_of(foxglove) == [] and "foxglove" not in fleet.business
    # the only one: every other demo client has its source and no warning
    others = [Client.objects.get(pk=fleet.clients[key].pk) for key in WITH_SOURCE]  # guard: unscoped-ok: test
    assert not any(business_source_missing(client) for client in others)

    reader = sign_in(clock, "business@example.test", {"clients.business_metrics": "all"})
    page = reader.get(f"/api/clients/{foxglove.pk}/business/").json()
    assert page["source_missing"] is True and page["source_set"] is False and page["latest"] is None
    assert all(day["students_total"] is None and day["orders"] == [] for day in page["days"])
    numbers = reader.get(f"/api/clients/{fleet.clients['northwind'].pk}/business/").json()
    assert numbers["source_missing"] is False and numbers["latest"]["day"] == NEWEST.isoformat()
    listed = {row["name"]: row["latest_day"] for row in reader.get("/api/business/clients/").json()["results"]}
    assert listed["Foxglove Classes"] is None and listed["Northwind Learning"] == NEWEST.isoformat()


def test_running_it_again_changes_nothing_and_records_nothing(fleet):
    before, events = snapshot(), len(source_events())
    again = demo.seed(NOW)
    assert again.business == fleet.business
    assert snapshot() == before
    assert len(source_events()) == events


def test_a_source_chosen_by_hand_in_the_demo_is_undone_by_the_next_seed(fleet):
    """Someone chose Foxglove's source on the demo: the next seed restores the picture (the warning, no numbers), and
    that change is audited as the system as well."""
    foxglove, chosen = fleet.clients["foxglove"], fleet.servers["demo-foxglove-1"]
    Client.objects.filter(pk=foxglove.pk).update(business_source=chosen)  # guard: unscoped-ok: test setup
    events = len(source_events())
    demo.seed(NOW)
    assert Client.objects.get(pk=foxglove.pk).business_source_id is None  # guard: unscoped-ok: test
    [event] = source_events()[events:]
    assert event.target_id == str(foxglove.pk) and event.actor_label == "system"
    assert event.details == {"server_id": None, "previous_server_id": str(chosen.pk), "automatic": True}
    assert rows_of(foxglove) == []


def test_a_later_seed_moves_the_days_on(fleet):
    """A seed a day later writes the 30 days up to that day (rows are replaced, never duplicated)."""
    later = NOW + timedelta(days=1)
    demo.seed(later)
    rows = rows_of(fleet.clients["orchid"])
    assert len(rows) == 30 and rows[-1].day == NEWEST + timedelta(days=1) and rows[0].day == NEWEST - timedelta(days=28)
    assert timezone.localdate(rows[-1].sampled_at) == rows[-1].day
