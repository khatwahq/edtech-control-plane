"""A client's stage and the uat -> live transition (deployments.golive; PHASES.md, "Gate: first live client";
SECURITY_AND_PERMISSIONS.md §4.4): the live gate's ONE check list (read by the client page, run again by the
transition), the refusals (a check failing, no permission, no step-up, a stale version, a wrong slug), the transition
and its audit event and Owners' notice once every check passes (only reachable here with the two closed checks opened
by the test), Back to UAT never offered, and the deploy pre-checks unchanged: a live client is still refused
``live_gate_closed``. Neutral names only; no server is reached."""

from __future__ import annotations

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from accounts.services import STEP_UP_PURPOSES
from audit.models import AuditEvent
from core.security import constant_time_equals
from deployments import golive, prechecks
from deployments.exceptions import CheckRefused
from fleet.models import Client
from monitoring.models import BackupRun
from tests.fleet.conftest import make_client, make_release, make_server, version_of
from tests.guards import scanners
from tests.rbac import conftest as rbac_conftest
from tests.rbac.conftest import sign_in

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture
commit_per_request = rbac_conftest.commit_per_request  # a fixture: on_commit callbacks run at each request's end
owner = rbac_conftest.owner  # a fixture: an Owner, who is told
pytestmark = pytest.mark.django_db
KEYS = ["stage_uat", "may_receive_updates", "server_running", "offsite_backup", "uat_signoff", "image_integrity"]
MANAGER = {"clients.manage": "all", "servers.view": "all"}


@pytest.fixture
def manager(clock):
    return sign_in(clock, "go.live@example.test", MANAGER)


@pytest.fixture
def gate_open(monkeypatch):
    """Opens the two checks closed in code (P10 and the UAT sign-off), to reach the transition in a test only."""
    monkeypatch.setattr(golive, "image_integrity_gate_open", lambda: True)
    monkeypatch.setattr(golive, "uat_signoff_recorded", lambda client: True)


def backup(server, *, hours_ago=1, ok=True, kind="offsite") -> BackupRun:
    stamp = timezone.now() - timedelta(hours=hours_ago)
    return BackupRun.objects.create(server=server, kind=kind, stamp=stamp, ok=ok, reported_at=stamp)


def ready_client(**fields) -> Client:
    """A UAT client with a ready server running a release and an off-site backup from an hour ago."""
    client = make_client(**fields)
    server = make_server(client=client, status="ready", installed_release=make_release(),
                         installed_recorded_at=timezone.now())  # fmt: skip
    backup(server)
    return client


def gate(actor, client) -> dict:
    response = actor.get(f"/api/clients/{client.pk}/go-live/")
    assert response.status_code == 200, response.content
    return response.json()


def checks(actor, client) -> dict[str, dict]:
    return {row["key"]: row for row in gate(actor, client)["checks"]}


def go_live(actor, clock, client, *, version=1, confirm=None, step_up=True):
    if step_up:
        actor.step_up(clock, golive.PURPOSE)
    data = {"confirm": client.slug if confirm is None else confirm} | ({} if version is None else {"version": version})
    return actor.send("post", f"/api/clients/{client.pk}/go-live/", data)


def stage_of(client) -> str:
    return Client.objects.filter(pk=client.pk).values_list("stage", flat=True).get()


def went_live(outcome=None) -> list[AuditEvent]:
    rows = AuditEvent.objects.filter(action="client.went_live").order_by("seq")
    return list(rows if outcome is None else rows.filter(outcome=outcome))


# --- the check list ---------------------------------------------------------------------------------------------------


def test_the_check_list_today_names_the_two_closed_checks(manager):
    client = ready_client()
    body = gate(manager, client)
    assert [row["key"] for row in body["checks"]] == KEYS
    assert (body["client"], body["stage"], body["version"], body["met"]) == (str(client.pk), "uat", 1, False)
    passed = {row["key"]: row["ok"] for row in body["checks"]}
    assert passed == {"stage_uat": True, "may_receive_updates": True, "server_running": True, "offsite_backup": True,
                      "uat_signoff": False, "image_integrity": False}  # fmt: skip
    rows = {row["key"]: row for row in body["checks"]}
    assert rows["image_integrity"]["reason"].startswith(
        "Image-integrity gate (P10) not enabled yet: an owner decision."
    )
    assert "cannot record" in rows["uat_signoff"]["reason"]
    assert all(row["label"] and row["reason"] for row in body["checks"])
    assert body["back_to_uat"] == {"allowed": False, "reason": golive.BACK_TO_UAT_REASON}


def test_every_client_reader_sees_it_and_only_they(clock):
    client = ready_client()
    viewer = sign_in(clock, "viewer@example.test", {"clients.view": "all"})
    rows = checks(viewer, client)
    # no server reader: the server checks fail and say why (the person could not go live either)
    for key in ("server_running", "offsite_backup"):
        assert rows[key]["ok"] is False and "servers.view" in rows[key]["reason"]
    servers_only = sign_in(clock, "servers.only@example.test", {"servers.view": "all"})
    assert servers_only.get(f"/api/clients/{client.pk}/go-live/").status_code == 403
    assert viewer.get(f"/api/clients/{make_client().pk}/go-live/").status_code == 200
    assert viewer.get("/api/clients/00000000-0000-0000-0000-000000000000/go-live/").status_code == 404


