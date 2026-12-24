"""The uat -> live transition (deployments.golive), and that nothing asked for in UAT runs on a live client."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core import mail
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from accounts import services as accounts
from audit.models import AuditEvent
from deployments import golive, prechecks, purge
from deployments.models import DemoPurge, DemoPurgeServer, Deployment, GoLive
from fleet.models import Client, Server
from monitoring.models import BackupRun
from remote import purge_jobs, transport
from tests.fleet.conftest import make_server
from tests.rbac.conftest import sign_in
from tests.remote.conftest import PIN, add_key

from .conftest import PERMS, confirm, dry, events, line, result, run
from .test_live import LIVE_PERMS, dried, go_live, start

GO_PERMS = {"clients.go_live": "all", "clients.view": "all", "servers.view": "all"}


@pytest.fixture
def notices(monkeypatch):
    sent = []
    monkeypatch.setattr(accounts, "notify_owners", lambda subject, body, **kwargs: sent.append((subject, body)))
    return sent


DIGEST = "d" * 64
BACKUP = {"id": "db-20261224T080000Z.dump", "stamp": "2026-12-24T08:00:00Z", "bytes": 1024, "sha256": "b" * 64}


class ClientSide:
    """The client server's side of ``purge-demo`` and ``set-stage live``: what each mode answers, changeable per test
    (``by_address``: for one server only), over each server's own stage as deploy.conf holds it (the platform's
    rules)."""

    def __init__(self):
        self.tasks, self.sent = [], []  # queued by the panel; received by the server
        self.answers = {"dry-run": {"status": "planned"}, "apply": {"status": "applied", "backup": BACKUP}, "stage": {}}
        self.by_address = {}  # (address, mode) -> answer
        self.stages, self.unmarked = {}, "uat"  # address -> "uat", "live" or "" (never marked)

    def run(self, **kwargs):
        command, address = kwargs["command"], kwargs["address"]
        mode = "stage" if command in ("set-stage live",) else command.removeprefix("purge-demo ")
        asked = json.loads(kwargs["stdin"])
        self.sent.append((mode, asked))
        answer = dict(self.by_address.get((address, mode), self.answers[mode]))
        stage = self.stages.setdefault(address, self.unmarked)
        if mode == "stage":
            return self.set_stage(address, stage, asked, answer)
        if "outcome" not in answer and stage != "uat":
            answer = {"status": "refused", "reason": "not_uat", "exit_code": 6}
        if "outcome" in answer:
            return answer["outcome"]
        code = answer.get("exit_code", 0)
        body = {
            "step": "purge_demo", "mode": mode, "status": "planned", "request_id": asked["request_id"],
            "plan_sha256": DIGEST, "counts": {"accounts.user": 12}, "kept": 0, "backup": None, "reason": None,
            "exit_code": code, **answer,
        }  # fmt: skip
        return transport.Outcome(code, ["starting", json.dumps(body)], False, 5)

    def set_stage(self, address, stage, asked, answer):
        if "outcome" not in answer and "status" not in answer:
            if stage in ("uat", "live"):
                self.stages[address] = "live"
                answer = {"status": "set" if stage == "uat" else "already"}
            else:
                answer = {"status": "refused", "reason": "not_uat", "exit_code": 6, "stage": "unset"}
        if "outcome" in answer:
            return answer["outcome"]
        code = answer.get("exit_code", 0)
        body = {"step": "set_stage", "request_id": asked["request_id"], "stage": "live", "reason": None,
                "exit_code": code, **answer}  # fmt: skip
        return transport.Outcome(code, [json.dumps(body)], False, 5)


@pytest.fixture(autouse=True)
def server(monkeypatch, fake):
    side = ClientSide()
    monkeypatch.setattr(purge, "_send", lambda name, pk: side.tasks.append((name, str(pk))))
    return side


@pytest.fixture
def purged(server, monkeypatch, django_capture_on_commit_callbacks):
    """Plays the two workers until nothing is queued: the ssh-worker's purge rows, then the default worker's finish."""

    def play():
        while server.tasks:
            name, pk = server.tasks.pop(0)
            with django_capture_on_commit_callbacks(execute=True), monkeypatch.context() as patched:
                if name == purge.SSH_RUN:
                    patched.setattr(transport, "run", server.run)
                    purge_jobs.run(pk)
                elif name == purge.SSH_LIVE:
                    patched.setattr(transport, "run", server.run)
                    purge_jobs.set_live(pk)
                else:
                    assert name == purge.FINISH
                    golive.finish(pk)

    return play


def proven(clock, world, fake, *, offsite=True) -> Deployment:
    """A customer client in UAT with a signed release deployed, checked by the server and verified."""
    go_live(world, recorded=False)  # the signed release
    Client.objects.filter(pk=world.client.pk).update(stage="uat", kind=Client.Kind.CUSTOMER)
    deployer = sign_in(clock, "deployer@example.test", PERMS)
    row = dried(deployer, clock, fake, world)
    assert confirm(deployer, clock, row).status_code == 200
    assert start(deployer, row).status_code == 202
    assert run(fake, row).state == "verifying"
    Deployment.objects.filter(pk=row.pk).update(state="verified")
    Server.objects.filter(pk=world.server.pk).update(installed_release=world.release)
    if offsite:
        now = timezone.now()
        BackupRun.objects.create(server=world.server, kind="offsite", stamp=now, ok=True, reported_at=now)
    return Deployment.objects.get(pk=row.pk)


def owner_actor(clock):
    return sign_in(clock, "boss@example.test", owner=True)


def promote(actor, clock, world, *, step_up=True, capture=None, **changes):
    if step_up:
        actor.step_up(clock, "clients.go_live")
    body = {
        "confirm": "client-a",
        "signed_off_on": str(timezone.localdate() - timedelta(days=1)),
        "signoff_note": "The teacher signed off by message.",
        **changes,
    }
    if capture is None:
        return actor.send("post", f"/api/clients/{world.client.pk}/go-live/", body)
    with capture(execute=True):
        return actor.send("post", f"/api/clients/{world.client.pk}/go-live/", body)


def client_of(world) -> Client:
    return Client.objects.get(pk=world.client.pk)


def assert_still_uat(world):
    client = client_of(world)
    assert (client.stage, client.went_live_at) == ("uat", None)
    assert not GoLive.objects.filter(client=client).exists()
    assert not [e for e in events("client.went_live") if e.outcome == "success"]


def test_a_client_goes_live_once_with_its_record_audit_and_notice(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    proof = proven(clock, world, fake)
    person = sign_in(clock, "golive@example.test", GO_PERMS)
    response = promote(person, clock, world, capture=django_capture_on_commit_callbacks)
    assert response.status_code == 202, response.content
    assert response.json()["record"] is None and response.json()["demo_purge"]["state"] == "running"
    assert_still_uat(world)  # asked is not live
    running = promote(person, clock, world)
    assert (running.status_code, running.json()["code"]) == (409, "golive_running")
    purged()
    assert [mode for mode, _ in server.sent] == ["dry-run", "apply", "stage"]
    assert server.sent[2][1] == {
        "schema": "edtech-set-stage/1", "request_id": server.sent[0][1]["request_id"], "client": "client-a",
    }  # fmt: skip
    assert list(server.stages.values()) == ["live"]
    [marked] = events("client.server_marked_live")
    assert marked.details["server_id"] == str(world.server.pk)
    assert server.sent[0][1] == {
        "schema": "edtech-purge-demo/1", "request_id": server.sent[1][1]["request_id"], "client": "client-a",
    }  # fmt: skip
    assert server.sent[1][1]["expect_sha256"] in (DIGEST,)
    shown = person.get(f"/api/clients/{world.client.pk}/go-live/").json()
    assert shown["record"]["offsite_backup"] == "ok" and shown["demo_purge"]["state"] == "done"
    assert shown["demo_purge"]["servers"][0]["backup_id"] == BACKUP["id"]
    [dry_event] = events("client.demo_purge_dry_run")
    [applied] = events("client.demo_purge_applied")
    assert dry_event.details["counts"] == ["accounts.user=12"]
    assert applied.details["backup_id"] == BACKUP["id"]
    client = client_of(world)
    assert client.stage == "live" and client.went_live_at is not None and not client.offsite_backup_waived
    record = GoLive.objects.get(client=client)
    assert record.proof == [{"server": str(world.server.pk), "deployment": str(proof.pk), "tag": "v1.1.0"}]
    [event] = [e for e in events("client.went_live") if e.outcome == "success"]  # the second ask was refused
    assert event.details["gate"] == "passed" and event.details["deployment_ids"] == [str(proof.pk)]
    assert event.details["reason_given"] is False and "signed off by message" not in str(event.details)
    assert len(notices) == 1 and "now live" in notices[0][0]
    again = promote(person, clock, world)
    assert (again.status_code, again.json()["code"]) == (409, "already_live")
    assert GoLive.objects.count() == 1


@pytest.mark.parametrize("fails", [False, True])
def test_the_go_live_notices_are_sent_in_arabic_once_committed(
    clock, world, fake, fake_zot, settings, django_capture_on_commit_callbacks, server, purged, fails
):
    settings.MAIL_DEFAULT_LANGUAGE = "ar"
    proven(clock, world, fake)
    if fails:
        server.answers["dry-run"] = {"status": "refused", "reason": "unknown_rows", "exit_code": 2}
    else:
        server.answers["apply"] = {"status": "applied", "backup": BACKUP, "kept": 3}
        server.answers["dry-run"] = {"status": "planned", "kept": 3}
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    mail.outbox.clear()
    purged()  # runs the on_commit callbacks: the real notify_owners, not the `notices` stand-in
    message = next(m for m in mail.outbox if "Live" in m.subject)
    assert message.subject.startswith("[لوحة خطوة] ")
    if fails:
        assert "ما بقاش Live" in message.subject and "مسح البيانات التجريبية فشل" in message.body
        assert "unknown_rows" not in message.body  # codes stay in the panel
    else:
        assert "بقى Live" in message.subject and "UAT" in message.body
        assert "واتسابت: \u200e3\u200e" in message.body


def test_off_site_backup_is_overridden_only_by_an_owner_with_a_reason(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, purged
):
    proven(clock, world, fake, offsite=False)
    person = sign_in(clock, "golive@example.test", GO_PERMS)
    refused = promote(person, clock, world)
    assert (refused.status_code, refused.json()["code"]) == (409, "offsite_backup_missing")
    refused = promote(person, clock, world, override_reason="not set up yet")
    assert (refused.status_code, refused.json()["code"]) == (403, "owner_required")
    assert_still_uat(world)
    boss = owner_actor(clock)
    reason = "storage is not bought yet"
    response = promote(boss, clock, world, override_reason=reason, capture=django_capture_on_commit_callbacks)
    assert response.status_code == 202, response.content
    purged()
    assert client_of(world).offsite_backup_waived is True
    assert boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["record"]["override_reason"] == reason
    event = next(e for e in events("client.went_live") if e.outcome == "success")
    assert (event.details["offsite_backup"], event.details["reason_given"]) == ("waived", True)
    assert not AuditEvent.objects.filter(details__icontains="storage is not bought").exists()
    assert "WARNING" in notices[0][1]
    detail = person.get(f"/api/clients/{world.client.pk}/").json()
    assert detail["offsite_backup_waived"] is True and detail["stage"] == "live"


@pytest.mark.parametrize(
    "change,expected",
    [
        ("unverified_by_server", "golive_server_unproven"),
        ("release_alerted", "golive_server_unproven"),
        ("degraded", "golive_server_unproven"),
        ("other_release_installed", "golive_server_unproven"),
        ("no_server", "golive_no_server"),
        ("unclear_deployment", "client_busy"),
        ("suspended", "golive_client_not_active"),
    ],
)
def test_the_gate_refuses(clock, world, fake, fake_zot, change, expected):
    proof = proven(clock, world, fake)
    rows = Deployment.objects.filter(pk=proof.pk)
    if change == "unverified_by_server":
        rows.update(server_verified=False)
    elif change == "release_alerted":
        type(world.release).objects.filter(pk=world.release.pk).update(integrity_alert=True)
    elif change == "degraded":
        rows.update(state="degraded")
    elif change == "other_release_installed":
        Server.objects.filter(pk=world.server.pk).update(installed_release=world.old)
    elif change == "no_server":
        Server.objects.filter(pk=world.server.pk).update(status="decommissioned")
    elif change == "unclear_deployment":
        rows.update(state="needs_human")
    else:
        Client.objects.filter(pk=world.client.pk).update(status="suspended")
    response = promote(owner_actor(clock), clock, world)
    assert (response.status_code, response.json()["code"]) == (409, expected)
    assert_still_uat(world)
    assert events("client.went_live")[-1].details == {"refusal": expected}


def test_the_person_the_slug_the_date_and_the_step_up(clock, world, fake, fake_zot):
    proven(clock, world, fake)
    boss = owner_actor(clock)
    assert promote(boss, clock, world, step_up=False).json()["code"] == "step_up_required"
    assert promote(boss, clock, world, confirm="client-b").json()["code"] == "confirmation_mismatch"
    future = str(timezone.localdate() + timedelta(days=1))
    assert promote(boss, clock, world, signed_off_on=future).status_code == 400
    assert promote(boss, clock, world, signoff_note="  ").status_code == 400
    deployer = sign_in(clock, "other@example.test", {**LIVE_PERMS, "clients.manage": "all"})
    assert promote(deployer, clock, world, step_up=False).status_code == 403
    assert_still_uat(world)
    checklist = boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["checklist"]
    assert all(item["ok"] for item in checklist), checklist


def test_no_api_write_makes_a_client_live(clock, world):
    boss = owner_actor(clock)
    for body in ({"stage": "live"}, {"went_live_at": timezone.now().isoformat()}, {"offsite_backup_waived": True}):
        response = boss.send("patch", f"/api/clients/{world.client.pk}/", {**body, "version": world.client.version})
        assert response.status_code == 400, response.content
    created = boss.send("post", "/api/clients/", {"name": "Client Z", "slug": "client-z", "stage": "live"})
    assert created.status_code == 400
    assert not Client.objects.filter(stage="live").exists()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE deployments_golive SET signoff_note = 'changed'",
        "DELETE FROM deployments_golive",
        "TRUNCATE deployments_golive",
    ],
)
def test_the_go_live_record_is_append_only_in_the_database(
    clock, world, fake, fake_zot, statement, django_capture_on_commit_callbacks, purged
):
    proven(clock, world, fake)
    response = promote(owner_actor(clock), clock, world, capture=django_capture_on_commit_callbacks)
    assert response.status_code == 202
    purged()
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # else TRUNCATE stops at the pending key checks
        cursor.execute(statement)
    assert GoLive.objects.get().signoff_note == "The teacher signed off by message."


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_transactional_test_can_still_flush_the_go_live_record(clock, world, fake, fake_zot, purged):
    """tests/conftest.py disables the triggers around the test database's flush only; this test's own flush (at its
    end) would fail on the TRUNCATE trigger otherwise."""
    proven(clock, world, fake)
    assert promote(owner_actor(clock), clock, world).status_code == 202
    purged()
    assert GoLive.objects.count() == 1


# --- the demo purge --------------------------------------------------------------------------------------------------


def lost():
    return transport.Outcome(None, [], True, 5)


@pytest.mark.parametrize(
    "mode,answer,reason",
    [
        ("dry-run", {"outcome": transport.Outcome(126, [], False, 5)}, "scripts_too_old"),
        ("dry-run", {"outcome": transport.Outcome(0, ["no line"], False, 5)}, "no_result_line"),
        ("dry-run", {"status": "refused", "reason": "unknown_rows", "exit_code": 2}, "unknown_rows"),
        ("dry-run", {"request_id": "another"}, "no_result_line"),
        ("dry-run", {"plan_sha256": "short"}, "no_result_line"),
        ("dry-run", {"counts": {"name@example.test": 1}}, "no_result_line"),
        ("apply", {"outcome": lost()}, "lost"),
        ("apply", {"status": "refused", "reason": "plan_changed", "exit_code": 2}, "plan_changed"),
        ("apply", {"status": "failed", "reason": "backup_failed", "exit_code": 1}, "backup_failed"),
        ("apply", {"status": "applied", "backup": None}, "no_backup_id"),
    ],
)
def test_anything_but_the_expected_answer_keeps_the_client_in_uat(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, mode, answer, reason
):
    proven(clock, world, fake)
    server.answers[mode] = answer
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert_still_uat(world)
    shown = boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_purge"]
    assert (shown["state"], shown["failure_code"]) == ("failed", reason)
    [event] = events("client.demo_purge_failed")
    assert (event.details["refusal"], event.details["reason"]) == ("demo_purge_failed", reason)
    assert "did not go live" in notices[-1][0]
    if mode == "dry-run":
        assert [sent for sent, _ in server.sent] == ["dry-run"]  # nothing is applied after a bad dry run
    server.answers = {"dry-run": {"status": "nothing"}, "apply": {}, "stage": {}}
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202  # ask again
    purged()
    assert client_of(world).stage == "live"
    assert [sent for sent, _ in server.sent][-2:] == ["dry-run", "stage"]  # nothing to remove: no apply


def test_a_gate_that_closes_during_the_purge_keeps_the_client_in_uat(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, purged
):
    proven(clock, world, fake)
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    Client.objects.filter(pk=world.client.pk).update(status="suspended")
    purged()
    assert_still_uat(world)
    assert DemoPurge.objects.get().failure_code in ("golive_client_not_active",)  # guard: unscoped-ok: test
    assert events("client.demo_purge_applied")  # what the server did is still on record


def test_no_other_job_runs_on_a_server_while_it_purges(
    clock, world, fake, fake_zot, django_capture_on_commit_callbacks
):
    proven(clock, world, fake)
    assert promote(owner_actor(clock), clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    assert prechecks.endpoints_busy(Server.objects.get(pk=world.server.pk))


def test_a_row_past_its_deadline_fails_and_the_client_stays_in_uat(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    proven(clock, world, fake)
    assert promote(owner_actor(clock), clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    server.tasks.clear()  # the ssh-worker never took it
    with django_capture_on_commit_callbacks(execute=True):
        assert purge.tick(timezone.now() + purge.QUEUE_LIMIT + timedelta(minutes=1)) == 1
    purged()
    assert_still_uat(world)
    assert DemoPurgeServer.objects.get().failure_code in ("timeout",)  # guard: unscoped-ok: test


# --- the server's stage after the purge, and the retry rule ----------------------------------------------------------


def stage_line(status="set", **extra):
    return {"status": status, **extra}


@pytest.mark.parametrize(
    "answer,reason",
    [
        ({"outcome": transport.Outcome(126, [], False, 5)}, "scripts_too_old"),
        ({"outcome": lost()}, "lost"),
        ({"outcome": transport.Outcome(0, ["no line"], False, 5)}, "no_result_line"),
        (stage_line(request_id="another"), "no_result_line"),
        (stage_line("refused", reason="write_failed", exit_code=4, stage="uat"), "write_failed"),
        (stage_line("set", stage="uat"), "unexpected_result"),
        (stage_line("done"), "no_result_line"),
    ],
)
def test_a_server_that_does_not_confirm_live_keeps_the_client_in_uat(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, answer, reason
):
    proven(clock, world, fake)
    server.answers["stage"] = answer
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert_still_uat(world)
    shown = boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_purge"]
    assert (shown["state"], shown["failure_code"]) == ("failed", reason)
    assert events("client.demo_purge_applied") and not events("client.server_marked_live")
    server.answers = {"dry-run": {"status": "nothing"}, "apply": {}, "stage": {}}
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert client_of(world).stage == "live"


def test_a_retry_after_the_answer_was_lost_on_a_server_already_live(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    """The server set itself Live and the panel never heard: the retry's purge is refused ``not_uat``, which counts as
    purged only because an earlier run purged this server; ``set-stage live`` then answers ``already``."""
    proven(clock, world, fake)
    server.answers["stage"] = {"outcome": lost()}
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert_still_uat(world)
    server.stages = dict.fromkeys(server.stages, "live")
    server.answers["stage"], before = {}, len(server.sent)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert [sent for sent, _ in server.sent[before:]] == ["dry-run", "stage"]  # nothing applied on a live server
    assert client_of(world).stage == "live"
    assert len(events("client.demo_purge_dry_run")) == 1 and len(events("client.server_marked_live")) == 1


def test_not_uat_on_a_server_never_purged_fails_the_run(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    proven(clock, world, fake)
    server.unmarked = ""  # prepared before the panel marked servers
    boss = owner_actor(clock)
    for _ in range(2):  # and it stays refused when asked again
        assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
        purged()
        assert_still_uat(world)
    assert [sent for sent, _ in server.sent] == ["dry-run", "dry-run"]
    assert DemoPurge.objects.filter(failure_code="not_uat").count() == 2  # guard: unscoped-ok: test


def test_an_unmarked_server_is_never_taken_for_a_live_one(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    """Purged once, then its marker lost: the retry rule passes the purge, and the server refuses to be set Live."""
    proven(clock, world, fake)
    server.answers["stage"] = {"outcome": lost()}
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    server.stages, server.answers["stage"] = dict.fromkeys(server.stages, ""), {}
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert_still_uat(world)
    latest = boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_purge"]
    assert latest["failure_code"] == "not_uat"


SECOND = "198.51.100.77"


def second_server(world, monkeypatch) -> Server:
    """Another server in service of the client, with the first one's proof (the gate itself is tested above)."""
    first = Server.objects.get(pk=world.server.pk)
    other = make_server(
        label="second", status="ready", address=SECOND, client=first.client, ssh_host_key_fingerprint=PIN,
        installed_release=world.release, installed_recorded_at=timezone.now(),
    )  # fmt: skip
    add_key(other)
    now = timezone.now()
    BackupRun.objects.create(server=other, kind="offsite", stamp=now, ok=True, reported_at=now)
    real = golive._proof
    monkeypatch.setattr(golive, "_proof", lambda client, server: real(client, first))
    return other


