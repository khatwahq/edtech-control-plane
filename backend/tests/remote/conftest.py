"""Helpers for the remote tests. The network is faked: an autouse fixture replaces the SSH client
(remote.transport) with a recorder, so no unit test can open a connection. Test data uses neutral names only."""

from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass, field

import pytest

from fleet import services as fleet
from fleet.models import ServerCredential
from remote import keys, transport
from tests.fleet.conftest import clock, make_client, make_release, make_server  # noqa: F401  (clock: a fixture)

PIN = "SHA256:" + "P" * 43
OTHER_PIN = "SHA256:" + "Q" * 43
ADDRESS = "192.0.2.10"  # documentation range: never a real host; REMOTE_ALLOW_PRIVATE_ADDRESSES lets it through here


@dataclass
class FakeTransport:
    calls: list = field(default_factory=list)
    logins: list = field(default_factory=list)
    outcome: transport.Outcome = field(default_factory=lambda: transport.Outcome(0, ['{"status":"ok"}'], False, 5))
    raises: Exception | None = None
    login_result: bool = True

    def run(self, **kwargs):
        self.calls.append(kwargs)
        if self.raises is not None:
            raise self.raises
        return self.outcome

    def login_refused(self, **kwargs):
        self.logins.append(kwargs)
        return self.login_result


@pytest.fixture(autouse=True)
def fake(monkeypatch, settings):
    recorder = FakeTransport()
    monkeypatch.setattr(transport, "run", recorder.run)
    monkeypatch.setattr(transport, "login_refused", recorder.login_refused)
    settings.REMOTE_ALLOW_PRIVATE_ADDRESSES = True
    return recorder


@pytest.fixture
def ssh_kek(settings):
    settings.SSH_KEK = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    return settings.SSH_KEK


def add_key(
    server, kind=ServerCredential.Kind.SSH_EDTECH_OPS, *, replace=False
) -> tuple[ServerCredential, keys.NewKey]:
    new = keys.generate(f"cp-test-{server.label}")
    row = fleet.add_ssh_key(
        server.pk,
        kind,
        public_key=new.public_key,
        fingerprint=new.fingerprint,
        private_key=new.private_key,
        replace=replace,
    )
    return row, new


def ready_server(**fields):
    client = make_client(domain=f"c{secrets.token_hex(3)}.example.com")
    defaults = {"status": "ready", "address": ADDRESS, "ssh_host_key_fingerprint": PIN, "client": client}
    return make_server(**{**defaults, **fields})


__all__ = ["ADDRESS", "OTHER_PIN", "PIN", "add_key", "make_release", "ready_server"]
