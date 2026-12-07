"""The SSH channel against a THROWAWAY container (phase 3 PR 3e; docs/DEVELOPMENT.md, "The throwaway SSH test").

Builds ``tests/remote/sshd`` (Ubuntu with sshd, the platform's own edtech-ops-dispatch and stand-ins for deploy.sh and
bootstrap.sh), runs it published on 127.0.0.1 only, and drives the real ``remote`` against it: the real asyncssh
client, the real host-key pin, the real dispatcher. Never any other host. The container and its image are removed at
the end, whatever happened.

Skipped unless ``REMOTE_SSH_IT=1`` (it needs Docker; CI does not run it). Run it locally inside a heavy-job slot:

    REMOTE_SSH_IT=1 python3 .../slot.py "3e ssh test" -- pytest -q -p no:cacheprovider tests/remote_it -s

Checks: ``deploy vX.Y.Z --dry-run`` reaches the dispatcher and deploy.sh; a deploy's password reaches stdin (only its
length is printed); a refused command exits 126 (the second layer, through a deliberately "patched" call of the
transport); a wrong host key is refused before authentication; an unknown pin and a running hold block before any
connection; a bootstrap ``harden`` runs as root with the one-time key, which is then refused and destroyed.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import time
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from fleet import services as fleet
from fleet.models import Server, ServerCredential
from notifications.models import Alert
from remote import keys, transport
from remote import services as remote
from remote.actions import BootstrapMode
from tests.fleet.conftest import make_client, make_release, make_server

pytestmark = [
    pytest.mark.skipif(os.environ.get("REMOTE_SSH_IT") != "1", reason="throwaway SSH container test: REMOTE_SSH_IT=1"),
    pytest.mark.django_db,
]
SSHD = Path(__file__).resolve().parents[1] / "remote" / "sshd"
OTHER_PIN = "SHA256:" + "Z" * 43


def _docker(*args: str, check: bool = True, input: bytes | None = None) -> str:
    result = subprocess.run(["docker", *args], input=input, capture_output=True, timeout=600, check=False)
    if check and result.returncode != 0:
        raise AssertionError(f"docker {args[0]} failed: {result.stderr.decode(errors='replace')[-2000:]}")
    return result.stdout.decode(errors="replace")


@pytest.fixture(scope="module")
def container():
    tag = f"cp-remote-sshd-test:{uuid.uuid4().hex[:12]}"
    name = f"cp-remote-sshd-{uuid.uuid4().hex[:8]}"
    try:
        _docker("build", "-q", "-t", tag, str(SSHD))
        _docker("run", "-d", "--name", name, "-p", "127.0.0.1::22", tag)
        port = int(_docker("port", name, "22/tcp").strip().splitlines()[0].rsplit(":", 1)[1])
        pin = _docker("exec", name, "ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub").split()[1]
        handle = {"name": name, "port": port, "pin": pin}
        for _ in range(50):
            if "Server listening" in _logs(handle):
                break
            time.sleep(0.2)
        yield handle
    finally:
        _docker("rm", "-f", name, check=False)
        _docker("rmi", "-f", tag, check=False)


def _logs(container) -> str:
    result = subprocess.run(["docker", "logs", container["name"]], capture_output=True, timeout=60, check=False)
    return (result.stdout + result.stderr).decode(errors="replace")


def _authorize(container, user_home: str, line: str) -> None:
    path = f"{user_home}/.ssh/authorized_keys"
    _docker("exec", "-i", container["name"], "sh", "-c", f"cat >> {path}", input=(line + "\n").encode())


@pytest.fixture
def channel(container, settings, monkeypatch):
    settings.SSH_KEK = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    settings.REMOTE_ALLOW_PRIVATE_ADDRESSES = True  # 127.0.0.1: the throwaway container, nothing else
    monkeypatch.setattr(remote, "SSH_PORT", container["port"])
    client = make_client(slug="client-it", domain="lms.example.com")
    server = make_server(status="ready", address="127.0.0.1", ssh_host_key_fingerprint=container["pin"], client=client)
    new = keys.generate(f"cp-edtech-ops-{server.label}")
    fleet.add_ssh_key(
        server.pk,
        ServerCredential.Kind.SSH_EDTECH_OPS,
        public_key=new.public_key,
        fingerprint=new.fingerprint,
        private_key=new.private_key,
    )
    _authorize(
        container,
        "/var/lib/edtech-ops",
        f'restrict,command="/usr/local/lib/edtech/edtech-ops-dispatch" {new.public_key}',
    )
    return {"server": server, "release": make_release("v1.2.3"), "key": new}


def test_dry_run_reaches_the_dispatcher_and_deploy_sh(channel):
    result = remote.dry_run(channel["server"].pk, channel["release"].pk)
    print("dry_run:", result.exit_status, result.lines)
    assert result.exit_status == 0 and not result.lost
    assert json.loads(result.lines[-1]) == {"status": "dry-run", "version": "v1.2.3", "exit_code": 0}
    fleet.chain_ssh_events()  # the default worker records what the ssh-worker left
    event = AuditEvent.objects.get(action="remote.command_run")
    assert event.details["command"] == "dry_run" and event.details["exit_status"] == 0


def test_a_deploy_sends_the_password_on_stdin_only(channel):
    password = secrets.token_urlsafe(24).encode()
    result = remote.deploy(channel["server"].pk, channel["release"].pk, password)
    print("deploy:", result.exit_status, result.lines)
    assert result.exit_status == 0
    assert json.loads(result.lines[0]) in ({"step": "stdin", "status": "ok", "bytes": len(password)},)
    assert password.decode() not in "\n".join(result.lines)
    fleet.chain_ssh_events()  # the default worker records what the ssh-worker left
    assert password.decode() not in json.dumps(list(AuditEvent.objects.values_list("details", flat=True)))


@pytest.mark.parametrize("command", ["id", "deploy v1.2.3; id", "deploy v1.2.3  --dry-run", "sh"])
def test_a_refused_command_exits_126(channel, container, command):
    """The second layer: a deliberately patched remote (here, the transport called with a command remote would never
    build) is refused by the server's dispatcher with exit 126."""
    credential = fleet.active_ssh_key(channel["server"].pk, ServerCredential.Kind.SSH_EDTECH_OPS)
    result = transport.run(
        address="127.0.0.1",
        port=container["port"],
        username="edtech-ops",
        private_key=fleet.ssh_private_key(credential),
        pinned=container["pin"],
        command=command,
        stdin=b"",
        timeout=60,
    )
    print(f"{command!r}:", result.exit_status, result.lines)
    assert result.exit_status == 126
    assert json.loads(result.lines[-1])["status"] == "rejected"


