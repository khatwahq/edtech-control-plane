"""Changing a site's contact details and payment numbers (deployments.site_changes), against a small stand-in for the
platform's ``client-config`` on the server. SSH is faked; made-up names, numbers and addresses only."""

# ruff: noqa: F811, RUF001  (the imported fixtures are used by name; Arabic text as a person types it)
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from audit.models import AuditEvent
from deployments import prechecks, site_changes, site_settings
from deployments.models import EndpointsJob, SiteSettings, SiteSettingsJob
from fleet import services as fleet
from fleet.models import Client, Server
from notifications.models import Alert
from remote import site_settings_jobs, transport
from tests.rbac.conftest import sign_in
from tests.remote.conftest import add_key, ready_server

from .conftest import events
from .test_site_settings import CONTACT, PAYMENT, boss, one, url, world  # noqa: F401  (boss, world: fixtures)

J = SiteSettingsJob.State
NEW_WALLET = "01000000777"
ALERT = "server.site_settings_unsure"


class Box:
    """What the server does with ``show`` and ``set``. ``refuse``: the next set's answer (status, reason, exit code,
    field); ``cut``: the connection breaks during the set, ``after`` or ``before`` the values are written."""

    def __init__(self):
        self.contact, self.payment = dict(CONTACT), dict(PAYMENT)
        self.exams, self.unfinished, self.refuse, self.cut = 0, False, None, ""
        self.sets, self.commands = [], []

    def line(self, request, action, status, reason=None, exit_code=0, field=None, *, values=True, **extra):
        body = {
            "step": "client-config", "action": action, "request_id": request["request_id"], "status": status,
            "payment": self.payment if values else None, "contact": self.contact if values else None,
            "sha256": "b" * 64 if values else None, "field": field, "open_timed_exams": self.exams if values else None,
            "restarted": False, "reason": reason, "exit_code": exit_code, **extra,
        }  # fmt: skip
        return transport.Outcome(exit_code, [json.dumps(body)], False, 5)

    def run(self, **kwargs):
        action = kwargs["command"].removeprefix("client-config ")
        self.commands.append(action)
        request = json.loads(kwargs["stdin"])
        if action == "show":
            return self.line(request, "show", "ok", "unfinished_change" if self.unfinished else None)
        self.sets.append(request)
        assert request["expect_sha256"] == "b" * 64
        if self.refuse:
            status, reason, code, field = self.refuse
            return self.line(request, "set", status, reason, code, field, values=status == "rolled_back")
        if self.cut != "before":
            wanted = {name: value or None for name, value in request["payment"].items()}
            same = (self.contact, self.payment) == (request["contact"], wanted) and not self.unfinished
            self.contact, self.payment, self.unfinished = request["contact"], wanted, False
        if self.cut:
            return transport.Outcome(None, [], True, 5)
        return self.line(request, "set", "unchanged" if same else "updated")


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(site_settings, "send", lambda name, pk: calls.append((name, str(pk))))
    return calls


@pytest.fixture
def box(monkeypatch, fake):
    server = Box()
    monkeypatch.setattr(transport, "run", server.run)
    return server


@pytest.fixture(autouse=True)
def known(boss, world, box, queued):
    """The panel has read the server once."""
    boss.send("post", url(world.client, "refresh"), {})
    work(queued)
    box.commands.clear()


def work(queued):
    """The ssh-worker: everything that is queued, and what that queues."""
    for row in SiteSettingsJob.objects.filter(state="queued").order_by("created_at"):
        (site_settings_jobs.show if row.action == "show" else site_settings_jobs.change)(str(row.pk))
    if SiteSettingsJob.objects.filter(state="queued").exists():
        work(queued)
    fleet.chain_ssh_events()


def change(actor, clock, world, *, code=True, servers=None, version=None, **body):
    if code:
        actor.step_up(clock, "clients.site_settings")
    payment = body.get("payment", {})
    body.setdefault("confirm_payment", {name: payment[name] for name in ("instapay", "wallet") if name in payment})
    if version is None:
        version = actor.get(url(world.client)).json()["version"]
    servers = [str(world.server.pk)] if servers is None else servers
    return actor.send("post", url(world.client), {"version": version, "servers": servers, **body})


