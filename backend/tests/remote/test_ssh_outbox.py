"""The ssh-worker holds SSH_KEK and the database only (ARCHITECTURE.md §9, PR 3e review): it never writes the audit
chain (keyed by DATA_KEK), opens an alert or sends a notice. It leaves ``fleet.SshEvent`` rows; the default worker
(``fleet.tasks.chain_ssh_events``: beat every minute, and a task sent at commit) records them, opens the critical
host-key alert and tells the Owners. A host-key mismatch still fails closed at once, and its alert is never lost."""

from __future__ import annotations

import hashlib
import os
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from audit import catalog
from audit import services as audit
from audit.models import AuditEvent
from config.celery import app
from fleet import services as fleet
from fleet.models import Server, ServerCredential, SshEvent
from notifications import services as alerts
from notifications.models import Alert, Notification
from remote import endpoint_jobs, prepare_jobs, site_settings_jobs, transport
from remote import services as remote
from remote.actions import BootstrapMode
from tests.fleet.conftest import make_server, sign_in

from .conftest import OTHER_PIN, PIN, add_key, make_release, ready_server

pytestmark = pytest.mark.django_db
PASSWORD = b"Test-Only-Registry-Pw-0123456789"
THIRD_PIN = "SHA256:" + "R" * 43


@pytest.fixture
def target(ssh_kek):
    server = ready_server()
    add_key(server)
    return {"server": server, "release": make_release("v2.0.1")}


def _refused(call, code):
    with pytest.raises(remote.RemoteRefused) as caught:
        call()
    assert caught.value.code in (code,)


def _no_data_kek(settings, monkeypatch):
    """The ssh-worker's environment: SSH_KEK (the ``ssh_kek`` fixture), and no DATA_KEK, SMTP or Telegram. Any write
    to the audit chain now raises, because the ring cannot be read."""
    settings.DATA_KEK, settings.DATA_KEK_RETIRED = "", ""
    settings.EMAIL_HOST_PASSWORD = ""
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)


def test_every_ssh_worker_path_runs_without_data_kek_and_records_nothing_itself(
    ssh_kek, fake, settings, monkeypatch, clock
):
    owner = sign_in(clock, "outbox-owner@example.test", owner=True).user
    settings.REMOTE_PREPARE_FROM = "203.0.113.5"
    kept, failing = _prepare_running(owner, "prep-1"), _prepare_running(owner, "prep-2")
    server = ready_server()
    boot_server = ready_server(status="provisioned", label="boot-1")
    release = make_release("v2.0.2")
    before = (AuditEvent.objects.count(), Alert.objects.count(), Notification.objects.count(), len(mail.outbox))
    _no_data_kek(settings, monkeypatch)

    add_key(server)  # the host command, in the ssh-worker
    add_key(server, replace=True)  # a rotation
    add_key(boot_server, ServerCredential.Kind.SSH_BOOTSTRAP)
    assert remote.dry_run(server.pk, release.pk).exit_status == 0  # also destroys the rotated key
    remote.deploy(server.pk, release.pk, PASSWORD)
    remote.bootstrap(boot_server.pk, BootstrapMode.HARDEN)  # destroys the bootstrap key once root refuses it
    # GAP 4: a setup that worked while root still accepts the key (key_left), and one that failed
    from tests.deployments.test_prepare import SETUP_OK

    fake.login_result, fake.outcome = False, transport.Outcome(0, SETUP_OK, False, 5)
    prepare_jobs.run(str(kept.pk))
    fake.outcome = transport.Outcome(1, ["setup: missing docker"], False, 5)
    prepare_jobs.run(str(failing.pk))
    # GAP 15: a panel-endpoints update the server refused (exit 2): its end goes through the outbox, with its alert
    job = _endpoints_queued(owner, server, settings)
    fake.outcome = transport.Outcome(2, ['{"step":"panel-endpoints","action":"set","status":"refused",'
                                         '"registry_host":null,"hooks_base_url":null,"report_url":null,'
                                         '"monthly_url":null,"retagged":0,"untagged":0,"agent":"not_run",'
                                         '"backup":null,"exit_code":2}'], False, 5)  # fmt: skip
    endpoint_jobs.update(str(job.pk))
    # a change of a site's payment values, on a server whose scripts do not know the command
    fake.outcome = transport.Outcome(126, [], False, 5)
    site_settings_jobs.change(str(_site_change_queued(owner, server).pk))
    _env_copy_fetched(fake, settings, server)
    fake.raises = transport.HostKeyRefused(OTHER_PIN)
    _refused(lambda: remote.dry_run(server.pk, release.pk), "host_key_mismatch")

    assert (AuditEvent.objects.count(), Alert.objects.count(), Notification.objects.count(), len(mail.outbox)) == before
    pending = list(SshEvent.objects.filter(chained_at__isnull=True).values_list("action", flat=True))
    assert sorted(set(pending)) == sorted(SshEvent.Action.values)  # every kind of event went through the outbox

    settings.DATA_KEK = os.environ["DATA_KEK"]  # back in the default worker, which holds the ring
    assert fleet.chain_ssh_events() == len(pending)
    assert not SshEvent.objects.filter(chained_at__isnull=True).exists()
    recorded = list(AuditEvent.objects.order_by("seq").values_list("action", flat=True))[before[0] :]
    # one event each, in the order they happened (the alert's own "alert.opened" comes with the mismatch)
    assert [action for action in recorded if action in SshEvent.Action.values] == pending
    # the mismatch, the key left on a server, the failed prepare, the failed endpoints update
    assert recorded.count("alert.opened") == 4
    assert Alert.objects.filter(kind="server.host_key_mismatch", severity="critical").count() == 1
    assert Alert.objects.filter(kind="server.prepare_root_key_left", severity="critical").count() == 1
    assert Alert.objects.filter(kind="server.prepare_failed", severity="warning").count() == 1
    assert Alert.objects.filter(kind="server.endpoints_failed", severity="warning").count() == 1


