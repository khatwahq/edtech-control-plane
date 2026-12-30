"""Settings, Integrations, Cloudflare: "Test connection", its result, the zone count, and a zone's next check.
Cloudflare is always a fake: nothing here opens a connection."""

from __future__ import annotations

import http.client
import json
import logging
from datetime import timedelta

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings as django_settings
from django.utils import timezone

from audit.models import AuditEvent
from cloudflare import connection, services, tasks
from cloudflare.api import ApiError
from cloudflare.models import ConnectionTest, DomainSetup
from tests.fleet.conftest import make_client

from .conftest import DOMAIN, MANAGER, sign_in

pytestmark = pytest.mark.django_db

URL = "/api/cloudflare/"
TOKEN = "cfut_" + "s" * 40
REAL_SEND = connection._send  # the ``queued`` fixture replaces it


@pytest.fixture
def queued(monkeypatch):
    messages = []
    monkeypatch.setattr(connection, "_send", messages.append)
    return messages


@pytest.fixture
def owner(clock, cf, queued, commit_per_request):
    return sign_in(clock, "owner@example.test", owner=True)


def ask(actor):
    return actor.send("post", f"{URL}test/", {})


def result_of(actor, queued, api):
    response = ask(actor)
    assert response.status_code == 202, response.content
    assert response.json()["status"] == "testing"
    connection.run(queued[-1], api)
    body = actor.get(URL).json()
    return body["status"], body["test"]["code"]


def test_before_any_test(owner):
    response = owner.get(URL)
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    assert response.json() == {
        "enabled": True,
        "status": "not_tested",
        "test": {"code": "", "at": None},
        "zones": {"set_up": 0, "active": 0},
    }


def test_a_test_that_works(owner, cf, queued):
    cf.add_zone(DOMAIN)
    assert result_of(owner, queued, cf) == ("connected", "ok")
    row = ConnectionTest.objects.get()  # guard: unscoped-ok: test
    assert owner.get(URL).json()["test"]["at"] and row.tested_at >= row.requested_at
    assert cf.writes == []  # reads only
    events = AuditEvent.objects.filter(action__startswith="cloudflare.").order_by("seq")
    assert [(e.action, e.actor_id, e.details) for e in events] == [
        ("cloudflare.test_requested", owner.user.pk, {}),
        ("cloudflare.tested", owner.user.pk, {"result": "ok"}),
    ]


@pytest.mark.parametrize(
    ("method", "error", "code"),
    [
        ("verify_token", "unauthorized", "token_rejected"),
        ("verify_token", "rejected", "token_rejected"),
        ("verify_token", "rate_limited", "rate_limited"),
        ("verify_token", "network", "network"),
        ("any_zone", "unauthorized", "zones_refused"),
        ("any_zone", "bad_response", "bad_response"),
        ("read_dns", "unauthorized", "dns_refused"),
        ("read_dns", "something new", "worker_error"),
    ],
)
def test_each_failure_is_its_own_fixed_code(owner, cf, queued, method, error, code):
    cf.add_zone(DOMAIN)
    cf.fail[method] = error
    assert result_of(owner, queued, cf) == ("failed", code)  # guard: not-a-secret: a result code
    assert code in connection.RESULTS and len(code) <= 20


@pytest.mark.parametrize("word", ["disabled", "expired", ""])
def test_a_token_that_is_not_active(owner, cf, queued, word):
    cf.token_word = word
    assert result_of(owner, queued, cf) == ("failed", "token_inactive")


def test_a_worker_without_a_token(owner, queued, monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    from cloudflare.api import Cloudflare

    assert result_of(owner, queued, Cloudflare) == ("failed", "not_configured")


def test_a_failure_replaces_an_older_success(owner, cf, queued):
    assert result_of(owner, queued, cf) == ("connected", "ok")
    cf.fail["verify_token"] = "unauthorized"
    ask(owner)
    assert owner.get(URL).json()["test"]["code"] == "ok"  # still the last finished one
    connection.run(queued[-1], cf)
    assert owner.get(URL).json()["status"] == "failed"


def test_the_token_is_nowhere_but_in_the_header(owner, queued, monkeypatch, caplog):
    """The real client over a fake connection that echoes the token in every way it can."""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    headers = []

    class Echo:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, body=None, headers=None, _seen=headers):
            assert method == "GET" and TOKEN not in path and body is None
            _seen.append(headers["Authorization"])

        def getresponse(self):
            class Response:
                status = 403

                def read(self, limit):
                    return json.dumps({"success": False, "errors": [{"code": 9109, "message": TOKEN}]}).encode()

            return Response()

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Echo)
    ask(owner)
    tasks.test_connection(queued[-1])  # the task itself, with its real client
    answer = owner.get(URL)
    assert answer.json()["test"]["code"] == "token_rejected"
    assert len(headers) == 2 and all(TOKEN in header for header in headers)
    row = ConnectionTest.objects.values().get()  # guard: unscoped-ok: test
    events = list(AuditEvent.objects.filter(action__startswith="cloudflare.").values_list("details", flat=True))
    for place in (answer.content.decode(), str(row), str(events), str(queued), caplog.text):
        assert TOKEN not in place and "cfut_" not in place