def last(server) -> SiteSettingsJob:
    return SiteSettingsJob.objects.filter(server=server, action="set").order_by("-created_at").first()


def owner_mails(part: str) -> list:
    return [message for message in mail.outbox if part in message.subject]


# --- it works --------------------------------------------------------------------------------------------------------


def test_a_changed_wallet_reaches_the_site_and_nothing_else_does(
    boss, clock, world, box, queued, django_capture_on_commit_callbacks
):  # fmt: skip
    with django_capture_on_commit_callbacks(execute=True):
        response = change(boss, clock, world, payment={"wallet": NEW_WALLET})
    assert response.status_code == 202, response.json()
    (row,) = response.json()["servers"]
    assert (row["job"]["action"], row["job"]["state"]) == ("set", "queued") == (
        row["last_change"]["action"], row["last_change"]["state"],
    )  # fmt: skip
    assert queued[-1] == ("remote.site_settings_jobs.change", str(last(world.server).pk))
    with django_capture_on_commit_callbacks(execute=True):
        work(queued)
    assert box.commands == ["show", "set"]
    (request,) = box.sets
    assert request["payment"] == {**PAYMENT, "wallet": NEW_WALLET} and request["contact"] == CONTACT
    row = one(boss, world.client)
    assert row["payment"]["wallet"] == NEW_WALLET and row["changed_by"] and row["changed_at"]
    assert (row["last_change"]["state"], row["last_change"]["result"]) == ("done", "updated")
    (message,) = owner_mails("Payment details changed")
    assert "wallet ends in 777" in message.body and NEW_WALLET not in message.body
    job = last(world.server)
    assert job.changes is None and job.seen is None and job.request is None  # the values are not kept twice
    assert job.fields == ["payment.wallet"]


def test_no_value_in_any_record(boss, clock, world, box, queued, caplog):
    change(boss, clock, world, payment={"wallet": NEW_WALLET}, contact={"phone": "+20 111 111 1111"})
    work(queued)
    (asked,) = events("client.site_settings_change_requested")
    assert asked.details["fields"] == ["contact.phone", "payment.wallet"]
    assert asked.details["endings"] == ["wallet:777"]
    assert events("server.site_settings_finished")[-1].details["state"] == "done"
    written = json.dumps([row.details for row in AuditEvent.objects.all()], default=str) + caplog.text
    written += "".join(message.body for message in mail.outbox)
    for value in (NEW_WALLET, PAYMENT["wallet"], PAYMENT["instapay"], "+20 111 111 1111"):
        assert value not in written


