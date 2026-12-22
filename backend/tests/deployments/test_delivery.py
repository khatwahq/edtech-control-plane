"""Features delivery (PR 3h; design/phase-3.md §3.6, §3.7) with SSH faked (tests/remote's autouse ``fake``): the result
line and its map, a person's delivery (permission, step-up, pre-checks, the ssh-worker's re-check), the file's states,
the automatic deliveries (renewal and its hourly retry, the end of a signing hold), confirmation from the server's
report (present and absent), the renewal alerts, the audit trail and the API. No real server, no network. Test-only
file bytes; neutral names only."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest
from django.utils import timezone

from deployments import delivery, services
from deployments.models import DeliveryEvent, DeployJob, Deployment, FeatureDelivery
from features.models import FeatureFile, RotationFile, SigningRequest
from fleet.models import Client, Server
from monitoring.models import ServerHealth
from notifications.models import Alert
from rbac.models import RolePermission
from remote import feature_jobs, transport
from tests.rbac import conftest as rbac_conftest

from .conftest import add_key, events, make_client, make_release, ready_server, sign_in

commit_per_request = rbac_conftest.commit_per_request  # a fixture: on_commit callbacks run at each request's end
PERMS = {"features.sign": "all", "clients.view": "all", "servers.view": "all"}
CONTENT = b'{\n  "format": "edtech-features/1",\n  "payload": "test-only-payload",\n  "signature": "test-only"\n}\n'
D = FeatureDelivery.State


def running_server(**fields):
    """A ready server that runs a release: a delivery needs one (``server_has_no_release``, GAP 11b)."""
    return ready_server(**{"installed_release": make_release(), "installed_recorded_at": timezone.now(), **fields})


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    """The ssh-worker's task is sent by name; here it is recorded, and the tests run it themselves."""
    calls = []
    monkeypatch.setattr(delivery, "_send", lambda pk: calls.append(str(pk)))
    return calls


@pytest.fixture
def place(db, request):
    request.getfixturevalue("ssh_kek")
    client = make_client(slug="client-a", domain="client-a.example.com")
    server = running_server(client=client)
    add_key(server)
    return client, server


@pytest.fixture
def person(db, clock):
    return sign_in(clock, "deliverer@example.test", PERMS)


def make_file(client, *, kind="sign", version=1_800_000_000, state="signed", content=CONTENT, risky=False,
              held=False, expires_in=timedelta(days=30)) -> FeatureFile:  # fmt: skip
    now = timezone.now()
    request = SigningRequest.objects.create(  # guard: unscoped-ok: test setup
        client=client,
        kind=kind,
        state="signed",
        risky=risky,
        hold_started_at=now - timedelta(hours=1) if held else None,
    )
    return FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=client, version=version, issued_at=now, expires_at=now + expires_in, enabled=["a"], request=request,
        content=content, sha256=hashlib.sha256(content).hexdigest(), state=state, signer_fingerprint="x",
    )  # fmt: skip


def result_line(file, status="installed", *, version=None, sha256=None, reason=None) -> str:
    data = {"step": "features", "status": status, "version": file.version if version is None else version,
            "sha256": file.sha256 if sha256 is None else sha256, "reason": reason}  # fmt: skip
    return json.dumps(data)


def deliver(person, clock, file, *, step_up=True):
    if step_up:
        person.step_up(clock, "features.deliver")
    return person.send("post", f"/api/features/files/{file.pk}/deliver/")


def run(fake, row, lines=None, exit_status=0, lost=False, raises=None) -> FeatureDelivery:
    fake.outcome = transport.Outcome(None if lost else exit_status, lines or [], lost, 9)
    fake.raises = raises
    feature_jobs.install(str(row.pk))
    return FeatureDelivery.objects.get(pk=row.pk)


def one_delivery(**filters) -> FeatureDelivery:
    return FeatureDelivery.objects.get(**filters)  # guard: unscoped-ok: test


def refresh(file) -> FeatureFile:
    return FeatureFile.objects.get(pk=file.pk)  # guard: unscoped-ok: test


def alerts(kind):
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))


def report(server, **block):
    ServerHealth.objects.update_or_create(
        server=server, defaults={"current": {"detail": {"release": {"features": block}}}}
    )


# --- the result line and its map (pure) -------------------------------------------------------------------------------


def test_only_the_one_features_line_is_read():
    lines = ["noise", '{"step": "other"}', json.dumps({"step": "features", "status": "installed", "version": 5,
                                                         "sha256": "a" * 64, "reason": None})]  # fmt: skip
    assert delivery.parse_result(lines) == delivery.Result("installed", 5, "a" * 64, "")
    assert delivery.parse_result(["noise"]) is None
    assert delivery.parse_result([lines[2], lines[2]]) is None  # two result lines: not trusted


