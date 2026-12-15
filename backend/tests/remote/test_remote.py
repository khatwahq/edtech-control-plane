"""remote's checks before and around a connection (design/phase-3.md §2, ARCHITECTURE.md §3-4), with the network faked
(``conftest.fake``): the hold, the host-key pin (unknown and changed), the key, the release, the version, the address,
the process (SSH_KEK only in the ssh-worker), the audit events and alerts, and that the private key never shows up in
a log, an API answer, an audit event or an alert."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from audit.models import AuditEvent
from fleet import services as fleet
from fleet.models import Server, ServerCredential
from notifications.models import Alert
from remote import services as remote
from remote import transport
from remote.actions import BootstrapMode
from tests.fleet.conftest import sign_in

from .conftest import ADDRESS, OTHER_PIN, PIN, add_key, make_release, ready_server

pytestmark = pytest.mark.django_db
OPS = ServerCredential.Kind.SSH_EDTECH_OPS
BOOT = ServerCredential.Kind.SSH_BOOTSTRAP
PASSWORD = b"Test-Only-Registry-Pw-0123456789"


@pytest.fixture
def target(ssh_kek):
    server = ready_server()
    row, new = add_key(server)
    return {"server": server, "row": row, "key": new, "release": make_release("v1.4.2")}


def _events(action):
    """The audit events of ``action``, after the default worker has recorded what the ssh-worker left (the beat task's
    body): the ssh-worker itself never writes the chain."""
    fleet.chain_ssh_events()
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))


def _refused(call, code):
    with pytest.raises(remote.RemoteRefused) as caught:
        call()
    assert caught.value.code in (code,)
    return caught.value


# --- what reaches the transport --------------------------------------------------------------------------------------


def test_a_dry_run_sends_exactly_the_fixed_command_with_stdin_closed(target, fake):
    result = remote.dry_run(target["server"].pk, target["release"].pk)
    assert result.exit_status == 0
    (call,) = fake.calls
    assert call["command"] == "deploy v1.4.2 --dry-run" and call["stdin"] == b""
    assert call["username"] == "edtech-ops" and call["address"] == ADDRESS and call["port"] == 22
    assert call["pinned"] == PIN and call["private_key"] == target["key"].private_key
    (event,) = _events("remote.command_run")
    assert event.outcome == "success" and event.actor_label == "system"
    assert event.details == {
        "command": "dry_run",
        "version": "v1.4.2",
        "exit_status": 0,
        "lost": False,
        "duration_ms": 5,
    }


def test_a_deploy_writes_the_password_to_stdin_and_nowhere_else(target, fake, caplog):
    caplog.set_level(logging.DEBUG)
    remote.deploy(target["server"].pk, target["release"].pk, PASSWORD)
    (call,) = fake.calls
    assert call["command"] == "deploy v1.4.2" and call["stdin"] in (PASSWORD + b"\n",)
    stored = json.dumps([event.details for event in AuditEvent.objects.all()])
    assert PASSWORD.decode() not in stored and PASSWORD.decode() not in caplog.text


@pytest.mark.parametrize(
    "password",
    [b"", b"short", b"x" * 257, b"has space in it 0123", b"line\nbreak-0123456789", "a-string-0123456789", None],
)
def test_a_bad_registry_password_is_refused_before_any_connection(target, fake, password):
    _refused(lambda: remote.deploy(target["server"].pk, target["release"].pk, password), "invalid_password")
    assert fake.calls == []


def test_the_address_and_pin_are_read_at_connect_time(target, fake):
    Server.objects.filter(pk=target["server"].pk).update(address="192.0.2.99", ssh_host_key_fingerprint=OTHER_PIN)
    remote.dry_run(target["server"].pk, target["release"].pk)
    assert (fake.calls[0]["address"], fake.calls[0]["pinned"]) == ("192.0.2.99", OTHER_PIN)


def test_a_lost_session_is_reported_and_audited_never_retried(target, fake):
    fake.outcome = transport.Outcome(None, [], True, 900)
    result = remote.deploy(target["server"].pk, target["release"].pk, PASSWORD)
    assert result.lost and result.exit_status is None and len(fake.calls) == 1
    assert _events("remote.command_run")[0].details["lost"] is True


# --- the hold --------------------------------------------------------------------------------------------------------


def test_the_hold_blocks_every_ssh_job_until_it_ends(target, fake):
    server = target["server"]
    Server.objects.filter(pk=server.pk).update(host_hold_until=timezone.now() + timedelta(minutes=30))
    _refused(lambda: remote.dry_run(server.pk, target["release"].pk), "host_hold")
    _refused(lambda: remote.deploy(server.pk, target["release"].pk, PASSWORD), "host_hold")
    assert fake.calls == []
    (refusal, _) = _events("remote.command_run")
    assert refusal.outcome == "refused" and refusal.details["refusal"] == "host_hold"
    Server.objects.filter(pk=server.pk).update(host_hold_until=timezone.now() - timedelta(seconds=1))
    assert remote.dry_run(server.pk, target["release"].pk).exit_status == 0


def test_a_chained_change_holds_ssh_until_the_new_hold_ends(target, fake, clock):
    """design/phase-3.md §2.1, second named test: A -> B (hold) -> C (hold) -> "revert to B" is a new change with a
    new hold, and no SSH job runs before it ends."""
    owner = sign_in(clock, "remote-owner@example.test", owner=True)
    server = target["server"]
    for address in ("192.0.2.21", "192.0.2.22", "192.0.2.21"):  # B, C, then B again
        owner.step_up(clock, "servers.set_host_key")
        version = Server.objects.get(pk=server.pk).version
        body = {"version": version, "address": address}
        assert owner.send("post", f"/api/servers/{server.pk}/host-key/", body).status_code == 200
    row = Server.objects.get(pk=server.pk)
    assert row.address == "192.0.2.21" and row.host_prior_address == ADDRESS
    _refused(lambda: remote.dry_run(server.pk, target["release"].pk), "host_hold")
    assert fake.calls == []


# --- the host-key pin ------------------------------------------------------------------------------------------------


def test_an_unknown_pin_fails_closed_with_a_critical_alert(target, fake):
    Server.objects.filter(pk=target["server"].pk).update(ssh_host_key_fingerprint="")
    _refused(lambda: remote.dry_run(target["server"].pk, target["release"].pk), "host_key_unknown")
    assert fake.calls == []
    (event,) = _events("server.host_key_mismatch")
    assert event.details == {
        "expected_fingerprint": "",
        "presented_fingerprint": "",
        "reason": "unknown",
        "command": "dry_run",
    }
    alert = Alert.objects.get(kind="server.host_key_mismatch")
    assert alert.severity == "critical" and alert.subject_id == target["server"].pk


def test_a_changed_host_key_fails_closed_with_a_critical_alert(target, fake):
    fake.raises = transport.HostKeyRefused(OTHER_PIN)
    _refused(lambda: remote.deploy(target["server"].pk, target["release"].pk, PASSWORD), "host_key_mismatch")
    (event,) = _events("server.host_key_mismatch")
    assert event.details["expected_fingerprint"] == PIN and event.details["presented_fingerprint"] == OTHER_PIN
    assert event.details["reason"] == "changed"
    alert = Alert.objects.get(kind="server.host_key_mismatch")
    assert alert.severity == "critical" and OTHER_PIN in alert.text and ADDRESS not in alert.text
    (refusal,) = _events("remote.command_run")
    assert refusal.outcome == "refused" and refusal.details["refusal"] == "host_key_mismatch"


def test_the_pin_check_accepts_only_the_pinned_ed25519_key():
    import asyncssh

    key = asyncssh.generate_private_key("ssh-ed25519")
    presented = key.export_public_key()
    public = asyncssh.import_public_key(presented)
    right = transport._PinnedClient(public.get_fingerprint("sha256"))
    assert right.validate_host_public_key("h", "192.0.2.1", 22, public)
    wrong = transport._PinnedClient(OTHER_PIN)
    assert not wrong.validate_host_public_key("h", "192.0.2.1", 22, public)
    assert wrong.presented == public.get_fingerprint("sha256")
    assert not transport._PinnedClient("").validate_host_public_key("h", "192.0.2.1", 22, public)
    assert transport.HOST_KEY_ALGORITHMS == ["ssh-ed25519"]


def test_the_connection_options_allow_nothing_but_the_one_key():
    options = transport._options(transport._PinnedClient(PIN), "edtech-ops", object())
    assert options["known_hosts"] == ([], [], []) and options["config"] == []
    assert options["agent_path"] is None and options["agent_forwarding"] is False
    assert options["x11_forwarding"] is False and options["password"] is None
    for name in ("password_auth", "kbdint_auth", "gss_auth", "gss_kex", "host_based_auth"):
        assert options[name] is False, name


# --- the server, the release, the key and the process ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"status": "planned"}, "server_state"),
        ({"status": "decommissioned"}, "server_archived"),
        ({"archived_at": timezone.now()}, "server_archived"),
        ({"address": ""}, "address_not_public"),
    ],
)
def test_the_server_must_be_reachable_and_in_service(target, fake, change, code):
    Server.objects.filter(pk=target["server"].pk).update(**change)
    _refused(lambda: remote.dry_run(target["server"].pk, target["release"].pk), code)
    assert fake.calls == []


def test_a_private_address_is_refused_outside_the_container_test(target, fake, settings):
    settings.REMOTE_ALLOW_PRIVATE_ADDRESSES = False
    for address in (ADDRESS, "127.0.0.1", "10.0.0.5", "169.254.1.1", "::1"):
        Server.objects.filter(pk=target["server"].pk).update(address=address)
        _refused(lambda: remote.dry_run(target["server"].pk, target["release"].pk), "address_not_public")
    assert fake.calls == []


@pytest.mark.parametrize(
    ("fields", "code"),
    [({"withdrawn": True}, "release_not_deployable"), ({"integrity_alert": True}, "release_not_deployable")],
)
def test_the_release_must_be_deployable(target, fake, fields, code):
    release = make_release("v2.0.0", **fields)
    _refused(lambda: remote.dry_run(target["server"].pk, release.pk), code)
    assert fake.calls == []


@pytest.mark.parametrize("tag", ["v1.0.0-rc.1", "v1.0.0-beta", "v1" + "0" * 40 + ".0.0"])
def test_a_release_tag_the_dispatcher_would_refuse_never_reaches_the_server(target, fake, tag):
    """Pre-release tags are valid releases in the panel, but not deploy targets: the dispatcher accepts vX.Y.Z only."""
    release = make_release(tag)
    _refused(lambda: remote.deploy(target["server"].pk, release.pk, PASSWORD), "invalid_version")
    _refused(lambda: remote.dry_run(target["server"].pk, release.pk), "invalid_version")
    assert fake.calls == []


@pytest.mark.parametrize("tag", ["v1.0.0; id", "v01.0.0", "v1.0.0 --force", "v1.0.0\nid", "$(id)", "v1.0.0\x00"])
def test_a_hostile_tag_read_from_the_database_never_reaches_the_server(target, fake, monkeypatch, tag):
    """The database refuses these tags (releases_release_tag_semver), but the ssh-worker trusts no row (T5: the DB can
    be written): a row that somehow holds one still cannot widen the command."""
    from types import SimpleNamespace

    row = {
        "tag": tag,
        "withdrawn": False,
        "integrity_alert": False,
        "release_json": None,
        "release_json_sig": None,
        "release_json_sha256": "",
    }
    found = SimpleNamespace(values=lambda *names: SimpleNamespace(first=lambda: {name: row[name] for name in names}))
    rows = SimpleNamespace(filter=lambda **kwargs: found)
    monkeypatch.setattr(remote, "Release", SimpleNamespace(objects=rows))
    _refused(lambda: remote.deploy(target["server"].pk, uuid.uuid4(), PASSWORD), "invalid_version")
    assert fake.calls == []


def test_unknown_ids_are_refused(target, fake):
    _refused(lambda: remote.dry_run(uuid.uuid4(), target["release"].pk), "server_not_found")
    _refused(lambda: remote.dry_run(target["server"].pk, uuid.uuid4()), "release_not_found")
    _refused(lambda: remote.bootstrap(uuid.uuid4(), BootstrapMode.RUN), "server_not_found")
    assert fake.calls == []


def test_no_key_no_connection(ssh_kek, fake):
    server = ready_server()
    _refused(lambda: remote.dry_run(server.pk, make_release("v1.0.1").pk), "no_key")
    assert fake.calls == []


def test_web_and_worker_have_no_ssh_kek_and_cannot_use_a_key(target, fake, settings):
    settings.SSH_KEK = ""
    _refused(lambda: remote.dry_run(target["server"].pk, target["release"].pk), "not_ssh_worker")
    from vault import services as vault

    with pytest.raises(vault.SshKekMissing):
        fleet.ssh_private_key(target["row"])
    assert fake.calls == []


def test_a_key_encrypted_under_another_ssh_kek_does_not_decrypt(target, fake, settings):
    import base64
    import secrets

    settings.SSH_KEK = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    _refused(lambda: remote.dry_run(target["server"].pk, target["release"].pk), "key_unreadable")
    assert fake.calls == []


# --- the private key never shows -----------------------------------------------------------------------------------


def _key_material(new) -> list[str]:
    body = b"".join(line for line in new.private_key.splitlines() if b"PRIVATE KEY" not in line).decode()
    return [body[i : i + 24] for i in range(0, len(body) - 24, 24)]


def test_the_private_key_is_never_in_a_log_an_api_answer_an_audit_event_or_an_alert(ssh_kek, fake, caplog, clock):
    caplog.set_level(logging.DEBUG)
    server = ready_server()
    row, new = add_key(server)
    assert new.private_key not in bytes(row.private_ciphertext)
    assert repr(new) == f"NewKey({new.fingerprint})"
    fake.raises = transport.HostKeyRefused(OTHER_PIN)
    _refused(lambda: remote.dry_run(server.pk, make_release("v3.0.0").pk), "host_key_mismatch")
    fleet.chain_ssh_events()
    reader = sign_in(clock, "reader@example.test", {"servers.view": "all", "audit.view": "all", "alerts.view": "all"})
    answers = "".join(
        reader.get(path).content.decode()
        for path in (f"/api/servers/{server.pk}/", "/api/servers/", "/api/audit/", "/api/alerts/")
    )
    places = {
        "log": caplog.text,
        "api": answers,
        "audit": json.dumps([e.details for e in AuditEvent.objects.all()]),
        "alerts": " ".join(Alert.objects.values_list("text", flat=True)),
        "mail": " ".join(m.body for m in mail.outbox),
    }
    for name, text in places.items():
        for chunk in _key_material(new):
            assert chunk not in text, name
    assert "PRIVATE KEY" not in "".join(places.values())


def test_the_host_command_prints_public_parts_only(ssh_kek, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    server = ready_server()
    call_command("ssh_key", "generate", "--server", server.label)
    out = capsys.readouterr().out
    row = fleet.active_ssh_key(server.pk, OPS)
    assert row.public_key in out and row.fingerprint in out and "PRIVATE" not in out
    private = fleet.ssh_private_key(row)
    body = b"".join(line for line in private.splitlines() if b"PRIVATE KEY" not in line).decode()
    assert body[:40] not in out and body[:40] not in caplog.text
    (event,) = _events("server.ssh_key_generated")
    assert event.actor_label == "host" and event.details["fingerprint"] == row.fingerprint


def test_the_host_command_needs_the_ssh_worker(settings):
    from django.core.management.base import CommandError

    settings.SSH_KEK = ""
    server = ready_server()
    with pytest.raises(CommandError, match="ssh-worker"):
        call_command("ssh_key", "generate", "--server", server.label)
    assert fleet.active_ssh_key(server.pk, OPS) is None


# --- keys: rotation, bootstrap expiry, destruction -----------------------------------------------------------------


def test_one_active_key_per_kind_and_a_rotation_keeps_the_old_one_until_a_dry_run_passes(target, fake):
    server = target["server"]
    with pytest.raises(fleet.Conflict):
        add_key(server)
    _new_row, new = add_key(server, replace=True)
    old = ServerCredential.objects.get(pk=target["row"].pk)
    assert old.rotated_at is not None and old.destroyed_at is None and bytes(old.private_ciphertext)
    (rotated,) = _events("server.ssh_key_rotated")
    assert rotated.details["previous_fingerprint"] == old.fingerprint
    fake.outcome = transport.Outcome(4, [], False, 3)
    remote.dry_run(server.pk, target["release"].pk)
    assert ServerCredential.objects.get(pk=old.pk).destroyed_at is None  # a failed dry-run proves nothing
    fake.outcome = transport.Outcome(0, [], False, 3)
    remote.dry_run(server.pk, target["release"].pk)
    assert fake.calls[-1]["private_key"] == new.private_key
    old.refresh_from_db()
    assert old.destroyed_at is not None and not bytes(old.private_ciphertext) and not bytes(old.private_nonce)
    assert _events("server.ssh_key_destroyed")[0].details["reason"] == "rotated"


def test_a_bootstrap_key_is_destroyed_24_hours_after_issue(ssh_kek):
    server = ready_server(status="provisioned")
    row, _ = add_key(server, BOOT)
    assert timedelta(hours=23, minutes=59) < row.expires_at - timezone.now() <= timedelta(hours=24)
    assert fleet.destroy_expired_bootstrap_keys() == 0
    assert fleet.destroy_expired_bootstrap_keys(now=row.expires_at + timedelta(seconds=1)) == 1
    row.refresh_from_db()
    assert row.destroyed_at is not None and bytes(row.private_ciphertext) == b""
    assert _events("server.ssh_key_destroyed")[0].details["reason"] == "expired"
    assert fleet.destroy_expired_bootstrap_keys(now=row.expires_at + timedelta(hours=1)) == 0


def test_the_expiry_sweep_is_a_beat_task_on_the_default_worker(settings):
    entry = settings.CELERY_BEAT_SCHEDULE["fleet-bootstrap-key-expiry"]
    assert entry["task"] == "fleet.tasks.destroy_expired_bootstrap_keys" and entry["schedule"] <= 5 * 60


# --- bootstrap -------------------------------------------------------------------------------------------------------


@pytest.fixture
def boot(ssh_kek):
    server = ready_server(status="provisioned")
    row, new = add_key(server, BOOT)
    return {"server": server, "row": row, "key": new}


def test_a_bootstrap_run_sends_the_fixed_command_as_root_and_tells_every_owner(
    boot, fake, clock, django_capture_on_commit_callbacks
):
    owner = sign_in(clock, "boot-owner@example.test", owner=True)
    with django_capture_on_commit_callbacks(execute=True):
        remote.bootstrap(boot["server"].pk, BootstrapMode.RUN)
    (call,) = fake.calls
    client = Server.objects.select_related("client").get(pk=boot["server"].pk).client
    assert call["username"] == "root" and call["stdin"] == b""
    assert call["command"] == f"bash /root/edtech-bootstrap/bootstrap.sh run {client.slug} {client.domain}"
    assert call["private_key"] == boot["key"].private_key
    (event,) = _events("remote.bootstrap_run")
    assert event.details["mode"] == "run" and event.details["bootstrap_closed"] is False
    assert [m.to[0] for m in mail.outbox if "bootstrap run" in m.subject] == [owner.user.email]
    assert fake.logins == []  # run does not close: the key stays


@pytest.mark.parametrize("mode", [BootstrapMode.HARDEN, BootstrapMode.CLOSE])
def test_after_harden_or_close_the_key_is_destroyed_only_once_root_refuses_it(boot, fake, mode):
    fake.login_result = False  # still accepted
    remote.bootstrap(boot["server"].pk, mode)
    assert ServerCredential.objects.get(pk=boot["row"].pk).destroyed_at is None
    fake.login_result = True
    remote.bootstrap(boot["server"].pk, mode)
    assert ServerCredential.objects.get(pk=boot["row"].pk).destroyed_at is not None
    assert [e.details["bootstrap_closed"] for e in _events("remote.bootstrap_run")] == [False, True]
    assert fake.logins[-1]["username"] == "root"


def test_bootstrap_refusals_are_audited_and_told_to_every_owner(boot, fake, clock, django_capture_on_commit_callbacks):
    sign_in(clock, "boot-owner2@example.test", owner=True)
    server = boot["server"]
    with django_capture_on_commit_callbacks(execute=True):
        Server.objects.filter(pk=server.pk).update(status="ready")
        _refused(lambda: remote.bootstrap(server.pk, BootstrapMode.RUN), "server_state")
        Server.objects.filter(pk=server.pk).update(status="provisioned")
        ServerCredential.objects.filter(pk=boot["row"].pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        _refused(lambda: remote.bootstrap(server.pk, BootstrapMode.HARDEN), "bootstrap_key_expired")
        _refused(lambda: remote.bootstrap(server.pk, "shell"), "invalid_mode")
        assert fake.calls == []
        remote.bootstrap(server.pk, BootstrapMode.CLOSE)  # close still runs while the key exists (close first)
    events = _events("remote.bootstrap_run")
    assert [e.outcome for e in events] == ["refused", "refused", "refused", "success"]
    assert len([m for m in mail.outbox if "bootstrap" in m.subject]) == 4


def test_a_bootstrap_without_a_client_domain_is_refused(ssh_kek, fake):
    server = ready_server(status="provisioned")
    Server.objects.filter(pk=server.pk).update(client=None)
    add_key(server, BOOT)
    _refused(lambda: remote.bootstrap(server.pk, BootstrapMode.RUN), "invalid_slug")
    assert fake.calls == []


def test_a_bootstrap_key_never_runs_a_deploy(ssh_kek, fake):
    server = ready_server()
    add_key(server, BOOT)
    _refused(lambda: remote.dry_run(server.pk, make_release("v5.0.0").pk), "no_key")
