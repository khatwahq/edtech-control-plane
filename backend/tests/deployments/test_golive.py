"""The uat -> live transition (deployments.golive), and that nothing asked for in UAT runs on a live client."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from accounts import services as accounts
from audit.models import AuditEvent
from deployments import golive, prechecks, purge
from deployments.models import DemoPurge, DemoPurgeServer, DeployJob, Deployment, GoLive, StageCheck
from fleet.models import Client, Server
from monitoring.models import BackupRun
from notifications.models import Alert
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
    """The client server's side of ``purge-demo`` and ``set-stage live|check``: what each mode answers, changeable per
    test (``by_address``: for one server only), over each server's own stage as deploy.conf holds it (the platform's
    rules)."""

    def __init__(self):
        self.tasks, self.sent = [], []  # queued by the panel; received by the server
        self.answers = {
            "dry-run": {"status": "planned"},
            "apply": {"status": "applied", "backup": BACKUP},
            "stage": {},
            "check": {},
        }
        self.checked = []  # (address, request id) of each read-only check, apart from ``sent``
        self.applied = set()  # the request ids of the applies: a dry run after one is the question "what is left"
        self.by_address = {}  # (address, mode) -> answer
        self.order = lambda task: 0  # the rows of a phase are queued by server id, which is random
        self.stages, self.unmarked = {}, "uat"  # address -> "uat", "live" or "" (never marked)

    def run(self, **kwargs):
        command, address = kwargs["command"], kwargs["address"]
        asked = json.loads(kwargs["stdin"])
        if command == "set-stage check":
            return self.check(address, asked)
        mode = "stage" if command == "set-stage live" else command.removeprefix("purge-demo ")
        if mode == "dry-run" and asked["request_id"] in self.applied:
            mode = "left"
        elif mode == "apply":
            self.applied.add(asked["request_id"])
        self.sent.append((mode, asked))
        nothing = {"status": "nothing", "counts": {}}
        answer = dict(self.by_address.get((address, mode), self.answers.get(mode, nothing)))
        stage = self.stages.setdefault(address, self.unmarked)
        if mode == "stage":
            return self.set_stage(address, stage, asked, answer)
        if "outcome" not in answer and stage != "uat":
            answer = {"status": "refused", "reason": "not_uat", "exit_code": 6}
        if "outcome" in answer:
            return answer["outcome"]
        code, mode = answer.get("exit_code", 0), "dry-run" if mode == "left" else mode
        body = {
            "step": "purge_demo", "mode": mode, "status": "planned", "request_id": asked["request_id"],
            "plan_sha256": DIGEST, "counts": {"accounts.user": 12}, "kept": 0, "backup": None, "reason": None,
            "exit_code": code, **answer,
        }  # fmt: skip
        return transport.Outcome(code, ["starting", json.dumps(body)], False, 5)

    def check(self, address, asked):
        self.checked.append((address, asked["request_id"]))
        answer = dict(self.by_address.get((address, "check"), self.answers.get("check", {})))
        stage = self.stages.get(address, self.unmarked)
        if "outcome" in answer:
            return answer["outcome"]
        if "status" not in answer:
            ready = {"status": "ready", "stage": stage}
            answer |= ready if stage else {"status": "refused", "reason": "not_uat", "exit_code": 6, "stage": "unset"}
        code = answer.get("exit_code", 0)
        body = {"step": "set_stage", "request_id": asked["request_id"], "reason": None, "exit_code": code, **answer}
        return transport.Outcome(code, [json.dumps(body)], False, 5)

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
            server.tasks.sort(key=server.order)  # stable: as queued, unless a test says which server is first
            name, pk = server.tasks.pop(0)
            with django_capture_on_commit_callbacks(execute=True), monkeypatch.context() as patched:
                if name in (purge.SSH_CHECK, purge.SSH_READY):
                    patched.setattr(transport, "run", server.run)
                    {purge.SSH_CHECK: purge_jobs.check, purge.SSH_READY: purge_jobs.ready}[name](pk)
                elif name == purge.SSH_RUN:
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


def answered(world, actor, *, ago=timedelta(minutes=1), state="ok", servers=None, stage="") -> None:
    """Every server's answer to the check, as an earlier question left it."""
    client = client_of(world)
    for server in golive.servers_of(client) if servers is None else servers:
        StageCheck.objects.create(
            client=client, server=server, actor=actor.user, state=state, checked_at=timezone.now() - ago,
            stage=stage, asked_at=timezone.now() - ago,
        )  # fmt: skip