def test_a_contact_change_writes_no_mail(boss, clock, world, box, queued, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        change(boss, clock, world, contact={"phone": None, "email": "office@example.test"})
        work(queued)
    assert box.contact["phone"] is None and box.contact["email"] == "office@example.test"
    assert not owner_mails("Payment details")


def test_numbers_are_cleaned_before_they_are_compared_and_sent(boss, clock, world, box, queued):
    arabic = "\u200e٠١٠٠٠٠٠٠٧٧٧ "  # (as pasted from a chat, with a direction mark)
    response = change(boss, clock, world, payment={"wallet": arabic, "instructions": "واحد\r\nاتنين ٢"},
                      confirm_payment={"wallet": NEW_WALLET},
                      contact={"whatsapp": "\u202a+20 100 000 0000\u202c"})  # fmt: skip
    assert response.status_code == 202, response.json()
    work(queued)
    assert box.payment["wallet"] == NEW_WALLET and box.payment["instructions"] == "واحد\nاتنين ٢"
    assert box.contact["whatsapp"] == "+20 100 000 0000"


def test_an_empty_wallet_hides_it(boss, clock, world, box, queued):
    assert change(boss, clock, world, payment={"wallet": ""}, confirm_payment={}).status_code == 400
    assert change(boss, clock, world, payment={"wallet": ""}).status_code == 202
    work(queued)
    assert box.sets[0]["payment"]["wallet"] == "" and one(boss, world.client)["payment"]["wallet"] is None
    assert last(world.server).result == "updated"


def test_the_same_value_restarts_nothing(boss, clock, world, box, queued):
    box.exams = 4
    change(boss, clock, world, payment={"wallet": PAYMENT["wallet"]})
    work(queued)
    assert (last(world.server).state, last(world.server).result) == (J.DONE, "unchanged")
    assert box.sets == [] and one(boss, world.client)["changed_at"] is None


# --- refused at the door ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"contact": {"phone": "call me"}}, "contact.phone"),
        ({"contact": {"whatsapp": "01000000000"}}, "contact.whatsapp"),  # wa.me needs the country code
        ({"contact": {"email": "nobody"}}, "contact.email"),
        ({"contact": {"address": "<b>"}}, "contact.address"),
        ({"contact": {"address_en": "x" * 201}}, "contact.address_en"),
        ({"contact": {"facebook": "x"}}, "contact.facebook"),
        ({"contact": {"phone": 5}}, "contact.phone"),
        ({"payment": {"wallet": None}, "confirm_payment": {"wallet": ""}}, "payment.wallet"),
        ({"payment": {"wallet": "x" * 201}}, "payment.wallet"),
        ({"payment": {"wallet": "\uff10\uff11\uff10"}}, "payment.wallet"),  # full-width digits
        ({"payment": {"instructions": "x" * 1001}}, "payment.instructions"),
        ({"payment": {"wallet": "0100"}, "confirm_payment": {"wallet": "0101"}}, "confirm_payment.wallet"),
        ({"payment": {"instapay": "a@b"}, "confirm_payment": {}}, "confirm_payment.instapay"),
        ({"contact": {"phone": None}, "confirm_payment": {"wallet": "1"}}, "confirm_payment.wallet"),
        ({"contact": {"phone": None}, "servers": ["00000000-0000-4000-8000-000000000001"]}, "servers"),
        ({"contact": {"phone": None}, "servers": []}, "servers"),
        ({"contact": {"phone": None}, "surprise": 1}, "surprise"),
    ],
)
def test_a_bad_request_names_its_field_and_starts_nothing(boss, clock, world, box, body, field):
    response = change(boss, clock, world, **body)
    assert response.status_code == 400 and field in response.json()["fields"], response.json()
    assert last(world.server) is None


def test_nothing_changed_and_a_stale_form(boss, clock, world):
    assert change(boss, clock, world).json()["code"] == "nothing_changed"
    response = change(boss, clock, world, contact={"phone": None}, version=5)
    assert (response.status_code, response.json()["code"]) == (409, "stale_version")
    assert response.json()["version"] == boss.get(url(world.client)).json()["version"]


def test_it_needs_a_fresh_code(boss, clock, world):
    response = change(boss, clock, world, code=False, payment={"wallet": NEW_WALLET})
    assert response.status_code == 403 and response.json()["purpose"] == "clients.site_settings"
    assert last(world.server) is None


def test_each_block_needs_its_own_permission(clock, world, box, queued):
    contact = sign_in(clock, "contact@example.test", {"clients.view": "all", "clients.contact_edit": "all"})
    response = change(contact, clock, world, payment={"wallet": NEW_WALLET})
    assert (response.status_code, response.json()["block"]) == (403, "payment")
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    assert change(reader, clock, world, contact={"phone": None}).json()["block"] == "contact"
    assert last(world.server) is None
    assert change(contact, clock, world, contact={"phone": None}).status_code == 202