def test_a_wrong_host_key_is_refused_before_authentication(channel, container):
    Server.objects.filter(pk=channel["server"].pk).update(ssh_host_key_fingerprint=OTHER_PIN)
    before = _logs(container).count("publickey")
    with pytest.raises(remote.RemoteRefused) as refused:
        remote.dry_run(channel["server"].pk, channel["release"].pk)
    assert refused.value.code in ("host_key_mismatch",)
    time.sleep(0.5)
    assert _logs(container).count("publickey") == before  # no authentication was attempted
    fleet.chain_ssh_events()  # the default worker records what the ssh-worker left
    event = AuditEvent.objects.get(action="server.host_key_mismatch")
    assert event.details["presented_fingerprint"] == container["pin"] and event.details["reason"] == "changed"
    assert Alert.objects.get(kind="server.host_key_mismatch").severity == "critical"


def test_an_unknown_pin_and_a_hold_block_before_any_connection(channel, container):
    before = _logs(container).count("Connection from")
    Server.objects.filter(pk=channel["server"].pk).update(ssh_host_key_fingerprint="")
    with pytest.raises(remote.RemoteRefused) as unknown:
        remote.dry_run(channel["server"].pk, channel["release"].pk)
    assert unknown.value.code in ("host_key_unknown",)
    Server.objects.filter(pk=channel["server"].pk).update(
        ssh_host_key_fingerprint=container["pin"], host_hold_until=timezone.now() + timedelta(minutes=59)
    )
    with pytest.raises(remote.RemoteRefused) as held:
        remote.dry_run(channel["server"].pk, channel["release"].pk)
    assert held.value.code in ("host_hold",)
    time.sleep(0.5)
    assert _logs(container).count("Connection from") == before


def test_bootstrap_harden_runs_as_root_and_the_key_is_then_destroyed(channel, container):
    server = channel["server"]
    Server.objects.filter(pk=server.pk).update(status=Server.Status.PROVISIONED)
    new = keys.generate(f"cp-bootstrap-{server.label}")
    row = fleet.add_ssh_key(
        server.pk,
        ServerCredential.Kind.SSH_BOOTSTRAP,
        public_key=new.public_key,
        fingerprint=new.fingerprint,
        private_key=new.private_key,
    )
    _authorize(
        container, "/root", f'restrict,from="127.0.0.1,172.16.0.0/12,192.168.0.0/16,10.0.0.0/8" {new.public_key}'
    )
    result = remote.bootstrap(server.pk, BootstrapMode.HARDEN)
    print("bootstrap harden:", result.exit_status, result.lines)
    assert result.exit_status == 0
    assert json.loads(result.lines[0]) == {
        "step": "bootstrap",
        "status": "ok",
        "mode": "harden",
        "slug": "client-it",
        "domain": "lms.example.com",
    }
    row.refresh_from_db()
    assert row.destroyed_at is not None and bytes(row.private_ciphertext) == b""
    fleet.chain_ssh_events()  # the default worker records what the ssh-worker left
    event = AuditEvent.objects.get(action="remote.bootstrap_run")
    assert event.details["bootstrap_closed"] is True and event.details["exit_status"] == 0
    with pytest.raises(remote.RemoteRefused) as again:
        remote.bootstrap(server.pk, BootstrapMode.RUN)
    assert again.value.code in ("no_key",)