@pytest.mark.parametrize(
    ("field", "value", "want"),
    [("status", "done", ("", 5, "a" * 64, "")), ("version", "5", ("installed", None, "a" * 64, "")),
     ("version", True, ("installed", None, "a" * 64, "")), ("sha256", "A" * 64, ("installed", 5, "", "")),
     ("reason", "Bad Reason; rm", ("installed", 5, "a" * 64, "unreadable")),
     ("reason", "below_floor", ("installed", 5, "a" * 64, "below_floor"))],
)  # fmt: skip
def test_each_field_is_checked(field, value, want):
    data = {"step": "features", "status": "installed", "version": 5, "sha256": "a" * 64, field: value}
    assert tuple(vars(delivery.parse_result([json.dumps(data)])).values()) == want


@pytest.mark.parametrize(
    ("exit_status", "lost", "parsed", "want"),
    [
        (0, False, ("installed", 7, "a" * 64, ""), ("confirmed", "installed")),
        (0, False, ("unchanged", 7, "a" * 64, ""), ("confirmed", "unchanged")),
        (0, False, ("installed", 6, "a" * 64, ""), ("failed", "mismatch")),
        (0, False, ("installed", 7, "b" * 64, ""), ("failed", "mismatch")),
        (3, False, ("refused", 7, "a" * 64, "below_floor"), ("refused", "installer_refused")),
        (126, False, None, ("refused", "server_cannot_receive_features")),
        (None, True, None, ("unknown", "lost")),
        (0, False, None, ("unknown", "no_result")),
        (0, False, ("refused", 7, "a" * 64, "x"), ("unknown", "result_disagrees")),
        (5, False, ("installed", 7, "a" * 64, ""), ("unknown", "result_disagrees")),
    ],
)
def test_the_map_never_assumes_success(exit_status, lost, parsed, want):
    result = delivery.Result(*parsed) if parsed else None
    mapped = delivery.map_install(exit_status, lost, result, version=7, sha256="a" * 64)
    assert (mapped.state, mapped.result) == want


def test_a_refusal_is_mapped_by_its_reason_never_its_number():
    for code in (2, 9, 77):
        mapped = delivery.map_install(code, False, delivery.Result("refused", 7, "", "wrong_client"), version=7,
                                      sha256="a" * 64)  # fmt: skip
        assert (mapped.result, mapped.reason) == ("installer_refused", "wrong_client")
    assert delivery.map_install(2, False, delivery.Result("refused", 7, "", ""), version=7, sha256="").reason in (
        "unstated",
    )


# --- a person's delivery ----------------------------------------------------------------------------------------------


def test_a_person_delivers_and_the_installer_confirms(place, person, clock, fake, queued, commit_per_request):
    client, _ = place
    old = make_file(client, version=1_700_000_000, state="confirmed")
    file = make_file(client)
    response = deliver(person, clock, file)
    assert response.status_code == 202, response.content
    row = one_delivery(file=file)
    assert (row.state, row.trigger, row.requested_by_id) == (D.QUEUED, "manual", person.user.pk)
    assert queued == [str(row.pk)]
    row = run(fake, row, ["some output", result_line(file)])
    (call,) = fake.calls
    assert call["command"] == "features install" and call["stdin"] in (CONTENT,)
    assert (row.state, row.result, row.confirmed_via, row.reported_version) == (D.CONFIRMED, "installed", "installer",
                                                                                 file.version)  # fmt: skip
    assert refresh(file).state == "confirmed" and refresh(old).state == "superseded"
    delivery.chain_events()
    (requested,) = events("features.delivery_requested")
    assert requested.details["trigger"] == "manual" and requested.actor_id == person.user.pk
    (sent,) = events("features.file_delivered")
    assert sent.details["state"] == "confirmed" and sent.details["sha256"] == file.sha256
    (confirmed,) = events("features.file_confirmed")
    assert confirmed.details["file_state"] == "confirmed" and confirmed.details["via"] == "installer"
    assert not events("features.file_renewed")  # a person's file is not a renewal