def test_one_busy_server_refuses_the_whole_request(boss, clock, world, box, queued):
    other = ready_server(label="box-two", client=world.client)
    add_key(other)
    boss.send("post", url(world.client, "refresh"), {})
    work(queued)
    both = [str(world.server.pk), str(other.pk)]
    job = EndpointsJob.objects.create(server=other, client=world.client, action="show", requested_by=boss.user)
    response = change(boss, clock, world, servers=both, contact={"phone": None})
    assert (response.status_code, response.json()["code"]) == (409, "deployment_in_progress")
    assert response.json()["server"] == str(other.pk) and last(world.server) is None
    EndpointsJob.objects.filter(pk=job.pk).update(state="done")
    assert change(boss, clock, world, servers=both, contact={"phone": None}).status_code == 202
    response = change(boss, clock, world, contact={"email": None})
    assert (response.status_code, response.json()["code"]) == (409, "settings_job_running")
    assert prechecks.endpoints_busy(world.server)  # and a deployment waits for it
    for server in (world.server, other):
        box.contact = dict(CONTACT)  # one stand-in plays both servers
        site_settings_jobs.change(str(last(server).pk))
        assert last(server).state == J.DONE
    assert not prechecks.endpoints_busy(world.server)


def test_a_server_that_was_never_read_or_is_too_old(boss, clock, world):
    other = ready_server(label="box-two", client=world.client)
    response = change(boss, clock, world, servers=[str(other.pk)], contact={"phone": None})
    assert (response.status_code, response.json()["code"]) == (409, "never_read")
    SiteSettings.objects.filter(server=world.server).update(last_read="not_offered")
    assert change(boss, clock, world, contact={"phone": None}).json()["code"] == "not_offered"
    Client.objects.filter(pk=world.client.pk).update(status="archived")
    assert change(boss, clock, world, contact={"phone": None}).json()["code"] == "client_archived"


# --- stopped by the job, the site untouched --------------------------------------------------------------------------


def test_a_value_changed_on_the_server_meanwhile_stops_it(boss, clock, world, box, queued):
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    box.payment["wallet"] = "01000000555"
    work(queued)
    assert (last(world.server).state, last(world.server).reason) == (J.FAILED, "changed_meanwhile")
    assert box.sets == [] and one(boss, world.client)["payment"]["wallet"] == "01000000555"


def test_another_value_changed_meanwhile_is_kept(boss, clock, world, box, queued):
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    box.contact["phone"] = "+20 122 222 2222"
    work(queued)
    assert last(world.server).state == J.DONE and box.contact["phone"] == "+20 122 222 2222"


@pytest.mark.parametrize("exams", [3, None])
def test_students_in_an_exam_stop_it_until_accepted(boss, clock, world, box, queued, exams):
    box.exams = exams
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    work(queued)
    assert last(world.server).reason == "open_timed_exams" and box.sets == []
    change(boss, clock, world, payment={"wallet": NEW_WALLET}, accept_open_exams=True)
    work(queued)
    assert last(world.server).state == J.DONE and box.payment["wallet"] == NEW_WALLET


def test_a_right_taken_away_before_the_job_runs_stops_it(boss, clock, world, box, queued):
    editor = sign_in(clock, "editor@example.test", {"clients.view": "all", "clients.contact_edit": "all"})
    assert change(editor, clock, world, contact={"phone": None}).status_code == 202
    type(editor.user).objects.filter(pk=editor.user.pk).update(is_active=False)
    work(queued)
    assert last(world.server).reason == "not_allowed" and box.commands == []


def test_a_server_that_moved_is_not_touched(boss, clock, world, box, queued):
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    Server.objects.filter(pk=world.server.pk).update(client=ready_server(label="box-two").client)
    work(queued)
    assert last(world.server).reason == "internal" and box.commands == []


# --- the server says no ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "reason", "field"),
    [
        (("refused", "bad_value", 2, "contact.phone"), "bad_value", "contact.phone"),
        (("refused", "arabic_digits", 2, "payment.wallet"), "bad_value", "payment.wallet"),
        (("refused", "changed_meanwhile", 6, None), "changed_meanwhile", ""),
        (("busy", "deploy_running", 3, None), "deploy_running", ""),
        (("failed", "unfinished_deploy", 4, None), "unfinished_deploy", ""),
        (("failed", "not_healthy_before", 4, None), "not_healthy_before", ""),
        (("failed", "release_too_old", 4, None), "not_offered", ""),
        (("failed", "config", 4, None), "config", ""),
        (("failed", "write_failed", 5, None), "write_failed", ""),
        (("refused", "something_new", 2, None), "internal", ""),
        (("rolled_back", "not_healthy", 20, None), "rolled_back", ""),
    ],
)
def test_a_refusal_keeps_its_reason_and_the_server_is_read_again(
    boss, clock, world, box, queued, said, reason, field
):  # fmt: skip
    box.refuse = said
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    work(queued)
    job = last(world.server)
    assert (job.state, job.reason, job.field) == (J.FAILED, reason, field)
    assert box.commands == ["show", "set", "show"]
    row = one(boss, world.client)
    assert row["payment"] == PAYMENT and row["changed_at"] is None and row["last_change"]["reason"] == reason
    assert not Alert.objects.filter(kind=ALERT).exists()
    assert reason in site_changes.REASONS


