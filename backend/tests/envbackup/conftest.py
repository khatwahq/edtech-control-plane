"""Fake age files: the header age writes for an ssh-ed25519 recipient, with random bytes for everything secret. They
decrypt to nothing; the panel never decrypts."""

import base64
import os

import pytest
from django.core.cache import cache

from envbackup import age
from fleet.models import Client, Server
from tests.rbac.conftest import Actor, clock, sign_in

__all__ = ["clock", "sign_in"]


def public_key(seed: bytes = b"k" * 32) -> str:
    wire = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + seed
    return f"ssh-ed25519 {base64.b64encode(wire).decode()} recovery@example.test"


def raw(data: bytes) -> bytes:
    return base64.b64encode(data).rstrip(b"=")


def stanza(kind: bytes, args: list[bytes], body: bytes) -> bytes:
    encoded = raw(body)
    lines = [encoded[i : i + 64] for i in range(0, len(encoded) + 1, 64)]
    return b"-> " + b" ".join([kind, *args]) + b"\n" + b"".join(line + b"\n" for line in lines)


def ed_stanza(tag: str) -> bytes:
    return stanza(b"ssh-ed25519", [tag.encode(), raw(os.urandom(32))], os.urandom(32))


def binary(stanzas: bytes, payload: bytes) -> bytes:
    return b"age-encryption.org/v1\n" + stanzas + b"--- " + raw(os.urandom(32)) + b"\n" + payload


def armor(data: bytes) -> str:
    text = base64.b64encode(data).decode()
    lines = [text[i : i + 64] for i in range(0, len(text), 64)]
    return "\n".join([age.BEGIN, *lines, age.END]) + "\n"


def sealed_file(key: str | None = None, *, size: int = 200, payload: bytes | None = None) -> str:
    tag = age.recipient_tag(key or public_key())
    return armor(binary(ed_stanza(tag), os.urandom(16 + size + 16) if payload is None else payload))


@pytest.fixture(autouse=True)
def recipient(settings):
    settings.ENV_BACKUP_RECIPIENT = public_key()
    settings.ENV_BACKUP_DRILL_DAYS = 90


@pytest.fixture(autouse=True)
def unthrottled_step_ups(monkeypatch):
    original = Actor.step_up

    def step_up(self, clock, purpose):
        cache.clear()
        original(self, clock, purpose)

    monkeypatch.setattr(Actor, "step_up", step_up)


@pytest.fixture
def client_row(db):
    return Client.objects.create(slug="example-co", name="Example Co")


@pytest.fixture
def server(client_row):
    return Server.objects.create(client=client_row, label="example-1")