def test_delivering_needs_the_sign_permission_and_a_fresh_step_up(place, clock, fake):
    client, _ = place
    file = make_file(client)
    reader = sign_in(clock, "reader@example.test", {"features.manage": "all", "clients.view": "all"})
    assert deliver(reader, clock, file, step_up=False).status_code == 403
    person = sign_in(clock, "deliverer@example.test", PERMS)
    response = deliver(person, clock, file, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert response.json()["purpose"] == "features.deliver"
    assert not FeatureDelivery.objects.exists()


@pytest.mark.parametrize(
    ("setup", "want"),
    [
        (lambda c, s: Client.objects.filter(pk=c.pk).update(status="archived"), "client_archived"),
        (lambda c, s: Server.objects.filter(pk=s.pk).update(host_hold_until=timezone.now() + timedelta(minutes=9)),
         "host_hold"),
        (lambda c, s: Server.objects.filter(pk=s.pk).update(ssh_host_key_fingerprint=""), "host_key_not_pinned"),
        (lambda c, s: Server.objects.filter(pk=s.pk).update(status="decommissioned"), "no_server"),
    ],
)  # fmt: skip
def test_the_pre_checks_refuse_before_anything_is_created(place, person, clock, fake, setup, want):
    client, server = place
    file = make_file(client)
    setup(client, server)
    response = deliver(person, clock, file)
    assert response.status_code == 409, response.content
    assert response.json()["code"] in (want,)
    (refused,) = events("features.delivery_requested")
    assert refused.outcome == "refused" and refused.details["refusal"] in (want,)
    assert not FeatureDelivery.objects.exists() and fake.calls == []


def test_a_server_without_a_key_is_refused(person, clock, fake, db, ssh_kek):
    client = make_client(slug="client-b", domain="client-b.example.com")
    running_server(client=client)  # no key added
    response = deliver(person, clock, make_file(client))
    assert response.status_code == 409 and response.json()["code"] == "no_ssh_key"


def test_one_job_per_server_a_deployment_or_a_delivery(place, person, clock, fake):
    client, server = place
    file = make_file(client)
    assert deliver(person, clock, file).status_code == 202
    again = deliver(person, clock, file)
    assert again.status_code == 409 and again.json()["code"] == "server_busy"
    FeatureDelivery.objects.update(state=D.REFUSED)
    from tests.fleet.conftest import make_release

    release = make_release("v9.9.9")
    job = DeployJob.objects.create(client=client, release=release, requested_by=person.user, reason="x")
    Deployment.objects.create(job=job, client=client, server=server, release=release, kind="update", stage="uat")
    busy = deliver(person, clock, file)
    assert busy.status_code == 409 and busy.json()["code"] == "server_busy"


def test_a_delivery_on_the_server_makes_a_deploy_wait(place, person, clock):
    from deployments import prechecks

    client, server = place
    file = make_file(client)
    assert deliver(person, clock, file).status_code == 202
    with pytest.raises(services.CheckRefused) as refused:
        prechecks._check_busy(client, server)
    assert refused.value.code in ("server_busy",)


@pytest.mark.parametrize("case", ["older", "failed", "rotation", "confirmed_everywhere"])
def test_only_the_newest_deliverable_file(place, person, clock, fake, case):
    client, server = place
    file = make_file(client, state="failed" if case == "failed" else "signed")
    if case == "older":
        make_file(client, version=file.version + 1)
    if case == "rotation":
        RotationFile.objects.create(
            client=client, request=SigningRequest.objects.create(client=client, kind="rotation"), paired_file=file,
            old_fingerprint="a", new_fingerprint="b", issued_at=timezone.now(), not_before=timezone.now(),
            expires_at=timezone.now() + timedelta(days=1), content=b"x", sha256="0" * 64,
        )  # fmt: skip
    if case == "confirmed_everywhere":
        FeatureDelivery.objects.create(file=file, client=client, server=server, trigger="manual", state=D.CONFIRMED)
    want = {"older": "file_not_current", "failed": "file_not_current", "rotation": "rotation_pair_not_deliverable",
            "confirmed_everywhere": "nothing_to_deliver"}[case]  # fmt: skip
    response = deliver(person, clock, file)
    assert response.status_code == 409 and response.json()["code"] == want


def test_the_ssh_worker_checks_the_person_again(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    assert deliver(person, clock, file).status_code == 202
    RolePermission.objects.filter(role=person.role, permission="features.sign").delete()
    row = run(fake, one_delivery(file=file), [result_line(file)])
    assert (row.state, row.result) == (D.REFUSED, "permission_denied") and fake.calls == []
    assert refresh(file).state == "signed"


# --- what the server answers ------------------------------------------------------------------------------------------


def _queued(place, person, clock, file):
    assert deliver(person, clock, file).status_code == 202
    return one_delivery(file=file)


def test_a_server_without_the_installer_answers_126(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    row = run(fake, _queued(place, person, clock, file), ["edtech-ops-dispatch: refused"], exit_status=126)
    assert (row.state, row.result) == (D.REFUSED, "server_cannot_receive_features")
    assert refresh(file).state == "signed"  # nothing reached an installer: the same bytes can go later
    delivery.chain_events()
    (alert,) = alerts("features.delivery_failed")
    assert alert.severity == "warning" and delivery.CANNOT_RECEIVE_TEXT in alert.text


def test_an_installer_refusal_fails_the_file_and_alerts(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    line = result_line(file, "refused", reason="below_floor")
    row = run(fake, _queued(place, person, clock, file), [line], exit_status=4)
    assert (row.state, row.result, row.installer_reason) == (D.REFUSED, "installer_refused", "below_floor")
    assert refresh(file).state == "failed"
    delivery.chain_events()
    (alert,) = alerts("features.delivery_failed")
    assert alert.severity == "critical" and "below_floor" in alert.text
    (event,) = events("features.file_delivered")
    assert event.outcome == "refused" and event.details["installer_reason"] == "below_floor"


@pytest.mark.parametrize("wrong", [{"version": 1}, {"sha256": "f" * 64}])
def test_another_version_or_sha256_is_a_critical_mismatch(place, person, clock, fake, wrong):
    client, _ = place
    file = make_file(client)
    row = run(fake, _queued(place, person, clock, file), [result_line(file, **wrong)])
    assert (row.state, row.result) == (D.FAILED, "mismatch")
    assert refresh(file).state == "delivered"
    delivery.chain_events()
    (alert,) = alerts("features.file_mismatch")
    assert alert.severity == "critical"
    assert events("features.file_mismatch")[0].details["reported_version"] == row.reported_version


def test_a_lost_session_is_unknown_and_never_retried_for_a_persons_file(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    row = run(fake, _queued(place, person, clock, file), lost=True)
    assert (row.state, row.result) == (D.UNKNOWN, "lost")
    delivery.tick(timezone.now() + timedelta(hours=5))
    assert FeatureDelivery.objects.count() == 1


def test_a_worker_error_during_the_call_is_unknown(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    row = run(fake, _queued(place, person, clock, file), raises=RuntimeError("boom"))
    assert (row.state, row.result) == (D.UNKNOWN, "worker_error")


def test_the_channel_refusing_is_a_refusal_with_nothing_installed(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    row = run(fake, _queued(place, person, clock, file), raises=transport.ConnectFailed("unreachable"))
    assert (row.state, row.result) == (D.REFUSED, "unreachable") and refresh(file).state == "signed"


def test_no_output_is_stored(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    run(fake, _queued(place, person, clock, file), ["/etc/edtech/features secret-path", result_line(file)])
    delivery.chain_events()
    stored = json.dumps([e.details for e in DeliveryEvent.objects.all()]) + json.dumps(
        list(FeatureDelivery.objects.values_list("result", "installer_reason", "reported_status"))
    )
    assert "secret-path" not in stored and "test-only" not in stored


# --- automatic deliveries -------------------------------------------------------------------------------------------


def test_a_renewal_is_delivered_and_retried_every_hour_with_the_same_bytes(
    place, fake, queued, django_capture_on_commit_callbacks
):
    client, _ = place
    file = make_file(client, kind="renewal")
    now = timezone.now()
    with django_capture_on_commit_callbacks(execute=True):
        delivery.tick(now)
    row = one_delivery(file=file)
    assert row.trigger == "renewal" and queued == [str(row.pk)]
    run(fake, row, [], exit_status=126)
    delivery.tick(now + timedelta(minutes=30))
    assert FeatureDelivery.objects.count() == 1  # not yet: an hour after the last one ended
    delivery.tick(now + timedelta(hours=1, minutes=1))
    retry = FeatureDelivery.objects.exclude(pk=row.pk).get()
    assert retry.trigger == "renewal_retry" and retry.file_id == file.pk
    run(fake, retry, lost=True)
    delivery.tick(now + timedelta(hours=2, minutes=2))
    third = FeatureDelivery.objects.order_by("-created_at").first()
    assert third.trigger == "renewal_retry"  # a lost renewal is retried by the hourly retry only
    run(fake, third, [result_line(file, "unchanged")])
    assert refresh(file).state == "confirmed"
    assert [call["stdin"] for call in fake.calls] == [CONTENT, CONTENT, CONTENT]
    delivery.chain_events()
    assert len(events("features.renewal_failed")) == 2
    (renewed,) = events("features.file_renewed")
    assert renewed.actor_id is None and renewed.details["version"] == file.version
    delivery.tick(now + timedelta(hours=9))
    assert FeatureDelivery.objects.count() == 3  # confirmed: no more retries


def test_a_file_signed_after_its_hold_is_delivered_once(place, fake):
    client, _ = place
    file = make_file(client, risky=True, held=True)
    now = timezone.now()
    delivery.tick(now)
    row = one_delivery(file=file)
    assert row.trigger == "hold_release"
    run(fake, row, lost=True)
    delivery.tick(now + timedelta(hours=3))
    assert FeatureDelivery.objects.count() == 1


def test_a_persons_file_that_was_not_held_waits_for_the_deliver_button(place, fake):
    client, _ = place
    make_file(client)
    delivery.tick()
    assert not FeatureDelivery.objects.exists()


def test_an_automatic_delivery_refused_by_a_pre_check_is_recorded_and_alerted(place, fake):
    client, server = place
    file = make_file(client, kind="renewal")
    Server.objects.filter(pk=server.pk).update(host_hold_until=timezone.now() + timedelta(minutes=30))
    delivery.tick()
    row = one_delivery(file=file)
    assert (row.state, row.result) == (D.REFUSED, "host_hold") and fake.calls == []
    (refused,) = events("features.delivery_requested")
    assert refused.outcome == "refused" and refused.details["refusal"] == "host_hold"
    assert alerts("features.delivery_failed")


def test_a_rotations_paired_file_is_never_delivered_automatically(place, fake):
    client, _ = place
    file = make_file(client, kind="rotation", risky=True, held=True)
    RotationFile.objects.create(
        client=client, request=file.request, paired_file=file, old_fingerprint="a", new_fingerprint="b",
        issued_at=timezone.now(), not_before=timezone.now(), expires_at=timezone.now() + timedelta(days=1),
        content=b"x", sha256="0" * 64,
    )  # fmt: skip
    delivery.tick()
    assert not FeatureDelivery.objects.exists()


def test_deliveries_that_wait_too_long_end(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    row = _queued(place, person, clock, file)
    delivery.tick(timezone.now() + timedelta(minutes=31))
    row = FeatureDelivery.objects.get(pk=row.pk)
    assert (row.state, row.result) == (D.FAILED, "never_started")
    assert run(fake, row).state == D.FAILED and fake.calls == []  # a late task does nothing
    FeatureDelivery.objects.create(file=file, client=client, server=place[1], trigger="manual", state=D.RUNNING,
                                   started_at=timezone.now())  # fmt: skip
    delivery.tick(timezone.now() + timedelta(minutes=11))
    assert FeatureDelivery.objects.filter(state=D.UNKNOWN, result="no_result_in_time").count() == 1


# --- confirmation from the server's report (optional; absent today) ---------------------------------------------------


@pytest.mark.parametrize(
    ("block", "confirmed"),
    [(None, False), ({"version": 1_800_000_000, "state": "valid", "expires_at": "2027-01-01T00:00:00Z"}, True),
     ({"version": 1_800_000_000, "valid": True, "suspended": False}, True),
     ({"version": 1_800_000_000, "state": "invalid"}, False), ({"version": 1_799_999_999, "state": "valid"}, False)],
)  # fmt: skip
def test_a_lost_delivery_is_confirmed_by_the_reported_version(place, person, clock, fake, block, confirmed):
    client, server = place
    file = make_file(client)
    run(fake, _queued(place, person, clock, file), lost=True)
    if block is not None:
        report(server, **block)
    delivery.tick()
    row = one_delivery(file=file)
    assert (row.state == D.CONFIRMED) is confirmed
    if confirmed:
        assert row.confirmed_via == "report" and refresh(file).state == "confirmed"


def test_the_reported_block_is_read_in_both_shapes_or_not_at_all(place):
    _, server = place
    assert delivery.reported_features(server.pk) is None
    report(server, version=5, state="valid", expires_at="2027-01-01T00:00:00Z", keys=[])
    got = delivery.reported_features(server.pk)
    assert (got.version, got.valid, got.suspended) == (5, True, None) and got.expires_at.year == 2027
    report(server, version=6, valid=True, expires_at=1_900_000_000, suspended=True)
    got = delivery.reported_features(server.pk)
    assert (got.version, got.valid, got.suspended) == (6, True, True)
    report(server, version="6", valid=True)
    assert delivery.reported_features(server.pk) is None


# --- renewal alerts ---------------------------------------------------------------------------------------------------


def test_the_renewal_alerts_open_per_cause_and_resolve_on_confirmation(place, fake):
    client, _ = place
    old = make_file(client, version=1_700_000_000, state="confirmed", expires_in=timedelta(days=10, minutes=30))
    now = timezone.now()
    delivery.tick(now + timedelta(minutes=89))
    assert not alerts("features.renewal_not_confirmed")
    delivery.tick(now + timedelta(minutes=91))  # 1 h after the 10-days-left point
    (ten,) = alerts("features.renewal_not_confirmed")
    assert ten.severity == "critical" and ten.dedupe.endswith(":10_days") and "Cairo" in ten.text
    delivery.tick(now + timedelta(minutes=95))
    assert len(alerts("features.renewal_not_confirmed")) == 1  # deduplicated
    delivery.tick(now + timedelta(days=7, minutes=31))
    assert len(alerts("features.renewal_not_confirmed")) == 2
    delivery.tick(now + timedelta(days=10, minutes=31))
    assert len(alerts("features.expired")) == 1
    renewal = make_file(client, kind="renewal")
    delivery.tick(now + timedelta(days=10, minutes=32))
    row = one_delivery(file=renewal)
    run(fake, row, [result_line(renewal)])
    assert refresh(old).state == "superseded"
    delivery.tick(now + timedelta(days=10, minutes=33))
    assert not alerts("features.renewal_not_confirmed") and not alerts("features.expired")


def test_no_renewal_alert_without_a_confirmed_file_or_for_an_archived_client(place):
    client, _ = place
    make_file(client, state="confirmed", expires_in=timedelta(days=1))
    Client.objects.filter(pk=client.pk).update(status="archived")
    delivery.tick()
    assert not alerts("features.renewal_not_confirmed") and not alerts("features.expired")


# --- the API ----------------------------------------------------------------------------------------------------------


def test_the_deliveries_answer(place, person, clock, fake):
    client, server = place
    make_file(client, version=1_700_000_000, state="confirmed", expires_in=timedelta(days=12, hours=1))
    file = make_file(client)
    answer = person.get(f"/api/clients/{client.pk}/features/deliveries/").json()
    assert answer["confirmed"]["days_left"] == 12 and answer["results"] == []
    assert answer["servers"] == [
        {"id": str(server.pk), "label": server.label, "status": "ready", "reported": None, "on_mac_key": False}
    ]
    run(fake, _queued(place, person, clock, file), [], exit_status=126)
    report(server, version=1_700_000_000, state="valid", expires_at="2099-01-01T00:00:00Z")
    answer = person.get(f"/api/clients/{client.pk}/features/deliveries/").json()
    (row,) = answer["results"]
    assert row["state"] == "refused" and row["result"] == "server_cannot_receive_features"
    assert row["server_label"] == server.label and row["requested_by"] == "deliverer@example.test"
    assert answer["servers"][0]["reported"]["valid"] is True and answer["servers"][0]["reported"]["days_left"] > 1000
    assert "test-only" not in json.dumps(answer)


def test_reading_deliveries_needs_a_features_permission(place, clock):
    client, _ = place
    outsider = sign_in(clock, "outsider@example.test", {"clients.view": "all"})
    assert outsider.get(f"/api/clients/{client.pk}/features/deliveries/").status_code == 403
    manager = sign_in(clock, "manager@example.test", {"features.manage": "all", "clients.view": "all"})
    assert manager.get(f"/api/clients/{client.pk}/features/deliveries/").status_code == 200


# --- PR #64 review: what a report can confirm, the lock order, one refusal, an expired file ---------------------------


def test_a_report_never_settles_a_server_that_mismatched_the_file(place, person, clock, fake):
    """Scenario A: a mismatch, then a lost session, then the server reports the same version. The report has no
    sha256, so it cannot tell the file sent from the one the installer said it holds: not confirmed."""
    client, server = place
    file = make_file(client)
    run(fake, _queued(place, person, clock, file), [result_line(file, sha256="f" * 64)])
    lost = run(fake, _queued_again(person, clock, file), lost=True)
    assert lost.state == D.UNKNOWN
    report(server, version=file.version, state="valid")
    delivery.tick()
    assert FeatureDelivery.objects.get(pk=lost.pk).state == D.UNKNOWN
    assert refresh(file).state == "delivered"
    assert alerts("features.file_mismatch")  # still open


@pytest.mark.parametrize("newer_ends", ["installer_refused", "lost"])
def test_a_report_settles_only_the_clients_newest_deliverable_file(place, person, clock, fake, newer_ends):
    """Scenario B: v1 lost, v2 signed and refused (or lost), then the server reports v1: v1 is not confirmed by the
    report (v2 waits to replace it, or failed), and v2's alerts stay open."""
    client, server = place
    v1 = make_file(client, version=1_800_000_000)
    run(fake, _queued(place, person, clock, v1), lost=True)
    v2 = make_file(client, version=1_800_000_001)
    if newer_ends == "installer_refused":
        run(fake, _queued_again(person, clock, v2), [result_line(v2, "refused", reason="below_floor")], exit_status=4)
    else:
        run(fake, _queued_again(person, clock, v2), lost=True)
    delivery.chain_events()
    assert len(alerts("features.delivery_failed")) == 2
    report(server, version=v1.version, state="valid")
    delivery.tick()
    assert one_delivery(file=v1).state == D.UNKNOWN and refresh(v1).state == "delivered"
    open_for = {a.dedupe for a in alerts("features.delivery_failed")}
    assert delivery.delivery_dedupe("features.delivery_failed", server.pk, v2.pk) in open_for


def test_a_report_confirmation_closes_no_mismatch_alert_and_no_newer_files_alert(place, person, clock, fake):
    client, server = place
    v1 = make_file(client, version=1_800_000_000)
    run(fake, _queued(place, person, clock, v1), [result_line(v1, sha256="f" * 64)])  # v1 mismatched
    v2 = make_file(client, version=1_800_000_001)
    run(fake, _queued_again(person, clock, v2), lost=True)
    report(server, version=v2.version, state="valid")
    delivery.tick()
    assert one_delivery(file=v2).confirmed_via == "report"
    assert [a.dedupe for a in alerts("features.file_mismatch")] == [
        delivery.delivery_dedupe("features.file_mismatch", server.pk, v1.pk)
    ]  # only the installer's own confirmation of v1 closes it
    assert not alerts("features.delivery_failed")  # v2's own (lost) alert is closed


def test_only_the_installers_confirmation_of_that_file_closes_its_mismatch_alert(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    run(fake, _queued(place, person, clock, file), [result_line(file, version=1)])
    delivery.chain_events()
    assert alerts("features.file_mismatch")
    run(fake, _queued_again(person, clock, file), [result_line(file, "unchanged")])
    delivery.chain_events()
    assert not alerts("features.file_mismatch") and refresh(file).state == "confirmed"


def test_an_installer_confirmation_never_closes_a_newer_files_alerts(place, fake):
    """v1 was running when v2 was signed; v2's delivery is lost; v1's installer confirmation leaves v2's alert open."""
    client, server = place
    v1 = make_file(client, version=1_800_000_000)
    v2 = make_file(client, version=1_800_000_001)
    lost = FeatureDelivery.objects.create(file=v2, client=client, server=server, trigger="manual", state=D.RUNNING,
                                          started_at=timezone.now())  # fmt: skip
    delivery.record(lost.pk, None)
    running = FeatureDelivery.objects.create(file=v1, client=client, server=server, trigger="manual",
                                             state=D.RUNNING, started_at=timezone.now())  # fmt: skip
    delivery.record(running.pk, transport.Outcome(0, [result_line(v1)], False, 9))
    assert FeatureDelivery.objects.get(pk=running.pk).state == D.CONFIRMED
    delivery.chain_events()
    assert [a.dedupe for a in alerts("features.delivery_failed")] == [
        delivery.delivery_dedupe("features.delivery_failed", server.pk, v2.pk)
    ]


def _queued_again(person, clock, file):
    """Another delivery of ``file`` (the server's earlier one ended)."""
    assert deliver(person, clock, file).status_code == 202
    return FeatureDelivery.objects.filter(file=file).order_by("-created_at").first()


def _lock_tables(captured) -> list[str]:
    order = []
    for query in captured:
        sql = query["sql"]
        if "FOR NO KEY UPDATE" in sql or "FOR UPDATE" in sql:
            table = sql.split(" FROM ", 1)[1].split()[0].strip('"')
            order.append(table)
    return order


@pytest.mark.parametrize("path", ["claim", "record", "expire", "settle"])
def test_every_path_locks_the_client_then_the_file_then_the_delivery(place, fake, path):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    client, server = place
    file = make_file(client)
    state = D.QUEUED if path == "claim" else D.RUNNING if path == "record" else D.UNKNOWN
    row = FeatureDelivery.objects.create(file=file, client=client, server=server, trigger="hold_release", state=state,
                                         started_at=timezone.now() - timedelta(hours=1))  # fmt: skip
    if path == "expire":
        FeatureDelivery.objects.filter(pk=row.pk).update(state=D.RUNNING)
    if path == "settle":
        report(server, version=file.version, state="valid")
    with CaptureQueriesContext(connection) as captured:
        if path == "claim":
            delivery.claim(row.pk)
        elif path == "record":
            delivery.record(row.pk, None)
        elif path == "expire":
            delivery._expire(timezone.now())
        else:
            delivery._settle_from_reports(timezone.now())
    tables = _lock_tables(captured.captured_queries)
    assert tables[:3] == ["fleet_client", "features_featurefile", "deployments_featuredelivery"], tables


def _two_servers(place):
    client, first = place
    second = running_server(client=client, label="second-server")
    add_key(second)
    return client, first, second


@pytest.mark.parametrize(
    ("other", "fails"),
    [("none_yet", False), ("queued", False), ("running", False), ("unknown", False), ("mismatch", False),
     ("confirmed", False), ("installer_refused", True), ("cannot_receive", True), ("nothing_sent", True)],
)  # fmt: skip
def test_one_refusal_fails_the_file_only_when_no_server_holds_it(place, fake, other, fails):
    client, first, second = _two_servers(place)
    file = make_file(client, kind="renewal")
    states = {"queued": (D.QUEUED, ""), "running": (D.RUNNING, ""), "unknown": (D.UNKNOWN, "lost"),
              "mismatch": (D.FAILED, "mismatch"), "confirmed": (D.CONFIRMED, "installed"),
              "installer_refused": (D.REFUSED, "installer_refused"),
              "cannot_receive": (D.REFUSED, "server_cannot_receive_features"),
              "nothing_sent": (D.REFUSED, "host_hold")}  # fmt: skip
    if other != "none_yet":
        state, result = states[other]
        FeatureDelivery.objects.create(file=file, client=client, server=second, trigger="renewal", state=state,
                                       result=result, started_at=timezone.now())  # fmt: skip
    row = FeatureDelivery.objects.create(file=file, client=client, server=first, trigger="renewal", state=D.QUEUED)
    run(fake, row, [result_line(file, "refused", reason="below_floor")], exit_status=4)
    assert (refresh(file).state == "failed") is fails


def test_a_lost_session_before_a_later_pre_check_refusal_still_holds_the_file(place, fake):
    client, first, second = _two_servers(place)
    file = make_file(client, kind="renewal")
    FeatureDelivery.objects.create(file=file, client=client, server=second, trigger="renewal", state=D.UNKNOWN,
                                   result="lost")  # fmt: skip
    FeatureDelivery.objects.create(
        file=file, client=client, server=second, trigger="renewal_retry", state=D.REFUSED, result="host_hold"
    )  # fmt: skip  (nothing ran: says nothing)
    row = FeatureDelivery.objects.create(file=file, client=client, server=first, trigger="renewal", state=D.QUEUED)
    run(fake, row, [result_line(file, "refused", reason="below_floor")], exit_status=4)
    assert refresh(file).state == "delivered"


def test_the_second_servers_refusal_then_fails_the_file(place, fake):
    client, first, second = _two_servers(place)
    file = make_file(client, kind="renewal")
    a = FeatureDelivery.objects.create(file=file, client=client, server=first, trigger="renewal", state=D.QUEUED)
    run(fake, a, [result_line(file, "refused", reason="below_floor")], exit_status=4)
    assert refresh(file).state == "delivered"  # the second server has not answered yet
    b = FeatureDelivery.objects.create(file=file, client=client, server=second, trigger="renewal", state=D.QUEUED)
    run(fake, b, [result_line(file, "refused", reason="below_floor")], exit_status=4)
    assert refresh(file).state == "failed"


def test_an_expired_file_is_not_delivered(place, person, clock, fake):
    client, _ = place
    file = make_file(client, expires_in=timedelta(seconds=-1))
    response = deliver(person, clock, file)
    assert response.status_code == 409 and response.json()["code"] == "file_expired"
    assert not FeatureDelivery.objects.exists()


def test_a_file_that_expires_while_queued_is_refused_by_the_claim(place, person, clock, fake):
    client, _ = place
    file = make_file(client)
    row = _queued(place, person, clock, file)
    FeatureFile.objects.filter(pk=file.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    row = run(fake, row, [result_line(file)])
    assert (row.state, row.result) == (D.REFUSED, "file_expired") and fake.calls == []


def test_an_expired_file_waiting_for_its_confirmation_fails(place, fake):
    client, server = place
    file = make_file(client, kind="renewal", expires_in=timedelta(days=1))
    busy = FeatureDelivery.objects.create(file=file, client=client, server=server, trigger="renewal",
                                          state=D.RUNNING, started_at=timezone.now())  # fmt: skip
    later = timezone.now() + timedelta(days=1, minutes=1)
    delivery._fail_expired(later)
    assert refresh(file).state == "signed"  # a delivery of it is under way: the next tick decides
    FeatureDelivery.objects.filter(pk=busy.pk).update(state=D.UNKNOWN, result="lost")
    delivery.tick(later)
    assert refresh(file).state == "failed" and FeatureDelivery.objects.count() == 1  # never sent again
    (event,) = events("features.file_expired_unconfirmed")
    assert event.actor_id is None and event.details["version"] == file.version
