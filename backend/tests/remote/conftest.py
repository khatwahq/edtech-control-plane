"""Helpers for the remote tests. The network is faked: an autouse fixture replaces the SSH client
(remote.transport) with a recorder, so no unit test can open a connection. Test data uses neutral names only."""

from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from fleet import services as fleet
from fleet.models import ServerCredential
from remote import keys, transport
from tests.fleet.conftest import clock, make_client, make_release, make_server  # noqa: F401  (clock: a fixture)

PIN = "SHA256:" + "P" * 43
OTHER_PIN = "SHA256:" + "Q" * 43
ADDRESS = "192.0.2.10"  # documentation range: never a real host; REMOTE_ALLOW_PRIVATE_ADDRESSES lets it through here
# The platform's shared deploy-frame vector (platform PR 182, copied verbatim: vectors/deploy_frame/README.md), each
# file pinned by the sha256 the platform gave (INBOX_CP "Platform → CP 19:20").
VECTOR = Path(__file__).resolve().parent / "vectors" / "deploy_frame"
# As sha256sum prints them (the README's own list).
VECTOR_SHA256SUMS = """
cfd1538df9354ed854f81dc07f52f07dc302d5b9eb504813d6e551c084484f9d  frame.bin
dedc3fb1c90675bab3737cad844010da42bbd45a2299f98b98846a338f458b8c  release.json
49686763aeddebce296a5fd95f15fcf0739ee78325a165b04e1434ed98c0158b  release.json.sig
ce74a78225e710e4387caab92e2596a7bd41d00e0ab6e3ddc24a0b14c7c2977b  token.txt
b327ea7bfd0dc1a04db93be91e5780bd874dc7a8940f1c408e63d8b137038450  allowed_signers
0f8c002a73265f8409049ca6de98807e938dda21939da7f2f00b0e64d850844c  test_signer.pub
"""
VECTOR_SHA256 = {name: digest for digest, name in (line.split() for line in VECTOR_SHA256SUMS.split("\n") if line)}


def read_vector() -> dict[str, bytes]:
    return {name: (VECTOR / name).read_bytes() for name in VECTOR_SHA256}


@pytest.fixture
def vector() -> dict[str, bytes]:
    return read_vector()


@dataclass
class FakeTransport:
    calls: list = field(default_factory=list)
    logins: list = field(default_factory=list)
    outcome: transport.Outcome = field(default_factory=lambda: transport.Outcome(0, ['{"status":"ok"}'], False, 5))
    raises: Exception | None = None
    login_result: bool = True
    # one outcome per session, in order, before ``outcome`` (GAP 4b: the baseline's session, then the setup's)
    outcomes: list = field(default_factory=list)

    def run(self, **kwargs):
        self.calls.append(kwargs)
        if self.raises is not None:
            raise self.raises
        return self.outcomes.pop(0) if self.outcomes else self.outcome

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


__all__ = [
    "ADDRESS",
    "OTHER_PIN",
    "PIN",
    "VECTOR",
    "VECTOR_SHA256",
    "add_key",
    "make_release",
    "read_vector",
    "ready_server",
]