def test_the_server_checks_fail_with_their_reasons(manager):
    bare = make_client()
    rows = checks(manager, bare)
    assert not rows["server_running"]["ok"]
    assert rows["server_running"]["reason"] == "The client has no server in service."
    assert not rows["offsite_backup"]["ok"]

    client = make_client()
    planned = make_server(client=client, status="planned")  # not in service: does not count
    backup(planned)
    stale = make_server(client=client, status="ready", label="server-stale")
    backup(stale, hours_ago=49)  # older than 48 hours
    backup(stale, hours_ago=1, kind="nightly")  # another kind does not count
    failed = make_server(client=client, status="maintenance", label="server-failed")
    backup(failed, ok=False)  # a failed copy does not count
    make_server(client=client, status="ready", archived_at=timezone.now(), label="server-archived")
    rows = checks(manager, client)
    assert not rows["server_running"]["ok"] and "deploy the client first" in rows["server_running"]["reason"]
    assert not rows["offsite_backup"]["ok"]
    assert rows["offsite_backup"]["reason"] == (
        "No ok off-site backup in the last 48 hours on server-failed, server-stale."
    )
    backup(stale)
    backup(failed)
    assert checks(manager, client)["offsite_backup"]["ok"] is True


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"status": "suspended"}, "The client is suspended."),
        ({"status": "archived"}, "The client is archived."),
        ({"support_until": "2000-01-01", "support_policy": "stop"}, "Support has ended"),
    ],
)
def test_a_client_that_may_not_receive_updates_fails(manager, fields, reason):
    row = checks(manager, ready_client(**fields))["may_receive_updates"]
    assert row["ok"] is False and row["reason"].startswith(reason)


# --- the transition: refused while the gate is not met (today: always) ------------------------------------------------


def test_go_live_is_refused_today_and_nothing_changes(manager, clock, commit_per_request, owner):
    client = ready_client()
    response = go_live(manager, clock, client)
    assert response.status_code == 409, response.content
    body = response.json()
    assert body["code"] == "live_gate_not_met"
    assert body["failing"] == ["uat_signoff", "image_integrity"]
    assert "Image-integrity gate (P10) not enabled yet" in body["message"]
    assert stage_of(client) == "uat" and version_of(client) == 1
    (event,) = went_live()
    assert (event.outcome, event.details, event.target_id) == ("refused", {"refusal": "live_gate_not_met"},
                                                               str(client.pk))  # fmt: skip
    assert not [message for message in mail.outbox if "is live" in message.subject]


def test_a_failing_check_refuses_even_with_the_closed_ones_open(manager, clock, gate_open):
    client = ready_client(status="suspended")
    response = go_live(manager, clock, client)
    assert (response.status_code, response.json()["code"]) == (409, "live_gate_not_met")
    assert response.json()["failing"] == ["may_receive_updates"]
    assert stage_of(client) == "uat"


# --- the transition once every check passes (the closed checks opened by the test) ------------------------------------


def test_go_live_sets_live_audits_and_tells_every_owner(manager, clock, gate_open, commit_per_request, owner):
    client = ready_client()
    assert gate(manager, client)["met"] is True
    response = go_live(manager, clock, client)
    assert response.status_code == 200, response.content
    assert response.json() == {"client": {"id": str(client.pk), "stage": "live", "version": 2}}
    assert stage_of(client) == "live" and version_of(client) == 2
    (event,) = went_live()
    assert (event.outcome, event.actor_id, event.target_type) == ("success", manager.user.pk, "client")
    assert event.details == {"previous_stage": "uat", "checks": KEYS}
    (notice,) = [message for message in mail.outbox if message.subject.endswith(f"{client.name} is live")]
    assert client.slug in notice.body and "go.live@example.test" in notice.body
    # once live, the page shows it, Back to UAT is still not offered, and a second go live is refused
    body = gate(manager, client)
    assert body["stage"] == "live" and body["met"] is False and body["back_to_uat"]["allowed"] is False
    again = go_live(manager, clock, client, version=2)
    assert (again.status_code, again.json()["code"]) == (409, "already_live")


def test_no_step_up_is_refused(manager, clock, gate_open):
    client = ready_client()
    response = go_live(manager, clock, client, step_up=False)
    assert (response.status_code, response.json()["code"]) == (403, "step_up_required")
    assert stage_of(client) == "uat"
    assert [event.details for event in went_live("refused")] == [{"refusal": "step_up_required"}]


def test_a_step_up_for_another_purpose_is_refused(manager, clock, gate_open):
    client = ready_client()
    manager.step_up(clock, "clients.suspend")
    response = go_live(manager, clock, client, step_up=False)
    assert (response.status_code, response.json()["code"]) == (403, "step_up_required")
    assert stage_of(client) == "uat"


def test_without_clients_manage_it_is_refused(clock, gate_open):
    client = ready_client()
    viewer = sign_in(clock, "viewer@example.test", {"clients.view": "all", "servers.view": "all"})
    response = go_live(viewer, clock, client)
    assert response.status_code == 403
    assert stage_of(client) == "uat"


