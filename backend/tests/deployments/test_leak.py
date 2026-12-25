"""The per-deploy registry pull password never leaks (remote/deploy_jobs.py, decision 34): on every way a run can end
(success, a failed run, an exception, the soft time limit, a lost session, a revoke that is not confirmed) and with a
hostile server that echoes the password back in a step line's output, in the result line, or in an error, it is
never in a log record, any table of any app, the registry's files, the API, or the process's stdout and stderr. A
negative control plants a value in each of those places and checks the scan finds it there. SSH and Zot are faked."""

from __future__ import annotations

import json
import logging
import sys

import pytest
from billiard.exceptions import SoftTimeLimitExceeded
from django.apps import apps
from django.db import connection

from deployments import serializers, services
from deployments.models import DeployEvent
from remote import registry, transport

from .conftest import line, result, run, to_queued

PATHS = (
    "success", "failure", "exception", "soft_timeout", "lost", "not_confirmed", "echo_in_step_output",
    "echo_in_result_line", "echo_in_error",
)  # fmt: skip


def _echoing(fake, how):
    """A hostile server: whatever deploy.sh got on stdin comes back where the panel reads."""

    def hostile(**kwargs):
        fake.calls.append(kwargs)
        echoed = kwargs["stdin"].decode().strip()
        if how == "echo_in_error":
            kwargs["on_output"](f"{echoed}\n".encode())  # the live steps see it first (remote.live_steps)
            raise RuntimeError(f"the server said {echoed}")
        if how == "echo_in_step_output":
            lines = [line("preflight", output=echoed), line(echoed, echoed, output=f"login {echoed}"),
                     result("deployed", 0)]  # fmt: skip
        else:
            lines = [line("preflight"), echoed,
                     json.dumps({"step": "result", "status": echoed, "version": echoed, "previous": echoed,
                                 "exit_code": 0, "output": echoed})]  # fmt: skip
        kwargs["on_output"]("".join(f"{one}\n" for one in lines).encode())
        return transport.Outcome(0, lines, False, 5)

    return hostile


def _not_confirmed(slug, password=None):
    raise registry.RegistryRefused("revoke_not_confirmed")


def _found(needle: str, caplog, capfd, fake_zot, deployer, row) -> set[str]:
    """Every place the needle is in: a log record, any table of any app, the registry's files, the API, or the
    process's stdout and stderr (read at the file descriptors, so a print or a log handler's output counts)."""
    places = set()
    for record in caplog.records:
        if needle in record.getMessage() or needle in str(record.args):
            places.add("log")
        if record.exc_info is not None and needle in str(record.exc_info[1]):
            places.add("log")
    with connection.cursor() as cursor:  # every table of every app
        for model in apps.get_models():
            cursor.execute(f"SELECT * FROM {connection.ops.quote_name(model._meta.db_table)}")  # noqa: S608
            if any(needle in repr(r) for r in cursor.fetchall()):
                places.add(f"table:{model._meta.label}")
    for path in fake_zot.directory.iterdir():
        if needle in path.read_text(errors="replace"):
            places.add("registry")
    for url in (f"/api/deployments/{row.pk}/", f"/api/clients/{row.client_id}/deployments/"):
        if needle in deployer.get(url).content.decode():
            places.add("api")
    out, err = capfd.readouterr()
    capfd.seen = getattr(capfd, "seen", "") + out + err  # readouterr consumes: keep what was read for later needles
    if needle in capfd.seen:
        places.add("output")
    return places


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize("how", PATHS)
def test_the_password_never_leaks(deployer, clock, world, fake, fake_zot, seen, caplog, capfd, monkeypatch, how):
    caplog.set_level(logging.DEBUG)
    row = to_queued(deployer, clock, fake, world)
    if how == "not_confirmed":
        monkeypatch.setattr(registry, "revoke", _not_confirmed)
    if how.startswith("echo_"):
        monkeypatch.setattr(transport, "run", _echoing(fake, how))
    elif how in ("exception", "soft_timeout"):
        fake.raises = RuntimeError("boom") if how == "exception" else SoftTimeLimitExceeded()
    if how == "failure":
        row = run(fake, row, [line("backup", "failed", 10), result("aborted", 10)], 10)
    elif how == "lost":
        row = run(fake, row, [line("switch")], lost=True)
    else:
        row = run(fake, row)
    services.chain_events()
    services.tick()
    (password,) = seen
    assert password in fake.calls[-1]["stdin"]  # it did reach the (fake) server, and only there
    assert row.pull_access_revoked is (how != "not_confirmed")
    text = password.decode()
    for needle in (text, text[:16], text[-16:]):  # the whole password, and any long piece of it
        assert _found(needle, caplog, capfd, fake_zot, deployer, row) == set()


PLANTED = "sentinel-planted-" + "q" * 23  # a stand-in for the password; never a real value


def _plant_log(row, fake_zot, monkeypatch):
    logging.getLogger("remote.deploy_jobs").error("a careless line: %s", PLANTED)


def _plant_column(row, fake_zot, monkeypatch):
    # a column the API never shows: only the table scan can find it
    DeployEvent.objects.filter(deployment=row).update(alert_text=PLANTED)  # guard: unscoped-ok: a test's plant


def _plant_registry_file(row, fake_zot, monkeypatch):
    (fake_zot.directory / "htpasswd.bak").write_text(f"client-a:{PLANTED}\n")


def _plant_api_answer(row, fake_zot, monkeypatch):
    # in the answer only, never in a table
    monkeypatch.setattr(serializers.DeploymentSerializer, "get_confirm_until", lambda self, r: PLANTED)


def _plant_stdout(row, fake_zot, monkeypatch):
    print(f"debug {PLANTED}")


def _plant_stderr(row, fake_zot, monkeypatch):
    sys.stderr.write(f"debug {PLANTED}\n")


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize(
    ("plant", "where"),
    [
        (_plant_log, "log"),
        (_plant_column, "table:deployments.DeployEvent"),
        (_plant_registry_file, "registry"),
        (_plant_api_answer, "api"),
        (_plant_stdout, "output"),
        (_plant_stderr, "output"),
    ],
    ids=["log", "column", "registry-file", "api", "stdout", "stderr"],
)
def test_the_scan_finds_a_planted_value_in_each_place(
    deployer, clock, world, fake, fake_zot, seen, caplog, capfd, monkeypatch, plant, where
):
    """The negative control (PR #60 review note 2): a scan that cannot find anything proves nothing. A value planted in
    one place is found there, by the very scan the test above uses."""
    caplog.set_level(logging.DEBUG)
    row = run(fake, to_queued(deployer, clock, fake, world))
    services.chain_events()
    assert _found(PLANTED, caplog, capfd, fake_zot, deployer, row) == set()  # nothing before the plant
    plant(row, fake_zot, monkeypatch)
    found = _found(PLANTED, caplog, capfd, fake_zot, deployer, row)
    assert where in found, found
    if where in ("table:deployments.DeployEvent", "api"):
        assert found == {where}  # the column is not in the API, and the API's value is not in a table