def test_going_back_failed_is_critical(boss, clock, world, box, queued):
    box.refuse = ("rollback_failed", "not_healthy", 21, None)
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    work(queued)
    alert = Alert.objects.get(kind=ALERT, resolved_at=None)
    assert alert.severity == "critical" and "may be down" in alert.text and NEW_WALLET not in alert.text
    box.refuse = None
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    work(queued)
    assert not Alert.objects.filter(kind=ALERT, resolved_at=None).exists()


# --- no clear answer -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cut", "state", "reason", "subject"),
    [
        ("after", J.DONE, "", "Payment details changed"),
        ("before", J.FAILED, "not_applied", "Payment details NOT changed"),
    ],
)
def test_a_broken_connection_is_settled_by_a_read(
    boss, clock, world, box, queued, django_capture_on_commit_callbacks, cut, state, reason, subject
):  # fmt: skip
    box.cut = cut
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    with django_capture_on_commit_callbacks(execute=True):
        site_settings_jobs.change(str(last(world.server).pk))
        fleet.chain_ssh_events()
    row = one(boss, world.client)
    assert (row["last_change"]["state"], row["last_change"]["reason"]) == ("unclear", "no_answer")
    assert owner_mails("NOT CONFIRMED") and Alert.objects.filter(kind=ALERT, severity="warning").exists()
    with django_capture_on_commit_callbacks(execute=True):
        work(queued)
        if cut == "before":  # the old values right after a broken connection say nothing: see the next test
            assert last(world.server).state == J.UNCLEAR and not owner_mails("NOT changed")
            half_an_hour_later(world.server)
            site_changes.tick()
            work(queued)
            fleet.chain_ssh_events()
    job = last(world.server)
    assert (job.state, job.reason) == (state, reason) and job.request is None
    assert owner_mails(subject) and not Alert.objects.filter(kind=ALERT, resolved_at=None).exists()


def half_an_hour_later(server) -> None:
    """As if the last change and every read since were half an hour older."""
    ago = timezone.now() - timedelta(minutes=31)
    SiteSettingsJob.objects.filter(pk=last(server).pk).update(finished_at=ago)
    SiteSettingsJob.objects.filter(server=server, action="show").update(created_at=ago)


def test_a_change_that_is_still_at_work_is_never_called_not_changed(
    boss, clock, world, box, queued, django_capture_on_commit_callbacks
):
    """The connection breaks at once, the reads still show the old number, and only then does the server write."""
    box.cut = "before"
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    with django_capture_on_commit_callbacks(execute=True):
        site_settings_jobs.change(str(last(world.server).pk))
        work(queued)
        boss.send("post", url(world.client, "refresh"), {})  # somebody looks too
        work(queued)
        fleet.chain_ssh_events()
    assert last(world.server).state == J.UNCLEAR and not owner_mails("NOT changed")
    assert Alert.objects.filter(kind=ALERT, resolved_at=None).exists()
    response = change(boss, clock, world, payment={"wallet": "01000000555"})  # and none goes beside it
    assert (response.status_code, response.json()["code"]) == (409, "settings_job_running")

    box.payment["wallet"] = NEW_WALLET
    boss.send("post", url(world.client, "refresh"), {})
    with django_capture_on_commit_callbacks(execute=True):
        work(queued)
        fleet.chain_ssh_events()
    assert last(world.server).state == J.DONE and owner_mails("Payment details changed")
    assert not Alert.objects.filter(kind=ALERT, resolved_at=None).exists()


