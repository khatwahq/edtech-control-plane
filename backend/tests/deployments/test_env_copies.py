"""The panel's own fetch of each server's sealed env files (deployments.env_copies). SSH is faked (tests/remote's
autouse ``fake``); the age files are made up and open with no key."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from core.security import constant_time_equals
from deployments import env_copies
from deployments.models import EndpointsJob, EnvCopyFetch
from envbackup.models import SealedCopy
from fleet import services as fleet
from fleet.models import Client, Server
from notifications.models import Alert
from remote import actions, env_copy_jobs, transport
from tests.envbackup.conftest import public_key, sealed_file
from tests.fleet.conftest import make_client, make_server
from tests.rbac.conftest import sign_in
from tests.remote.conftest import add_key, ready_server

S = EnvCopyFetch.State
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


def sealed_outcome(row, text=None, *, status="sealed", exit_status=0, **extra) -> transport.Outcome:
    text = sealed_file() if text is None else text
    line = {
        "step": "env-seal", "request_id": str(row.request), "status": status, "size": len(text),
        "sealed_sha256": hashlib.sha256(text.encode()).hexdigest(), "recipient_sha256": "b" * 64, "reason": None,
        "exit_code": exit_status,
    }  # fmt: skip
    return transport.Outcome(exit_status, [*text.splitlines(), json.dumps({**line, **extra})], False, 5)


def refused(row, reason, exit_status) -> transport.Outcome:
    line = {"step": "env-seal", "request_id": str(row.request), "status": "failed", "sealed_sha256": None, "size": 0,
            "recipient_sha256": None, "reason": reason, "exit_code": exit_status}  # fmt: skip
    return transport.Outcome(exit_status, [json.dumps(line)], False, 5)


@pytest.fixture(autouse=True)
def recipient(settings):
    settings.ENV_BACKUP_RECIPIENT = public_key()


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(env_copies, "_send", lambda row: calls.append((str(row.pk), str(row.request))))
    return calls


@pytest.fixture
def server(db, request):
    request.getfixturevalue("ssh_kek")
    server = ready_server(label="box-one")
    add_key(server)
    return server


def tick(after=timedelta(0)) -> int:
    from django.test import TestCase

    with TestCase.captureOnCommitCallbacks(execute=True):
        return env_copies.tick(timezone.now() + after)


def row_of(server) -> EnvCopyFetch:
    return EnvCopyFetch.objects.get(server=server)  # guard: unscoped-ok: test


def copies(server) -> list[SealedCopy]:
    return list(SealedCopy.objects.filter(server=server).order_by("number"))  # guard: unscoped-ok: test


def fetch(fake, sent, make_outcome) -> None:
    """Runs the newest task that was sent, against the answer made for its row."""
    pk, request = sent[-1]
    fake.raises = None
    fake.outcome = make_outcome(EnvCopyFetch.objects.get(pk=pk))  # guard: unscoped-ok: test
    env_copy_jobs.fetch(pk, request)


def test_the_first_tick_asks_and_the_file_lands_in_the_vault(server, fake, sent):
    assert tick() == 1 and tick() == 0  # one try at a time
    text = sealed_file(size=90_000)
    fetch(fake, sent, lambda row: sealed_outcome(row, text))
    (copy,) = copies(server)
    assert (copy.armored, copy.uploaded_by, copy.number, copy.client_id) == (text, None, 1, server.client_id)
    row = row_of(server)
    assert (row.state, row.reason, row.failing_since) == (S.OK, "", None) and row.ok_at
    call = fake.calls[-1]
    assert (call["username"], call["command"]) == ("edtech-ops", "server-env seal")
    assert json.loads(call["stdin"])["request_id"] == str(row.request)
    fleet.chain_ssh_events()
    event = AuditEvent.objects.get(action="server.env_copy_fetched")
    assert event.details["sha256"] == copy.sha256 and event.details["number"] == 1


def test_once_a_day_and_an_unchanged_file_adds_nothing(server, fake, sent):
    tick()
    text = sealed_file()
    fetch(fake, sent, lambda row: sealed_outcome(row, text))
    assert tick(DAY - HOUR) == 0
    assert tick(DAY + HOUR) == 1
    fetch(fake, sent, lambda row: sealed_outcome(row, text, status="unchanged"))
    assert len(copies(server)) == 1 and row_of(server).state == S.OK
    EnvCopyFetch.objects.update(asked_at=timezone.now() - 2 * DAY)
    assert tick() == 1
    fetch(fake, sent, lambda row: sealed_outcome(row))  # the env files changed
    assert [copy.number for copy in copies(server)] == [1, 2]


def test_a_job_that_changed_the_env_files_asks_again_at_once(server, fake, sent, clock):
    boss = sign_in(clock, "boss@example.test", owner=True)
    tick()
    fetch(fake, sent, lambda row: sealed_outcome(row))
    job = {"server": server, "client": server.client, "state": "done", "finished_at": timezone.now(),
           "requested_by": boss.user}  # fmt: skip
    EndpointsJob.objects.create(action="show", **job)  # guard: unscoped-ok: test
    assert tick() == 0  # a look changes nothing
    EndpointsJob.objects.create(action="set", **job)  # guard: unscoped-ok: test
    assert tick() == 1


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        (lambda row: transport.Outcome(126, [], False, 5), "scripts_too_old"),
        (lambda row: transport.Outcome(None, [], True, 5), "no_answer"),
        (lambda row: refused(row, "no_recipient", 6), "no_recipient"),
        (lambda row: refused(row, "recipient_differs", 6), "recipient_differs"),
        (lambda row: refused(row, "deploy_running", 3), "busy"),
        (lambda row: refused(row, "not_root", 4), "config"),
        (lambda row: sealed_outcome(row, sealed_sha256="c" * 64), "no_answer"),  # cut or changed on the way
        (lambda row: sealed_outcome(row, size=3), "no_answer"),
        (lambda row: sealed_outcome(row, request_id=str(uuid.uuid4())), "no_answer"),  # another try's answer
        (lambda row: sealed_outcome(row, sealed_sha256=None), "no_answer"),
        (lambda row: sealed_outcome(row, exit_status=1), "config"),
        (lambda row: sealed_outcome(row, sealed_file(public_key(b"x" * 32))), "bad_file"),  # another key
        (lambda row: sealed_outcome(row, "SECRET_KEY=abc\n"), "bad_file"),  # a server that sends it open
    ],
)
def test_what_is_not_a_good_copy_is_never_kept(server, fake, sent, caplog, make, reason):
    tick()
    fetch(fake, sent, make)
    row = row_of(server)
    assert (row.state, row.reason, copies(server)) == (S.FAILED, reason, []) and row.failing_since
    assert "SECRET" not in caplog.text
    soon = reason in ("no_answer", "busy")
    assert tick(HOUR + timedelta(minutes=1)) == (1 if soon else 0)


def test_no_connection_is_tried_again_within_the_day(server, fake, sent):
    tick()
    pk, request = sent[-1]
    fake.raises = transport.ConnectFailed("timeout")
    env_copy_jobs.fetch(pk, request)
    assert row_of(server).reason == "unreachable"
    assert tick(timedelta(minutes=30)) == 0 and tick(HOUR + timedelta(minutes=1)) == 1


def test_a_late_answer_of_an_earlier_try_changes_nothing(server, fake, sent):
    tick()
    pk, request = sent[-1]
    claim = env_copies.claim(pk, request)
    assert claim is not None and env_copies.claim(pk, request) is None  # once
    old = sealed_outcome(row_of(server))
    assert tick(2 * HOUR) == 1  # the worker died: the deadline passed, and the server is asked again
    env_copies.record(claim, old)
    assert copies(server) == [] and row_of(server).state == S.QUEUED
    env_copy_jobs.fetch(pk, request)  # the old task comes back too
    assert row_of(server).state == S.QUEUED and not fake.calls


def test_three_days_without_a_copy_is_a_warning_until_one_comes(server, fake, sent):
    tick()
    fetch(fake, sent, lambda row: refused(row, "no_recipient", 6))
    alerts = Alert.objects.filter(kind="env_backup.copy_missing")
    tick(2 * DAY)
    assert not alerts.exists()
    EnvCopyFetch.objects.update(failing_since=timezone.now() - 4 * DAY)
    tick()
    tick()
    alert = alerts.get()
    assert alert.resolved_at is None and "box-one" in alert.text and "--set-recipient" in alert.text
    fetch(fake, sent, lambda row: sealed_outcome(row))
    tick()
    alert.refresh_from_db()
    assert alert.resolved_at is not None and not row_of(server).alerted


def test_who_is_never_asked(server, settings, sent):
    settings.ENV_BACKUP_RECIPIENT = ""
    assert tick() == 0
    settings.ENV_BACKUP_RECIPIENT = public_key()
    Server.objects.filter(pk=server.pk).update(status="planned")  # guard: unscoped-ok: test
    assert tick() == 0
    Server.objects.filter(pk=server.pk).update(status="live")  # guard: unscoped-ok: test
    Client.objects.filter(pk=server.client_id).update(status="archived")  # guard: unscoped-ok: test
    assert tick() == 0 and not sent


def test_a_server_without_a_client_is_not_asked_and_stops_nothing(server, sent):
    make_server(label="box-spare", status="ready", address="192.0.2.77", client=None)
    assert tick() == 1 and [row.server_id for row in EnvCopyFetch.objects.all()] == [
        server.pk
    ]  # guard: unscoped-ok: test


def test_a_server_that_moves_is_never_stored_for_the_wrong_client(server, fake, sent):
    tick()
    claim = env_copies.claim(*sent[-1])
    outcome = sealed_outcome(row_of(server))
    other = make_client(slug="other", name="Other")
    Server.objects.filter(pk=server.pk).update(client=other)  # guard: unscoped-ok: test
    env_copies.record(claim, outcome)
    assert copies(server) == [] and row_of(server).state == S.FAILED
    assert tick() == 1  # asked at once for the client it has now
    assert row_of(server).client_id == other.pk and row_of(server).failing_since is None


def test_the_request_is_one_line_that_cannot_choose_the_key():
    key = public_key()
    request = str(uuid.uuid4())
    line = actions.server_env_seal_stdin(request, "client-a", key)
    fixed = " ".join(key.split()[:2]) + "\n"  # as "Prepare server" sends it: without the comment
    sent = json.loads(line)
    assert constant_time_equals(sent["recipient_sha256"], hashlib.sha256(fixed.encode()).hexdigest())
    assert list(sent) == ["schema", "request_id", "client", "recipient_sha256"] and line.count(b"\n") == 1
    assert (sent["schema"], sent["request_id"], sent["client"]) == ("edtech-env-seal/1", request, "client-a")
    assert b" " not in line  # the server reads the line with a fixed pattern
    assert len(actions.server_env_seal_stdin(request, "a" * 63, key)) <= actions.SERVER_ENV_SEAL_MAX
    for slug, bad in (("Client A", key), ("client-a", ""), ("client-a", "ssh-rsa AAAA")):
        with pytest.raises(actions.InvalidArgument):
            actions.server_env_seal_stdin(request, slug, bad)
    assert re.fullmatch(r"[a-z-]+ [a-z]+", actions.SERVER_ENV_SEAL)


def test_the_vault_says_that_nobody_uploaded_it(server, fake, sent, clock):
    tick()
    fetch(fake, sent, lambda row: sealed_outcome(row))
    boss = sign_in(clock, "boss@example.test", owner=True)
    body = boss.get(f"/api/clients/{server.client_id}/env-backups/").json()
    assert body["copies"][0]["uploaded_by"] is None