def test_an_unexpected_error_is_logged_by_type_only(owner, queued, caplog):
    def broken():
        raise RuntimeError(TOKEN)

    assert result_of(owner, queued, broken) == ("failed", "worker_error")
    assert "RuntimeError" in caplog.text and TOKEN not in caplog.text


def test_the_soft_time_limit_is_a_result(owner, queued):
    def slow():
        raise SoftTimeLimitExceeded

    assert result_of(owner, queued, slow) == ("failed", "timeout")


def test_one_test_at_a_time_and_each_message_counts_once(owner, cf, queued):
    ask(owner)
    busy = ask(owner)
    assert (busy.status_code, busy.json()["code"], len(queued)) == (409, "busy", 1)
    connection.run(queued[0], cf)
    first = owner.get(URL).json()
    cf.fail["verify_token"] = "unauthorized"
    connection.run(queued[0], cf)  # delivered twice
    assert owner.get(URL).json() == first
    assert AuditEvent.objects.filter(action="cloudflare.tested").count() == 1


def test_a_test_the_worker_never_answers(owner, cf, queued):
    ask(owner)
    late = timezone.now() - connection.STUCK
    ConnectionTest.objects.update(requested_at=late)  # guard: unscoped-ok: test
    body = owner.get(URL).json()
    assert (body["status"], body["test"]["code"]) == ("failed", "no_answer")
    assert ask(owner).status_code == 202  # may be asked again
    connection.run(queued[0], cf)  # the old message comes late: it is not the request in progress
    assert owner.get(URL).json()["status"] == "testing"
    connection.run(queued[1], cf)
    assert owner.get(URL).json()["status"] == "connected"


def test_an_unanswered_test_ends_the_result_before_it(owner, cf, queued, monkeypatch):
    """A later test that could not even be sent does not bring the older "connected" back."""
    assert result_of(owner, queued, cf) == ("connected", "ok")
    ask(owner)
    late = timezone.now() - connection.STUCK
    ConnectionTest.objects.update(requested_at=late)  # guard: unscoped-ok: test
    assert owner.get(URL).json()["test"]["code"] == "no_answer"

    def down(*args, **kwargs):
        raise ConnectionError

    monkeypatch.setattr(connection, "_send", REAL_SEND)
    monkeypatch.setattr("celery.current_app.send_task", down)
    assert ask(owner).json()["code"] == "not_started"
    body = owner.get(URL).json()
    assert (body["status"], body["test"]) == ("not_tested", {"code": "", "at": None})


def test_a_test_is_over_before_it_counts_as_unanswered():
    assert connection.SOFT_LIMIT < connection.HARD_LIMIT
    assert connection.EXPIRES + connection.HARD_LIMIT < connection.STUCK
    assert tasks.test_connection.time_limit == connection.HARD_LIMIT.total_seconds()
    assert tasks.test_connection.name == connection.TASK


def test_the_message_carries_the_requests_id_only(owner, monkeypatch):
    monkeypatch.undo()
    calls = []
    monkeypatch.setattr("celery.app.base.Celery.send_task", lambda self, *a, **k: calls.append((a, k)))
    connection._send("an-id")
    assert calls == [((connection.TASK,), {"args": ["an-id"], "expires": 120})]


def test_off_unless_set(owner, queued, settings):
    settings.CLOUDFLARE_ACCOUNT_ID = ""
    assert (owner.get(URL).json()["enabled"], owner.get(URL).json()["status"]) == (False, "off")
    refused = ask(owner)
    assert (refused.status_code, refused.json()["code"], queued) == (409, "cloudflare_disabled", [])


