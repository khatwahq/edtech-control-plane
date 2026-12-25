"""The alert for a screen that goes off while the client's features file needs it (monitoring.screens), through the
ingest endpoint with faked ``edtech-report/3`` reports."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.utils import timezone

from deployments.models import FeatureDelivery
from features import screens as rule
from features.models import FeatureFile, SigningRequest
from fleet.models import MaintenanceWindow, Server
from monitoring import screens, services
from monitoring.models import ReportSample, ServerHealth
from notifications.models import Alert

from .conftest import make_server
from .test_ingest import post, report
from .test_rules import T0, agent, bearer, now, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
V2 = json.loads((Path(__file__).parents[2] / "monitoring/schema/report-v2.json").read_text())
V3 = json.loads((Path(__file__).parents[2] / "monitoring/schema/report-v3.json").read_text())
ON = {"student_v2": True, "staff_v2": True}
STAFF_OFF = {"student_v2": True, "staff_v2": False}


def ui(flags):
    def change(body):
        kept = {key: body[key] for key in ("server", "stream", "seq", "sent_at", "age_s", "late")}
        body.update({**V3, **kept, "release": {**V3["release"], "ui": flags}})

    return change


def as_v2(body):
    kept = {key: body[key] for key in ("server", "stream", "seq", "sent_at", "age_s", "late")}
    body.update({**V2, **kept})


ANSWERS = {"confirmed": ("confirmed", "installed"), "failed": ("refused", "installer_refused")}


def signed(client, enabled, version=100, state="confirmed"):
    """A file of the client in ``state``: confirmed by, or refused by, each of its servers; ``signed``: not sent."""
    request = SigningRequest.objects.create(client=client, kind="sign", state="signed")  # guard: unscoped-ok: test
    file = FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=client, version=version, issued_at=timezone.now(), enabled=enabled, request=request,
        expires_at=timezone.now() + timedelta(days=30),
        content=b"test-only", sha256="0" * 64, state=state, signer_fingerprint="x",
    )  # fmt: skip
    for one in Server.objects.filter(client=client) if state in ANSWERS else ():  # guard: unscoped-ok: test
        answered(file, one, *ANSWERS[state])
    return file


def answered(file, server, state, result=""):  # noqa: F811
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
        file=file, client=file.client, server=server, trigger="manual", state=state, result=result
    )


def alerts(server) -> list[Alert]:  # noqa: F811
    rows = Alert.objects.filter(kind=services.SCREENS_OFF, subject_id=server.pk, resolved_at__isnull=True)
    return list(rows)  # guard: unscoped-ok: test


def test_it_opens_when_a_screen_goes_off_and_closes_when_both_are_on(agent, server):  # noqa: F811
    signed(server.client, ["ai_speaking", "exams"])
    agent.send(0, ui(ON))
    assert alerts(server) == []
    agent.send(1, ui(STAFF_OFF))
    (alert,) = alerts(server)
    assert alert.severity == "warning" and alert.subject_type == "server" and alert.audience == ""
    assert "the new staff screens off" in alert.text and "student" not in alert.text
    assert "AI speaking review" in alert.text and server.label in alert.text
    agent.send(2, ui(STAFF_OFF))
    assert [row.pk for row in alerts(server)] == [alert.pk]
    agent.send(3, ui(ON))
    assert alerts(server) == []


def test_a_file_that_failed_on_every_server_opens_nothing_and_closes_nothing_that_is_held(agent, server):  # noqa: F811
    signed(server.client, ["ai_speaking", "exams"], version=100, state="failed")
    agent.send(0, ui(STAFF_OFF))
    assert alerts(server) == []  # no server has it
    signed(server.client, ["ai_speaking", "exams"], version=101)
    signed(server.client, ["exams"], version=102, state="failed")
    agent.send(1, ui(STAFF_OFF))
    assert len(alerts(server)) == 1  # the confirmed file still runs


def test_flags_that_are_not_known_neither_open_nor_close_it(agent, server):  # noqa: F811
    signed(server.client, ["ai_speaking", "exams"])
    agent.send(0, ui(None))
    agent.send(1)  # a /1 report
    assert alerts(server) == []
    agent.send(2, ui(STAFF_OFF))
    agent.send(3, ui(None))
    agent.send(4)
    assert len(alerts(server)) == 1


@pytest.mark.parametrize("newest", [ON, STAFF_OFF], ids=["on", "off"])
@pytest.mark.parametrize("older", ["v2", STAFF_OFF, ON], ids=["v2", "v3_off", "v3_on"])
def test_an_older_report_arriving_later_changes_neither_the_flags_nor_the_alert(
    client, agent, server, bearer, now, monkeypatch, newest, older  # noqa: F811
):  # fmt: skip
    """After a platform update the agent may still send spooled ``/2`` reports next to new ``/3`` ones."""
    signed(server.client, ["ai_speaking", "exams"])
    agent.send(0, ui(newest))
    before = [(row.pk, row.times_seen) for row in alerts(server)]
    assert len(before) == (newest is not ON)
    monkeypatch.setattr(screens, "timezone", SimpleNamespace(now=now))

    def spooled(seq, **changes):
        body = report(server, seq, at=now.now, late=True, age=600)
        (as_v2 if older == "v2" else ui(older))(body)
        body.update(changes)
        assert post(client, bearer, body).status_code == 204

    now.now = T0 + timedelta(minutes=2)
    spooled(2)  # late: captured before the newest one, whatever its sequence number
    spooled(2, late=False)  # a number already seen: ignored
    assert ReportSample.objects.filter(server=server).count() == 2  # guard: unscoped-ok: test
    assert screens.of_client(server.client_id) == [newest]
    assert (rule.problem(server.client_id, ["ai_speaking"]) == "") is (newest is ON)  # may be turned on, or not
    assert [(row.pk, row.times_seen) for row in alerts(server)] == before


def test_it_closes_when_the_feature_is_gone_even_with_flags_not_known(agent, server):  # noqa: F811
    signed(server.client, ["ai_speaking", "exams"])
    agent.send(0, ui(STAFF_OFF))
    assert len(alerts(server)) == 1
    file = signed(server.client, ["exams"], version=101, state="signed")
    agent.send(1, ui(None))
    assert len(alerts(server)) == 1  # not sent yet: the server still runs the first one
    answered(file, server, "unknown", "lost")
    agent.send(2, ui(None))
    assert len(alerts(server)) == 1  # it may run either
    answered(file, server, "confirmed", "installed")
    agent.send(3, ui(None))
    assert alerts(server) == []


@pytest.mark.parametrize("newer_state", ["confirmed", "delivered"])
def test_each_server_is_judged_by_its_own_file(agent, server, newer_state):  # noqa: F811
    """The server refused the newer file without the feature, another one took it; and the other way round."""
    other = make_server(client=server.client, label="other-server")
    signed(server.client, ["ai_speaking", "exams"])
    without = signed(server.client, ["exams"], version=101, state="signed")
    FeatureFile.objects.filter(pk=without.pk).update(state=newer_state)  # guard: unscoped-ok: test
    answered(without, server, "refused", "installer_refused")
    answered(without, other, "confirmed", "installed")
    agent.send(0, ui(STAFF_OFF))
    assert len(alerts(server)) == 1
    screens.watch(other, {"release": {"ui": STAFF_OFF}})
    assert alerts(other) == []
    again = signed(server.client, ["ai_speaking", "exams"], version=102, state="signed")
    answered(without, server, "confirmed", "installed")
    answered(again, server, "refused", "installer_refused")
    answered(again, other, "confirmed", "installed")
    agent.send(1, ui(STAFF_OFF))
    assert alerts(server) == []
    screens.watch(other, {"release": {"ui": STAFF_OFF}})
    assert len(alerts(other)) == 1


def test_a_server_that_missed_newer_files_is_judged_by_the_superseded_one_it_runs(agent, server):  # noqa: F811
    file = signed(server.client, ["ai_speaking", "exams"])
    FeatureFile.objects.filter(pk=file.pk).update(state="superseded")  # guard: unscoped-ok: test
    signed(server.client, ["exams"], version=101, state="signed")
    agent.send(0, ui(STAFF_OFF))
    assert len(alerts(server)) == 1


def test_a_client_without_the_feature_or_a_file_opens_nothing(agent, server):  # noqa: F811
    agent.send(0, ui(STAFF_OFF))
    signed(server.client, ["exams"])
    agent.send(1, ui(STAFF_OFF))
    assert alerts(server) == []


def test_it_is_not_muted_in_maintenance_and_ends_when_the_server_leaves_service(agent, server):  # noqa: F811
    signed(server.client, ["ai_speaking", "exams"])
    server.status = "maintenance"
    server.save(update_fields=["status"])
    MaintenanceWindow.objects.create(  # guard: unscoped-ok: test setup
        server=server, started_at=T0, planned_end=T0 + timedelta(hours=2), reason="Planned work"
    )
    agent.send(0, ui(STAFF_OFF))
    assert len(alerts(server)) == 1
    server.status = "decommissioned"
    server.save(update_fields=["status"])
    services._sweep_others(set(), T0)
    assert alerts(server) == []


def test_the_reader_answers_one_entry_per_server_in_service(agent, server):  # noqa: F811
    agent.send(0, ui(STAFF_OFF))
    make_server(client=server.client, status="maintenance")
    make_server(client=server.client, status="planned")
    row = ServerHealth.objects.filter(server=server)  # guard: unscoped-ok: test
    row.update(last_report_at=timezone.now())
    assert sorted(screens.of_client(server.client_id), key=str) == [None, STAFF_OFF]
    row.update(last_report_at=timezone.now() - services.SILENT_STATE)
    assert screens.of_client(server.client_id) == [None, None]
