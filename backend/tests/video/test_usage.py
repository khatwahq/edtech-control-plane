"""Reading the clients' video use: the command against a fake HTTP connection, what is kept and whose it is, the use in
a client's answer, the typed GPU minutes, the alert, and where the credential may be. Nothing reaches the service."""

from __future__ import annotations

import ast
import http.client
import inspect
import json
import logging
import signal
import time as clock
import uuid
from datetime import UTC, date, datetime, timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from fleet import services as fleet
from fleet.models import Client
from notifications.models import Alert
from tests.fleet.conftest import make_client
from tests.rbac.conftest import as_request
from tests.remote.test_ssh_worker_config import BASH, REPO, _prod, _service, _ssh_worker
from tests.test_deploy_env_scripts import check_env, deploy, env_text, valid_env  # noqa: F401
from tests.test_settings_environments import GOOD_KEK
from tests.video.conftest import answer, path, sign_in
from tests.video.test_records import refused_by_database
from video import tasks, usage, usage_client, usage_reader
from video.models import AppendOnlyError, VideoExtraUsage, VideoLibrary, VideoUsageReading

pytestmark = pytest.mark.django_db

CREDENTIAL = "made-up-reading-credential"
NOON = datetime(2026, 3, 20, 10, 0, tzinfo=UTC)  # 12:00 in Cairo
TODAY = date(2026, 3, 20)
DRM = {"drm_policy": "aes128_signed", "enterprise_drm_billing_mode": "per_gb"}


class Connection:
    """Answers by path: a (status, body) pair, or an exception. ``answers`` holds one by library and kind."""

    calls: list = []
    answers: dict = {}
    slow = None  # what waits: "headers" or "body"

    def __init__(self, host, port, **kwargs):
        assert (host, port, kwargs["timeout"]) == ("api.v-stream.net", 443, 8)
        assert kwargs["context"].check_hostname and kwargs["context"].verify_mode == 2

    def request(self, method, path, body=None, headers=None):
        assert headers["Authorization"] == f"Bearer {CREDENTIAL}"  # guard: not-a-secret: a made-up value
        assert (method, body) == ("GET", None)
        self.calls.append(path)
        self.path = path

    def getresponse(self):
        if self.slow == "headers":
            clock.sleep(10)
        library, _, kind = self.path.removeprefix("/api/v1/libraries/").partition("/")
        found = self.answers[library, kind]
        found = found() if callable(found) else found
        if isinstance(found, BaseException):
            raise found
        self.status, self.body = found
        return self

    def read(self, limit):
        if self.slow == "body":
            clock.sleep(10)
        return (self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode())[:limit]

    def close(self):
        pass


class Time:
    now = NOON

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def time(monkeypatch):
    """The panel's clock: every date in these tests is a fixed one."""
    found = Time()
    monkeypatch.setattr(timezone, "now", found)
    return found


@pytest.fixture(autouse=True)
def service(monkeypatch):
    monkeypatch.setenv("VSTREAM_ACCOUNT_KEY", CREDENTIAL)
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    Connection.calls, Connection.answers = [], {}
    return Connection


def linked(user, client, time, since=NOON - timedelta(days=60), library=None) -> VideoLibrary:
    # guard: unscoped-ok: test
    version = VideoLibrary.objects.filter(client=client).count() + 1
    kept, time.now = time.now, since
    row = VideoLibrary.objects.create(
        client=client, version=version, library_uuid=library or uuid.uuid4(), linked_by=user
    )
    time.now = kept
    return row


def unlinked(row, user, when) -> None:
    row.unlinked_at, row.unlinked_by = when, user
    row.save(update_fields=sorted(VideoLibrary.UNLINKING))


def says(row, storage=1_000, trend=(), settings=None, **rest) -> None:
    """What the service answers about a library. ``trend``: (date, bytes, views) triples."""
    days = [{"date": day, "bandwidth_bytes": size, "views": views} for day, size, views in trend]
    body = {"storage_bytes": storage, "bandwidth_trend_daily": days, "play_duration_seconds": 77, **rest}
    library = str(row.library_uuid)
    Connection.answers[library, "analytics"] = (200, {"data": body})
    Connection.answers[library, ""] = settings or (200, {"data": {"uuid": library, "name": "x", **DRM}})


def run() -> str:
    out = StringIO()
    call_command("video_usage_read", stdout=out)
    (line,) = out.getvalue().splitlines()
    return line


def failed_run() -> str:
    with pytest.raises(CommandError) as caught:
        run()
    return str(caught.value)