@pytest.mark.parametrize(("perms", "status"), [(None, 401), ({}, 403), ({**MANAGER, "clients.view": "all"}, 403)])
def test_owners_only(clock, cf, queued, client, perms, status):
    http_client = client if perms is None else sign_in(clock, "other@example.test", perms).client
    assert http_client.get(URL).status_code == status
    if perms is not None:
        assert http_client.post(f"{URL}test/").status_code == 403
    assert queued == [] and not ConnectionTest.objects.exists()  # guard: unscoped-ok: test


def test_a_request_checks_the_owner_again_under_the_lock(owner, queued, monkeypatch):
    monkeypatch.setattr("cloudflare.views.IsOwner.has_permission", lambda *args: True)
    monkeypatch.setattr(connection.rbac, "is_owner", lambda user: False)
    refused = ask(owner)
    assert (refused.status_code, refused.json()["code"], queued) == (403, "owner_only", [])


def test_the_zones_set_up_are_counted_once_each(owner):
    for n, (zone, status) in enumerate([("a" * 32, "active"), ("b" * 32, "pending"), ("a" * 32, "active"), ("", "")]):
        client = make_client(slug=f"co-{n}", name=f"Co {n}", domain=f"co-{n}.example.test")
        DomainSetup.objects.create(client=client, domain=client.domain, zone_id=zone, zone_status=status)
    assert owner.get(URL).json()["zones"] == {"set_up": 2, "active": 1}


# --- WD1: a zone's next check ---------------------------------------------------------------------------------------


def test_the_next_check_follows_the_sweep(site):
    def next_check():
        return site.state()["zone"]["next_check_at"]

    def seen(value):
        return None if value is None else value.isoformat().replace("+00:00", "Z")

    assert next_check() is None  # nothing added
    site.do("zone")
    row = DomainSetup.objects.get()  # guard: unscoped-ok: test
    assert next_check() == seen(row.zone_checked_at + services.TICK)
    # overdue (the worker was down): due now, never a time in the past
    old = timezone.now() - timedelta(hours=1)
    DomainSetup.objects.update(zone_checked_at=old)  # guard: unscoped-ok: test
    assert next_check() > seen(timezone.now() - timedelta(minutes=1))

    # active: once a day, and an hour after a failed try
    site.cf.activate(DOMAIN)
    services.tick(site.cf)
    services.tick(site.cf)
    row.refresh_from_db()
    assert row.zone_status == "active" and row.records_checked_at
    assert next_check() == seen(row.records_checked_at + services.REFRESH_AFTER)
    now = timezone.now()
    DomainSetup.objects.update(records_checked_at=None, records_tried_at=now)  # guard: unscoped-ok: test
    assert next_check() == seen(now + services.REFRESH_RETRY)
    DomainSetup.objects.update(action_state="running", action_at=now)  # guard: unscoped-ok: test
    assert next_check() is None  # the sweep leaves a zone with a step in progress alone
    stuck = now - services.STUCK - timedelta(minutes=1)
    DomainSetup.objects.update(action_at=stuck)  # guard: unscoped-ok: test
    assert next_check() == seen(now + services.REFRESH_RETRY)  # the next tick ends a stuck step


def test_waiting_zones_take_turns_and_a_new_one_goes_first(site):
    """One tick asks about ``POLLED`` zones: the next check counts the ticks before a zone's turn, and a zone that was
    never asked about is not left behind the others."""
    site.do("zone")
    mine = DomainSetup.objects.get()  # guard: unscoped-ok: test
    before = timezone.now() - timedelta(hours=1)
    for number in range(services.POLLED):
        other = make_client(slug=f"waiting-{number}")
        # guard: unscoped-ok: test
        DomainSetup.objects.create(
            client=other, domain=f"w{number}.example.test", zone_id=f"{number:032x}", zone_status="pending",
            zone_checked_at=before,
        )  # fmt: skip
    due = mine.zone_checked_at + services.TICK
    assert services.next_check_at(mine) == due + services.TICK  # a whole tick of others is ahead
    DomainSetup.objects.filter(pk=mine.pk).update(zone_checked_at=None)  # guard: unscoped-ok: test
    mine.refresh_from_db()
    assert services.next_check_at(mine) < timezone.now() + timedelta(seconds=5)
    asked = []

    class Pending:
        def get_zone(self, zone_id):
            asked.append(zone_id)
            return {"status": "pending", "name_servers": []}

    services.tick(Pending)
    assert asked[0] == mine.zone_id and len(asked) == services.POLLED


