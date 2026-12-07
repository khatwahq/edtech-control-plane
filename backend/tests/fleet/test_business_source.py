"""The business-source rule (design/observability.md §7.3; owner's decisions after the O4/O5 reviews, 2026-12-07).

A client (not archived) with no source and exactly one server in service (``ready`` or ``maintenance``, not archived)
gets that server, audited ``client.business_source_changed`` with actor ``system``, wherever that can become true: a
server made ready, assigned, moved, decommissioned, archived or restored, maintenance started or ended (by hand or
expired), and the beat sweep that is also the backfill. A retired source stops being it, and the rule runs again. Two
or more servers in service and no source: no guess, the "no business source" warning (a flag, never a number). None:
no source and no warning."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from fleet import services, tasks
from fleet.models import Client, MaintenanceWindow, Server, business_source_missing
from monitoring.models import BusinessDay
from tests.rbac.conftest import sign_in

from .conftest import make_client, make_server, version_of

pytestmark = pytest.mark.django_db
BUSINESS_KEYS = ("students_total", "active_7d", "active_30d", "registrations", "watch_hours", "exam_attempts",
                 "interactive_answers", "daily_actions", "orders")  # fmt: skip


def events(outcome: str = "success") -> list[AuditEvent]:
    rows = AuditEvent.objects.filter(action="client.business_source_changed", outcome=outcome)  # guard: unscoped-ok
    return list(rows.order_by("seq"))


def source_of(client: Client):
    return Client.objects.filter(pk=client.pk).values_list("business_source_id", flat=True).get()  # guard: unscoped-ok


def set_source(client: Client, server: Server | None) -> None:
    Client.objects.filter(pk=client.pk).update(business_source=server)  # guard: unscoped-ok: test setup


def assert_system(event: AuditEvent, server, previous) -> None:
    assert (event.actor_id, event.actor_label) == (None, "system")
    assert event.details == {
        "server_id": str(server.pk) if server else None,
        "previous_server_id": str(previous.pk) if previous else None,
        "automatic": True,
    }
    assert all(isinstance(value, (str, int, bool, type(None))) for value in event.details.values())  # flat


def patch(actor, server, **body):
    response = actor.send("patch", f"/api/servers/{server.pk}/", {"version": version_of(server), **body})
    assert response.status_code == 200, response.content
    return response


def post(actor, server, action, **body):
    response = actor.send("post", f"/api/servers/{server.pk}/{action}/", {"version": version_of(server), **body})
    assert response.status_code == 200, response.content
    return response


def start(actor, server, minutes=120):
    until = (timezone.now() + timedelta(minutes=minutes)).isoformat()
    return post(actor, server, "maintenance/start", reason="disk resize", until=until)


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "fleet.manager@example.test", {"clients.manage": "all", "servers.manage": "all"})


@pytest.fixture
def client_a(db):
    return make_client()


# --- one ready server: set, audited as the system ---------------------------------------------------------------------


def test_the_only_ready_server_becomes_the_source_audited_as_the_system(manager, client_a):
    server = make_server(client=client_a, status="provisioned")
    before = version_of(client_a)
    patch(manager, server, status="ready")
    assert source_of(client_a) == server.pk and version_of(client_a) == before + 1
    [event] = events()
    assert_system(event, server, None)
    assert event.target_id == str(client_a.pk)


def test_an_automatic_change_raises_the_version_so_an_older_manual_one_is_stale(manager, client_a):
    first = make_server(client=client_a, status="provisioned")
    other = make_server(client=client_a, status="provisioned")
    seen = version_of(client_a)
    patch(manager, first, status="ready")
    url = f"/api/clients/{client_a.pk}/business-source/"
    stale = manager.send("post", url, {"server": str(other.pk), "version": seen})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert source_of(client_a) == first.pk
    assert events("refused")[-1].details == {"refusal": "stale_version"}


# --- two or more ready servers: no guess, the warning --------------------------------------------------------------


def test_two_ready_servers_and_no_source_are_not_guessed_and_show_the_warning(manager, client_a, clock):
    first = make_server(client=client_a, status="ready")
    second = make_server(client=client_a, status="provisioned")
    patch(manager, second, status="ready")  # first was ready before any rule ran: still two, no guess
    assert source_of(client_a) is None and events() == []
    assert services.settle_business_sources() == 0 and source_of(client_a) is None
    client_a.refresh_from_db()
    assert business_source_missing(client_a) is True

    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    sheet = reader.send("get", f"/api/clients/{client_a.pk}/").json()
    assert sheet["business_source_missing"] is True and sheet["business_source"] is None
    listed = reader.send("get", "/api/clients/").json()["results"]
    assert [row["business_source_missing"] for row in listed if row["id"] == str(client_a.pk)] == [True]
    for answer in (sheet, *listed):
        assert not set(BUSINESS_KEYS) & set(answer)  # a flag, never a number
    assert reader.send("get", f"/api/clients/{client_a.pk}/business/").status_code == 403

    business = sign_in(clock, "numbers@example.test", {"clients.business_metrics": "all"})
    page = business.send("get", f"/api/clients/{client_a.pk}/business/").json()
    assert page["source_missing"] is True and page["source_set"] is False

    done = manager.send(
        "post",
        f"/api/clients/{client_a.pk}/business-source/",
        {"server": str(first.pk), "version": version_of(client_a)},
    )
    assert done.status_code == 200
    assert reader.send("get", f"/api/clients/{client_a.pk}/").json()["business_source_missing"] is False
    assert business.send("get", f"/api/clients/{client_a.pk}/business/").json()["source_missing"] is False


def test_no_ready_server_means_no_source_and_no_warning(manager, client_a, clock):
    make_server(client=client_a, status="provisioned")
    make_server(client=client_a, status="planned")
    make_server(client=client_a, status="ready", archived_at=timezone.now())  # archived: not a candidate
    assert services.settle_business_sources() == 0
    assert source_of(client_a) is None and events() == []
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    assert reader.send("get", f"/api/clients/{client_a.pk}/").json()["business_source_missing"] is False
    business = sign_in(clock, "numbers@example.test", {"clients.business_metrics": "all"})
    assert business.send("get", f"/api/clients/{client_a.pk}/business/").json()["source_missing"] is False


# --- a retired source stops being it, then the rule runs again ------------------------------------------------------


def test_a_decommissioned_source_hands_over_to_the_only_other_ready_server(manager, client_a):
    source = make_server(client=client_a, status="ready")
    other = make_server(client=client_a, status="ready")
    set_source(client_a, source)
    patch(manager, source, status="decommissioned")
    assert source_of(client_a) == other.pk
    [event] = events()  # the clear and the new source are one change
    assert_system(event, other, source)


def test_a_decommissioned_source_with_two_other_ready_servers_is_cleared_and_warns(manager, client_a):
    source = make_server(client=client_a, status="ready")
    make_server(client=client_a, status="ready")
    make_server(client=client_a, status="ready")
    set_source(client_a, source)
    patch(manager, source, status="decommissioned")
    assert source_of(client_a) is None
    [event] = events()
    assert_system(event, None, source)
    client_a.refresh_from_db()
    assert business_source_missing(client_a) is True


def test_an_archived_source_hands_over_or_is_cleared(manager, client_a):
    source = make_server(client=client_a, status="ready")
    other = make_server(client=client_a, status="ready")
    set_source(client_a, source)
    post(manager, source, "archive")
    assert source_of(client_a) == other.pk
    assert_system(events()[-1], other, source)
    post(manager, other, "archive")  # no ready server left: cleared, and no warning
    assert source_of(client_a) is None
    assert_system(events()[-1], None, other)
    client_a.refresh_from_db()
    assert business_source_missing(client_a) is False
    post(manager, source, "restore")  # back as the only ready server: it becomes the source again
    assert source_of(client_a) == source.pk
    assert_system(events()[-1], source, None)


def test_a_source_moved_to_another_client_hands_over_on_both_sides(manager, client_a):
    source = make_server(client=client_a, status="ready")
    other = make_server(client=client_a, status="ready")
    set_source(client_a, source)
    client_b = make_client()
    patch(manager, source, client=str(client_b.pk))
    assert source_of(client_a) == other.pk
    assert source_of(client_b) == source.pk
    assert {(e.target_id, e.details["server_id"]) for e in events()} == {
        (str(client_a.pk), str(other.pk)),
        (str(client_b.pk), str(source.pk)),
    }
    assert all(e.actor_label == "system" for e in events())


def test_a_non_source_leaving_makes_the_remaining_server_the_source(manager, client_a):
    first = make_server(client=client_a, status="ready")
    second = make_server(client=client_a, status="ready")
    patch(manager, second, client=None)
    assert source_of(client_a) == first.pk
    assert_system(events()[-1], first, None)


# --- maintenance: a server in maintenance is in service (it still reports) -------------------------------------------


def test_starting_maintenance_with_two_servers_guesses_nothing_and_warns(manager, client_a, clock):
    first = make_server(client=client_a, status="ready")
    make_server(client=client_a, status="ready")
    start(manager, first)  # one ready and one in maintenance: still two in service
    assert source_of(client_a) is None and events() == []
    assert services.settle_business_sources() == 0 and source_of(client_a) is None
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    assert reader.send("get", f"/api/clients/{client_a.pk}/").json()["business_source_missing"] is True
    listed = reader.send("get", "/api/clients/").json()["results"]
    assert [row["business_source_missing"] for row in listed if row["id"] == str(client_a.pk)] == [True]
    business = sign_in(clock, "numbers@example.test", {"clients.business_metrics": "all"})
    assert business.send("get", f"/api/clients/{client_a.pk}/business/").json()["source_missing"] is True


def test_a_source_retired_while_the_other_is_in_maintenance_hands_over_to_it(manager, client_a):
    source = make_server(client=client_a, status="ready")
    other = make_server(client=client_a, status="ready")
    set_source(client_a, source)
    start(manager, other)
    patch(manager, source, status="decommissioned")
    assert source_of(client_a) == other.pk  # its numbers keep counting: no silent gap
    [event] = events()
    assert_system(event, other, source)
    client_a.refresh_from_db()
    assert business_source_missing(client_a) is False


def _alone_in_maintenance_without_a_source(manager, client_a):
    server = make_server(client=client_a, status="ready")
    start(manager, server)
    set_source(client_a, None)  # a row from before the rule
    return server


def test_maintenance_ended_by_hand_runs_the_rule(manager, client_a):
    server = _alone_in_maintenance_without_a_source(manager, client_a)
    events_before = len(events())
    post(manager, server, "maintenance/end")
    assert source_of(client_a) == server.pk
    assert len(events()) == events_before + 1
    assert_system(events()[-1], server, None)


def test_an_expired_maintenance_window_runs_the_rule(manager, client_a):
    server = _alone_in_maintenance_without_a_source(manager, client_a)
    window = MaintenanceWindow.objects.get(server=server, ended_at__isnull=True)  # guard: unscoped-ok: test
    assert services.end_expired_maintenance(now=window.planned_end) == 1
    assert source_of(client_a) == server.pk
    assert_system(events()[-1], server, None)
    assert events()[-1].request_id == ""  # the sweep has no request


def test_a_source_in_maintenance_stays_the_source(manager, client_a):
    source = make_server(client=client_a, status="ready")
    make_server(client=client_a, status="ready")
    set_source(client_a, source)
    start(manager, source)
    post(manager, source, "maintenance/end")
    assert source_of(client_a) == source.pk and events() == []


# --- an archived client is left alone, as the manual change refuses it ---------------------------------------------


def test_an_archived_client_is_untouched_by_the_rule_and_the_sweep(manager):
    archived = make_client(status=Client.Status.ARCHIVED)
    lone = make_server(client=archived, status="ready")
    assert services.settle_business_sources() == 0
    assert source_of(archived) is None
    source = make_server(client=archived, status="ready")
    set_source(archived, source)
    patch(manager, lone, status="decommissioned")  # a server edit on the archived client: the rule skips it
    patch(manager, source, status="decommissioned")
    assert source_of(archived) == source.pk  # not cleared either
    assert services.settle_business_sources() == 0 and source_of(archived) == source.pk
    assert events() == []
    set_source(archived, None)
    make_server(client=archived, status="ready")
    make_server(client=archived, status="ready")
    archived.refresh_from_db()
    assert business_source_missing(archived) is False  # no warning on an archived client: nobody can choose


# --- the backfill: the beat sweep -----------------------------------------------------------------------------------


def test_the_sweep_backfills_older_rows_and_is_idempotent(manager):
    single = make_client()
    one = make_server(client=single, status="ready")
    make_server(client=single, status="provisioned")
    several = make_client()
    make_server(client=several, status="ready")
    make_server(client=several, status="ready")
    empty = make_client()
    make_server(client=empty, status="planned")
    retired = make_client()  # a source decommissioned before the rule cleared retired sources
    old = make_server(client=retired, status="decommissioned")
    heir = make_server(client=retired, status="ready")
    set_source(retired, old)
    stray = make_client()  # a source that is no longer the client's at all
    owner_now = make_client()
    moved = make_server(client=owner_now, status="ready")
    set_source(owner_now, moved)
    set_source(stray, moved)
    chosen = make_client()  # a source chosen by hand among two: left alone
    mine = make_server(client=chosen, status="ready")
    make_server(client=chosen, status="ready")
    set_source(chosen, mine)
    versions = {row.pk: version_of(row) for row in (single, several, empty, retired, stray, chosen)}

    assert services.settle_business_sources() == 3
    assert source_of(single) == one.pk
    assert source_of(several) is None and source_of(empty) is None
    assert source_of(retired) == heir.pk
    assert source_of(stray) is None
    assert source_of(chosen) == mine.pk
    for row, bumped in ((single, 1), (several, 0), (empty, 0), (retired, 1), (stray, 1), (chosen, 0)):
        assert version_of(row) == versions[row.pk] + bumped
    by_client = {event.target_id: event for event in events()}
    assert_system(by_client[str(single.pk)], one, None)
    assert_system(by_client[str(retired.pk)], heir, old)
    assert_system(by_client[str(stray.pk)], None, moved)
    assert len(events()) == 3

    assert services.settle_business_sources() == 0  # idempotent
    assert len(events()) == 3


def test_the_sweep_is_a_scheduled_beat_task(monkeypatch):
    from django.conf import settings

    schedule = {entry["task"]: entry["schedule"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert schedule["fleet.tasks.settle_business_sources"] == 5 * 60
    calls = []
    monkeypatch.setattr(services, "settle_business_sources", lambda: calls.append(1) or 0)
    tasks.settle_business_sources()
    assert calls == [1]


def test_one_failing_client_does_not_stop_the_sweep(monkeypatch):
    first, second = make_client(), make_client()
    make_server(client=first, status="ready")
    make_server(client=second, status="ready")
    real = services._settle_one
    failing = min((first.pk, second.pk), key=str)

    def settle(pk):
        if pk == failing:
            raise RuntimeError("boom")
        return real(pk)

    monkeypatch.setattr(services, "_settle_one", settle)
    assert services.settle_business_sources() == 1
    assert source_of(first if failing == second.pk else second) is not None
    assert source_of(first if failing == first.pk else second) is None


def test_no_business_day_is_written_by_the_rule(manager, client_a):
    server = make_server(client=client_a, status="provisioned")
    patch(manager, server, status="ready")
    assert BusinessDay.objects.count() == 0  # guard: unscoped-ok: test


# --- the rule on one client now (settle_business_source: the status demo, which runs without the beat) --------------


def test_settling_one_client_is_the_sweeps_step_for_that_client_only(client_a):
    one = make_server(client=client_a, status="ready")
    other_client = make_client()
    make_server(client=other_client, status="ready")
    assert services.settle_business_source(client_a.pk) == 1
    assert source_of(client_a) == one.pk and source_of(other_client) is None  # no other client is touched
    [event] = events()
    assert_system(event, one, None)
    assert services.settle_business_source(client_a.pk) == 0 and len(events()) == 1  # idempotent


def test_settling_afresh_undoes_a_choice_when_the_rule_would_not_choose(client_a):
    first = make_server(client=client_a, status="ready")
    make_server(client=client_a, status="ready")
    set_source(client_a, first)  # chosen by hand
    assert services.settle_business_source(client_a.pk) == 0 and source_of(client_a) == first.pk  # the rule keeps it
    before = version_of(client_a)
    assert services.settle_business_source(client_a.pk, fresh=True) == 1
    assert source_of(client_a) is None and version_of(client_a) == before + 1
    [event] = events()
    assert_system(event, None, first)
    client_a.refresh_from_db()
    assert business_source_missing(client_a) is True
    assert services.settle_business_source(client_a.pk, fresh=True) == 0 and len(events()) == 1  # idempotent


def test_settling_afresh_picks_the_only_server_in_service_over_an_older_choice(client_a):
    old = make_server(client=client_a, status="ready")
    set_source(client_a, old)
    Server.objects.filter(pk=old.pk).update(status="provisioned")  # guard: unscoped-ok: test setup
    only = make_server(client=client_a, status="maintenance")
    assert services.settle_business_source(client_a.pk, fresh=True) == 1
    assert source_of(client_a) == only.pk
    [event] = events()
    assert_system(event, only, old)


def test_settling_afresh_without_a_server_in_service_leaves_no_source_and_records_nothing(client_a):
    make_server(client=client_a, status="provisioned")
    assert services.settle_business_source(client_a.pk, fresh=True) == 0
    assert source_of(client_a) is None and events() == []


def test_settling_leaves_an_archived_or_unknown_client_alone(client_a):
    import uuid

    first = make_server(client=client_a, status="ready")
    make_server(client=client_a, status="ready")
    set_source(client_a, first)
    Client.objects.filter(pk=client_a.pk).update(status="archived")  # guard: unscoped-ok: test setup
    for fresh in (False, True):
        assert services.settle_business_source(client_a.pk, fresh=fresh) == 0
    assert source_of(client_a) == first.pk and events() == []
    assert services.settle_business_source(uuid.uuid4(), fresh=True) == 0
    assert services.settle_business_source(uuid.uuid4()) == 0