def promote(actor, clock, world, *, step_up=True, capture=None, checked=True, **changes):
    if checked:
        answered(world, actor)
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
    assert [mode for mode, _ in server.sent] == ["dry-run", "apply", "left", "stage"]
    [verified] = events("client.demo_purge_verified")
    assert (verified.details["left"], verified.details["kept"]) == (0, 0)
    assert len(server.checked) == 1  # the run asked again, before the dry run
    assert server.sent[3][1] == {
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
    assert server.sent == [] and len(server.checked) == 2  # refused at the check, before any dry run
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


def on_second(pk) -> bool:
    return DemoPurgeServer.objects.get(pk=pk).server.address == SECOND  # guard: unscoped-ok: test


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


@pytest.mark.parametrize(
    "answer,reason",
    [
        ({"status": "planned", "counts": {"accounts.user": 1}}, "demo_data_left"),
        ({"status": "planned", "counts": {}}, "demo_data_left"),
        ({"outcome": lost()}, "lost"),
        ({"status": "refused", "reason": "unknown_rows", "exit_code": 2}, "unknown_rows"),
        ({"status": "failed", "reason": "plan_failed", "exit_code": 1}, "plan_failed"),
    ],
)
def test_no_server_is_marked_live_before_it_says_no_demo_data_is_left(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, answer, reason
):
    proven(clock, world, fake)
    server.answers["left"] = answer
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert_still_uat(world)
    assert [mode for mode, _ in server.sent] == ["dry-run", "apply", "left"]  # never told to go Live
    assert set(server.stages.values()) == {"uat"} and not events("client.demo_purge_verified")
    shown = boss.get(f"/api/clients/{world.client.pk}/go-live/").json()
    assert (shown["demo_purge"]["failure_code"], shown["demo_data_removed"]) == (reason, "yes")
    del server.answers["left"]
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert client_of(world).stage == "live" and len(events("client.demo_purge_verified")) == 1


def test_a_row_that_was_never_purged_is_not_told_to_go_live(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    proven(clock, world, fake)
    capture = django_capture_on_commit_callbacks
    assert promote(owner_actor(clock), clock, world, capture=capture).status_code == 202
    server.tasks.clear()
    rows = DemoPurgeServer.objects.all()  # guard: unscoped-ok: test
    rows.update(ready=True)
    server.tasks.append((purge.SSH_LIVE, str(rows.get().pk)))
    purged()
    assert server.sent == []
    rows.update(state="done", stage_live=True)  # even so, the last step wants the purge itself
    with capture(execute=True):
        assert golive.finish(rows.get().purge_id) == "failed"
    assert_still_uat(world)
    # guard: not-a-secret: one of the fixed failure codes
    assert DemoPurge.objects.get().failure_code == "demo_data_left"  # guard: unscoped-ok: test


# --- the check before anything is deleted (contract v1.2) -------------------------------------------------------------


def ask(actor, world, capture):
    with capture(execute=True):
        return actor.send("post", f"/api/clients/{world.client.pk}/go-live/check/", {})


def scripts_item(actor, world) -> dict:
    shown = actor.get(f"/api/clients/{world.client.pk}/go-live/").json()
    # guard: not-a-secret: a fixed checklist code
    [item] = [row for row in shown["checklist"] if row["code"] == "golive_scripts_too_old"]
    assert "owner_may_override" not in item
    return {"ok": item["ok"], "servers": [(row["state"], row["failure_code"]) for row in shown["server_checks"]]}


def test_go_live_is_refused_until_every_server_said_it_can_finish(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    proven(clock, world, fake)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    refused = promote(boss, clock, world, checked=False)
    assert (refused.status_code, refused.json()["code"]) == (409, "golive_scripts_too_old")
    assert scripts_item(boss, world) == {"ok": False, "servers": [("none", "")]}
    assert ask(boss, world, capture).status_code == 202
    assert ask(boss, world, capture).status_code == 202  # one still waiting is not asked twice
    assert len(server.tasks) == 1 and scripts_item(boss, world) == {"ok": False, "servers": [("queued", "")]}
    purged()
    assert scripts_item(boss, world) == {"ok": True, "servers": [("ok", "")]}
    assert events("client.golive_servers_checked")[-1].details == {"server_ids": [str(world.server.pk)]}
    assert server.sent == []  # it changed nothing
    assert promote(boss, clock, world, checked=False, capture=capture).status_code == 202
    purged()
    assert client_of(world).stage == "live"
    assert ask(boss, world, capture).json()["code"] == "already_live"


@pytest.mark.parametrize(
    "answer,reason",
    [
        ({"outcome": transport.Outcome(126, [], False, 5)}, "scripts_too_old"),
        ({"outcome": lost()}, "lost"),
        ({"outcome": transport.Outcome(0, ["no line"], False, 5)}, "no_result_line"),
        (stage_line("ready", request_id="another", stage="uat"), "no_result_line"),
        (stage_line("ready", stage="other"), "unexpected_result"),
        (stage_line("set", stage="live"), "unexpected_result"),  # the answer of the other verb
        (stage_line("refused", reason="not_uat", exit_code=6, stage="unset"), "not_uat"),
        (stage_line("refused", reason="deploy_running", exit_code=3, stage=None), "deploy_running"),
        (stage_line("failed", reason="config_error", exit_code=4, stage=None), "config_error"),
    ],
)
def test_no_other_answer_lets_a_purge_start(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, answer, reason
):
    proven(clock, world, fake)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    server.answers["check"] = answer
    ask(boss, world, capture)
    purged()
    assert scripts_item(boss, world) == {"ok": False, "servers": [("failed", reason)]}
    assert promote(boss, clock, world, checked=False).json()["code"] == "golive_scripts_too_old"
    # and where the server answered well before and does not now, the run stops before the dry run
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert_still_uat(world)
    shown = boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_purge"]
    assert (shown["failure_code"], shown["servers"][0]["may_have_removed"]) == (reason, False)
    assert server.sent == [] and "removed already" not in notices[-1][1]


def test_an_old_answer_and_another_clients_answer_count_as_none(clock, world, fake, fake_zot):
    proven(clock, world, fake)
    boss = owner_actor(clock)
    answered(world, boss, ago=purge.CHECK_FRESH + timedelta(minutes=1))
    assert scripts_item(boss, world) == {"ok": False, "servers": [("none", "")]}
    answered(world, boss)
    assert scripts_item(boss, world)["ok"] is True
    answered(world, boss, state="failed")  # the newest answer is the one that counts
    assert scripts_item(boss, world)["ok"] is False
    assert promote(boss, clock, world, checked=False).json()["code"] == "golive_scripts_too_old"


def test_one_server_that_cannot_finish_keeps_every_servers_data(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch
):
    proven(clock, world, fake)
    other = second_server(world, monkeypatch)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    answered(world, boss, servers=[Server.objects.get(pk=world.server.pk)])
    assert promote(boss, clock, world, checked=False).json()["code"] == "golive_scripts_too_old"
    server.by_address[SECOND, "check"] = {"outcome": transport.Outcome(126, [], False, 5)}
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert_still_uat(world)
    # the other server may have had its dry run, which changes nothing; nobody was told to remove anything
    assert {mode for mode, _ in server.sent} <= {"dry-run"}
    run = DemoPurge.objects.get()  # guard: unscoped-ok: test
    states = {row.server_id: (row.state, row.failure_code) for row in run.servers.all()}
    assert states == {world.server.pk: ("failed", "aborted"), other.pk: ("failed", "scripts_too_old")}
    # guard: not-a-secret: one of the fixed failure codes
    assert run.failure_code == "scripts_too_old" and other.label in notices[-1][1]
    server.by_address.clear()
    server.stages[other.address] = "live"  # Live already, and no run of ours purged it: refused before any purge
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert {mode for mode, _ in server.sent} <= {"dry-run"}
    # guard: not-a-secret: one of the fixed failure codes
    assert DemoPurge.objects.first().failure_code == "not_uat"  # guard: unscoped-ok: test


@pytest.mark.parametrize("reason", ["real_lock_rule", "real_usage"])
def test_a_server_that_refuses_its_dry_run_keeps_every_servers_data(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch, reason
):
    proven(clock, world, fake)
    second_server(world, monkeypatch)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    first = Server.objects.get(pk=world.server.pk).address
    for refusing in (first, SECOND):  # whichever is asked first
        server.sent.clear()
        server.by_address = {(refusing, "dry-run"): {"status": "refused", "reason": reason, "exit_code": 6}}
        assert promote(boss, clock, world, capture=capture).status_code == 202
        purged()
        assert_still_uat(world)
        assert {mode for mode, _ in server.sent} == {"dry-run"} and removed(boss, world) == "no"
        assert reason in notices[-1][1]
    server.sent.clear()
    server.by_address = {(first, "dry-run"): {"status": "nothing"}}  # one with nothing to remove waits for the other
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert client_of(world).stage == "live"
    assert [mode for mode, _ in server.sent] == ["dry-run", "dry-run", "apply", "left", "stage", "stage"]


@pytest.mark.parametrize("reason,exit_code", [("demo_data", 6), ("demo_check_failed", 7)])
def test_the_servers_own_refusal_to_go_live_with_demo_data(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, reason, exit_code
):
    proven(clock, world, fake)
    status = "refused" if exit_code == 6 else "failed"
    server.answers["stage"] = {"status": status, "stage": None, "reason": reason, "exit_code": exit_code}
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert_still_uat(world)
    assert boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_purge"]["failure_code"] == reason


def test_no_server_is_marked_live_when_the_clients_servers_changed(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch
):
    proven(clock, world, fake)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    assert promote(boss, clock, world, capture=capture).status_code == 202
    real = purge.record_left

    def one_more_server(*args, **kwargs):
        second_server(world, monkeypatch)
        return real(*args, **kwargs)

    monkeypatch.setattr(purge, "record_left", one_more_server)
    purged()
    assert_still_uat(world)
    assert [mode for mode, _ in server.sent] == ["dry-run", "apply", "left"] and set(server.stages.values()) == {"uat"}
    run = DemoPurge.objects.get()  # guard: unscoped-ok: test
    assert run.failure_code == "servers_changed"  # guard: not-a-secret: one of the fixed failure codes


@pytest.mark.parametrize("change", ["added", "removed"])
@pytest.mark.parametrize("asks", ["ready", "run", "live"])
def test_a_server_that_comes_or_goes_while_a_task_waits_stops_that_task(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch, asks, change
):
    """The change is made between the queueing and the claim: nothing is removed, and no server goes Live, after it."""
    proven(clock, world, fake)
    other = second_server(world, monkeypatch) if change == "removed" else None
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    assert promote(boss, clock, world, capture=capture).status_code == 202
    real, before = purge.claim, []
    task = {"ready": (False, False), "run": (True, False), "live": (True, True)}[asks]

    def claim(row_id, *, ready=True, purged=False):
        if (ready, purged) == task and not before:
            before.append(len(server.sent))
            if other is None:
                second_server(world, monkeypatch)
            else:
                Server.objects.filter(pk=other.pk).update(archived_at=timezone.now())
        return real(row_id, ready=ready, purged=purged)

    monkeypatch.setattr(purge, "claim", claim)
    purged()
    assert_still_uat(world)
    assert before and server.sent[before[0] :] == [] and "live" not in server.stages.values()
    run = DemoPurge.objects.get()  # guard: unscoped-ok: test
    # guard: not-a-secret: one of the fixed failure codes
    assert run.state == "failed" and (other is not None or run.failure_code == "servers_changed")


def half(actor, world) -> dict:
    """label -> (applied, marked_live) of each server on the go-live page."""
    shown = actor.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_purge"]["servers"]
    return {row["label"]: (row["applied"], row["marked_live"]) for row in shown}


def partial():
    # guard: unscoped-ok: test
    return Alert.objects.filter(kind="clients.golive_partial", resolved_at=None)


@pytest.mark.parametrize(
    ("answer", "second"),
    [
        ({"outcome": lost()}, "maybe"),
        ({"outcome": transport.Outcome(0, ["no line"], False, 5)}, "maybe"),
        ({"status": "refused", "reason": "demo_data", "exit_code": 6}, "no"),
        ({"outcome": transport.Outcome(126, [], False, 5)}, "no"),
    ],
)
def test_a_go_live_that_stops_half_way_says_which_servers_are_live(
    clock,
    world,
    fake,
    fake_zot,
    notices,
    django_capture_on_commit_callbacks,
    server,
    purged,
    monkeypatch,
    answer,
    second,
):
    proven(clock, world, fake)
    second_server(world, monkeypatch)
    first = Server.objects.get(pk=world.server.pk).label
    server.order = lambda task: task[0] != purge.FINISH and on_second(task[1])
    server.by_address[SECOND, "stage"] = answer
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert_still_uat(world)
    assert half(boss, world) == {first: (True, "yes"), "second": (True, second)}
    alert = partial().get()
    assert (alert.severity, alert.subject_id, alert.link) == (
        "critical",
        client_of(world).pk,
        f"/clients/{world.client.pk}",
    )
    assert first in alert.text and ("second" in alert.text) is (second == "maybe")
    assert "لسه في UAT" in alert.text and "is still in UAT" in alert.text and alert.text.count(first) == 2
    assert "Marked Live already" in notices[-1][1]
    # a retry that ends before it asks the first server anything still knows that it is Live
    server.by_address[SECOND, "check"] = {"outcome": lost()}
    monkeypatch.setattr(purge, "_requester_may", lambda actor: False)
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert half(boss, world)[first] == (False, "yes") and partial().get().pk == alert.pk
    monkeypatch.undo()


def test_the_retry_finishes_a_half_way_go_live_and_closes_its_alert(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch
):
    proven(clock, world, fake)
    second_server(world, monkeypatch)
    server.order = lambda task: task[0] != purge.FINISH and on_second(task[1])
    server.by_address[SECOND, "stage"] = {"outcome": lost()}
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert partial().exists()
    server.by_address.clear()
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert client_of(world).stage == "live" and not partial().exists()
    assert {live for _, live in half(boss, world).values()} == {"yes"}


def test_a_server_that_says_later_that_it_is_in_uat_is_live_no_more(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    """``set-stage live`` was lost on the way: the next check settles it."""
    proven(clock, world, fake)
    label = Server.objects.get(pk=world.server.pk).label
    server.answers["stage"] = {"outcome": lost()}
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert half(boss, world)[label][1] == "maybe" and partial().exists()
    server.answers["dry-run"] = {"outcome": lost()}  # it is asked its stage, and the run ends there
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert half(boss, world)[label][1] == "no" and not partial().exists()


def watch(capture):
    with capture(execute=True):
        golive.watch()


def stopped_on_second(clock, world, server, purged, capture, monkeypatch, boss) -> Server:
    """The first server is Live and the second one's answer to ``set-stage live`` was lost."""
    other = second_server(world, monkeypatch)
    server.order = lambda task: task[0] != purge.FINISH and on_second(task[1])
    server.by_address[SECOND, "stage"] = {"outcome": lost()}
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    server.by_address.clear()
    server.order = lambda task: 0
    return other


def test_the_alert_names_the_servers_of_now_and_the_watch_leaves_a_true_one_alone(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch
):
    proven(clock, world, fake)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    other = stopped_on_second(clock, world, server, purged, capture, monkeypatch, boss)
    first = Server.objects.get(pk=world.server.pk)
    alert = partial().get()
    assert first.label in alert.text and "second" in alert.text
    watch(capture)
    assert (partial().get().pk, partial().get().times_seen) == (alert.pk, alert.times_seen)  # no message each minute
    Server.objects.filter(pk=other.pk).update(archived_at=timezone.now())
    watch(capture)
    now = partial().get()
    assert now.pk != alert.pk and first.label in now.text and "second" not in now.text
    Server.objects.filter(pk=first.pk).update(status="decommissioned")
    watch(capture)
    assert not partial().exists()


@pytest.mark.parametrize("fields", [{"status": "archived"}, {"stage": "live"}])
def test_the_alert_ends_with_the_client(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch, fields
):
    proven(clock, world, fake)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    stopped_on_second(clock, world, server, purged, capture, monkeypatch, boss)
    assert partial().exists()
    Client.objects.filter(pk=world.client.pk).update(**fields)
    watch(capture)
    assert not partial().exists()


def test_a_check_after_a_hand_reset_settles_it_and_one_asked_before_the_run_does_not(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch
):
    proven(clock, world, fake)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    stopped_on_second(clock, world, server, purged, capture, monkeypatch, boss)
    first = Server.objects.get(pk=world.server.pk).label
    server.stages = dict.fromkeys(server.stages, "uat")  # somebody put them back by hand
    answered(world, boss, ago=timedelta(hours=1), stage="uat")  # an older answer says nothing of now
    assert half(boss, world)[first][1] == "yes"
    ask(boss, world, capture)
    purged()
    assert {live for _, live in half(boss, world).values()} == {"no"}
    watch(capture)
    assert not partial().exists()


def test_a_server_known_to_be_live_stays_so_when_the_next_answer_is_lost(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch
):
    proven(clock, world, fake)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    stopped_on_second(clock, world, server, purged, capture, monkeypatch, boss)
    first = Server.objects.get(pk=world.server.pk)
    server.by_address[first.address, "stage"] = {"outcome": lost()}
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert half(boss, world)[first.label][1] == "yes"


def test_the_alerts_text_claims_no_go_live_and_holds_both_languages_whole():
    said = golive._partial_text("x" * 200, ["y" * 100] * 9)
    assert len(said) <= 500 and said.endswith("or record it if it was done by hand.")
    assert not re.search(r"again|finish|stopped|تاني|يكمل", said)


def test_the_watch_says_nothing_of_a_go_live_that_runs(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch
):
    """One server is Live before the next one by design."""
    proven(clock, world, fake)
    second_server(world, monkeypatch)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    real, seen = purge.record_stage, []

    def between(*args, **kwargs):
        real(*args, **kwargs)
        golive.watch()
        seen.append(partial().exists())

    monkeypatch.setattr(purge, "record_stage", between)
    assert promote(boss, clock, world, capture=capture).status_code == 202
    purged()
    assert seen == [False, False] and client_of(world).stage == "live"


def test_the_code_from_before_these_columns_can_still_write_its_rows(world):
    """After a rollback of the panel: the database fills what the older code does not know."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'deployments_demopurgeserver' "
            "AND is_nullable = 'NO' AND column_default IS NULL"
        )
        needed = {name for (name,) in cursor.fetchall()}
    assert not needed & {"stage_known", "ready", "none_left", "may_have_removed"}


def test_a_stage_that_ran_out_of_time_may_be_live(
    clock, world, fake, fake_zot, django_capture_on_commit_callbacks, server
):
    proven(clock, world, fake)
    capture = django_capture_on_commit_callbacks
    assert promote(owner_actor(clock), clock, world, capture=capture).status_code == 202
    rows = DemoPurgeServer.objects.all()  # guard: unscoped-ok: test
    pk = world.server.pk
    for state, answer in (("queued", "no"), ("running", "maybe")):
        rows.update(state=state, ready=True, purged=True, deadline=timezone.now(), stage_known="uat")
        assert purge.marked_live(world.client.pk) == {pk: answer}
        with capture(execute=True):
            assert purge.tick(timezone.now() + timedelta(minutes=1)) == 1
        assert purge.marked_live(world.client.pk) == {pk: answer}


def test_the_runs_from_before_the_column(clock, world, fake, fake_zot, django_capture_on_commit_callbacks):
    proven(clock, world, fake)
    assert promote(owner_actor(clock), clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    rows = DemoPurgeServer.objects.all()  # guard: unscoped-ok: test
    migration = import_module("deployments.migrations.0023_golive_stage_known")
    for fields, answer in (
        ({"state": "failed", "purged": False}, "no"),
        ({"state": "failed", "purged": True}, "maybe"),
        ({"state": "done", "purged": True}, "no"),
        ({"state": "done", "purged": True, "stage_live": True}, "yes"),
    ):
        rows.update(**{"stage_live": False, "stage_known": "", **fields})
        migration.earlier_runs(apps, connection.schema_editor())
        assert purge.marked_live(world.client.pk) == {world.server.pk: answer}


def test_a_question_whose_task_was_lost_can_be_asked_again_after_ten_minutes(
    clock, world, fake, fake_zot, django_capture_on_commit_callbacks, server
):
    proven(clock, world, fake)
    boss, checks = owner_actor(clock), StageCheck.objects.all()  # guard: unscoped-ok: test
    for _ in range(2):  # still waiting: the second time asks nothing more
        assert ask(boss, world, django_capture_on_commit_callbacks).status_code == 202
        assert checks.count() == 1
    checks.update(created_at=timezone.now() - purge.CHECK_WAIT)
    assert ask(boss, world, django_capture_on_commit_callbacks).status_code == 202
    assert checks.count() == 2


def test_who_may_ask_the_servers(clock, world, fake, fake_zot, django_capture_on_commit_callbacks, server, purged):
    proven(clock, world, fake)
    deployer = sign_in(clock, "other@example.test", {**LIVE_PERMS, "clients.manage": "all"})
    assert ask(deployer, world, django_capture_on_commit_callbacks).status_code == 403
    person = sign_in(clock, "golive@example.test", GO_PERMS)
    assert ask(person, world, django_capture_on_commit_callbacks).status_code == 202
    type(person.user).objects.filter(pk=person.user.pk).update(is_active=False)
    purged()
    assert server.checked == []
    # guard: not-a-secret: one of the fixed failure codes
    assert StageCheck.objects.get().failure_code == "requester_not_allowed"  # guard: unscoped-ok: test


# --- an apply whose answer does not say what happened ----------------------------------------------------------------


@pytest.mark.parametrize(
    "answer,maybe",
    [
        ({"outcome": lost()}, True),
        ({"outcome": transport.Outcome(0, ["no line"], False, 5)}, True),
        ({"status": "applied", "backup": None}, True),
        ({"status": "failed", "reason": "apply_failed", "exit_code": 1, "backup": BACKUP}, True),
        ({"status": "failed", "reason": "command_failed", "exit_code": 7, "backup": BACKUP}, True),
        ({"status": "failed", "reason": "backup_failed", "exit_code": 1}, False),
        ({"status": "refused", "reason": "plan_changed", "exit_code": 2}, False),
        ({"outcome": transport.Outcome(126, [], False, 5)}, False),
    ],
)
def test_the_record_says_when_demo_data_may_be_gone(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, answer, maybe
):
    proven(clock, world, fake)
    server.answers["apply"] = answer
    boss = owner_actor(clock)
    assert promote(boss, clock, world, capture=django_capture_on_commit_callbacks).status_code == 202
    purged()
    assert_still_uat(world)
    shown = boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_purge"]["servers"][0]
    assert shown["may_have_removed"] is maybe
    assert shown["backup_id"] == (BACKUP["id"] if answer.get("backup") else "")
    found = events("client.demo_purge_unconfirmed")
    assert len(found) == int(maybe) and not events("client.demo_purge_applied")
    if maybe:
        assert found[0].details["reason"] == shown["failure_code"] and found[0].details["counts"]
        assert found[0].details["backup_id"] == shown["backup_id"]
    assert ("may have been removed" in notices[-1][1]) is maybe
    assert removed(boss, world) == ("maybe" if maybe else "no")


def removed(actor, world) -> str:
    return actor.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_data_removed"]


def test_a_retry_that_deletes_nothing_still_says_an_earlier_run_did(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged, monkeypatch
):
    """The first server is purged and the second's backup fails; asked again, the first has nothing left to remove."""
    proven(clock, world, fake)
    second_server(world, monkeypatch)
    boss, capture = owner_actor(clock), django_capture_on_commit_callbacks
    assert removed(boss, world) == "no"
    server.by_address[SECOND, "apply"] = {"status": "failed", "reason": "backup_failed", "exit_code": 1}
    first = Server.objects.get(pk=world.server.pk).address
    server.order = lambda task: task[0] != purge.FINISH and on_second(task[1])  # the first server is first, always
    for _ in range(2):
        assert promote(boss, clock, world, capture=capture).status_code == 202
        purged()
        assert_still_uat(world)
        assert removed(boss, world) == "yes" and "removed already" in notices[-1][1]
        server.by_address[first, "dry-run"] = {"status": "nothing"}
    shown = boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["demo_purge"]
    assert shown["failure_code"] == "backup_failed" and not any(row["deleted"] for row in shown["servers"])


def test_an_attempt_from_before_the_column_counts_as_maybe(
    clock, world, fake, fake_zot, django_capture_on_commit_callbacks
):
    proven(clock, world, fake)
    capture = django_capture_on_commit_callbacks
    assert promote(owner_actor(clock), clock, world, capture=capture).status_code == 202
    rows = DemoPurgeServer.objects.all()  # guard: unscoped-ok: test
    migration = import_module("deployments.migrations.0022_golive_check")
    for plan, answer in (("", "no"), (DIGEST, "maybe")):
        rows.update(state="failed", plan_sha256=plan)
        migration.unknown_applies(apps, connection.schema_editor())
        assert purge.demo_data_removed(client_of(world)) == answer


def test_a_purge_that_ran_out_of_time_may_have_removed_the_data(
    clock, world, fake, fake_zot, notices, django_capture_on_commit_callbacks, server, purged
):
    proven(clock, world, fake)
    capture = django_capture_on_commit_callbacks
    assert promote(owner_actor(clock), clock, world, capture=capture).status_code == 202
    rows = DemoPurgeServer.objects.all()  # guard: unscoped-ok: test
    rows.update(state="running", ready=True, plan_sha256=DIGEST)
    assert purge.demo_data_removed(client_of(world)) == "maybe"  # the apply may be running now
    server.tasks.clear()
    with capture(execute=True):
        assert purge.tick(timezone.now() + purge.QUEUE_LIMIT + timedelta(minutes=1)) == 1
    purged()
    assert rows.get().may_have_removed and len(events("client.demo_purge_unconfirmed")) == 1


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


# --- a go-live done by hand, recorded afterwards ----------------------------------------------------------------------


def by_hand(actor, clock, world, *, step_up=True, **changes):
    if step_up:
        actor.step_up(clock, "clients.go_live")
    today = timezone.localdate()
    body = {
        "confirm": "client-a", "went_live_on": str(today), "signed_off_on": str(today),
        "signoff_note": "The teacher signed off by message.", "reason": "The panel was too old. Done by the owner.",
        "demo_data_removed": True, **changes,
    }  # fmt: skip
    return actor.send("post", f"/api/clients/{world.client.pk}/go-live/record/", body)


def in_uat(world, *, created=timedelta(days=30)):
    """A client in UAT whose last deployment the panel never verified: its server sends no reports."""
    Client.objects.filter(pk=world.client.pk).update(
        stage="uat", kind=Client.Kind.CUSTOMER, created_at=timezone.now() - created
    )


def test_a_go_live_by_hand_is_recorded_with_its_real_day(
    clock, world, notices, server, django_capture_on_commit_callbacks
):
    in_uat(world)
    boss, url = owner_actor(clock), f"/api/clients/{world.client.pk}/go-live/"
    assert boss.get(url).json()["can_record_by_hand"] is False
    answered(world, boss, stage="live")
    shown = boss.get(url).json()
    assert shown["can_record_by_hand"] is True and shown["server_checks"][0]["stage"] == "live"
    golive.watch()
    assert Alert.objects.filter(kind=golive.PARTIAL_ALERT, resolved_at__isnull=True).count() == 1
    day = timezone.localdate() - timedelta(days=3)
    with django_capture_on_commit_callbacks(execute=True):
        response = by_hand(boss, clock, world, went_live_on=str(day), signed_off_on=str(day - timedelta(days=1)))
    assert response.status_code == 200, response.content
    client, record = client_of(world), GoLive.objects.get()
    assert client.stage == "live" and timezone.localdate(client.went_live_at) == day and client.offsite_backup_waived
    assert record.by_hand and record.offsite_backup == "waived"
    assert record.proof == [
        {"server": str(world.server.pk), "check": str(StageCheck.objects.get().pk), "tag": "v1.0.0"}
    ]
    body = response.json()
    assert body["record"]["by_hand"] is True and body["can_record_by_hand"] is False
    assert body["record"]["override_reason"] == "The panel was too old. Done by the owner."
    [event] = events("client.golive_recorded")
    assert event.details["went_live_on"] == str(day) and "too old" not in str(event.details)
    assert not Alert.objects.filter(kind=golive.PARTIAL_ALERT, resolved_at__isnull=True).exists()
    assert len(notices) == 1 and "done by hand" in notices[0][1]
    assert server.sent == [] and server.tasks == []  # nothing ran on a server
    assert not DemoPurge.objects.exists()
    again = by_hand(boss, clock, world)
    assert (again.status_code, again.json()["code"]) == (409, "already_live")


@pytest.mark.parametrize("answers", ["none", "uat", "old", "failed", "waiting_after_live", "one_of_two"])
def test_by_hand_needs_every_server_to_say_live(clock, world, answers):
    in_uat(world)
    boss = owner_actor(clock)
    if answers == "uat":
        answered(world, boss, stage="uat")
    elif answers == "old":
        answered(world, boss, stage="live", ago=timedelta(hours=25))
    elif answers == "failed":
        answered(world, boss, state="failed")
    elif answers == "waiting_after_live":
        answered(world, boss, stage="live")
        answered(world, boss, state="queued")
    elif answers == "one_of_two":
        answered(world, boss, stage="live")
        make_server(client=world.client, status="ready", label="second")
    response = by_hand(boss, clock, world)
    assert (response.status_code, response.json()["code"]) == (409, "golive_server_not_live")
    assert boss.get(f"/api/clients/{world.client.pk}/go-live/").json()["can_record_by_hand"] is False
    assert_still_uat(world)


def test_by_hand_is_an_owners_with_a_code_the_slug_and_true_dates(clock, world):
    in_uat(world, created=timedelta(days=5))
    boss = owner_actor(clock)
    answered(world, boss, stage="live")
    person = sign_in(clock, "golive@example.test", GO_PERMS)
    refused = by_hand(person, clock, world)
    assert (refused.status_code, refused.json()["code"]) == (403, "owner_required")
    assert by_hand(boss, clock, world, step_up=False).json()["code"] == "step_up_required"
    assert by_hand(boss, clock, world, confirm="client-b").json()["code"] == "confirmation_mismatch"
    today = timezone.localdate()
    for field, changes in (
        ("went_live_on", {"went_live_on": str(today + timedelta(days=1))}),
        (
            "went_live_on",
            {"went_live_on": str(today - timedelta(days=6)), "signed_off_on": str(today - timedelta(days=7))},
        ),
        ("signed_off_on", {"went_live_on": str(today - timedelta(days=1))}),
        ("signoff_note", {"signoff_note": " "}),
        ("reason", {"reason": " "}),
        ("demo_data_removed", {"demo_data_removed": False}),
    ):
        response = by_hand(boss, clock, world, **changes)
        assert response.status_code == 400 and field in str(response.json()), (field, response.content)
    assert_still_uat(world)


@pytest.mark.parametrize(
    "change,expected",
    [("busy", "client_busy"), ("suspended", "golive_client_not_active"), ("running", "golive_running"),
     ("no_server", "golive_no_server")],
)  # fmt: skip
def test_by_hand_is_refused_while_something_is_open(clock, world, change, expected):
    in_uat(world)
    boss = owner_actor(clock)
    answered(world, boss, stage="live")
    if change == "busy":
        job = DeployJob.objects.create(
            client=world.client, release=world.release, requested_by=boss.user, reason="an update"
        )
        Deployment.objects.create(
            job=job, client=world.client, server=world.server, release=world.release, kind="update",
            stage="uat", state="awaiting_confirmation",
        )  # fmt: skip
    elif change == "suspended":
        Client.objects.filter(pk=world.client.pk).update(status="suspended")
    elif change == "running":
        DemoPurge.objects.create(client=client_of(world), actor=boss.user, signed_off_on=timezone.localdate())
    else:
        Server.objects.filter(pk=world.server.pk).update(status="decommissioned")
    response = by_hand(boss, clock, world)
    assert (response.status_code, response.json()["code"]) == (409, expected)
    assert client_of(world).went_live_at is None