@pytest.mark.parametrize("step", ["dry-run", "stage"])
def test_no_server_is_set_live_before_every_server_is_purged_and_a_partial_run_is_retried(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch, step
):
    proven(clock, world, fake)
    second_server(world, monkeypatch)
    server.by_address[SECOND, step] = {"outcome": lost()}
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert_still_uat(world)
    order = [sent for sent, _ in server.sent]
    if step == "dry-run":
        assert "stage" not in order  # one server not purged: none is told to go Live
    else:
        assert order.index("stage") > max(i for i, sent in enumerate(order) if sent == "apply")
    assert not DemoPurgeServer.objects.filter(state__in=DemoPurgeServer.ACTIVE).exists()  # guard: unscoped-ok: test
    server.by_address.clear()
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert client_of(world).stage == "live"
    assert sorted(server.stages.values()) == ["live", "live"]


# --- a reconcile of a deployment that started while the client was UAT ----------------------------------------------


def lost_in_uat(clock, world, fake):
    go_live(world, recorded=False)
    Client.objects.filter(pk=world.client.pk).update(stage="uat")
    person = sign_in(clock, "ops@example.test", LIVE_PERMS)
    row = dried(person, clock, fake, world)
    assert confirm(person, clock, row).status_code == 200
    assert start(person, row).status_code == 202
    row = run(fake, row, lines=[], lost=True)
    assert (row.state, row.approval_rule) == ("unknown", "not_required")
    return person, row


