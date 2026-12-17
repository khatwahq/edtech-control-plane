"""FINDING-10, "Run the deploy again": an Owner runs a ``needs_human`` deployment's release again (the slug typed,
step-up ``deploy.confirm``), through the same ssh-worker run (``remote.deploy_jobs.run``: the same command, the same
frame). A known end settles the original (``reconciled`` / ``rerun_<state>``) and frees the client; any other end
leaves the original ``needs_human`` with the new exit code. SSH is faked (tests/remote's autouse ``fake``) and the
registry's login check too (``fake_zot``): no test opens a connection. Neutral names only."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from accounts.models import UserSession
from deployments import delivery, services
from deployments.exceptions import Conflict
from deployments.models import DeployJob, Deployment
from monitoring.models import ReportSample, ServerHealth
from notifications.models import Alert
from rbac.models import UserRole
from tests.rbac.conftest import as_request, commit_per_request

from .conftest import RUN_OK, ask, confirm, dry, events, line, result, run, sign_in, to_queued
from .test_first_gated import make_file

SLUG = "client-a"
NEEDS = [line("preflight"), line("backup"), line("switch"), line("verify", "failed", 1), result("rollback_failed", 21)]
FAILED_EARLY = [line("backup", "failed", 10), result("aborted", 10)]
FIXTURES = (commit_per_request,)  # the on_commit sends run at the end of each request, as in production


@pytest.fixture
def boss(db, clock):
    return sign_in(clock, "owner@example.test", owner=True)


def needs_human(deployer, clock, world, fake) -> Deployment:
    row = run(fake, to_queued(deployer, clock, fake, world), NEEDS, 21)
    assert (row.state, row.exit_status, row.result) == ("needs_human", 21, "rollback_failed")
    return row


def rerun(actor, clock, row, slug=SLUG, *, step_up="deploy.confirm"):
    if step_up:
        actor.step_up(clock, step_up)
    return actor.send("post", f"/api/deployments/{row.pk}/rerun/", {"confirm": slug})


def again_of(response) -> Deployment:
    assert response.status_code == 202, response.content
    return Deployment.objects.get(pk=response.json()["id"])


def _report(server, version, seconds=1):
    when = timezone.now() + timedelta(seconds=seconds)
    detail = {"detail": {"release": {"version": version}}}
    ServerHealth.objects.filter(server=server).update(last_report_at=when, current=detail)
    ReportSample.objects.create(server=server, sampled_at=when, received_at=when, stream="s",
                                seq=int(when.timestamp() * 1000), detail={"release": {"version": version}})  # fmt: skip


# --- the request -----------------------------------------------------------------------------------------------------


def test_an_owner_runs_it_again_through_the_same_deploy_path(
    deployer, boss, clock, world, fake, sent, commit_per_request
):
    row = needs_human(deployer, clock, world, fake)
    first_run = fake.calls[-1]
    response = rerun(boss, clock, row)
    again = again_of(response)
    assert (again.kind, again.reconciles_id, again.state) == ("reconcile", row.pk, "queued")
    assert (again.release_id, again.server_id, again.job_id) == (row.release_id, row.server_id, row.job_id)
    assert (again.dry_run_result, again.dry_run_at, again.approval_rule) == ("rerun", None, "not_required")
    assert again.confirmed_by_id == boss.user.pk and again.requester_session_id is not None
    assert services.is_rerun(again)
    assert sent[-1] == (services.SSH_RUN, str(again.pk))  # the run itself: no dry-run
    assert [name for name, _ in sent].count(services.SSH_DRY_RUN) == 1  # the original's only
    (event,) = events("deployment.rerun_requested")
    assert (event.outcome, event.actor_id) == ("success", boss.user.pk)
    assert event.details["reconciles_id"] == str(row.pk) and event.details["previous_exit"] == 21
    calls = len(fake.calls)
    again = run(fake, again)
    assert len(fake.calls) == calls + 1
    assert fake.calls[-1]["command"] == first_run["command"]  # the same deploy <tag>, no new command shape
    assert again.state == "verifying"
    row.refresh_from_db()
    assert (row.state, row.result) == ("reconciled", "rerun_succeeded")


def test_a_successful_re_run_frees_the_client(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = run(fake, again_of(rerun(boss, clock, row)))
    _report(world.server, "v1.1.0")
    services.tick()
    again.refresh_from_db()
    assert again.state == "verified"
    assert not Deployment.objects.filter(client=world.client, state__in=Deployment.ACTIVE).exists()
    assert DeployJob.objects.get(pk=row.job_id).state == "done"
    world.server.refresh_from_db()
    assert world.server.installed_release_id == world.release.pk
    # the client is free: a new request is no longer client_busy (same version now: refused for that, not busy)
    assert ask(deployer, clock, world).json()["code"] not in ("client_busy", "server_busy")


def test_an_unchanged_answer_settles_the_original_rerun_unchanged(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = run(fake, again_of(rerun(boss, clock, row)), [line("preflight"), result("unchanged", 0)])
    assert again.state == "verifying"
    row.refresh_from_db()
    assert (row.state, row.result) == ("reconciled", "rerun_unchanged")


# --- the failures: the original stays needs_human, with the new exit code --------------------------------------------


def test_exit_21_again_keeps_the_original_needs_human(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = run(fake, again_of(rerun(boss, clock, row)), NEEDS, 21)
    assert again.state == "closed"  # the original is the one row a person follows
    row.refresh_from_db()
    assert (row.state, row.exit_status, row.result) == ("needs_human", 21, "rollback_failed")
    assert again_of(rerun(boss, clock, row)).state == "queued"  # and it can be run again once more


def test_another_failure_records_its_exit_code_on_the_original(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = run(fake, again_of(rerun(boss, clock, row)), FAILED_EARLY, 10)
    assert again.state == "failed_nothing_changed" and again.exit_status == 10
    row.refresh_from_db()
    assert (row.state, row.exit_status) == ("needs_human", 10)
    assert row.result in (again.result,)


def test_a_lost_re_run_keeps_the_original_needs_human(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = run(fake, again_of(rerun(boss, clock, row)), RUN_OK[:3], lost=True)
    assert again.state == "closed"
    row.refresh_from_db()
    assert (row.state, row.exit_status, row.lost) == ("needs_human", None, True)


def test_a_re_run_whose_worker_died_keeps_the_original_needs_human(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = again_of(rerun(boss, clock, row))
    assert services.claim_run(again.pk) is not None  # the worker claims it, then dies
    services.tick(now=timezone.now() + timedelta(minutes=31))
    again.refresh_from_db()
    assert again.state == "closed"
    row.refresh_from_db()
    assert (row.state, row.result) == ("needs_human", "no_result")
    assert Alert.objects.filter(kind=services.NOT_REVOKED, resolved_at=None).exists()  # its alerts stay open


def test_a_refused_re_run_ran_nothing_and_keeps_the_original_as_it_was(deployer, boss, clock, world, fake, monkeypatch):
    row = needs_human(deployer, clock, world, fake)
    again = again_of(rerun(boss, clock, row))
    UserSession.objects.filter(pk=again.requester_session_id).update(revoked_at=timezone.now())
    calls = len(fake.calls)
    again = run(fake, again)
    assert (again.state, again.refusal) == ("failed_nothing_changed", "requester_session_ended")
    assert len(fake.calls) == calls
    row.refresh_from_db()
    assert (row.state, row.exit_status, row.result) == ("needs_human", 21, "rollback_failed")


def test_the_worker_refuses_a_re_run_of_someone_no_longer_an_owner(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = again_of(rerun(boss, clock, row))
    UserRole.objects.filter(user=boss.user, role__is_system=True).delete()  # guard: unscoped-ok: test
    assert boss.user.is_active
    calls = len(fake.calls)
    again = run(fake, again)
    assert (again.state, again.refusal) == ("failed_nothing_changed", "requester_not_owner")
    assert len(fake.calls) == calls


def _first_gated_needs_human(deployer, clock, world, fake) -> Deployment:
    left = needs_human(deployer, clock, world, fake)
    Deployment.objects.filter(pk=left.pk).update(state="closed")  # in its place: the same row, a first gated deploy
    fields = {f.attname: getattr(left, f.attname) for f in Deployment._meta.concrete_fields if not f.primary_key}
    fields.update(kind="first", state="needs_human", first_gated_file_id=make_file(world.client).pk)
    return Deployment.objects.create(**{k: v for k, v in fields.items() if k not in ("created_at", "updated_at")})


@pytest.mark.parametrize(
    "lines",
    [
        RUN_OK,
        [line("preflight"), result("unchanged", 0)],
        [*RUN_OK[:-1], line("prune", "warning"), result("deployed", 0)],
    ],
)
def test_a_re_run_of_a_first_gated_deploy_says_the_gated_modules_are_off(deployer, boss, clock, world, fake, lines):
    row = _first_gated_needs_human(deployer, clock, world, fake)
    run(fake, again_of(rerun(boss, clock, row)), lines)
    services.chain_events()
    (alert,) = Alert.objects.filter(kind=delivery.FIRST_GATED_ALERT)
    assert alert.severity == "critical" and "gated modules are OFF" in alert.text


def test_a_rolled_back_re_run_keeps_the_rollbacks_warning_and_never_says_deployed(deployer, boss, clock, world, fake):
    row = _first_gated_needs_human(deployer, clock, world, fake)
    again = run(fake, again_of(rerun(boss, clock, row)), [line("switch"), result("rolled_back", 20)], 20)
    assert again.result in ("rolled_back",)
    services.chain_events()
    assert not Alert.objects.filter(kind=delivery.FIRST_GATED_ALERT).exists()
    alert = Alert.objects.get(dedupe=f"{services.FAILED}:deployment:{again.pk}")  # the re-run's own
    assert alert.severity == "warning" and "deployed" not in alert.text
    row.refresh_from_db()
    assert (row.state, row.result) == ("reconciled", "rerun_rolled_back")


def test_the_worker_refuses_a_re_run_whose_original_was_settled_meanwhile(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = again_of(rerun(boss, clock, row))
    for seconds in (1, 2, 3):  # the agent reports the target, steadily, before the worker claims the re-run
        _report(world.server, "v1.1.0", seconds)
    services.tick()
    row.refresh_from_db()
    assert (row.state, row.result) == ("reconciled", "succeeded_unrecorded")
    calls = len(fake.calls)
    again = run(fake, again)
    assert (again.state, again.refusal) == ("failed_nothing_changed", "original_settled")
    assert len(fake.calls) == calls  # nothing ran
    row.refresh_from_db()
    assert (row.state, row.result) == ("reconciled", "succeeded_unrecorded")


# --- the refusals ----------------------------------------------------------------------------------------------------


def test_only_an_owner(deployer, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    response = rerun(deployer, clock, row)
    assert (response.status_code, response.json()["code"]) == (403, "owner_required")
    assert events("deployment.rerun_requested")[0].details["refusal"] == "owner_required"


def test_the_slug_must_be_typed(deployer, boss, clock, world, fake, sent):
    row = needs_human(deployer, clock, world, fake)
    response = rerun(boss, clock, row, slug="client-b")
    assert (response.status_code, response.json()["code"]) == (400, "confirmation_mismatch")
    assert Deployment.objects.count() == 1


@pytest.mark.parametrize("purpose", [None, "deploy.reconcile", "deploy.request"])
def test_the_step_up_must_be_deploy_confirm(deployer, boss, clock, world, fake, purpose):
    row = needs_human(deployer, clock, world, fake)
    response = rerun(boss, clock, row, step_up=purpose)
    assert (response.status_code, response.json()["code"]) == (403, "step_up_required")
    assert Deployment.objects.count() == 1


def test_only_from_needs_human(deployer, boss, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world), RUN_OK[:3], lost=True)
    assert row.state == "unknown"  # a reconcile is the way out of unknown
    response = rerun(boss, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "wrong_state")


@pytest.mark.parametrize("state", ["awaiting_confirmation", "queued", "running", "verifying", "verified", "degraded",
                                   "failed_nothing_changed", "reconciled", "closed", "cancelled"])  # fmt: skip
def test_no_other_state_can_be_run_again(deployer, boss, clock, world, fake, state):
    row = needs_human(deployer, clock, world, fake)
    Deployment.objects.filter(pk=row.pk).update(state=state)
    response = rerun(boss, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "wrong_state")


def test_a_withdrawn_release_is_refused(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    type(world.release).objects.filter(pk=world.release.pk).update(withdrawn=True)
    response = rerun(boss, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "release_not_available")
    assert Deployment.objects.count() == 1


def test_an_active_reconcile_blocks_it_and_the_other_way(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    boss.step_up(clock, "deploy.reconcile")
    assert boss.send("post", f"/api/deployments/{row.pk}/reconcile/").status_code == 202
    response = rerun(boss, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "reconcile_busy")


def test_a_second_click_gives_no_second_run(deployer, boss, clock, world, fake, sent, commit_per_request):
    row = needs_human(deployer, clock, world, fake)
    again_of(rerun(boss, clock, row))
    response = rerun(boss, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "reconcile_busy")
    assert [name for name, _ in sent].count(services.SSH_RUN) == 2  # the original's run and one re-run
    boss.step_up(clock, "deploy.reconcile")
    response = boss.send("post", f"/api/deployments/{row.pk}/reconcile/")
    assert (response.status_code, response.json()["code"]) == (409, "reconcile_busy")


def test_a_reconcile_row_left_needs_human_can_be_run_again(deployer, boss, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world), RUN_OK[:3], lost=True)
    boss.step_up(clock, "deploy.reconcile")
    reconcile = Deployment.objects.get(pk=boss.send("post", f"/api/deployments/{row.pk}/reconcile/").json()["id"])
    reconcile = dry(fake, reconcile, [line("recover", "planned"), result("dry-run", 0)])
    assert confirm(deployer, clock, reconcile).status_code == 200  # the job's requester confirms and runs it
    assert deployer.send("post", f"/api/deployments/{reconcile.pk}/run/").status_code == 202
    reconcile = run(fake, Deployment.objects.get(pk=reconcile.pk), NEEDS, 21)
    assert reconcile.state == "needs_human"
    again = run(fake, again_of(rerun(boss, clock, reconcile)))
    assert again.reconciles_id == reconcile.pk
    reconcile.refresh_from_db()
    assert (reconcile.state, reconcile.result) == ("reconciled", "rerun_succeeded")


def test_the_deploy_screen_reads_the_re_run(deployer, boss, clock, world, fake):
    row = needs_human(deployer, clock, world, fake)
    again = again_of(rerun(boss, clock, row))
    body = boss.get(f"/api/deployments/{again.pk}/").json()
    assert (body["kind"], body["reconciles"], body["dry_run_result"]) == ("reconcile", str(row.pk), "rerun")
    assert body["confirmed_by"] == boss.user.name  # the name only, never the email or an id
    assert boss.get(f"/api/deployments/{row.pk}/").json()["confirmed_by"] == deployer.user.name


# --- two clicks at the same time: one run --------------------------------------------------------------------------


def _session_with_step_up(user):
    request = as_request(user)
    UserSession.objects.filter(pk=request.staff_session.pk).update(  # guard: unscoped-ok: a fresh step-up
        step_up_purpose=services.PURPOSE_CONFIRM, step_up_at=timezone.now()
    )
    return request


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_re_runs_at_once_give_one_run(deployer, boss, clock, world, fake, sent):
    row = needs_human(deployer, clock, world, fake)
    barrier, outcomes = threading.Barrier(2), []

    def press():
        request = _session_with_step_up(boss.user)
        try:
            barrier.wait()
            services.rerun(boss.user, row, confirm_slug=SLUG, request=request)
            outcomes.append("ok")
        except Conflict as exc:
            outcomes.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=press) for _ in range(2)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(outcomes) == ["ok", "reconcile_busy"]
    assert Deployment.objects.filter(reconciles=row).count() == 1
    assert [name for name, _ in sent].count(services.SSH_RUN) == 2  # the original's run and one re-run


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_re_run_and_a_reconcile_at_once_give_one(deployer, boss, clock, world, fake, sent):
    row = needs_human(deployer, clock, world, fake)
    barrier, outcomes = threading.Barrier(2), []

    def press(how):
        request = _session_with_step_up(boss.user)
        if how == "reconcile":
            UserSession.objects.filter(pk=request.staff_session.pk).update(step_up_purpose=services.PURPOSE_RECONCILE)
        try:
            barrier.wait()
            if how == "reconcile":
                services.reconcile(boss.user, row, request=request)
            else:
                services.rerun(boss.user, row, confirm_slug=SLUG, request=request)
            outcomes.append("ok")
        except Conflict as exc:
            outcomes.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=press, args=(how,)) for how in ("rerun", "reconcile")]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(outcomes) == ["ok", "reconcile_busy"]
    assert Deployment.objects.filter(reconciles=row).count() == 1
