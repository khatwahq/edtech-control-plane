"""The per-deploy registry pull password never leaks (remote/deploy_jobs.py, decision 34): on every way a run can end
(success, a failed run, an exception, the soft time limit, a lost session, a revoke that is not confirmed) and with a
hostile server that echoes the password back in a step line's output, in the result line, or in an error, it is
never in a log record, any table of any app, the registry's files or the API. SSH and Zot are faked."""

from __future__ import annotations

import json
import logging

import pytest
from billiard.exceptions import SoftTimeLimitExceeded
from django.apps import apps
from django.db import connection

from deployments import services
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
            raise RuntimeError(f"the server said {echoed}")
        if how == "echo_in_step_output":
            lines = [line("preflight", output=echoed), line(echoed, echoed, output=f"login {echoed}"),
                     result("deployed", 0)]  # fmt: skip
        else:
            lines = [line("preflight"), echoed,
                     json.dumps({"step": "result", "status": echoed, "version": echoed, "previous": echoed,
                                 "exit_code": 0, "output": echoed})]  # fmt: skip
        return transport.Outcome(0, lines, False, 5)

    return hostile


def _not_confirmed(slug, password=None):
    raise registry.RegistryRefused("revoke_not_confirmed")


def _assert_nowhere(needle: str, caplog, fake_zot, deployer, row) -> None:
    for record in caplog.records:
        assert needle not in record.getMessage() and needle not in str(record.args), record.name
        assert record.exc_info is None or needle not in str(record.exc_info[1])
    with connection.cursor() as cursor:  # every table of every app
        for model in apps.get_models():
            cursor.execute(f"SELECT * FROM {connection.ops.quote_name(model._meta.db_table)}")  # noqa: S608
            assert all(needle not in repr(r) for r in cursor.fetchall()), model._meta.label
    for path in fake_zot.directory.iterdir():
        assert needle not in path.read_text(errors="replace")
    for url in (f"/api/deployments/{row.pk}/", f"/api/clients/{row.client_id}/deployments/"):
        assert needle not in deployer.get(url).content.decode()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize("how", PATHS)
def test_the_password_never_leaks(deployer, clock, world, fake, fake_zot, seen, caplog, monkeypatch, how):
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
        _assert_nowhere(needle, caplog, fake_zot, deployer, row)