def kept(client, day=None) -> list[VideoUsageReading]:
    # guard: unscoped-ok: test
    rows = VideoUsageReading.objects.filter(client=client).order_by("day", "read_at")
    return list(rows.filter(day=day) if day else rows)


def used(client, today=TODAY) -> usage.Use:
    # guard: unscoped-ok: test
    tables = [model.objects.all() for model in (VideoLibrary, VideoUsageReading, VideoExtraUsage)]
    return usage.of_client(client, *tables, today=today)


def alerts() -> list[Alert]:
    # guard: unscoped-ok: test
    return list(Alert.objects.filter(kind="video.reading_missing", resolved_at=None))


@pytest.fixture
def school(owner, time):
    client = make_client()
    client.link = linked(owner.user, client, time)
    return client


# --- one reading ----------------------------------------------------------------------------------------------------


def test_a_reading_keeps_today_and_each_day_of_the_trend(school):
    says(school.link, 5_000, [("2026-03-18", 10, 1), ("2026-03-19", 0, 0), ("2026-03-20", 30, 3)])
    assert run() == (
        "video usage: 1 read, 3 rows stored, 0 without storage, 0 skipped, 0 finished, 0 days lowered, "
        "settings not read: 0, failed: 0"
    )
    library = school.link.library_uuid
    assert Connection.calls == [f"/api/v1/libraries/{library}/analytics", f"/api/v1/libraries/{library}"]
    first, second, today = kept(school)
    assert (first.day, first.bandwidth_bytes, first.views) == (date(2026, 3, 18), 10, 1)
    assert (first.storage_bytes, first.play_seconds_total, first.drm_policy, first.drm_billing_mode) == (None,) * 4
    assert (second.bandwidth_bytes, second.views) == (0, 0)  # a zero the service gave is a zero
    assert (today.day, today.storage_bytes, today.bandwidth_bytes, today.views) == (TODAY, 5_000, 30, 3)
    assert (today.play_seconds_total, today.drm_policy, today.drm_billing_mode) == (77, "aes128_signed", "per_gb")
    assert {row.read_at for row in kept(school)} == {NOON} and {row.library_uuid for row in kept(school)} == {library}


def test_only_a_new_or_changed_value_of_another_day_is_stored_again(school, time):
    says(school.link, 100, [("2026-03-18", 10, 1), ("2026-03-19", 20, 2)])
    run()
    time.now += timedelta(hours=1)
    says(school.link, 300, [("2026-03-18", 10, 1), ("2026-03-19", 25, 2)])
    assert ", 2 rows stored," in run()  # today's, always, and the changed day
    assert [row.bandwidth_bytes for row in kept(school, date(2026, 3, 18))] == [10]
    assert [row.bandwidth_bytes for row in kept(school, date(2026, 3, 19))] == [20, 25]
    time.now += timedelta(hours=1)
    says(school.link, 300, [("2026-03-18", None, 1), ("2026-03-19", 20, 2)])  # nothing given changes nothing
    assert ", 2 rows stored," in run()
    assert len(kept(school, date(2026, 3, 18))) == 1
    now = used(school).current
    assert (now.delivery.value, now.storage.value) == (30, 300)  # the newest of each day, back to 20 too


def test_a_value_that_was_not_given_is_null_and_hides_no_earlier_one(school, time):
    says(school.link, 100, [("2026-03-20", 9, 1)])
    run()
    time.now += timedelta(hours=1)
    library = str(school.link.library_uuid)
    trend = [{"date": "2026-03-19"}, {"date": "2026-03-18", "bandwidth_bytes": 4}]
    Connection.answers[library, "analytics"] = (200, {"bandwidth_trend_daily": trend})  # and without ``data``
    Connection.answers[library, ""] = (200, {"data": {"uuid": library}})
    assert "1 read, 2 rows stored, 1 without storage, 0 skipped" in run()
    last = kept(school, TODAY)[-1]
    assert [last.storage_bytes, last.bandwidth_bytes, last.views, last.play_seconds_total, last.drm_policy] == [
        None
    ] * 5
    assert kept(school, date(2026, 3, 19)) == []  # a day with no value at all is no reading
    now = used(school).current
    assert (now.storage.value, now.delivery.value, now.delivery.days_read) == (100, 13, 2)


