"""GAP 4 over a real SSH channel: the real ``remote.transport`` (asyncssh client) against an asyncssh server started in
this process on 127.0.0.1 (a random port; no other host, no container, no network). The server plays a fresh VPS with
the panel's provisioning key in root's ``authorized_keys``: the host-key scan must not try a login; the setup command
gets the scripts as a tar on stdin, checks the panel's SHA256SUMS like ``sha256sum -c`` would, answers the setup's JSON
result line; the close command removes the key, after which root refuses it."""

from __future__ import annotations

import asyncio
import hashlib
import io
import tarfile
import threading
import warnings

import pytest

from deployments import provisioning
from fleet.models import Server, ServerCredential
from remote import actions, keys, prepare_jobs, transport
from remote import services as remote

from .test_prepare import BASELINE_OK, SETUP_OK, ask, boss, current, fetched, scan, start, world  # noqa: F401  (fixtures)

with warnings.catch_warnings():  # asyncssh still names DSA types, which cryptography marks deprecated
    warnings.simplefilter("ignore")
    import asyncssh

REAL_RUN, REAL_LOGIN, REAL_SCAN = transport.run, transport.login_refused, transport.scan_host_key


class Vps:
    def __init__(self, provisioning_key: str):
        self.host_key = asyncssh.generate_private_key("ssh-ed25519")
        self.allowed = {provisioning_key.split()[1]}
        self.auth_attempts = 0
        self.commands: list[str] = []
        self.unpacked: dict[str, bytes] = {}
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.port = 0

    def _server(self):
        vps = self

        class Server(asyncssh.SSHServer):
            def begin_auth(self, username):
                vps.auth_attempts += 1
                return True

            def public_key_auth_supported(self):
                return True

            def validate_public_key(self, username, key):
                blob = key.export_public_key("openssh").decode().split()[1]
                return username == "root" and blob in vps.allowed

        return Server()

    async def _handle(self, process) -> None:
        chunks = []
        while chunk := await process.stdin.read(65536):
            chunks.append(chunk)
        data, command = b"".join(chunks), process.command
        self.commands.append(command)
        baseline = actions.PREPARE_BASELINE_FORM.fullmatch(command)
        if baseline or actions.PREPARE_FORM.fullmatch(command):
            with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                self.unpacked = {m.name: archive.extractfile(m).read() for m in archive.getmembers()}
            sums = self.unpacked["SHA256SUMS"].decode().splitlines()
            ok = all(hashlib.sha256(self.unpacked[name]).hexdigest() in (digest,) for digest, name in
                     (line.split("  ") for line in sums))  # fmt: skip
            for text in (BASELINE_OK if baseline else SETUP_OK) if ok else ["sha256sum: FAILED"]:
                process.stdout.write(text.encode() + b"\n")
            process.exit(0 if ok else 1)
        elif actions.PREPARE_CLOSE_FORM.fullmatch(command):
            self.allowed.clear()
            process.stdout.write(b"removed\n")
            process.exit(0)
        else:
            process.exit(126)

    def _serve(self):
        asyncio.set_event_loop(self.loop)

        async def start():
            self.acceptor = await asyncssh.create_server(
                self._server, "127.0.0.1", 0, server_host_keys=[self.host_key], process_factory=self._handle,
                encoding=None,
            )  # fmt: skip
            self.port = self.acceptor.sockets[0].getsockname()[1]
            self.ready.set()

        self.loop.run_until_complete(start())
        self.loop.run_forever()

    def __enter__(self):
        self.thread.start()
        assert self.ready.wait(20)
        return self

    def __exit__(self, *exc):
        async def stop():
            self.acceptor.close()
            await self.acceptor.wait_closed()

        asyncio.run_coroutine_threadsafe(stop(), self.loop).result(20)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(20)


def test_prepare_over_ssh_scan_confirm_setup_and_key_removal(boss, clock, world, fetched, monkeypatch):  # noqa: F811
    monkeypatch.setattr(transport, "run", REAL_RUN)
    monkeypatch.setattr(transport, "login_refused", REAL_LOGIN)
    monkeypatch.setattr(transport, "scan_host_key", REAL_SCAN)
    with Vps(world.bootstrap.public_key) as vps:
        presented = vps.host_key.get_fingerprint("sha256")
        Server.objects.filter(pk=world.server.pk).update(address="127.0.0.1")
        monkeypatch.setattr(remote, "SSH_PORT", vps.port)
        assert ask(boss, clock, world).status_code == 202
        prepare_jobs.scan(str(current(world).pk))
        row = current(world)
        assert (row.state, row.presented_fingerprint) == ("host_key_shown", presented)
        assert vps.auth_attempts == 0 and vps.commands == []  # the scan never tried a login
        boss.step_up(clock, "servers.set_host_key")
        url = f"/api/servers/{world.server.pk}/prepare/{row.pk}/confirm-host-key/"
        assert boss.send("post", url, {"fingerprint": presented}).status_code == 200
        Server.objects.filter(pk=world.server.pk).update(host_hold_until=None)
        assert start(boss, clock, world).status_code == 202
        provisioning.fetch(current(world).pk)
        prepare_jobs.run(str(current(world).pk))
    row = current(world)
    assert row.state == "ok" and row.root_line_removed, (row.state, row.failure_code)
    assert len(vps.commands) == 3 and actions.PREPARE_BASELINE_FORM.fullmatch(vps.commands[0])
    assert vps.unpacked["edtech-ops.pub"].decode().strip() == world.ops.public_key
    assert ServerCredential.objects.get(pk=world.bootstrap.pk).destroyed_at is not None
    assert Server.objects.get(pk=world.server.pk).status == "provisioned"


def test_the_scan_returns_the_presented_key_and_a_pinned_run_refuses_another(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(transport, "scan_host_key", REAL_SCAN)
    monkeypatch.setattr(transport, "run", REAL_RUN)
    with Vps(world.bootstrap.public_key) as vps:
        assert transport.scan_host_key(address="127.0.0.1", port=vps.port) == vps.host_key.get_fingerprint("sha256")
        assert vps.auth_attempts == 0
        other = asyncssh.generate_private_key("ssh-ed25519").get_fingerprint("sha256")
        with pytest.raises(transport.HostKeyRefused) as refused:
            private = keys.generate("x").private_key
            transport.run(address="127.0.0.1", port=vps.port, username="root", private_key=private, pinned=other,
                          command="true", stdin=b"", timeout=5)  # fmt: skip
        assert refused.value.presented == vps.host_key.get_fingerprint("sha256")
        assert vps.auth_attempts == 0 and vps.commands == []  # refused at the key exchange, before any login