def test_new_values_that_may_not_be_in_force_stay_unclear_until_finished(boss, clock, world, box, queued):
    box.cut = "after"
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    site_settings_jobs.change(str(last(world.server).pk))
    box.cut, box.unfinished = "", True
    work(queued)
    assert last(world.server).state == J.UNCLEAR
    row = one(boss, world.client)
    assert row["unfinished_change"] is True and row["payment"]["wallet"] == NEW_WALLET

    first = last(world.server)
    assert change(boss, clock, world).status_code == 409  # read in the same minute: it may have been at work still
    SiteSettingsJob.objects.filter(pk=first.pk).update(finished_at=timezone.now() - timedelta(minutes=2))
    assert change(boss, clock, world).status_code == 202  # "Finish the change"
    work(queued)
    assert (last(world.server).state, last(world.server).result) == (J.DONE, "finished")
    row = one(boss, world.client)
    assert row["unfinished_change"] is False and row["changed_by"]
    first.refresh_from_db()
    assert first.request is None
    assert not Alert.objects.filter(kind=ALERT, resolved_at=None).exists()
    assert change(boss, clock, world, payment={"wallet": "01000000555"}).status_code == 202  # the next one is free
    work(queued)
    assert last(world.server).state == J.DONE and box.payment["wallet"] == "01000000555"


def test_an_answer_with_other_values_is_not_taken_for_done(boss, clock, world, box, queued, monkeypatch):
    def run(**kwargs):
        outcome = box.run(**kwargs)
        if kwargs["command"].endswith("set"):
            body = json.loads(outcome.lines[-1])
            body["payment"] = {**body["payment"], "wallet": "01000000123"}
            return transport.Outcome(0, [json.dumps(body)], False, 5)
        return outcome

    monkeypatch.setattr(transport, "run", run)
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    site_settings_jobs.change(str(last(world.server).pk))
    assert last(world.server).state == J.UNCLEAR
    work(queued)
    assert last(world.server).state == J.DONE  # the read says the new value is there


def test_silence_is_ended_by_the_clock_and_the_server_is_asked_again(boss, clock, world, box, queued):
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    job = last(world.server)
    assert site_changes.claim(job.pk) and site_changes.claim(job.pk) is None
    later = timezone.now() + timedelta(minutes=26)
    assert site_changes.tick() == 0 and site_changes.tick(later) == 1
    assert (last(world.server).state, last(world.server).reason) == (J.FAILED, "unreachable")  # it was never sent

    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    SiteSettingsJob.objects.filter(pk=last(world.server).pk).update(
        state="running", sent=True, request={"contact": CONTACT, "payment": {**PAYMENT, "wallet": NEW_WALLET}},
        deadline=timezone.now(),
    )  # fmt: skip
    assert site_changes.tick() == 1 and last(world.server).state == J.UNCLEAR
    reads = SiteSettingsJob.objects.filter(action="show")
    SiteSettingsJob.objects.filter(action="show", state="queued").update(state="failed")
    before = reads.count()
    site_changes.tick()
    assert reads.count() == before  # asked less than ten minutes ago
    site_changes.tick(timezone.now() + timedelta(minutes=11))
    assert reads.count() == before + 1


# --- a cut-off change ------------------------------------------------------------------------------------------------


@pytest.fixture
def cut_off(boss, world, box, queued):
    box.unfinished, box.payment["wallet"] = True, "01000000666"  # a wrong number, in the file and maybe not on the site
    boss.send("post", url(world.client, "refresh"), {})
    work(queued)


def test_a_cut_off_change_can_be_corrected_without_going_live(boss, clock, world, box, queued, cut_off):
    assert change(boss, clock, world, payment={"wallet": NEW_WALLET}).status_code == 202
    work(queued)
    assert [request["payment"]["wallet"] for request in box.sets] == [NEW_WALLET]
    assert last(world.server).result == "updated" and one(boss, world.client)["unfinished_change"] is False