def _endpoints_queued(owner, server, settings):
    """A GAP 15 panel-endpoints update, queued with the panel's own (made-up) values."""
    from deployments.models import EndpointsJob

    settings.PANEL_REGISTRY_HOST, settings.PANEL_HOOKS_BASE_URL = (
        "registry.cp.example.com/edtech",
        "https://hooks.cp.example.com",
    )
    return EndpointsJob.objects.create(  # guard: unscoped-ok: test
        server=server, client=server.client, action="set", requested_by=owner,
        registry_host=settings.PANEL_REGISTRY_HOST, hooks_base_url=settings.PANEL_HOOKS_BASE_URL,
    )  # fmt: skip


def _env_copy_fetched(fake, settings, server):
    from deployments.models import EnvCopyFetch
    from remote import env_copy_jobs
    from tests.deployments.test_env_copies import sealed_outcome
    from tests.envbackup.conftest import public_key

    settings.ENV_BACKUP_RECIPIENT = public_key()
    row = EnvCopyFetch.objects.create(  # guard: unscoped-ok: test
        server=server, client=server.client, request=uuid.uuid4(), state="queued", asked_at=timezone.now(),
    )  # fmt: skip
    fake.outcome = sealed_outcome(row)
    env_copy_jobs.fetch(str(row.pk), str(row.request))
    row.refresh_from_db()
    assert row.state == "ok"


def _site_change_queued(owner, server):
    from deployments.models import SiteSettingsJob

    return SiteSettingsJob.objects.create(  # guard: unscoped-ok: test
        server=server, client=server.client, action="set", requested_by=owner, fields=["payment.wallet"],
        changes={"contact": {}, "payment": {"wallet": "1"}}, seen={"contact": {}, "payment": {}},
    )  # fmt: skip


def _prepare_running(owner, label):
    """A GAP 4 prepare at ``running`` (the default worker fetched and checked the scripts already)."""
    from deployments.models import ServerPrepare, ServerPrepareFile
    from tests.deployments.test_prepare import SCRIPTS, verified_release

    server = ready_server(status="planned", label=label)
    add_key(server)
    add_key(server, ServerCredential.Kind.SSH_BOOTSTRAP)
    release = verified_release(f"v1.3.{label[-1]}")
    row = ServerPrepare.objects.create(  # guard: unscoped-ok: test
        server=server,
        client=server.client,
        release=release,
        requested_by=owner,
        started_by=owner,
        state="running",
        presented_fingerprint=PIN,
        confirmed_fingerprint=PIN,
    )
    for name, content in SCRIPTS.items():
        ServerPrepareFile.objects.create(  # guard: unscoped-ok: test
            prepare=row, name=name, sha256=hashlib.sha256(content).hexdigest(), content=content
        )
    return row


