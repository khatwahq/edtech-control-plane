"""The contact details and payment numbers of a client's site, read from its servers (deployments.site_settings). SSH
is faked (tests/remote's autouse ``fake``): no test opens a connection. Made-up names, numbers and addresses only."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from deployments import site_settings
from deployments.models import SiteSettings, SiteSettingsJob
from fleet import services as fleet
from fleet.models import Client, Server
from notifications.models import Alert
from remote import actions, site_settings_jobs, transport
from remote import services as remote
from tests.rbac.conftest import sign_in
from tests.remote.conftest import ADDRESS, PIN, add_key, ready_server

from .conftest import events

J = SiteSettingsJob.State
CONTACT = {
    "phone": "+20 100 000 0000",
    "whatsapp": "201000000000",
    "email": "",
    "address": None,
    "address_en": "1 Test St",
}
PAYMENT = {"instapay": "sample@instapay", "wallet": "01000000009", "instructions": "ادفع\nوابعت الصورة"}  # noqa: RUF001
SECRET_ISH = ("sample@instapay", "01000000009", "+20 100 000 0000", "201000000000")


def answer(job, **extra) -> str:
    body = {
        "step": "client-config", "action": "show", "request_id": str(job.pk), "status": "ok", "payment": PAYMENT,
        "contact": CONTACT, "sha256": "a" * 64, "field": None, "open_timed_exams": 0, "restarted": False,
        "reason": None, "exit_code": 0,
    }  # fmt: skip
    return json.dumps({**body, **extra})


def refusal(job, reason, exit_code, status="failed") -> str:
    return answer(job, status=status, reason=reason, exit_code=exit_code, payment=None, contact=None, sha256=None,
                  open_timed_exams=None)  # fmt: skip


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(site_settings, "_send", lambda name, pk: calls.append((name, str(pk))))
    return calls


@pytest.fixture
def world(db, request):
    request.getfixturevalue("ssh_kek")
    server = ready_server(label="box-one")
    add_key(server)
    return SimpleNamespace(server=server, client=server.client)


@pytest.fixture
def boss(db, clock):
    return sign_in(clock, "boss@example.test", owner=True)


def url(client, *rest) -> str:
    return "/".join([f"/api/clients/{client.pk}/site-settings", *rest]) + "/"


def refresh(actor, client):
    return actor.send("post", url(client, "refresh"), {})


def latest(server) -> SiteSettingsJob:
    return SiteSettingsJob.objects.filter(server=server).order_by("-created_at").first()  # guard: unscoped-ok: test


def read(fake, server, line=None, *, exit_status=0, lost=False) -> SiteSettingsJob:
    job = latest(server)
    fake.outcome = transport.Outcome(
        None if lost else exit_status, ["client-config: a word", answer(job) if line is None else line(job)], lost, 5
    )
    site_settings_jobs.show(str(job.pk))
    return latest(server)


def one(actor, client) -> dict:
    (row,) = actor.get(url(client)).json()["servers"]
    return row


def test_a_read_shows_what_the_site_has(boss, world, fake, queued, django_capture_on_commit_callbacks):
    row = one(boss, world.client)
    assert (row["state"], row["contact"], row["payment"], row["unfinished_change"]) == ("never_read", None, None, None)
    with django_capture_on_commit_callbacks(execute=True):
        response = refresh(boss, world.client)
    assert response.status_code == 202
    (sent,) = response.json()["servers"]
    assert (sent["job"]["action"], sent["job"]["state"]) == ("show", "queued")
    job = latest(world.server)
    assert queued == [("remote.site_settings_jobs.show", str(job.pk))]

    assert read(fake, world.server).state == J.DONE
    (call,) = fake.calls
    assert call["command"] == "client-config show" and call["username"] == "edtech-ops"
    assert call["pinned"] == PIN and call["address"] == ADDRESS
    assert json.loads(call["stdin"]) == {
        "schema": "edtech-client-config/1", "request_id": str(job.pk), "client": world.client.slug,
    }  # fmt: skip
    data = boss.get(url(world.client)).json()
    assert data["can_edit"] == {"contact": True, "payment": True}
    (row,) = data["servers"]
    assert row["server"] == str(world.server.pk) and row["name"] == "box-one" and row["stage"] == "uat"
    assert row["state"] == "known" and row["contact"] == CONTACT and row["payment"] == PAYMENT
    assert row["unfinished_change"] is False and row["open_timed_exams"] == 0 and row["read_at"]
    assert row["job"]["state"] == "done" and row["job"]["reason"] is None and row["last_change"] is None


def test_the_values_stand_in_no_event_alert_or_log(boss, world, fake, caplog):
    refresh(boss, world.client)
    read(fake, world.server)
    fleet.chain_ssh_events()
    (event,) = events("client.site_settings_read")
    assert event.details["server_ids"] == [str(world.server.pk)]
    assert events("remote.command_run")[-1].details["command"] == "client_config_show"
    written = json.dumps([row.details for row in AuditEvent.objects.all()], default=str) + caplog.text
    assert not [value for value in SECRET_ISH if value in written]
    assert not Alert.objects.exists()


def test_who_may_look_and_who_may_read_again(clock, world, fake, boss):
    refresh(boss, world.client)
    read(fake, world.server)
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    data = reader.get(url(world.client)).json()
    assert data["can_edit"] == {"contact": False, "payment": False}
    assert data["servers"][0]["contact"] == CONTACT and data["servers"][0]["payment"] is None
    assert refresh(reader, world.client).status_code == 403
    contact = sign_in(clock, "contact@example.test", {"clients.view": "all", "clients.contact_edit": "all"})
    data = contact.get(url(world.client)).json()
    assert data["can_edit"] == {"contact": True, "payment": False} and data["servers"][0]["payment"] is None
    assert refresh(contact, world.client).status_code == 202
    for stranger in (
        sign_in(clock, "nobody@example.test", {"servers.view": "all"}),
        sign_in(clock, "editor@example.test", {"clients.payment_edit": "all"}),  # no right to see the client
    ):
        assert stranger.get(url(world.client)).status_code == 403
        assert refresh(stranger, world.client).status_code == 403


def test_a_second_refresh_waits_for_the_first(boss, world):
    assert refresh(boss, world.client).status_code == 202
    assert refresh(boss, world.client).status_code == 202
    assert SiteSettingsJob.objects.count() == 1 and len(events("client.site_settings_read")) == 1


def test_an_archived_client_is_not_read(boss, world):
    Client.objects.filter(pk=world.client.pk).update(status="archived")
    response = refresh(boss, world.client)
    assert response.status_code == 409 and response.json()["code"] == "client_archived"
    assert not SiteSettingsJob.objects.exists()


@pytest.mark.parametrize(
    ("line", "exit_status", "state", "reason"),
    [
        (lambda job: "", 126, "not_offered", "not_offered"),  # the dispatcher does not know the command
        (lambda job: refusal(job, "release_too_old", 4), 4, "not_offered", "not_offered"),
        (lambda job: refusal(job, "config", 4), 4, "unreachable", "config"),
        (lambda job: refusal(job, "wrong_client", 2, "refused"), 2, "unreachable", "config"),
        (lambda job: refusal(job, "deploy_running", 3, "busy"), 3, "unreachable", "deploy_running"),
        (lambda job: refusal(job, "bad_input", 2, "refused"), 2, "unreachable", "internal"),
        (lambda job: answer(job, request_id="00000000-0000-4000-8000-000000000001"), 0, "unreachable", "no_answer"),
        (lambda job: answer(job, action="set"), 0, "unreachable", "no_answer"),
        (lambda job: answer(job), 4, "unreachable", "no_answer"),  # the line and the exit status disagree
        (lambda job: answer(job)[:-5], 0, "unreachable", "no_answer"),
        (lambda job: answer(job, contact={"phone": "1"}), 0, "unreachable", "no_answer"),
        (lambda job: answer(job, payment={**PAYMENT, "wallet": 5}), 0, "unreachable", "no_answer"),
        (lambda job: answer(job, payment={**PAYMENT, "wallet": "\x00"}), 0, "unreachable", "no_answer"),
        (lambda job: answer(job, payment={**PAYMENT, "wallet": "\ud800"}), 0, "unreachable", "no_answer"),
        (lambda job: answer(job, payment=None), 0, "unreachable", "no_answer"),
        (lambda job: answer(job, sha256="x"), 0, "unreachable", "no_answer"),
        (lambda job: answer(job, open_timed_exams=True), 0, "unreachable", "no_answer"),
        (lambda job: answer(job, reason="something_new"), 0, "unreachable", "internal"),
        (lambda job: refusal(job, None, 0, "ok"), 0, "unreachable", "internal"),
        (lambda job: "[]", 0, "unreachable", "no_answer"),
    ],
)
def test_a_read_that_fails_says_why_and_keeps_the_old_values(boss, world, fake, line, exit_status, state, reason):
    refresh(boss, world.client)
    first = read(fake, world.server, line, exit_status=exit_status)
    assert (first.state, first.reason) == (J.FAILED, reason)
    row = one(boss, world.client)
    assert (row["state"], row["contact"], row["read_at"], row["unfinished_change"]) == (state, None, None, None)

    refresh(boss, world.client)
    read(fake, world.server)
    before = one(boss, world.client)
    version = boss.get(url(world.client)).json()["version"]
    refresh(boss, world.client)
    read(fake, world.server, line, exit_status=exit_status)
    row = one(boss, world.client)
    assert row["state"] == state and row["job"]["reason"] == reason
    assert (row["contact"], row["payment"], row["read_at"]) == (CONTACT, PAYMENT, before["read_at"])
    assert row["unfinished_change"] is None and row["open_timed_exams"] is None
    assert boss.get(url(world.client)).json()["version"] == version  # the same values: an open form stays good


def test_a_lost_connection_and_a_refused_one(boss, world, fake):
    refresh(boss, world.client)
    assert read(fake, world.server, lost=True).reason == "no_answer"
    refresh(boss, world.client)
    fake.raises = transport.ConnectFailed("unreachable")
    assert read(fake, world.server).reason == "unreachable"
    refresh(boss, world.client)
    fake.raises = RuntimeError("broken")
    assert read(fake, world.server).reason == "internal"
    fake.raises = None
    Server.objects.filter(pk=world.server.pk).update(ssh_host_key_fingerprint="")
    refresh(boss, world.client)
    calls = len(fake.calls)
    assert read(fake, world.server).reason == "unreachable"
    assert len(fake.calls) == calls  # no pinned host key: nothing was tried


def test_a_cut_off_change_is_told(boss, world, fake):
    refresh(boss, world.client)
    read(fake, world.server)
    version = boss.get(url(world.client)).json()["version"]
    refresh(boss, world.client)
    read(fake, world.server, lambda job: answer(job, reason="unfinished_change", open_timed_exams=None))
    row = one(boss, world.client)
    assert row["state"] == "known" and row["unfinished_change"] is True and row["open_timed_exams"] is None
    assert boss.get(url(world.client)).json()["version"] != version


def test_the_version_moves_with_a_value_and_with_the_servers_only(boss, world, fake):
    def version():
        return boss.get(url(world.client)).json()["version"]

    refresh(boss, world.client)
    read(fake, world.server)
    first = version()
    assert 0 <= first < 2**53  # a JavaScript number
    refresh(boss, world.client)
    read(fake, world.server, lambda job: answer(job, open_timed_exams=3))
    assert version() == first
    refresh(boss, world.client)
    read(fake, world.server, lambda job: answer(job, payment={**PAYMENT, "wallet": "01000000008"}))
    second = version()
    assert second != first
    ready_server(label="box-two", client=world.client)
    assert version() not in (first, second)


def test_every_server_has_its_own_line_and_a_planned_one_has_none(boss, world, fake):
    other = ready_server(label="box-two", client=world.client)
    add_key(other)
    ready_server(label="box-planned", client=world.client, status="planned")
    refresh(boss, world.client)
    read(fake, world.server)
    one_row, two_row = boss.get(url(world.client)).json()["servers"]
    assert (one_row["name"], one_row["state"]) == ("box-one", "known")
    assert (two_row["name"], two_row["state"], two_row["job"]["state"]) == ("box-two", "never_read", "queued")


def test_a_server_that_moved_shows_nothing_of_the_client_before(boss, world, fake):
    refresh(boss, world.client)
    read(fake, world.server)
    other = ready_server(label="box-two").client
    job_before = latest(world.server)
    Server.objects.filter(pk=world.server.pk).update(client=other)
    assert boss.get(url(world.client)).json()["servers"] == []
    rows = {row["name"]: row for row in boss.get(url(other)).json()["servers"]}
    assert rows["box-one"]["state"] == "never_read" and rows["box-one"]["contact"] is None
    assert rows["box-one"]["job"] is None
    refresh(boss, other)
    assert latest(world.server).pk != job_before.pk
    assert read(fake, world.server).state == J.DONE
    assert SiteSettings.objects.get(server=world.server).client_id == other.pk


def test_a_read_queued_before_the_move_is_not_sent(boss, world, fake):
    refresh(boss, world.client)
    Server.objects.filter(pk=world.server.pk).update(client=ready_server(label="box-two").client)
    assert read(fake, world.server).reason == "internal"
    assert fake.calls == [] and not SiteSettings.objects.exists()


def test_a_job_runs_once_and_ends_at_its_deadline(boss, world, fake):
    refresh(boss, world.client)
    job = latest(world.server)
    assert site_settings.claim(job.pk) is not None and site_settings.claim(job.pk) is None
    assert site_settings.tick() == 0
    assert site_settings.tick(timezone.now() + timedelta(minutes=6)) == 1
    assert (latest(world.server).state, latest(world.server).reason) == (J.FAILED, "no_answer")
    site_settings.record(job.pk, transport.Outcome(0, [answer(job)], False, 5))  # too late: it changes nothing
    assert one(boss, world.client)["state"] == "unreachable"


def test_the_ssh_worker_refuses_a_job_of_another_server(boss, world, fake):
    refresh(boss, world.client)
    other = ready_server(label="box-two")
    with pytest.raises(remote.RemoteRefused) as refused:
        remote.client_config_show(other.pk, latest(world.server).pk)
    assert str(refused.value) == "job_not_found" and fake.calls == []


def test_a_long_arabic_answer_arrives_whole(boss, world, fake):
    """The answer is one ASCII line, six characters for each Arabic letter: more than the transport keeps of a line
    unless it is asked for more."""
    long = {**PAYMENT, "instructions": "ح" * 1000}
    contact = {**CONTACT, "address": "ش" * 1000}
    refresh(boss, world.client)
    line = answer(latest(world.server), payment=long, contact=contact)
    assert line.isascii() and len(line) > transport.MAX_LINE
    assert transport._lines(line.encode()) != [line]
    assert transport._lines(line.encode(), actions.CLIENT_CONFIG_LINE_MAX) == [line]
    read(fake, world.server, lambda job: line)
    assert fake.calls[-1]["max_line"] == actions.CLIENT_CONFIG_LINE_MAX
    assert one(boss, world.client)["payment"] == long