@pytest.mark.parametrize(
    "change",
    [
        {"storage_bytes": "5"},
        {"storage_bytes": 5.0},
        {"storage_bytes": True},
        {"storage_bytes": -1},
        {"storage_bytes": 2**63},
        {"bandwidth_bytes": "0"},
        {"views_count": []},
        {"play_duration_seconds": "1:00"},
        {"bandwidth_trend_daily": {}},
        {"bandwidth_trend_daily": [5]},
        {"bandwidth_trend_daily": [{"bandwidth_bytes": 1, "views": 1}]},
        {"bandwidth_trend_daily": [{"date": "2026-02-30", "bandwidth_bytes": 1}]},
        {"bandwidth_trend_daily": [{"date": "2026-03-19T00:00:00Z", "bandwidth_bytes": 1}]},
        {"bandwidth_trend_daily": [{"date": "2026-03-19", "bandwidth_bytes": 1.5}]},
        {"bandwidth_trend_daily": [{"date": "2026-03-19", "bandwidth_bytes": 1, "views": "1"}]},
        {"bandwidth_trend_daily": [{"date": "2026-03-19", "bandwidth_bytes": 1}] * 2},
        {"storage_bytes": None},  # and an empty trend: nothing to keep
    ],
    ids=repr,
)
def test_a_wrong_type_fails_the_whole_reading(school, change):
    says(school.link, **{"storage_bytes": 1, **change})
    assert failed_run().endswith("failed: 1 (bad_response)")
    assert kept(school) == []