def test_no_next_check_while_cloudflare_is_off(site, settings):
    site.do("zone")
    settings.CLOUDFLARE_PANEL_ADDRESSES = []
    assert site.state()["zone"]["next_check_at"] is None


def test_the_sweep_runs_as_often_as_the_next_check_says():
    assert django_settings.CELERY_BEAT_SCHEDULE["cloudflare-tick"]["schedule"] == services.TICK.total_seconds()


def test_an_api_error_has_no_text():
    assert str(ApiError("network")) == "network"


def test_a_result_is_dropped_once_the_token_or_the_account_is_replaced(owner, cf, queued, monkeypatch, settings):
    """ "Connected" never speaks for a token that was not tested. The worker notices at its next timed job."""
    monkeypatch.setattr(services, "tick", lambda: None)  # the zones' part, not under test
    changes = [
        lambda: monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN[::-1]),
        lambda: monkeypatch.delenv("CLOUDFLARE_API_TOKEN"),
        lambda: setattr(settings, "CLOUDFLARE_ACCOUNT_ID", "c" * 32),
    ]
    for change in changes:
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
        assert result_of(owner, queued, cf) == ("connected", "ok")
        tasks.tick()
        assert owner.get(URL).json()["status"] == "connected"  # the same setup: kept
        change()
        tasks.tick()
        body = owner.get(URL).json()
        assert (body["status"], body["test"]) == ("not_tested", {"code": "", "at": None})
    row = str(ConnectionTest.objects.values().get())  # guard: unscoped-ok: test
    assert TOKEN not in row and TOKEN[::-1] not in row


def test_a_running_test_is_not_dropped_and_keeps_what_it_was_made_with(owner, cf, queued, monkeypatch):
    monkeypatch.setattr(services, "tick", lambda: None)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    ask(owner)
    tasks.tick()
    assert owner.get(URL).json()["status"] == "testing"
    connection.run(queued[-1], cf)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN[::-1])  # the worker starts again with another token
    tasks.tick()
    assert owner.get(URL).json()["status"] == "not_tested"


def test_a_message_that_cannot_be_sent_leaves_no_test_running(owner, cf, queued, monkeypatch, caplog):
    from celery import current_app

    assert result_of(owner, queued, cf) == ("connected", "ok")

    def down(*args, **kwargs):
        raise ConnectionError(TOKEN)

    monkeypatch.setattr(connection, "_send", REAL_SEND)
    monkeypatch.setattr(current_app, "send_task", down)
    response = ask(owner)
    assert (response.status_code, response.json()["code"]) == (409, "not_started")
    assert owner.get(URL).json()["status"] == "connected"  # the last finished one, and it may be asked again
    assert "ConnectionError" in caplog.text and TOKEN not in caplog.text + response.content.decode()


@pytest.mark.parametrize(
    ("error", "asked", "refreshed"),
    [("unauthorized", 4, 1), ("rejected", 4, 1), ("bad_response", 4, 1), ("network", 1, 1), ("rate_limited", 1, 0)],
)
def test_one_refused_zone_never_holds_back_the_others(site, monkeypatch, error, asked, refreshed):
    """A zone deleted at Cloudflare: it goes to the back of the line, and the daily check of the active zones runs."""
    zones = [f"{number:032x}" for number in range(1, 5)]
    for number, zone in enumerate(zones):
        client = make_client(slug=f"line-{number}")
        # guard: unscoped-ok: test
        DomainSetup.objects.create(client=client, domain=client.domain, zone_id=zone, zone_status="pending")
    first = zones[0]
    # guard: unscoped-ok: test
    DomainSetup.objects.exclude(zone_id=first).update(zone_checked_at=timezone.now() - timedelta(hours=1))
    calls, refreshes = [], []

    class Refusing:
        def get_zone(self, zone_id):
            calls.append(zone_id)
            if zone_id == first:
                raise ApiError(error)
            return {"status": "pending", "name_servers": []}

    monkeypatch.setattr(services, "_refresh_active", lambda *args: refreshes.append(args))
    services.tick(Refusing)
    assert calls[0] == first and len(calls) == asked and len(refreshes) == refreshed
    refused = DomainSetup.objects.get(zone_id=first)  # guard: unscoped-ok: test
    assert refused.zone_checked_at is None and refused.zone_tried_at  # tried, and never shown as an answer
    services.tick(Refusing)
    assert calls[asked] != first or asked == 4  # after a sweep cut short, the others come first
    assert set(calls) == set(zones)