def test_a_mismatch_fails_closed_at_once_and_its_alert_is_never_lost(target, fake, monkeypatch):
    fake.raises = transport.HostKeyRefused(OTHER_PIN)
    server, release = target["server"], target["release"]
    _refused(lambda: remote.deploy(server.pk, release.pk, PASSWORD), "host_key_mismatch")  # refused before the worker
    assert Alert.objects.count() == 0 and SshEvent.objects.filter(alert_text__gt="").count() == 1

    def broken(*args, **kwargs):
        raise RuntimeError("the alert table is locked")

    monkeypatch.setattr(alerts, "open_alert", broken)
    fleet.chain_ssh_events()  # the mismatch row fails and stays pending; the other row is recorded
    assert SshEvent.objects.filter(chained_at__isnull=True, action="server.host_key_mismatch").count() == 1
    assert not AuditEvent.objects.filter(action="server.host_key_mismatch").exists()  # same transaction: rolled back

    monkeypatch.undo()
    fleet.chain_ssh_events()
    fleet.chain_ssh_events()  # a second run finds nothing left: chained exactly once
    assert AuditEvent.objects.filter(action="server.host_key_mismatch").count() == 1
    alert = Alert.objects.get(kind="server.host_key_mismatch")
    assert alert.severity == "critical" and OTHER_PIN in alert.text and PIN in alert.text


def test_another_presented_key_is_a_new_alert_and_the_same_one_is_not(target, fake):
    server, release = target["server"], target["release"]
    for presented in (OTHER_PIN, OTHER_PIN, THIRD_PIN):
        fake.raises = transport.HostKeyRefused(presented)
        _refused(lambda: remote.dry_run(server.pk, release.pk), "host_key_mismatch")
    fleet.chain_ssh_events()
    open_alerts = Alert.objects.filter(kind="server.host_key_mismatch", resolved_at__isnull=True)
    assert open_alerts.count() == 2
    assert {alert.dedupe for alert in open_alerts} == {
        fleet.host_key_alert_dedupe(server.pk, {"reason": "changed", "presented_fingerprint": pin})
        for pin in (OTHER_PIN, THIRD_PIN)
    }
    assert AuditEvent.objects.filter(action="server.host_key_mismatch").count() == 3  # every refusal is recorded


def test_the_chaining_runs_on_the_default_worker_every_minute(settings):
    entry = next(e for e in settings.CELERY_BEAT_SCHEDULE.values() if e["task"] == "fleet.tasks.chain_ssh_events")
    assert entry["schedule"] == 60
    assert app.amqp.router.route({}, "fleet.tasks.chain_ssh_events")["queue"].name == "celery"


def test_the_outbox_refuses_what_the_audit_log_would_refuse(target):
    rows = SshEvent.objects.count()
    with pytest.raises(ValueError):
        fleet.ssh_event("remote.command_run", actor=audit.SYSTEM, server_id=target["server"].pk, details={"stdin": "x"})
    with pytest.raises(ValueError):
        fleet.ssh_event("server.host_key_set", actor=audit.SYSTEM, server_id=target["server"].pk)  # not an SSH event
    assert SshEvent.objects.count() == rows


# --- the first pin (design/phase-3.md §2.1) --------------------------------------------------------------------------


def test_no_ssh_job_runs_during_the_hold_of_a_first_pin(ssh_kek, fake, clock):
    holder = sign_in(clock, "first-pin-ssh@example.test", {"servers.set_host_key": "all", "servers.manage": "all"})
    server = make_server(client=ready_server().client)
    holder.step_up(clock, "servers.set_host_key")
    body = {"version": 1, "address": "192.0.2.30", "ssh_host_key_fingerprint": PIN}
    assert holder.send("post", f"/api/servers/{server.pk}/host-key/", body).status_code == 200
    version = Server.objects.get(pk=server.pk).version
    moved = holder.send("patch", f"/api/servers/{server.pk}/", {"version": version, "status": "provisioned"})
    assert moved.status_code == 200
    add_key(server)
    release = make_release("v2.0.3")
    _refused(lambda: remote.dry_run(server.pk, release.pk), "host_hold")
    assert fake.calls == []
    Server.objects.filter(pk=server.pk).update(host_hold_until=timezone.now() - timedelta(seconds=1))
    assert remote.dry_run(server.pk, release.pk).exit_status == 0


# --- the legacy audit name -------------------------------------------------------------------------------------------


def test_the_old_host_key_action_is_kept_for_old_events_and_never_recorded(clock):
    entry = catalog.get("servers.host_key_changed")
    assert entry.legacy and "fields" in entry.details
    with pytest.raises(ValueError):
        audit.record("servers.host_key_changed", actor=audit.SYSTEM, details={"fields": ["address"]})
    reader = sign_in(clock, "legacy-reader@example.test", {"audit.view": "all"})
    response = reader.get("/api/audit/?action=servers.host_key_changed")
    assert response.status_code == 200, response.content
