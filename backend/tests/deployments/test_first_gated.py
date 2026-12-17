"""GAP 11b: the first gated deploy of a fresh server (docs/design/first-gated-deploy.md §3-§7), with SSH faked
(tests/remote's autouse ``fake``) and the registry's login check faked (``fake_zot``). No real server, no network.

A test catalog entry gates ``v1.3.0`` (``gated_since``), as test_prechecks.py does, so nothing here depends on the
catalog of any open PR. Test-only file bytes; neutral names only."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone

from audit.models import AuditEvent
from deployments import delivery, exitmap, prechecks, services
from deployments.models import DeployEvent, DeployJob, Deployment, FeatureDelivery
from features import catalog
from features import services as features_services
from features.models import FeatureFile, RotationFile, SigningKey, SigningRequest
from fleet.models import Client, Server
from monitoring.models import ReportSample, ServerHealth
from notifications.models import Alert
from remote import deploy_jobs, transport

from .conftest import (
    PERMS,
    add_key,
    events,
    line,
    make_client,
    make_release,
    mirrored,
    ready_server,
    result,
    sign_in,
)

TAG = "v1.3.0"
SLUG = "client-a"
CONTENT = b'{\n  "format": "edtech-features/1",\n  "payload": "test-only-payload",\n  "signature": "test-only-sig"\n}\n'
FINGERPRINT = "sha256:" + "1" * 64
DRY_FRESH = [line("preflight"), line("images", "planned"), result("dry-run", 0, previous="none", fresh=True)]
RUN_DONE = result("deployed", 0, version=TAG, previous="none", fresh=True)
RUN_OK = [line("preflight"), line("backup"), line("switch"), line("verify"), RUN_DONE]
FAILED_ALERT = "deployment.first_gated_features_failed"
REAL_CATALOG = catalog.FEATURES  # the panel's real copy (BUG-9: exams, online_sales, student_tracking gate v1.3.0)


@pytest.fixture
def gated(monkeypatch):
    """A test catalog entry gated since v1.3.0 (never the real catalog of an open PR)."""
    first = catalog.FEATURES[0]
    monkeypatch.setattr(catalog, "FEATURES", (first.__class__(**{**first.__dict__, "gated_since": TAG}),
                                              *catalog.FEATURES[1:]))  # fmt: skip


def make_file(client, *, version=1_800_000_000, state="signed", expires_in=timedelta(days=30), enabled=("a",),
              fingerprint=FINGERPRINT, content=CONTENT, kind="sign") -> FeatureFile:  # fmt: skip
    now = timezone.now()
    request = SigningRequest.objects.create(client=client, kind=kind, state="signed")  # guard: unscoped-ok: test
    return FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=client, version=version, issued_at=now, expires_at=now + expires_in, enabled=list(enabled),
        request=request, content=content, sha256=hashlib.sha256(content).hexdigest(), state=state,
        signer_fingerprint=fingerprint,
    )  # fmt: skip


@pytest.fixture
def fresh(db, request, gated):
    """A uat client with one fresh server (provisioned, no release, no agent report), v1.3.0 mirrored for it, and a
    signed features file of the active key with 30 days left."""
    for name in ("ssh_kek", "fake_zot"):
        request.getfixturevalue(name)
    release = make_release(TAG, mirror_state="mirrored")
    client = make_client(kind=Client.Kind.INTERNAL, slug=SLUG, domain="client-a.example.com")
    server = ready_server(client=client, status="provisioned")
    add_key(server)
    mirrored(release, client)
    SigningKey.objects.create(  # guard: unscoped-ok: test setup (no real key: placeholder bytes)
        state="active", public_key="P" * 43, fingerprint=FINGERPRINT, private_nonce=bytes(12),
        private_ciphertext=bytes(48),
    )  # fmt: skip
    return SimpleNamespace(client=client, server=server, release=release, file=make_file(client))


@pytest.fixture
def boss(db, clock):
    return sign_in(clock, "boss@example.test", owner=True)


def ask_first(actor, clock, w, *, file=None, slug=SLUG, servers=None, step_up=True):
    if step_up:
        actor.step_up(clock, "deploy.first_gated")
    body = {"release": str(w.release.pk), "servers": [str(s.pk) for s in servers or [w.server]],
            "reason": "first deploy", "first_gated_file": str((file or w.file).pk), "confirm": slug}  # fmt: skip
    return actor.send("post", f"/api/clients/{w.client.pk}/deployments/", body)


def ask_plain(actor, clock, w):
    actor.step_up(clock, "deploy.request")
    body = {"release": str(w.release.pk), "servers": [str(w.server.pk)], "reason": "first deploy"}
    return actor.send("post", f"/api/clients/{w.client.pk}/deployments/", body)


class Router:
    """The fake SSH channel answering each command of one job: the dry-run, the deploy, then ``features install``."""

    def __init__(self, fake, monkeypatch):
        self.fake, self.answers = fake, {}
        monkeypatch.setattr(transport, "run", self.run)

    def run(self, **kwargs):
        self.fake.calls.append(kwargs)
        command = kwargs["command"]
        key = "features" if command.startswith("features") else "dry" if "--dry-run" in command else "deploy"
        answer = self.answers[key]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def set(self, key, lines, exit_status=0, lost=False):
        self.answers[key] = transport.Outcome(None if lost else exit_status, lines, lost, 5)


@pytest.fixture
def ssh(fake, monkeypatch):
    return Router(fake, monkeypatch)


def installed(file, status="installed", **extra) -> str:
    return json.dumps({"step": "features", "status": status, "version": file.version, "sha256": file.sha256,
                       "reason": None, **extra})  # fmt: skip


def only_row() -> Deployment:
    return Deployment.objects.get()  # guard: unscoped-ok: test


def dry(ssh, row, lines=None, exit_status=0) -> Deployment:
    ssh.set("dry", DRY_FRESH if lines is None else lines, exit_status)
    deploy_jobs.dry_run(str(row.pk))
    return Deployment.objects.get(pk=row.pk)


def confirm(actor, clock, row, slug=SLUG):
    actor.step_up(clock, "deploy.confirm")
    return actor.send("post", f"/api/deployments/{row.pk}/confirm/", {"confirm": slug})


def to_queued(actor, clock, ssh, w) -> Deployment:
    response = ask_first(actor, clock, w)
    assert response.status_code == 202, response.content
    row = dry(ssh, only_row())
    assert row.state == "awaiting_confirmation", row.dry_run_result
    assert confirm(actor, clock, row).status_code == 200
    assert actor.send("post", f"/api/deployments/{row.pk}/run/").status_code == 202
    return Deployment.objects.get(pk=row.pk)


def run_job(ssh, row, install_lines, install_exit=0, *, run_lines=None, run_exit=0, lost=False) -> Deployment:
    ssh.set("deploy", RUN_OK if run_lines is None else run_lines, run_exit)
    ssh.set("features", install_lines, install_exit, lost=lost)
    deploy_jobs.run(str(row.pk))
    return Deployment.objects.get(pk=row.pk)


def first_delivery() -> FeatureDelivery:
    return FeatureDelivery.objects.get(trigger="first_deploy")  # guard: unscoped-ok: test


def open_alerts(kind):
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))


def report(server, version, when=None):
    when = when or timezone.now() + timedelta(seconds=1)
    ServerHealth.objects.update_or_create(
        server=server, defaults={"last_report_at": when, "current": {"detail": {"release": {"version": version}}}}
    )
    ReportSample.objects.create(server=server, sampled_at=when, received_at=when, stream="s",
                                seq=int(when.timestamp() * 1000), detail={"release": {"version": version}})  # fmt: skip


def _refused(response, want, status=409):
    assert response.status_code == status, response.content
    assert response.json()["code"] in (want,)
    assert not Deployment.objects.exists()


# --- the offer and the request ---------------------------------------------------------------------------------------


def test_a_plain_request_is_refused_and_offers_the_first_gated_deploy_to_an_owner(boss, clock, fresh):
    response = ask_plain(boss, clock, fresh)
    _refused(response, "features_file_not_confirmed")
    body = response.json()
    assert body["first_gated_available"] is True
    offer = body["first_gated"]
    assert offer == {
        "file": str(fresh.file.pk), "version": fresh.file.version, "sha256_prefix": fresh.file.sha256[:12],
        "modules": ["a"], "expires_at": fresh.file.expires_at.isoformat(), "server": str(fresh.server.pk),
        "server_label": fresh.server.label, "release": str(fresh.release.pk), "tag": TAG,
    }  # fmt: skip
    assert "test-only" not in response.content.decode()  # never the file's bytes or its signature


def test_the_offer_is_only_for_an_owner_one_fresh_server_and_a_shippable_file(boss, clock, fresh):
    deployer = sign_in(clock, "deployer@example.test", PERMS)
    assert ask_plain(deployer, clock, fresh).json()["first_gated_available"] is False
    FeatureFile.objects.filter(pk=fresh.file.pk).update(expires_at=timezone.now() + timedelta(days=5))
    assert ask_plain(boss, clock, fresh).json()["first_gated_available"] is False
    FeatureFile.objects.filter(pk=fresh.file.pk).update(expires_at=timezone.now() + timedelta(days=30))
    ServerHealth.objects.create(server=fresh.server, current={"detail": {"release": {"version": "junk"}}})
    assert ask_plain(boss, clock, fresh).json()["first_gated_available"] is False


def test_the_owner_requests_it_with_the_slug_and_the_first_gated_step_up(boss, clock, fresh, sent):
    response = ask_first(boss, clock, fresh, step_up=False)
    assert (response.status_code, response.json()["code"]) == (403, "step_up_required")
    assert response.json()["purpose"] == "deploy.first_gated"
    boss.step_up(clock, "deploy.request")  # a step-up for the plain request does not count
    assert ask_first(boss, clock, fresh, step_up=False).status_code == 403
    _refused(ask_first(boss, clock, fresh, slug="client-b"), "confirmation_mismatch", 400)
    response = ask_first(boss, clock, fresh)
    assert response.status_code == 202, response.content
    row = only_row()
    assert (row.kind, row.state, row.first_gated_file_id) == ("first", "dry_running", fresh.file.pk)
    assert response.json()["deployments"][0]["first_gated_file"] == str(fresh.file.pk)
    (event,) = events("deployment.first_gated_requested")
    assert event.details == {"job_id": str(row.job_id), "server_id": str(fresh.server.pk), "tag": TAG,
                             "file_id": str(fresh.file.pk), "version": fresh.file.version,
                             "sha256": fresh.file.sha256}  # fmt: skip
    # the proof was used: the same request again needs a new one
    Deployment.objects.update(state="cancelled")
    DeployJob.objects.update(state="done")
    assert ask_first(boss, clock, fresh, step_up=False).json()["code"] == "step_up_required"


def test_only_an_owner_may_ask_for_it(clock, fresh):
    deployer = sign_in(clock, "deployer@example.test", PERMS)
    _refused(ask_first(deployer, clock, fresh), "owner_required", 403)
    (event,) = events("deployment.requested")
    assert (event.outcome, event.details) == ("refused", {"refusal": "owner_required"})


def test_it_names_exactly_one_server(boss, clock, fresh):
    other = ready_server(client=fresh.client, status="provisioned")
    add_key(other)
    _refused(ask_first(boss, clock, fresh, servers=[fresh.server, other]), "invalid_servers", 400)


def _ran(w):
    job = DeployJob.objects.create(client=w.client, release=w.release, requested_by=sign_in(
        __import__("tests.accounts.conftest", fromlist=["Clock"]).Clock(), "x@example.test", PERMS).user,
        reason="x", state="done")  # fmt: skip
    Deployment.objects.create(job=job, client=w.client, server=w.server, release=w.release, kind="first", stage="uat",
                              state="failed_nothing_changed", started_at=timezone.now())  # fmt: skip


def _delivered(w, state, result=""):
    FeatureDelivery.objects.create(file=w.file, client=w.client, server=w.server, trigger="manual", state=state,
                                   result=result)  # fmt: skip


NOT_FRESH = {
    "installed_release": lambda w: Server.objects.filter(pk=w.server.pk).update(
        installed_release=make_release("v1.0.0"), installed_recorded_at=timezone.now()),
    "reported_version": lambda w: ServerHealth.objects.create(server=w.server,
                                                              current={"detail": {"release": {"version": "v1.0.0"}}}),
    "junk_release_key": lambda w: ServerHealth.objects.create(server=w.server,
                                                              current={"detail": {"release": {"version": "junk"}}}),
    "empty_release_key": lambda w: ServerHealth.objects.create(server=w.server, current={"detail": {"release": None}}),
    "features_block_only": lambda w: ServerHealth.objects.create(
        server=w.server, current={"detail": {"release": {"features": {"version": 1}}}}),
    "report_not_a_dict": lambda w: ServerHealth.objects.create(server=w.server, current={"detail": ["release"]}),
    "a_deployment_ran": _ran,
    "installer_confirmed": lambda w: _delivered(w, "confirmed", "installed"),
    "installer_refused": lambda w: _delivered(w, "refused", "installer_refused"),
    "installer_unknown": lambda w: _delivered(w, "unknown", "lost"),
    "installer_mismatch": lambda w: _delivered(w, "failed", "mismatch"),
}  # fmt: skip


@pytest.mark.parametrize("case", sorted(NOT_FRESH))
def test_each_freshness_signal_alone_refuses(boss, clock, fresh, case):
    NOT_FRESH[case](fresh)
    before = Deployment.objects.count()
    response = ask_first(boss, clock, fresh)
    assert (response.status_code, response.json()["code"]) == (409, "not_fresh"), response.content
    assert Deployment.objects.count() == before
    assert prechecks.fresh_server(Server.objects.get(pk=fresh.server.pk)) is False


def test_a_fresh_server_is_fresh_and_an_agent_report_without_a_release_keeps_it_fresh(fresh):
    assert prechecks.fresh_server(fresh.server) is True
    ServerHealth.objects.create(server=fresh.server, first_report_at=timezone.now(), current={"detail": {"disk": 1}})
    assert prechecks.fresh_server(fresh.server) is True  # first_report_at is not a freshness signal (§3)


def test_a_delivery_that_never_reached_the_installer_keeps_it_fresh(fresh):
    _delivered(fresh, "refused", "server_has_no_release")
    _delivered(fresh, "failed", "never_started")
    assert prechecks.fresh_server(fresh.server) is True


def _rotation_pair(w):
    request = SigningRequest.objects.create(client=w.client, kind="rotation", state="signed")
    now = timezone.now()
    RotationFile.objects.create(client=w.client, request=request, paired_file=w.file, old_fingerprint=FINGERPRINT,
                                new_fingerprint="sha256:" + "2" * 64, issued_at=now, not_before=now,
                                expires_at=now + timedelta(days=7), content=b"{}", sha256="0" * 64)  # fmt: skip


NOT_SHIPPABLE = {
    "under_ten_days": lambda w: FeatureFile.objects.filter(pk=w.file.pk).update(
        expires_at=timezone.now() + timedelta(days=9)),
    "failed": lambda w: FeatureFile.objects.filter(pk=w.file.pk).update(state="failed"),
    "superseded": lambda w: FeatureFile.objects.filter(pk=w.file.pk).update(state="superseded"),
    "rotation_pair": _rotation_pair,
    "suspended_mode": lambda w: FeatureFile.objects.filter(pk=w.file.pk).update(enabled=["a", "suspended_mode"]),
    "another_key": lambda w: FeatureFile.objects.filter(pk=w.file.pk).update(signer_fingerprint="sha256:" + "9" * 64),
    "no_active_key": lambda w: SigningKey.objects.update(state="retired"),
    "not_the_newest": lambda w: make_file(w.client, version=1_800_000_001),
}  # fmt: skip


@pytest.mark.parametrize("case", sorted(NOT_SHIPPABLE))
def test_only_the_clients_shippable_file_may_ship(boss, clock, fresh, case):
    NOT_SHIPPABLE[case](fresh)
    _refused(ask_first(boss, clock, fresh), "first_gated_file_not_shippable")


def test_a_release_that_gates_no_module_needs_no_features_file(boss, clock, fresh):
    plain = make_release("v1.2.0", mirror_state="mirrored")  # the test catalog gates from v1.3.0
    mirrored(plain, fresh.client)
    _refused(ask_first(boss, clock, SimpleNamespace(**{**vars(fresh), "release": plain})), "first_gated_not_needed")
    assert ask_plain(boss, clock, SimpleNamespace(**{**vars(fresh), "release": plain})).status_code == 202


def test_with_the_real_catalog_v1_3_0_takes_the_first_gated_deploy(boss, clock, fresh, monkeypatch):
    """BUG-9: the real catalog gates v1.3.0, so its first deploy goes with the features file (it was refused
    ``first_gated_not_needed`` while the catalog had no ``gated_since``), and a plain first deploy is refused."""
    monkeypatch.setattr(catalog, "FEATURES", REAL_CATALOG)  # undo the test entry: nothing else gates here
    assert features_services.gating_keys(TAG) == ["exams", "online_sales", "student_tracking"]
    plain = ask_plain(boss, clock, fresh)
    _refused(plain, "features_file_not_confirmed")
    assert plain.json()["first_gated_available"] is True
    response = ask_first(boss, clock, fresh)
    assert response.status_code == 202, response.content
    assert (only_row().kind, only_row().first_gated_file_id) == ("first", fresh.file.pk)


def test_with_the_real_catalog_an_older_release_still_needs_no_features_file(boss, clock, fresh, monkeypatch):
    monkeypatch.setattr(catalog, "FEATURES", REAL_CATALOG)
    plain = make_release("v1.2.0", mirror_state="mirrored")
    mirrored(plain, fresh.client)
    older = SimpleNamespace(**{**vars(fresh), "release": plain})
    _refused(ask_first(boss, clock, older), "first_gated_not_needed")
    assert ask_plain(boss, clock, older).status_code == 202


def test_confirm_re_checks_that_the_release_still_gates_modules(boss, clock, fresh, ssh, monkeypatch):
    original = catalog.FEATURES
    assert ask_first(boss, clock, fresh).status_code == 202
    row = dry(ssh, only_row())
    ungated = tuple(f.__class__(**{**f.__dict__, "gated_since": ""}) for f in original)
    monkeypatch.setattr(catalog, "FEATURES", ungated)
    response = confirm(boss, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "first_gated_not_needed")


def test_another_clients_file_is_not_shippable(boss, clock, fresh):
    other = make_file(make_client(slug="client-b", domain="client-b.example.com"))
    _refused(ask_first(boss, clock, fresh, file=other), "first_gated_file_not_shippable")


def test_the_database_keeps_the_file_on_first_deployments_only_and_never_changes_it(boss, clock, fresh):
    assert ask_first(boss, clock, fresh).status_code == 202
    row = only_row()
    with pytest.raises(DatabaseError), transaction.atomic():
        Deployment.objects.filter(pk=row.pk).update(first_gated_file=None)
    with pytest.raises(IntegrityError), transaction.atomic():
        Deployment.objects.create(job=row.job, client=fresh.client, server=fresh.server, release=fresh.release,
                                  kind="update", stage="uat", state="cancelled",
                                  first_gated_file=fresh.file)  # fmt: skip
    with pytest.raises(IntegrityError), transaction.atomic():
        Deployment.objects.create(job=row.job, client=fresh.client, server=fresh.server, release=fresh.release,
                                  kind="reconcile", reconciles=row, stage="uat", state="cancelled",
                                  first_gated_file=fresh.file)  # fmt: skip


def test_an_update_never_takes_the_exception(fresh, clock):
    server = Server.objects.get(pk=fresh.server.pk)
    for kind in ("update", "reconcile"):
        with pytest.raises(services.CheckRefused) as refused:
            prechecks._check_first_gated(fresh.client, server, fresh.release, kind, fresh.file, owner=True)
        assert refused.value.code in ("not_fresh",)


# --- the dry-run: the server's own word (Platform PR 197) ----------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [{"fresh": False}, {}, {"fresh": "true"}, {"fresh": 1}, {"fresh": None}, {"fresh": True, "dry_run": "true"}],
    ids=["false", "missing", "string", "number", "null", "dry_run_not_a_boolean"],
)
def test_a_dry_run_that_does_not_say_fresh_ends_not_fresh(boss, clock, fresh, ssh, extra):
    assert ask_first(boss, clock, fresh).status_code == 202
    data = {"step": "result", "status": "dry-run", "version": TAG, "previous": "none", "exit_code": 0, "dry_run": True}
    data = {k: v for k, v in data.items() if k != "dry_run" or "dry_run" not in extra}
    row = dry(ssh, only_row(), [line("preflight"), json.dumps({**data, **extra})])
    assert (row.state, row.dry_run_result) == ("dry_run_failed", "not_fresh")


def test_a_fresh_dry_run_waits_for_the_confirmation(boss, clock, fresh, ssh):
    assert ask_first(boss, clock, fresh).status_code == 202
    row = dry(ssh, only_row())
    assert (row.state, row.dry_run_result) == ("awaiting_confirmation", "dry_run_ok")


def test_previous_none_is_never_a_freshness_signal(boss, clock, fresh, ssh):
    assert ask_first(boss, clock, fresh).status_code == 202
    row = dry(ssh, only_row(), [result("dry-run", 0, previous="none")])  # no ``fresh``: an older deploy.sh
    assert (row.state, row.dry_run_result) == ("dry_run_failed", "not_fresh")


# --- the re-checks: confirm, run and the ssh-worker's claim ---------------------------------------------------------


def test_confirm_re_checks_the_exception(boss, clock, fresh, ssh):
    assert ask_first(boss, clock, fresh).status_code == 202
    row = dry(ssh, only_row())
    ServerHealth.objects.create(server=fresh.server, current={"detail": {"release": {"version": "junk"}}})
    response = confirm(boss, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "not_fresh")


def test_confirm_re_checks_the_same_file(boss, clock, fresh, ssh):
    assert ask_first(boss, clock, fresh).status_code == 202
    row = dry(ssh, only_row())
    make_file(fresh.client, version=1_800_000_002)  # a newer file: the pinned one is no longer the shippable one
    response = confirm(boss, clock, row)
    assert (response.status_code, response.json()["code"]) == (409, "first_gated_file_not_shippable")


def test_the_ssh_worker_re_checks_before_it_connects(boss, clock, fresh, ssh):
    row = to_queued(boss, clock, ssh, fresh)
    ServerHealth.objects.create(server=fresh.server, current={"detail": {"release": {"version": "junk"}}})
    calls = len(ssh.fake.calls)
    row = run_job(ssh, row, [])
    assert (row.state, row.refusal) == ("failed_nothing_changed", "not_fresh")
    assert len(ssh.fake.calls) == calls  # nothing ran, nothing installed
    assert not FeatureDelivery.objects.exists()


def test_the_ssh_worker_refuses_a_requester_who_is_no_longer_an_owner(boss, clock, fresh, ssh):
    from rbac.models import UserRole

    row = to_queued(boss, clock, ssh, fresh)
    deployer = sign_in(clock, "keeper@example.test", owner=True)  # another Owner, so the last one may lose the role
    assert deployer
    UserRole.objects.filter(user=boss.user).delete()
    row = run_job(ssh, row, [])
    assert row.state == "failed_nothing_changed" and row.refusal in ("owner_required", "permission_denied")


# --- the run and the install, in one job ------------------------------------------------------------------------------


def test_deployed_then_installed_confirms_the_file_and_the_next_deploy_passes_the_plain_check(boss, clock, fresh, ssh):
    row = to_queued(boss, clock, ssh, fresh)
    row = run_job(ssh, row, ["some output", installed(fresh.file)])
    assert (row.state, row.result) == ("verifying", "deployed")
    commands = [call["command"] for call in ssh.fake.calls]
    assert commands == [f"deploy {TAG} --dry-run", f"deploy {TAG}", "features install"]
    assert ssh.fake.calls[-1]["stdin"] in (CONTENT,)
    sent = first_delivery()
    assert (sent.state, sent.result, sent.deployment_id, sent.confirmed_via) == ("confirmed", "installed", row.pk,
                                                                                 "installer")  # fmt: skip
    assert FeatureFile.objects.get(pk=fresh.file.pk).state == "confirmed"
    services.chain_events()
    delivery.chain_events()
    (finished,) = events("deployment.first_gated_finished")
    assert finished.outcome == "success"
    assert (finished.details["state"], finished.details["file_state"]) == ("confirmed", "confirmed")
    assert events("features.file_confirmed") and not open_alerts(FAILED_ALERT)
    # verify as usual, then the next gated release needs no exception
    report(fresh.server, TAG)
    services.tick(timezone.now() + timedelta(seconds=2))
    assert Deployment.objects.get(pk=row.pk).state == "verified"
    newer = make_release("v1.4.0", mirror_state="mirrored")
    mirrored(newer, fresh.client)
    boss.step_up(clock, "deploy.request")
    body = {"release": str(newer.pk), "servers": [str(fresh.server.pk)], "reason": "next"}
    response = boss.send("post", f"/api/clients/{fresh.client.pk}/deployments/", body)
    assert response.status_code == 202, response.content
    assert response.json()["deployments"][0]["kind"] == "update"


@pytest.mark.parametrize(
    ("lines", "exit_status", "lost", "state", "result"),
    [
        (["{}"], 40, False, "refused", "installer_refused"),
        (["{}"], 19, False, "refused", "installer_refused"),
        ([], 0, True, "unknown", "lost"),
        (None, 0, False, "failed", "mismatch"),
    ],
    ids=["no_verifier_image_40", "expired_19", "lost", "mismatch"],
)  # fmt: skip
def test_an_install_that_does_not_confirm_is_critical_and_the_deployment_still_verifies(
    boss, clock, fresh, ssh, lines, exit_status, lost, state, result
):
    reason = {40: "no_verifier_image", 19: "expired"}.get(exit_status)
    if reason:
        lines = [installed(fresh.file, "refused", reason=reason)]
    if lines is None:
        lines = [installed(fresh.file, version=fresh.file.version + 1)]
    row = run_job(ssh, to_queued(boss, clock, ssh, fresh), lines, exit_status, lost=lost)
    sent = first_delivery()
    assert (sent.state, sent.result) == (state, result)
    services.chain_events()
    delivery.chain_events()
    (alert,) = open_alerts(FAILED_ALERT)
    assert alert.severity == "critical" and "gated modules are OFF" in alert.text
    (finished,) = events("deployment.first_gated_finished")
    assert finished.outcome == "refused" and finished.details["result"] == result
    report(fresh.server, TAG)
    services.tick(timezone.now() + timedelta(seconds=2))
    assert Deployment.objects.get(pk=row.pk).state == "verified"


def test_a_deploy_that_did_not_deploy_installs_nothing(boss, clock, fresh, ssh):
    row = to_queued(boss, clock, ssh, fresh)
    row = run_job(ssh, row, [], run_lines=[line("backup", "failed", 10), result("aborted", 10)], run_exit=10)
    assert row.state == "failed_nothing_changed"
    assert not FeatureDelivery.objects.exists()
    assert [c["command"] for c in ssh.fake.calls][-1] == f"deploy {TAG}"
    services.chain_events()
    (finished,) = events("deployment.first_gated_finished")
    assert (finished.outcome, finished.details["result"]) == ("refused", "not_deployed")
    assert not open_alerts(FAILED_ALERT)  # the deploy's own alert says it failed


def test_a_redelivered_run_task_installs_once(boss, clock, fresh, ssh):
    row = run_job(ssh, to_queued(boss, clock, ssh, fresh), [installed(fresh.file)])
    deploy_jobs.run(str(row.pk))
    assert services.start_first_gated_delivery(row.pk) is None
    assert FeatureDelivery.objects.filter(deployment=row).count() == 1
    assert [c["command"] for c in ssh.fake.calls].count("features install") == 1


def _ended_with_the_alert(row, result):
    """The deploy still verifies; its features install ended ``result`` with the critical alert, recorded once."""
    services.chain_events()
    delivery.chain_events()
    (finished,) = events("deployment.first_gated_finished")
    assert (finished.outcome, finished.details["result"]) == ("refused", result)
    (alert,) = open_alerts(FAILED_ALERT)
    assert alert.severity == "critical" and "gated modules are OFF" in alert.text
    assert Deployment.objects.get(pk=row.pk).state == "verifying"


@pytest.mark.parametrize("where", ["start", "install"])
def test_an_install_that_raises_in_the_job_is_recorded_with_the_alert(boss, clock, fresh, ssh, monkeypatch, where):
    def boom(*args, **kwargs):
        raise RuntimeError("worker error")

    target = (services, "start_first_gated_delivery") if where == "start" else (deploy_jobs.feature_jobs, "install")
    monkeypatch.setattr(*target, boom)
    row = run_job(ssh, to_queued(boss, clock, ssh, fresh), [installed(fresh.file)])
    assert "features install" not in [c["command"] for c in ssh.fake.calls]
    assert (first_delivery().state, first_delivery().result) == ("failed", "never_started")  # at once, not by the tick
    _ended_with_the_alert(row, "never_started")


def test_a_worker_dying_between_the_run_and_the_install_leaves_a_queued_delivery(boss, clock, fresh, ssh, monkeypatch):
    monkeypatch.setattr(deploy_jobs, "_first_gated_install", lambda deployment_id: None)  # died after record_run
    row = run_job(ssh, to_queued(boss, clock, ssh, fresh), [installed(fresh.file)])
    assert first_delivery().state == "queued"  # committed with the run's result
    deploy_jobs.run(str(row.pk))  # the redelivered task stops at the claim
    assert "features install" not in [c["command"] for c in ssh.fake.calls]
    delivery.tick(timezone.now() + delivery.QUEUE_LIMIT + timedelta(minutes=1))
    assert (first_delivery().state, first_delivery().result) == ("failed", "never_started")
    _ended_with_the_alert(row, "never_started")


def test_the_tick_ends_a_deployed_first_gated_deploy_with_no_delivery(boss, clock, fresh, ssh, monkeypatch):
    monkeypatch.setattr(delivery, "create_first_deploy", lambda *args: None)  # nothing queued, nothing recorded
    row = run_job(ssh, to_queued(boss, clock, ssh, fresh), [installed(fresh.file)])
    assert not FeatureDelivery.objects.exists()
    delivery.tick(timezone.now() + timedelta(minutes=1))
    services.chain_events()
    assert not events("deployment.first_gated_finished")  # not before ORPHAN_AFTER
    delivery.tick(timezone.now() + delivery.ORPHAN_AFTER + timedelta(minutes=1))
    delivery.tick(timezone.now() + delivery.ORPHAN_AFTER + timedelta(minutes=2))  # once
    _ended_with_the_alert(row, "not_started")


def test_a_run_with_no_result_found_running_the_release_opens_the_alert(boss, clock, fresh, ssh):
    row = to_queued(boss, clock, ssh, fresh)
    ssh.set("deploy", RUN_OK[:2], lost=True)
    deploy_jobs.run(str(row.pk))
    assert Deployment.objects.get(pk=row.pk).state == "unknown"
    assert not FeatureDelivery.objects.exists()  # installed only after "deployed"
    base = timezone.now()
    for seconds in (1, 2, 3):
        report(fresh.server, TAG, base + timedelta(seconds=seconds))
    services.tick()
    row = Deployment.objects.get(pk=row.pk)
    assert (row.state, row.result) == ("reconciled", "succeeded_unrecorded")
    (alert,) = open_alerts(FAILED_ALERT)
    assert alert.severity == "critical" and "never installed" in alert.text


def test_the_busy_exception_covers_only_the_linked_delivery(boss, clock, fresh, ssh):
    row = to_queued(boss, clock, ssh, fresh)
    ssh.set("deploy", RUN_OK)
    from deployments import services as engine

    claim = engine.claim_run(row.pk)
    engine.record_run(claim.deployment_id, transport.Outcome(0, RUN_OK, False, 5), revoked=True)
    linked_id = engine.start_first_gated_delivery(row.pk)
    linked = FeatureDelivery.objects.get(pk=linked_id)
    row = Deployment.objects.get(pk=row.pk)
    client, server = Client.objects.get(pk=fresh.client.pk), Server.objects.get(pk=fresh.server.pk)
    delivery.check_delivery(client, server, delivery=linked)  # its own deployment does not make it wait
    manual = FeatureDelivery(file=fresh.file, client=client, server=server, trigger="manual")
    with pytest.raises(services.CheckRefused) as refused:
        delivery.check_delivery(client, server, delivery=manual)
    assert refused.value.code in ("server_has_no_release", "server_busy")
    prechecks._check_busy(client, server, job=row.job, deployment=row)  # the linked delivery is the deployment's own
    other = Deployment(pk=None, server=server)
    with pytest.raises(services.CheckRefused) as refused:
        prechecks._check_busy(client, server, job=row.job, deployment=other)
    assert refused.value.code in ("server_busy",)


# --- deliveries to a server with no release ---------------------------------------------------------------------------


def test_a_person_cannot_deliver_to_a_server_with_no_release(fresh, clock, fake):
    person = sign_in(clock, "deliverer@example.test", {"features.sign": "all", "clients.view": "all",
                                                       "servers.view": "all"})  # fmt: skip
    person.step_up(clock, "features.deliver")
    response = person.send("post", f"/api/features/files/{fresh.file.pk}/deliver/")
    assert (response.status_code, response.json()["code"]) == (409, "server_has_no_release")
    assert not FeatureDelivery.objects.exists() and fake.calls == []


def test_the_tick_never_delivers_to_a_server_with_no_release(fresh, fake, monkeypatch):
    sent = []
    monkeypatch.setattr(delivery, "_send", lambda pk: sent.append(pk))
    SigningRequest.objects.filter(pk=fresh.file.request_id).update(risky=True, hold_started_at=timezone.now())
    delivery.tick()
    (row,) = FeatureDelivery.objects.all()
    assert (row.state, row.result) == ("refused", "server_has_no_release")
    assert sent == [] and fake.calls == []
    assert FeatureFile.objects.get(pk=fresh.file.pk).state == "signed"  # never failed by it: still shippable
    assert prechecks.shippable_file(fresh.client) == FeatureFile.objects.get(pk=fresh.file.pk)


# --- the audit: ids, the version and the sha256 only ----------------------------------------------------------------


def test_the_new_events_carry_no_token_bytes_or_signature(boss, clock, fresh, ssh):
    run_job(ssh, to_queued(boss, clock, ssh, fresh), [installed(fresh.file, "refused", reason="expired")], 19)
    services.chain_events()
    delivery.chain_events()
    rows = [*events("deployment.first_gated_requested"), *events("deployment.first_gated_finished")]
    assert len(rows) == 2
    stored = json.dumps([row.details for row in rows] + [row.details for row in DeployEvent.objects.all()])
    for needle in ("test-only", "payload", "signature", "token", "password"):
        assert needle not in stored
    assert all(set(row.details) <= {"job_id", "server_id", "tag", "file_id", "version", "sha256", "delivery_id",
                                    "state", "result", "file_state"} for row in rows)  # fmt: skip
    assert AuditEvent.objects.filter(action="deployment.first_gated_finished", outcome="refused").exists()


# --- the exit map (pure) ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("extra", "exit_status", "want"),
    [
        ({"fresh": True}, 0, True),
        ({"fresh": False}, 0, False),
        ({}, 0, False),
        ({"fresh": "true"}, 0, False),
        ({"fresh": 1}, 0, False),
        ({"fresh": None}, 0, False),
        ({"fresh": True, "exit_code": 4}, 4, False),
        ({"fresh": True}, 4, False),
        ({"fresh": True, "dry_run": False}, 0, False),
    ],
    ids=["true", "false", "missing", "string", "number", "null", "non_zero_exit", "process_exit", "not_a_dry_run"],
)  # fmt: skip
def test_fresh_is_a_strict_boolean_of_an_exit_zero_dry_run(extra, exit_status, want):
    data = {"step": "result", "status": "dry-run", "version": TAG, "previous": "none", "exit_code": 0, "dry_run": True,
            **extra}  # fmt: skip
    parsed = exitmap.parse([json.dumps(data)])
    assert exitmap.fresh_dry_run(exit_status, False, parsed) is want
    assert exitmap.fresh_dry_run(exit_status, True, parsed) is False  # a lost session is never fresh


def test_previous_stays_information_only():
    for previous in ("none", "v1.2.0", None, "junk"):
        data = {"step": "result", "status": "dry-run", "exit_code": 0, "dry_run": True, "previous": previous}
        assert exitmap.fresh_dry_run(0, False, exitmap.parse([json.dumps(data)])) is False