def reconcile(actor, clock, row):
    actor.step_up(clock, "deploy.reconcile")
    return actor.send("post", f"/api/deployments/{row.pk}/reconcile/")


def recover_lines():
    return [line("preflight", release_signature="verified"), line("recover", "planned"), result("dry-run", 0)]


def test_a_live_client_gets_no_reconcile_of_a_uat_deployment(clock, world, fake, fake_zot):
    person, row = lost_in_uat(clock, world, fake)
    go_live(world)
    response = reconcile(person, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "reconcile_needs_live_deploy"), response.content
    assert Deployment.objects.count() == 1


def test_a_uat_reconcile_already_queued_does_not_run_once_the_client_is_live(clock, world, fake, fake_zot):
    person, row = lost_in_uat(clock, world, fake)
    response = reconcile(person, clock, row)
    assert response.status_code == 202, response.content
    again = dry(fake, Deployment.objects.get(pk=response.json()["id"]), recover_lines())
    assert again.state == "awaiting_confirmation", again.dry_run_result
    assert confirm(person, clock, again).status_code == 200
    assert start(person, again).status_code == 202
    go_live(world)
    calls = len(fake.calls)
    ended = run(fake, again)
    assert (ended.state, ended.refusal) == ("failed_nothing_changed", "reconcile_needs_live_deploy")
    assert len(fake.calls) == calls
