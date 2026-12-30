"""The history of the usage the panel has read: kept per client and cycle, never changed, never deleted."""

import io
from datetime import date, timedelta

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from aireviewer import client as service
from aireviewer import services
from aireviewer.models import AiTenant, AiUsageMonth, AppendOnlyError
from tests.fleet.conftest import make_client

from .conftest import client_path, link

pytestmark = pytest.mark.django_db


def rows() -> list[AiUsageMonth]:
    return list(AiUsageMonth.objects.order_by("period_start", "read_at"))  # guard: unscoped-ok: test


def reading(cost: int, start: date = date(2026, 3, 1)) -> service.Usage:
    return service.Usage(cycle_start=start, attempts=3, billed_ms=90_000, cost_micro_usd=cost, storage_bytes=2048)


def run() -> str:
    out = io.StringIO()
    call_command("aireviewer_usage_snapshot", stdout=out)
    return out.getvalue()


@pytest.fixture
def linked(fake, operator, clock) -> AiTenant:
    client = make_client()
    link(operator, clock, client)
    return AiTenant.objects.get(client=client)  # guard: unscoped-ok: test


def test_opening_a_report_records_it_once_even_for_a_reader_without_costs(linked, viewer):
    for _ in range(2):
        assert viewer.get(client_path(linked.client)).status_code == 200
    [row] = rows()
    assert (row.client_id, row.period_start, row.cost_micro_usd) == (linked.client_id, date(2026, 3, 1), 4321)
    assert (row.attempts, row.billed_ms, row.storage_bytes) == (3, 90_000, 2048)


def test_the_last_value_of_each_cycle_stays_after_a_reset(linked):
    now = timezone.now()
    steps = [reading(10), reading(25), reading(25), reading(0, date(2026, 4, 1))]
    added = [services.record_usage(linked, value, now + timedelta(hours=i)) for i, value in enumerate(steps)]
    assert added == [True, True, False, True]
    assert services.record_usage(linked, reading(12), now) is False  # a slow answer never becomes the newest
    latest = AiUsageMonth.objects.latest_per_cycle()  # guard: unscoped-ok: test
    assert [(row.period_start.month, row.cost_micro_usd) for row in latest] == [(3, 25), (4, 0)]


def test_the_command_reads_every_linked_client_and_writes_nothing_to_the_service(linked, fake):
    before = len(fake.writes())
    out = run()
    assert "1 recorded, 0 unchanged, 0 failed" in out and "4321" not in out
    assert "0 recorded, 1 unchanged" in run()
    assert len(rows()) == 1 and len(fake.writes()) == before


def test_one_clients_failure_does_not_stop_the_others(linked, fake, operator, clock):
    other = make_client()
    link(operator, clock, other)
    fake.fail[("GET", f"/admin/tenants/{linked.remote_id}/usage")] = OSError("down")
    with pytest.raises(CommandError, match=r"1 recorded, 0 unchanged, 1 failed \(network\)"):
        run()
    assert [row.client_id for row in rows()] == [other.pk]


def test_off_reads_and_records_nothing(db, monkeypatch):
    monkeypatch.delenv(service.URL_ENV, raising=False)
    assert "off" in run() and rows() == []


def test_recorded_usage_is_never_changed_or_deleted(linked):
    services.record_usage(linked, reading(10), timezone.now())
    [row] = rows()
    everything = AiUsageMonth.objects.all()  # guard: unscoped-ok: test
    for attempt in (row.save, row.delete, everything.delete, lambda: everything.update(cost_micro_usd=0)):
        with pytest.raises(AppendOnlyError):
            attempt()
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # else TRUNCATE stops at the pending foreign key check first
    for statement in (
        "UPDATE aireviewer_aiusagemonth SET cost_micro_usd = 0",
        "DELETE FROM aireviewer_aiusagemonth",
        "TRUNCATE aireviewer_aiusagemonth",
    ):
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement)
    assert [r.cost_micro_usd for r in rows()] == [10]


def new_day(operator, clock, linked, path: str, day: int):
    operator.step_up(clock, "aireviewer.tenant")
    if path == "plan":
        body = {"kind": "standard", "starts_on": timezone.localdate().isoformat(), "cycle_day": day}
        return operator.send("post", client_path(linked.client, "plan/"), body)
    return operator.send("patch", client_path(linked.client), {"cycle_day": day})


@pytest.mark.parametrize("path", ["plan", "patch"])
def test_a_new_renewal_day_keeps_what_the_ending_cycle_used(fake, linked, operator, clock, path):
    """The service answers for the current cycle only, and a new renewal day starts another one at once."""
    assert rows() == []
    response = new_day(operator, clock, linked, path, 14)
    assert response.status_code in (200, 201), response.content
    [row] = rows()
    assert (row.period_start, row.billed_ms, row.cost_micro_usd) == (date(2026, 3, 1), 90_000, 4321)
    done = [(method, p.rsplit("/", 1)[-1]) for method, p, _ in fake.calls]
    assert done.index(("GET", "usage")) < next(i for i, call in enumerate(done) if call[0] == "PATCH")


@pytest.mark.parametrize("path", ["plan", "patch"])
def test_a_new_renewal_day_is_refused_when_that_usage_cannot_be_read(fake, linked, operator, clock, path):
    fake.calls.clear()
    fake.fail[("GET", f"/admin/tenants/{linked.remote_id}/usage")] = TimeoutError("lost")
    response = new_day(operator, clock, linked, path, 14)
    assert (response.status_code, response.json()["code"]) == (502, "ai_reviewer_network")
    assert fake.writes() == [] and rows() == []


def test_the_same_renewal_day_reads_nothing_more(fake, linked, operator, clock):
    fake.calls.clear()
    assert new_day(operator, clock, linked, "patch", 1).status_code == 200
    assert not [p for _, p, _ in fake.calls if p.endswith("/usage")]
