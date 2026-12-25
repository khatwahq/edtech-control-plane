"""DR1: the run's steps saved while deploy.sh still runs (``remote.live_steps``), and what they must never do: change
the run's result, wait on the run's behalf, outlive the final write, or keep a raw line. SSH is faked; the saving thread
is the real one, on its own database connection."""

from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta

import pytest
from django.db import OperationalError, connection, transaction
from django.utils import timezone

from deployments import services
from deployments.models import Deployment, DeploymentStep
from notifications.models import Alert
from remote import deploy_jobs, live_steps, transport

from .conftest import RUN_OK, line, result, to_queued

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)
SECRET = "sentinel-in-a-raw-line"  # a stand-in for whatever a server might print; never a real value


@pytest.fixture(autouse=True)
def _no_thread_left():
    yield
    for thread in threading.enumerate():
        if thread.name == "live-steps":
            thread.join(20)
            assert not thread.is_alive()


def text(*lines) -> bytes:
    return "".join(f"{one}\n" for one in lines).encode()


def steps(row) -> list[tuple[int, str, str]]:
    found = DeploymentStep.objects.filter(deployment=row, phase="run").order_by("seq")
    return list(found.values_list("seq", "step", "status"))


def eventually(check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def server(monkeypatch, talk, *, lines=RUN_OK, exit_status=0):
    """``talk(on_output)`` is what the server says while it runs; then the run ends with ``lines``."""

    def running(**kwargs):
        talk(kwargs["on_output"])
        return transport.Outcome(exit_status, lines, False, 5)

    monkeypatch.setattr(transport, "run", running)


def test_the_steps_show_while_the_run_goes_on(deployer, clock, world, fake, monkeypatch):
    row = to_queued(deployer, clock, fake, world)
    seen = []

    def talk(on_output):
        first = text(line("preflight"), "not json", line("backup"))
        on_output(first[:20])  # a line cut anywhere
        on_output(first[20:])
        assert eventually(lambda: len(steps(row)) == 2)
        seen.append(deployer.get(f"/api/deployments/{row.pk}/").json())
        on_output(line("switch").encode())  # no end of line yet: not a step yet
        on_output(b"\n" + text(line("verify")))
        assert eventually(lambda: len(steps(row)) == 4)

    server(monkeypatch, talk)
    deploy_jobs.run(str(row.pk))
    (during,) = seen
    assert during["state"] == "running"
    assert [(s["seq"], s["step"], s["status"]) for s in during["steps"] if s["phase"] == "run"] == [
        (0, "preflight", "ok"), (1, "backup", "ok")]  # fmt: skip
    row.refresh_from_db()
    assert (row.state, row.result) == ("verifying", "deployed")
    assert [name for _, name, _ in steps(row)] == ["preflight", "backup", "switch", "verify", "prune"]


def test_the_final_write_corrects_what_was_saved(deployer, clock, world, fake, monkeypatch):
    row = to_queued(deployer, clock, fake, world)

    def talk(on_output):
        on_output(text(line("lock"), line("images", "failed", 11), line("migrate"), line("switch")))
        assert eventually(lambda: len(steps(row)) == 4)

    server(monkeypatch, talk, lines=[line("backup", "failed", 10), result("aborted", 10)], exit_status=10)
    deploy_jobs.run(str(row.pk))
    assert steps(row) == [(0, "backup", "failed")]
    assert DeploymentStep.objects.filter(deployment=row, phase="dry_run").count() == 3  # the dry-run's stay
    assert Deployment.objects.get(pk=row.pk).state == "failed_nothing_changed"


@pytest.mark.parametrize("broken", ["session", "worker"])
def test_a_run_whose_output_is_lost_keeps_the_steps_it_showed(deployer, clock, world, fake, monkeypatch, broken):
    """The person who reconciles sees how far it got; the state and the alert are those of any lost run."""
    row = to_queued(deployer, clock, fake, world)

    def running(**kwargs):
        kwargs["on_output"](text(line("backup"), line("migrate")))
        assert eventually(lambda: len(steps(row)) == 2)
        if broken == "worker":
            raise RuntimeError("the worker broke off")
        return transport.Outcome(None, [], True, 5)

    monkeypatch.setattr(transport, "run", running)
    deploy_jobs.run(str(row.pk))
    row.refresh_from_db()
    assert (row.state, row.lost) == ("unknown", broken == "session")
    assert steps(row) == [(0, "backup", "ok"), (1, "migrate", "ok")]
    assert Alert.objects.filter(kind__startswith="deploy.", resolved_at__isnull=True).exists()


def test_a_failure_to_save_is_logged_and_changes_nothing(deployer, clock, world, fake, monkeypatch, caplog):
    row = to_queued(deployer, clock, fake, world)
    tried = []

    def broken(*args):
        tried.append(args)
        raise OperationalError(f"DETAIL: {SECRET}")

    monkeypatch.setattr(services, "save_live_steps", broken)

    def talk(on_output):
        for _ in range(live_steps.MAX_FAILURES + 3):
            on_output(text(line("preflight", output=SECRET), SECRET))
        assert eventually(lambda: len(tried) == live_steps.MAX_FAILURES)

    server(monkeypatch, talk)
    with caplog.at_level(logging.DEBUG):
        deploy_jobs.run(str(row.pk))
    row.refresh_from_db()
    assert (row.state, row.pull_access_revoked) == ("verifying", True)
    assert [name for _, name, _ in steps(row)] == ["preflight", "backup", "switch", "verify", "prune"]
    assert "a live step was not saved (OperationalError)" in caplog.text and SECRET not in caplog.text


def test_a_save_that_hangs_never_delays_the_run(deployer, clock, world, fake, monkeypatch):
    row = to_queued(deployer, clock, fake, world)
    entered, release = threading.Event(), threading.Event()
    real = services.save_live_steps

    def hanging(*args):
        entered.set()
        assert release.wait(20)
        return real(*args)

    monkeypatch.setattr(services, "save_live_steps", hanging)

    def talk(on_output):
        on_output(text(line("lock"), line("images")))
        assert entered.wait(15)
        on_output(text(line("backup")))

    server(monkeypatch, talk)
    try:
        deploy_jobs.run(str(row.pk))  # returns while the save still hangs
        row.refresh_from_db()
        final = steps(row)
        assert row.state == "verifying" and len(final) == 5
    finally:
        release.set()
    _join()
    assert steps(row) == final  # the late save found the run over and wrote nothing


def _join():
    for thread in threading.enumerate():
        if thread.name == "live-steps":
            thread.join(20)


def test_a_worker_that_dies_leaves_the_run_as_recoverable_as_before(deployer, clock, world, fake, monkeypatch):
    row = to_queued(deployer, clock, fake, world)

    class Killed(BaseException):
        pass

    def running(**kwargs):
        kwargs["on_output"](text(line("preflight"), line("switch")))
        assert eventually(lambda: len(steps(row)) == 2)
        raise Killed

    monkeypatch.setattr(transport, "run", running)
    with pytest.raises(Killed):
        deploy_jobs.run(str(row.pk))
    _join()
    row.refresh_from_db()
    assert row.state == "running" and len(steps(row)) == 2
    services.tick(timezone.now() + services.RUN_LIMIT + timedelta(minutes=1))
    row.refresh_from_db()
    assert (row.state, row.result, row.pull_access_revoked) == ("unknown", "no_result", False)
    assert Alert.objects.filter(kind="deploy.failed").count() == 1
    assert services.save_live_steps(row.pk, 2, [_step("verify")]) is False  # over: nothing is added
    assert len(steps(row)) == 2
    deployer.step_up(clock, "deploy.reconcile")
    assert deployer.send("post", f"/api/deployments/{row.pk}/reconcile/").status_code == 202


def _step(name):
    from deployments.exitmap import Step

    return Step(name, "ok", 0, 5)


def test_only_a_running_deployment_takes_a_step_and_a_locked_one_is_never_waited_for(
    deployer, clock, world, fake
):  # fmt: skip
    row = to_queued(deployer, clock, fake, world)
    assert services.save_live_steps(row.pk, 0, [_step("backup")]) is False  # queued: not running yet
    Deployment.objects.filter(pk=row.pk).update(state="running", started_at=timezone.now())
    assert services.save_live_steps(row.pk, 0, [_step("backup")]) is True
    assert services.save_live_steps(row.pk, 0, [_step("backup"), _step("switch")]) is True  # saved again: no error
    assert steps(row) == [(0, "backup", "ok"), (1, "switch", "ok")]
    failed = []

    def other():
        started = time.monotonic()
        try:
            services.save_live_steps(row.pk, 2, [_step("verify")])
        except OperationalError:
            failed.append(time.monotonic() - started)
        finally:
            connection.close()

    with transaction.atomic():
        services._lock(row.pk)  # the final write, or the tick, at work
        thread = threading.Thread(target=other)
        thread.start()
        thread.join(10)
    assert failed and failed[0] < 5
    assert len(steps(row)) == 2


def test_no_raw_text_is_stored_and_a_flood_is_bounded(deployer, clock, world, fake, monkeypatch, caplog):
    row = to_queued(deployer, clock, fake, world)
    during = []

    def talk(on_output):
        on_output(text(SECRET, line(SECRET, SECRET, output=SECRET, extra=SECRET), "[" * 3000))
        assert eventually(lambda: len(steps(row)) == 1)
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM deployments_deploymentstep")
            during.append(repr(cursor.fetchall()))
        for _ in range(300):
            on_output(text(*[line("images")] * 100))
        assert eventually(lambda: len(steps(row)) == 64 or not _alive())

    server(monkeypatch, talk)
    with caplog.at_level(logging.DEBUG):
        deploy_jobs.run(str(row.pk))
    assert "other" in during[0] and SECRET not in during[0] and SECRET not in caplog.text
    row.refresh_from_db()
    assert row.state == "verifying" and len(steps(row)) == 5


def _alive() -> bool:
    return any(thread.name == "live-steps" for thread in threading.enumerate())


def test_feed_stops_at_its_limit_and_after_the_end():
    live = live_steps.LiveSteps("unused")
    live.close()
    live.feed(b"x")
    assert live._thread is None  # closed: nothing starts
    live = live_steps.LiveSteps("unused")
    live._fed = live_steps.MAX_BYTES
    live.feed(b"x")
    assert live._thread is None