def test_a_manager_without_a_server_reader_cannot_go_live(clock, gate_open):
    client = ready_client()
    no_servers = sign_in(clock, "no.servers@example.test", {"clients.manage": "all"})
    response = go_live(no_servers, clock, client)
    assert (response.status_code, response.json()["code"]) == (409, "live_gate_not_met")
    assert response.json()["failing"] == ["server_running", "offsite_backup"]
    assert stage_of(client) == "uat"


def test_a_stale_or_missing_version_is_refused(manager, clock, gate_open):
    client = ready_client()
    Client.objects.filter(pk=client.pk).update(version=2, notes="changed meanwhile")
    stale = go_live(manager, clock, client, version=1)
    assert (stale.status_code, stale.json()["code"]) == (409, "stale_version")
    assert stale.json()["version"] == 2 and stale.json()["current"] == {"version": 2, "stage": "uat"}
    missing = go_live(manager, clock, client, version=None)
    assert (missing.status_code, missing.json()["code"]) == (428, "version_required")
    assert stage_of(client) == "uat" and version_of(client) == 2
    assert [event.details for event in went_live("refused")] == [{"refusal": "stale_version"}]


def test_the_slug_must_be_typed_exactly(manager, clock, gate_open):
    client = ready_client()
    for typed in ("", "wrong", client.slug.upper()):
        response = go_live(manager, clock, client, confirm=typed)
        assert response.status_code == 400, typed
        assert stage_of(client) == "uat"
    assert go_live(manager, clock, client, confirm=f"  {client.slug} ").status_code == 200


def test_unknown_fields_and_a_stage_edit_are_refused(manager, clock, gate_open):
    client = ready_client()
    manager.step_up(clock, golive.PURPOSE)
    response = manager.send("post", f"/api/clients/{client.pk}/go-live/",
                            {"version": 1, "confirm": client.slug, "stage": "live"})  # fmt: skip
    assert response.status_code == 400
    assert manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "stage": "live"}).status_code == 400
    assert stage_of(client) == "uat"


# --- Back to UAT, the step-up purpose, the only writer of live, and the deploy pre-checks -----------------------------


def test_back_to_uat_is_never_offered(manager, clock):
    live = ready_client(stage="live")
    body = gate(manager, live)
    assert body["back_to_uat"] == {"allowed": False, "reason": golive.BACK_TO_UAT_REASON}
    manager.step_up(clock, golive.PURPOSE)
    for path in ("back-to-uat", "go-uat", "stage"):
        assert manager.send("post", f"/api/clients/{live.pk}/{path}/", {"version": 1}).status_code == 404
    assert stage_of(live) == "live"


def test_the_step_up_purpose_is_registered_and_the_backup_limit_is_monitorings():
    from monitoring.rules import OFFSITE_LIMIT

    assert golive.PURPOSE in STEP_UP_PURPOSES and golive.PERMISSION == "clients.manage"
    assert golive.OFFSITE_FRESH == OFFSITE_LIMIT


def test_only_the_transition_writes_live():
    """SECURITY_AND_PERMISSIONS.md §4.4: ``uat -> live`` is the only writer of ``live`` in the application (the demo
    seeds create their own made-up clients and are not a code path of the panel)."""
    writes = re.compile(r"stage\s*=\s*(Client\.Stage\.LIVE|Stage\.LIVE|[\"']live[\"'])")
    found = []
    for path in scanners.app_python_files():
        if path.name in {"demo.py", "panel_demo.py"} or "management" in path.parts:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if writes.search(line):
                found.append(f"{path.relative_to(scanners.BACKEND_ROOT)}:{number}")
    assert [where.split(":")[0] for where in found] == ["deployments/golive.py"]


def test_the_deploy_pre_checks_still_refuse_every_live_client(monkeypatch):
    """The P10 deploy gate is not opened or weakened: ``live_gate_closed`` for every deploy to a live client, whatever
    the live gate's own checks say."""
    monkeypatch.setattr(golive, "image_integrity_gate_open", lambda: True)
    live = make_client(stage="live")
    with pytest.raises(CheckRefused) as refused:
        prechecks.check_person({"deploy.live": "all"}, live)
    assert constant_time_equals("live_gate_closed", refused.value.code)
    assert prechecks._MESSAGES["live_gate_closed"] == (
        "Live clients cannot be deployed to until the image-integrity gate (P10) is in place."
    )
    assert prechecks.permission_for(live) == "deploy.live"
    prechecks.check_person({"deploy.uat": "all"}, make_client())  # a UAT client is not affected


def test_opening_the_gate_needs_the_dangerous_key():
    """A tripwire (review of #151, F2): SECURITY_AND_PERMISSIONS.md §4.4 wants the dangerous ``clients.go_live`` key for
    the transition. While the P10 gate is closed nobody can go live, so ``clients.manage`` is enough; whoever opens it
    must change the key in the same PR (an owner decision)."""
    assert golive.image_integrity_gate_open() is False or golive.PERMISSION == "clients.go_live"
