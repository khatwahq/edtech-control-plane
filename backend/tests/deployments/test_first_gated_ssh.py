"""GAP 11b over a real SSH channel: the real ``remote.transport`` and asyncssh client against an asyncssh server started
in this process on 127.0.0.1 (a random port; no other host, no container, no network). The server answers the dry-run,
then the deploy and then ``features install`` in ONE ssh-worker job (``remote.deploy_jobs.run``), as deploy.sh and the
platform's installer would on a fresh server. The registry's login check is faked (``fake_zot``)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import warnings

import pytest

from deployments import delivery, services
from deployments.models import Deployment, FeatureDelivery
from features.models import FeatureFile
from fleet.models import Server
from remote import deploy_jobs, transport
from remote import services as remote

from .conftest import line, result
from .test_first_gated import SLUG, TAG, boss, fresh, gated  # noqa: F401  (fixtures)

with warnings.catch_warnings():  # asyncssh still names DSA types, which cryptography marks deprecated
    warnings.simplefilter("ignore")
    import asyncssh

REAL_RUN = transport.run  # taken before the autouse fixture of tests/remote replaces it with a recorder


class FreshServer:
    """deploy.sh and the installer of a fresh server, in miniature: every command reads all of stdin first."""

    def __init__(self, authorized: str, version: int):
        self.host_key = asyncssh.generate_private_key("ssh-ed25519")
        self.authorized, self.version = authorized, version
        self.commands: list[tuple[str, str]] = []  # (command, sha256 of what arrived on stdin)
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.port = 0

    async def _handle(self, process) -> None:
        chunks = []
        while chunk := await process.stdin.read(65536):
            chunks.append(chunk)
        data = b"".join(chunks)
        digest = hashlib.sha256(data).hexdigest()
        command = process.command
        self.commands.append((command, digest))
        if command == "features install":
            answer = {"step": "features", "status": "installed", "version": self.version, "sha256": digest}
            lines = [json.dumps(answer)]
        elif command.endswith("--dry-run"):
            lines = [line("preflight"), result("dry-run", 0, version=TAG, previous="none", fresh=True)]
        else:
            done = result("deployed", 0, version=TAG, previous="none", fresh=False)
            lines = [line("preflight"), line("switch"), line("verify"), done]
        for text in lines:
            process.stdout.write(text.encode() + b"\n")
        process.exit(0)

    def _serve(self):
        asyncio.set_event_loop(self.loop)

        async def start():
            self.acceptor = await asyncssh.create_server(
                asyncssh.SSHServer, "127.0.0.1", 0, server_host_keys=[self.host_key],
                authorized_client_keys=asyncssh.import_authorized_keys(self.authorized), process_factory=self._handle,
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


def test_the_deploy_then_the_features_install_in_one_job_over_ssh(boss, clock, fresh, monkeypatch):  # noqa: F811
    from fleet import services as fleet
    from remote import keys

    new = keys.generate("cp-test-fresh")  # the server's edtech-ops key, replacing the one the fixture added
    fleet.add_ssh_key(fresh.server.pk, "ssh_edtech_ops", public_key=new.public_key, fingerprint=new.fingerprint,
                      private_key=new.private_key, replace=True)  # fmt: skip
    with FreshServer(new.public_key, fresh.file.version) as server:
        Server.objects.filter(pk=fresh.server.pk).update(
            address="127.0.0.1", ssh_host_key_fingerprint=server.host_key.get_fingerprint("sha256")
        )
        monkeypatch.setattr(transport, "run", REAL_RUN)
        monkeypatch.setattr(remote, "SSH_PORT", server.port)
        sent = []
        monkeypatch.setattr(services, "_send", lambda name, pk: sent.append(name))
        boss.step_up(clock, "deploy.first_gated")
        body = {"release": str(fresh.release.pk), "servers": [str(fresh.server.pk)], "reason": "first deploy",
                "first_gated_file": str(fresh.file.pk), "confirm": SLUG}  # fmt: skip
        assert boss.send("post", f"/api/clients/{fresh.client.pk}/deployments/", body).status_code == 202
        row = Deployment.objects.get()
        deploy_jobs.dry_run(str(row.pk))
        assert Deployment.objects.get(pk=row.pk).state == "awaiting_confirmation"
        boss.step_up(clock, "deploy.confirm")
        assert boss.send("post", f"/api/deployments/{row.pk}/confirm/", {"confirm": SLUG}).status_code == 200
        assert boss.send("post", f"/api/deployments/{row.pk}/run/").status_code == 202
        deploy_jobs.run(str(row.pk))  # one job: the deploy, then the install
    assert [command for command, _ in server.commands] == [f"deploy {TAG} --dry-run", f"deploy {TAG}",
                                                           "features install"]  # fmt: skip
    assert server.commands[-1][1] == fresh.file.sha256  # the file's exact bytes arrived on stdin
    row = Deployment.objects.get(pk=row.pk)
    assert (row.state, row.result) == ("verifying", "deployed")
    sent_file = FeatureDelivery.objects.get(deployment=row)
    assert (sent_file.trigger, sent_file.state, sent_file.result) == ("first_deploy", "confirmed", "installed")
    assert FeatureFile.objects.get(pk=fresh.file.pk).state == "confirmed"
    services.chain_events()
    delivery.chain_events()


@pytest.fixture(autouse=True)
def _gated(gated):  # noqa: F811
    return gated