def test_finishing_stops_when_any_value_moved(boss, clock, world, box, queued, cut_off):
    change(boss, clock, world)
    box.contact["address_en"] = "2 Other St"
    work(queued)
    assert last(world.server).reason == "changed_meanwhile" and box.sets == []


def test_a_cut_off_change_needs_both_permissions_and_its_own_request(
    boss, clock, world, box, queued, cut_off
):  # fmt: skip
    payer = sign_in(clock, "payer@example.test", {"clients.view": "all", "clients.payment_edit": "all"})
    response = change(payer, clock, world, payment={"wallet": NEW_WALLET})
    assert (response.status_code, response.json()["block"]) == (403, "contact")
    other = ready_server(label="box-two", client=world.client)
    add_key(other)
    box.unfinished = False
    boss.send("post", url(world.client, "refresh"), {})
    work(queued)
    SiteSettings.objects.filter(server=world.server).update(unfinished=True)
    response = change(boss, clock, world, servers=[str(world.server.pk), str(other.pk)], contact={"phone": None})
    assert (response.status_code, response.json()["code"]) == (409, "unfinished_change")
    assert response.json()["server"] == str(world.server.pk)


def test_a_cut_off_change_that_the_panel_did_not_know_stops_a_normal_one(boss, clock, world, box, queued):
    change(boss, clock, world, contact={"phone": None})
    box.unfinished = True
    work(queued)
    assert last(world.server).reason == "unfinished_change" and box.sets == []
    assert one(boss, world.client)["unfinished_change"] is True


# --- what QA found ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mark", ["\n", "\r\n", "\t", "\u2028", "\x85"])
def test_two_numbers_on_two_lines_never_become_one(boss, clock, world, queued, mark):
    both = f"01000000000{mark}01111111111"
    response = change(boss, clock, world, payment={"wallet": both})
    assert response.status_code == 400 and "payment.wallet" in str(response.json())
    response = change(boss, clock, world, contact={"address": f"1 Test St{mark}Floor 2"})
    assert response.status_code == 400 and last(world.server) is None
    assert site_changes.clean("wallet", f" 01000000000{mark}") == "01000000000"  # at the end it is only a copy's rest
    words = "a b" if mark == "\t" else "a\nb"
    assert site_changes.clean("instructions", f"a{mark}b") == words


def test_spaces_around_a_value_written_by_hand_are_not_a_difference(boss, clock, world, box, queued, monkeypatch):
    box.contact["address_en"] = " 1 Test St "
    boss.send("post", url(world.client, "refresh"), {})
    work(queued)

    def run(**kwargs):  # the server takes them off when it writes
        outcome = box.run(**kwargs)
        if kwargs["command"].endswith("set"):
            body = json.loads(outcome.lines[-1])
            body["contact"]["address_en"] = "1 Test St"
            return transport.Outcome(0, [json.dumps(body)], False, 5)
        return outcome

    monkeypatch.setattr(transport, "run", run)
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    site_settings_jobs.change(str(last(world.server).pk))
    assert last(world.server).state == J.DONE


def test_a_site_that_may_be_down_after_a_payment_change_is_mailed(
    boss, clock, world, box, queued, django_capture_on_commit_callbacks
):
    box.refuse = ("rollback_failed", "not_healthy", 21, None)
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    with django_capture_on_commit_callbacks(execute=True):
        site_settings_jobs.change(str(last(world.server).pk))
        fleet.chain_ssh_events()
    assert owner_mails("may be down after a change of payment details")


def test_a_server_that_moves_while_it_is_read_is_not_changed(boss, clock, world, box, queued):
    change(boss, clock, world, payment={"wallet": NEW_WALLET})
    job = last(world.server)
    assert site_changes.claim(job.pk)
    other = Client.objects.create(slug="other-one", name="Other")
    Server.objects.filter(pk=world.server.pk).update(client=other)
    assert site_changes.prepare(job.pk, None) is False
    job.refresh_from_db()
    assert (job.state, job.sent) == (J.FAILED, False)