@pytest.mark.parametrize(
    ("given", "code"),
    [
        ((302, {}), "bad_response"),
        ((500, {}), "bad_response"),
        ((200, b"<html>"), "bad_response"),
        ((200, b'{"storage_bytes": NaN}'), "bad_response"),
        ((200, []), "bad_response"),
        ((200, {"data": None}), "bad_response"),
        ((200, b"x" * (1024 * 1024 + 1)), "bad_response"),
        ((401, {}), "unauthorized"),
        ((403, {}), "unauthorized"),
        ((404, {}), "not_found"),
        ((422, {}), "rejected"),
        ((429, {}), "too_soon"),
        (TimeoutError(CREDENTIAL), "network"),
        (http.client.BadStatusLine(CREDENTIAL), "network"),
    ],
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_a_failed_read_is_a_fixed_code_and_is_tried_once(school, caplog, given, code):
    caplog.set_level(logging.DEBUG)
    says(school.link)
    Connection.answers[str(school.link.library_uuid), "analytics"] = given
    said = failed_run()
    assert said.endswith(f"failed: 1 ({code})") and len(Connection.calls) == 1 and kept(school) == []
    assert CREDENTIAL not in said + caplog.text


def test_settings_that_cannot_be_read_are_null_and_do_not_lose_the_use(school, time):
    others = (200, {"data": {"uuid": str(uuid.uuid4()), **DRM}})
    wrong = (200, {"data": {"uuid": str(school.link.library_uuid), "drm_policy": 5}})
    for given, code in (((403, {}), "unauthorized"), (others, "bad_response"), (wrong, "bad_response")):
        time.now += timedelta(hours=1)
        says(school.link, settings=given)
        assert run().endswith(f"settings not read: 1 ({code}), failed: 0")
        last = kept(school)[-1]
        assert (last.storage_bytes, last.drm_policy, last.drm_billing_mode) == (1_000, None, None)


# --- the run --------------------------------------------------------------------------------------------------------


def test_one_failing_library_does_not_stop_the_others(owner, time, monkeypatch, caplog):
    clients = [make_client() for _ in range(4)]
    links = [linked(owner.user, client, time, NOON - timedelta(days=9 - n)) for n, client in enumerate(clients)]
    for row in links:
        says(row)
    Connection.answers[str(links[0].library_uuid), "analytics"] = (500, {})
    keep = usage_reader._keep

    def broken(link, *args):
        if link.pk == links[2].pk:
            raise RuntimeError("the database said no")
        return keep(link, *args)

    monkeypatch.setattr(usage_reader, "_keep", broken)
    said = failed_run()
    assert said.startswith("video usage: 2 read, 2 rows stored,") and said.endswith(
        "failed: 2 (bad_response, internal)"
    )
    assert [len(kept(client)) for client in clients] == [0, 1, 0, 1]


def test_clients_archived_or_unlinked_longer_ago_are_not_read(owner, time, school):
    archived, gone, left = make_client(), make_client(), NOON - timedelta(days=8)  # their last days are finished
    linked(owner.user, archived, time)
    Client.objects.filter(pk=archived.pk).update(status="archived", archived_at=left)  # guard: unscoped-ok: test
    unlinked(linked(owner.user, gone, time), owner.user, left)
    says(school.link)
    assert run().startswith("video usage: 1 read, 1 rows stored")
    assert len(Connection.calls) == 2


@pytest.mark.parametrize("what", ["unlinked", "archived"])
def test_a_library_that_changes_while_it_is_read_keeps_nothing(owner, school, what):
    says(school.link)
    given = Connection.answers[str(school.link.library_uuid), "analytics"]

    def meanwhile():
        if what == "unlinked":
            unlinked(school.link, owner.user, NOON)
        else:
            Client.objects.filter(pk=school.pk).update(status="archived")  # guard: unscoped-ok: test
        return given

    Connection.answers[str(school.link.library_uuid), "analytics"] = meanwhile
    assert run().startswith("video usage: 0 read, 0 rows stored, 0 without storage, 1 skipped") and not kept(school)


def test_two_runs_at_once_store_once(school):
    says(school.link)
    other = connection.copy()  # the other run's own database session
    try:
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", [usage_reader.RUN_LOCK])
        assert run() == "video usage: another run is still going, nothing read"
        assert Connection.calls == [] and kept(school) == []
        with other.cursor() as cursor:  # closing the session frees it too, but only a moment later
            cursor.execute("SELECT pg_advisory_unlock(%s)", [usage_reader.RUN_LOCK])
    finally:
        other.close()
    assert run().startswith("video usage: 1 read, 1 rows stored")
    with connection.cursor() as cursor:  # and the lock is given back
        cursor.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = %s", [734_612])
        assert cursor.fetchone() == (0,)


def test_nothing_is_done_while_the_switch_is_off_or_the_credential_is_missing(school, settings, monkeypatch):
    settings.VIDEO_BILLING_ENABLED = False
    assert run() == "video usage: video billing is off here, nothing read"
    settings.VIDEO_BILLING_ENABLED = True
    for empty in (
        lambda: monkeypatch.setenv("VSTREAM_ACCOUNT_KEY", ""),
        lambda: monkeypatch.delenv("VSTREAM_ACCOUNT_KEY"),
    ):
        empty()
        assert run() == "video usage: VSTREAM_ACCOUNT_KEY is not set here, nothing read"
    for unusable in ("short", "with a space in the middle", "new\nline" * 4):
        monkeypatch.setenv("VSTREAM_ACCOUNT_KEY", unusable)
        said = failed_run()
        assert said.endswith("failed: 1 (not_configured)") and unusable not in said
    assert Connection.calls == [] and kept(school) == []


# --- whose day ------------------------------------------------------------------------------------------------------


def test_each_client_keeps_only_the_days_it_was_linked(owner, time):
    first, second, library = make_client(), make_client(), uuid.uuid4()
    trend = [(f"2026-03-{day}", 1 << (day - 14), 1) for day in range(14, 21)]
    old = linked(owner.user, first, time, NOON - timedelta(days=4), library)  # the 16th
    time.now = NOON - timedelta(days=2)
    says(old, 100, trend[:5])
    run()
    assert [row.day.day for row in kept(first)] == [16, 17, 18]  # not the days before the link
    unlinked(old, owner.user, time.now + timedelta(hours=1))
    new = linked(owner.user, second, time, time.now + timedelta(hours=2), library)  # the 18th too
    time.now = NOON
    says(new, 200, trend)
    run()
    assert [row.day.day for row in kept(second)] == [18, 19, 20]
    assert len(kept(first)) == 3  # nothing more for the first
    before, after = used(first).current, used(second).current
    assert (before.delivery.value, before.delivery.days_read) == (4 + 8, 2)  # the day of the move is the new client's
    assert (after.delivery.value, after.delivery.days_read) == (16 + 32 + 64, 3)
    assert (before.storage.value, before.storage.days_read, before.storage.days_missing) == (None, 0, 2)
    assert before.storage.reason == "not_read"
    assert (after.storage.value, after.storage.days_read, after.storage.days_missing) == (200, 1, 2)


def leaves(row, user, how, when, other, time) -> None:
    kept, time.now = time.now, when
    if how == "archived":
        # guard: unscoped-ok: test
        Client.objects.filter(pk=row.client_id).update(status="archived", archived_at=when)
    else:
        unlinked(row, user, when)
    if how == "moved":
        linked(user, other, time, when + timedelta(hours=30), row.library_uuid)
    time.now = kept


def test_an_archived_clients_days_end_with_the_archive_whatever_is_written_to_it_later(owner, time):
    """A contract that ends after the archive is written on the client's row: no day after the archive becomes its."""
    client = make_client()
    row = linked(owner.user, client, time, NOON - timedelta(days=4))
    says(row, 100, [("2026-03-20", 100, 1)])
    run()
    time.now = NOON + timedelta(days=1)
    fleet.archive_client(owner.user, client, version=client.version, request=as_request(owner.user))
    client.refresh_from_db()
    assert client.archived_at == time.now
    for later in (4, 30):
        time.now = NOON + timedelta(days=later)
        assert fleet.mirror_contract_dates(client, start=None, end=time.now.date()) is True
        days = [("2026-03-21", 900, 5), ("2026-03-22", 50, 1), ("2026-03-24", 60, 1), ("2026-04-02", 70, 1)]
        says(row, 100, days)
        run()
        assert {reading.day for reading in kept(client)} == {date(2026, 3, 20), date(2026, 3, 21)}
    found = used(client, today=time.now.date())
    assert found.current.delivery.value is None and found.closed[0].delivery.value == 1_000
    # the 16th to the 19th were never read; no day after the archive is missing, in March or in April
    assert (found.current.delivery.days_missing, found.closed[0].delivery.days_missing) == (0, 4)
    time.now += timedelta(hours=1)
    client = fleet.restore_client(owner.user, client, version=client.version, request=as_request(owner.user))
    assert client.archived_at is None


@pytest.mark.parametrize("read_before", [True, False], ids=["read before", "never read"])
@pytest.mark.parametrize("how", ["unlinked", "moved", "archived"])
def test_the_last_days_of_a_library_that_left_are_finished(owner, time, how, read_before):
    """The service goes on counting a day after we last asked. The last day is the link's, not the last reading's:
    it left on the 21st, and the last reading, if any, was on the 20th."""
    client, other = make_client(), make_client()
    row = linked(owner.user, client, time, NOON - timedelta(days=4))
    if read_before:
        says(row, 100, [("2026-03-19", 7, 1), ("2026-03-20", 100, 1)])
        run()
    leaves(row, owner.user, how, NOON + timedelta(days=1), other, time)
    time.now = NOON + timedelta(days=3)
    trend = [
        ("2026-03-15", 3, 1),
        ("2026-03-19", 7, 1),
        ("2026-03-20", 10_000, 9),
        ("2026-03-21", 9_000, 5),
        ("2026-03-22", 50, 1),
    ]
    says(row, 100, trend)
    assert "1 finished" in run()
    found = {day: kept(client, date(2026, 3, day))[-1].bandwidth_bytes for day in (19, 20, 21)}
    assert found == {19: 7, 20: 10_000, 21: 9_000}
    assert kept(client, date(2026, 3, 15)) == []  # before its link
    assert kept(client, date(2026, 3, 22)) == []  # after it left
    assert all(reading.storage_bytes is None for reading in kept(client) if reading.read_at == time.now)
    rows = len(kept(client))
    time.now += timedelta(hours=1)
    assert "1 finished" in run() and len(kept(client)) == rows  # nothing new, nothing stored
    if how == "moved":
        assert min(reading.day.day for reading in kept(other)) >= 22
    time.now = NOON + timedelta(days=9)
    Connection.calls.clear()
    assert "0 finished" in run()
    assert len(Connection.calls) == (2 if how == "moved" else 0)  # the new client's own reading


def test_a_day_after_the_link_ended_is_nobodys(owner, time, school):
    unlinked(school.link, owner.user, NOON)
    time.now = NOON + timedelta(days=2)
    says(school.link, 100, [("2026-03-20", 5, 1), ("2026-03-21", 6, 1)])
    run()
    assert [row.day.day for row in kept(school)] == [20]


def test_a_library_that_left_and_was_deleted_is_no_failure(owner, time, school):
    says(school.link)
    run()
    unlinked(school.link, owner.user, NOON)
    Connection.answers[str(school.link.library_uuid), "analytics"] = (404, {})
    assert "0 finished" in run()
    Connection.answers[str(school.link.library_uuid), "analytics"] = (500, {})
    assert failed_run().endswith("failed: 1 (bad_response)")


# --- a month --------------------------------------------------------------------------------------------------------


def reading(client, day, hour=0, **values) -> None:
    moment = datetime(day.year, day.month, day.day, 8 + hour, tzinfo=UTC)
    VideoUsageReading.objects.create(  # guard: unscoped-ok: test
        client=client, library_uuid=client.link.library_uuid, day=day, read_at=moment, **values
    )


def test_a_month_is_the_mean_of_the_storage_and_the_sum_of_the_traffic(owner, time):
    client = make_client()
    client.link = linked(owner.user, client, time, datetime(2026, 2, 26, 12, tzinfo=UTC))
    reading(client, date(2026, 2, 26), storage_bytes=10, bandwidth_bytes=1)
    reading(client, date(2026, 2, 28), storage_bytes=99)
    reading(client, date(2026, 2, 28), 1, storage_bytes=13, bandwidth_bytes=2)  # the day's newest counts
    reading(client, date(2026, 3, 1), storage_bytes=50, bandwidth_bytes=0)
    found = used(client, date(2026, 3, 2))
    (february,) = found.closed
    assert february.month == date(2026, 2, 1)
    assert february.storage == usage.Figure(12, 2, 1, None)  # 11.5 to the nearest byte; the 27th is missing
    assert february.delivery == usage.Figure(3, 2, 1, None)
    assert found.current.storage == usage.Figure(50, 1, 0, None)  # today is not missing before it ends
    assert found.current.delivery == usage.Figure(0, 1, 0, None)  # a known zero
    assert used(client, date(2026, 3, 3)).current.storage.days_missing == 1
    assert len(used(client, date(2027, 9, 9)).closed) == usage.CLOSED_MONTHS


def test_a_day_whose_traffic_goes_down_is_said(school, time):
    says(school.link, 100, [("2026-03-19", 5_000_000, 4)])
    run()
    assert used(school).current.delivery_lowered == 0
    time.now = NOON + timedelta(hours=1)
    says(school.link, 100, [("2026-03-19", 0, 4)])
    assert "1 days lowered" in run()
    found = used(school).current
    assert (found.delivery.value, found.delivery_lowered) == (0, 1)
    time.now = NOON + timedelta(hours=2)
    says(school.link, 100, [("2026-03-19", 5_000_001, 4)])  # it was a slip of the service's
    assert "0 days lowered" in run()
    found = used(school).current
    assert (found.delivery.value, found.delivery_lowered) == (5_000_001, 0)


@pytest.mark.parametrize("part", ["headers", "body"])
def test_a_request_that_trickles_is_given_up_whatever_it_waits_for(school, monkeypatch, part):
    says(school.link)
    monkeypatch.setattr(usage_client, "ANSWER_SECONDS", 0.2)
    monkeypatch.setattr(Connection, "slow", part)
    before, began = signal.getsignal(signal.SIGALRM), clock.monotonic()
    assert failed_run().endswith("failed: 1 (network)")
    assert clock.monotonic() - began < 5
    monkeypatch.setattr(Connection, "slow", None)
    assert run().startswith("video usage: 1 read")
    assert signal.getsignal(signal.SIGALRM) == before and signal.getitimer(signal.ITIMER_REAL) == (0, 0)


def test_the_clients_answer_says_what_is_not_known_and_why(viewer, manager, clock, school):
    says(school.link, 700, [("2026-03-19", 11, 1)])
    run()
    body = viewer.get(path(school)).json()["use"]
    assert body["current"] == {
        "month": "2026-03",
        "storage": {"mean_bytes": 700, "days_read": 1, "days_missing": 19, "reason": None},
        "delivery": {"bytes": 11, "days_read": 1, "days_missing": 18, "reason": None, "days_lowered": 0},
        "gpu": {"minutes": None, "version": 0, "reason": "not_typed"},
    }
    assert [row["month"] for row in body["closed"]] == ["2026-02", "2026-01"]
    assert body["closed"][0]["storage"] == {
        "mean_bytes": None, "days_read": 0, "days_missing": 28, "reason": "not_read"
    }  # fmt: skip
    never = viewer.get(path(make_client())).json()["use"]
    assert never["closed"] == [] and never["current"]["delivery"] == {
        "bytes": None, "days_read": 0, "days_missing": 0, "reason": "no_library", "days_lowered": 0
    }  # fmt: skip


# --- the typed GPU minutes ------------------------------------------------------------------------------------------


def typed(actor, client, minutes=5, version=0, month="2026-02", **extra):
    body = {"gpu_minutes": minutes, "version": version, **extra}
    return actor.send("post", path(client, f"months/{month}/extra/"), body)


def test_typed_minutes_are_versions_of_a_month(manager, school):
    first = typed(manager, school, 0)
    assert first.status_code == 201
    assert first.json()["use"]["closed"][0]["gpu"] == {"minutes": 0, "version": 1, "reason": None}  # typed: a real 0
    assert answer(typed(manager, school, 7)) == (409, "stale_version")
    assert answer(manager.send("post", path(school, "months/2026-02/extra/"), {"gpu_minutes": 1})) == (
        428, "version_required"
    )  # fmt: skip
    body = typed(manager, school, 7, 1).json()["use"]
    assert body["closed"][0]["gpu"] == {"minutes": 7, "version": 2, "reason": None}
    assert body["current"]["gpu"]["minutes"] is None
    assert typed(manager, school, 3, month="2026-03").json()["use"]["current"]["gpu"]["minutes"] == 3
    rows = VideoExtraUsage.objects.filter(client=school, month="2026-02-01")  # guard: unscoped-ok: test
    assert list(rows.values_list("version", "gpu_minutes")) == [(1, 0), (2, 7)]
    # guard: unscoped-ok: test
    events = AuditEvent.objects.filter(action="video.extra_usage_recorded", outcome="success").order_by("seq")
    assert [event.details for event in events] == [
        {"month": "2026-02", "version": 1}, {"month": "2026-02", "version": 2}, {"month": "2026-03", "version": 1}
    ]  # fmt: skip


def test_typed_minutes_that_cannot_be_right_are_refused(manager, school):
    for change in ({"minutes": -1}, {"minutes": "5"}, {"minutes": 1.0}, {"minutes": None}, {"note": "x"}):
        assert typed(manager, school, **change).status_code == 400
    for month in ("2026-13", "2026-2", "0000-01", "1999-12", "2026-04", "x"):
        assert answer(typed(manager, school, month=month)) == (400, "invalid_month")
    assert answer(typed(manager, make_client(status=Client.Status.ARCHIVED))) == (409, "client_archived")
    school.pk = uuid.uuid4()
    assert answer(typed(manager, school)) == (404, "not_found")
    assert not VideoExtraUsage.objects.exists()  # guard: unscoped-ok: test


def test_only_a_manager_may_type_minutes(viewer, clock, school, settings):
    costs = sign_in(clock, "video.costs@example.test", {"video.view": "all", "video.costs": "all"})
    for actor in (viewer, costs):  # before the input is read, and audited
        assert answer(typed(actor, school, "bad", month="bad")) == (403, "permission_denied")
    # guard: unscoped-ok: test
    refused = AuditEvent.objects.filter(action="video.extra_usage_recorded")
    assert [event.outcome for event in refused] == ["refused", "refused"]
    settings.VIDEO_BILLING_ENABLED = False
    assert answer(typed(viewer, school)) == (404, "not_found")


# --- the tables -----------------------------------------------------------------------------------------------------


def test_the_rows_are_append_only(owner, school):
    says(school.link)
    run()
    usage.type_minutes(owner.user, school, date(2026, 2, 1), 1, 5)
    for model, column in ((VideoUsageReading, "storage_bytes"), (VideoExtraUsage, "gpu_minutes")):
        # guard: unscoped-ok: the test tries what must be refused
        everything = model.objects.all()
        row = everything.get()
        for change in (
            row.save,
            row.delete,
            everything.delete,
            lambda rows=everything, name=column: rows.update(**{name: 9}),
            lambda rows=everything, name=column, one=row: rows.bulk_update([one], [name]),
        ):
            with pytest.raises(AppendOnlyError):
                change()
        table = model._meta.db_table
        for statement in ("UPDATE {} SET {} = 9", "DELETE FROM {}", "TRUNCATE {}"):
            refused_by_database(statement.format(table, column))
        assert everything.count() == 1
    for month, version in ((date(2026, 2, 1), 1), (date(2026, 2, 2), 1), (date(2026, 1, 1), 0)):
        with pytest.raises(IntegrityError), transaction.atomic():
            usage.type_minutes(owner.user, school, month, version, 5)


# --- the alert ------------------------------------------------------------------------------------------------------


def test_a_library_nobody_reads_for_26_hours_opens_one_alert_until_it_is_read(school, time):
    says(school.link)
    run()
    time.now = NOON + timedelta(hours=25, minutes=59)
    tasks.library_tick()
    assert alerts() == []
    time.now = NOON + timedelta(hours=26)
    says(school.link, None, [("2026-03-20", 1, 1)])
    run()  # read, but without the storage: not a good reading
    for _ in range(3):
        tasks.library_tick()
    (alert,) = alerts()
    assert (alert.subject_id, alert.times_seen) == (school.pk, 1) and alert.link == f"/clients/{school.pk}"
    time.now += timedelta(hours=1)
    says(school.link)
    run()
    tasks.library_tick()
    assert alerts() == []


def test_a_library_linked_a_moment_ago_is_not_late(owner, time, school):
    unlinked(school.link, owner.user, NOON)
    fresh = linked(owner.user, school, time, NOON, school.link.library_uuid)  # and linking again starts anew
    tasks.library_tick()
    assert alerts() == []
    time.now = NOON + timedelta(hours=26)
    tasks.library_tick()
    assert len(alerts()) == 1
    unlinked(fresh, owner.user, time.now)
    tasks.library_tick()
    assert alerts() == []


def test_an_archived_client_or_the_switch_off_closes_the_alert(school, settings):
    tasks.library_tick()
    assert len(alerts()) == 1
    settings.VIDEO_BILLING_ENABLED = False
    tasks.library_tick()
    assert alerts() == []
    settings.VIDEO_BILLING_ENABLED = True
    tasks.library_tick()
    assert len(alerts()) == 1
    Client.objects.filter(pk=school.pk).update(status="archived")  # guard: unscoped-ok: test
    tasks.library_tick()
    assert alerts() == []


# --- the credential -------------------------------------------------------------------------------------------------


def test_the_client_can_only_read():
    tree = ast.parse(inspect.getsource(usage_client))
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    requests = [node for node in calls if getattr(node.func, "attr", "") == "request"]
    assert [node.args[0].value for node in requests] == ["GET"]
    assert sum(getattr(node.func, "attr", "") == "HTTPSConnection" for node in calls) == 1


def test_only_web_starts_with_the_reading_credential():
    held = {"VSTREAM_ACCOUNT_KEY": CREDENTIAL}
    assert _prod(**held).returncode == 0
    signer = {"PANEL_SERVICE": "signer", "SSH_KEK": None, "SIGN_KEK": GOOD_KEK}
    for result in (_prod(PANEL_SERVICE="worker", **held), _ssh_worker(**held), _ssh_worker(**signer, **held)):
        assert result.returncode != 0
        assert "VSTREAM_ACCOUNT_KEY" in result.stderr and CREDENTIAL not in result.stderr


def test_the_compose_files_give_the_reading_credential_to_the_backend_alone():
    line = "VSTREAM_ACCOUNT_KEY: ${VSTREAM_ACCOUNT_KEY:-}"
    prod = (REPO / "deploy" / "compose.prod.yml").read_text()
    assert line in _service(prod, "backend") and prod.count("VSTREAM_ACCOUNT_KEY") == 2
    for name in ("compose.proxy.yml", "compose.selfupdate.yml"):
        assert "VSTREAM_ACCOUNT_KEY" not in (REPO / "deploy" / name).read_text()
    dev = (REPO / "docker-compose.dev.yml").read_text()
    assert line in _service(dev, "backend") and dev.count(line) == 1
    empty = 'VSTREAM_ACCOUNT_KEY: ""'
    assert empty in dev.split("\nservices:\n", 1)[0]
    assert all(empty in _service(dev, name) for name in ("ssh-worker", "signer"))


def test_the_reading_credential_is_in_no_setting_and_read_in_one_place():
    backend = REPO / "backend"
    named = {
        str(path.relative_to(backend))
        for path in backend.rglob("*.py")
        if "tests" not in path.relative_to(backend).parts and "VSTREAM_ACCOUNT_KEY" in path.read_text(encoding="utf-8")
    }
    assert named == {"video/usage_client.py", "config/settings/base.py", "config/settings/prod.py"}
    for line in (backend / "config/settings/base.py").read_text().splitlines():
        assert "VSTREAM_ACCOUNT_KEY" not in line or line.startswith("#")


@pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")
def test_check_env_refuses_the_account_wide_credential_as_the_reading_one(deploy):  # noqa: F811
    values = {**valid_env(), "VSTREAM_ADMIN_KEY": CREDENTIAL, "VSTREAM_ACCOUNT_KEY": CREDENTIAL}
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and "FIX: VSTREAM_ACCOUNT_KEY must differ from VSTREAM_ADMIN_KEY" in result.stdout
    assert CREDENTIAL not in result.stdout + result.stderr
    assert check_env(deploy, env_text({**values, "VSTREAM_ADMIN_KEY": "another-made-up-one"})).returncode == 0
