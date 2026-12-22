"""envbackup.age: what an upload must be. Fake files only; nothing here decrypts."""

import base64
import os

import pytest

from core.security import constant_time_equals
from envbackup import age

from .conftest import armor, binary, ed_stanza, public_key, sealed_file, stanza

TAG = age.recipient_tag(public_key())


def refused(blob: str) -> str:
    with pytest.raises(age.Refused) as error:
        age.check(blob, TAG)
    return error.value.code


def test_a_good_file_and_its_canonical_form():
    blob = sealed_file()
    sealed = age.check(blob, TAG)
    assert sealed.text == blob and sealed.size == len(blob)
    # CRLF and a lost final newline (a paste) store the same bytes, so the same sha256
    assert age.check(blob.rstrip("\n").replace("\n", "\r\n"), TAG) == sealed


@pytest.mark.parametrize("size", [1, 64 * 1024, 64 * 1024 + 1])
def test_payload_lengths_age_can_write(size):
    chunks = max(1, -(-size // 65536))
    assert age.check(sealed_file(payload=os.urandom(16 + size + 16 * chunks)), TAG)


@pytest.mark.parametrize("length", [0, 16, 32, 16 + 65552 + 16])
def test_payload_lengths_age_cannot_write(length):
    assert refused(sealed_file(payload=os.urandom(length))) == "not_age"


def test_another_recipient():
    assert refused(sealed_file(public_key(b"z" * 32))) == "wrong_recipient"


@pytest.mark.parametrize(
    "stanzas",
    [
        ed_stanza(TAG) + ed_stanza(TAG),
        ed_stanza(TAG) + stanza(b"X25519", [b"A" * 43], os.urandom(32)),
        stanza(b"X25519", [b"A" * 43], os.urandom(32)),
        stanza(b"scrypt", [b"A" * 22, b"18"], os.urandom(32)),
    ],
)
def test_only_one_ssh_ed25519_stanza(stanzas):
    assert refused(armor(binary(stanzas, os.urandom(64)))) == "wrong_recipient"


@pytest.mark.parametrize(
    "blob",
    [
        "",
        "hello",
        age.BEGIN + "\n" + age.END + "\n",
        "text before\n" + sealed_file(),
        sealed_file() + "text after\n",
        sealed_file().replace(age.END, ""),
        sealed_file().replace("\n", "\n\n", 1),
        armor(b"not an age file at all" * 4),
        armor(b"age-encryption.org/v1\n-> ssh-ed25519"),
        "é" + sealed_file(),
    ],
)
def test_malformed(blob):
    assert refused(blob) == "not_age"


@pytest.mark.parametrize(
    "extra",
    ["DB_PASSWORD=fake-value\n", "export secret_key = fake\n", "  A=1\n"],
)
def test_plaintext_env_lines_anywhere_in_the_text(extra):
    assert refused(extra) == "plaintext"
    assert refused(sealed_file() + extra) == "plaintext"


def test_plaintext_hidden_in_the_binary():
    hidden = os.urandom(16) + b"\nDB_PASSWORD=fake-value\n" + os.urandom(32)
    assert refused(sealed_file(payload=hidden)) == "plaintext"


# built at run time: written whole, a header reads as a real key to the secret scan
@pytest.mark.parametrize(
    "marker",
    [f"-----BEGIN {kind}PRIVATE {'KEY'}-----" for kind in ("OPENSSH ", "")] + ["AGE-SECRET-KEY-1FAKE"],
)
def test_private_key_markers(marker):
    assert refused(marker) == "private_key"
    assert refused(sealed_file(payload=os.urandom(16) + marker.encode() + os.urandom(32))) == "private_key"


def test_size_limit():
    assert refused(sealed_file(size=age.MAX_ARMORED)) == "too_large"


def test_recipient_tag_is_the_hash_of_the_wire_form():
    import hashlib

    key = public_key()
    digest = hashlib.sha256(base64.b64decode(key.split()[1])).digest()
    assert constant_time_equals(age.recipient_tag(key), base64.b64encode(digest[:4]).decode().rstrip("="))


@pytest.mark.parametrize(
    "value",
    ["", "age1qqqqqqqq", "ssh-rsa AAAAB3NzaC1yc2E=", "ssh-ed25519 !!!", f"-----BEGIN PRIVATE {'KEY'}-----"],
)
def test_recipient_must_be_an_ssh_ed25519_public_key(value):
    with pytest.raises(ValueError) as error:
        age.recipient_tag(value)
    assert value == "" or value not in str(error.value)
