"""releases.release_signature: the SSHSIG check of a release.json pair (P10), proved against the platform's shared
vector (tests/remote/vectors/deploy_frame: a throwaway TEST key; the real release key is never involved), then with
keys generated here: one byte changed, another namespace, another key, another hash, a malformed armor or blob."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from releases import models, release_signature
from tests.remote.conftest import read_vector

from .signing import TestKey

MESSAGE = b'{\n  "schema": 1,\n  "version": "v1.4.0"\n}\n'


@pytest.fixture
def vector():
    return read_vector()


def test_the_vectors_pair_verifies_with_its_allowed_signers_line(vector):
    key = release_signature.parse_signers(vector["allowed_signers"].decode())
    assert release_signature.verify(key, vector["release.json"], vector["release.json.sig"])


def test_the_vectors_test_signer_is_the_pinned_key(vector):
    key = release_signature.parse_signers(vector["allowed_signers"].decode())
    encoded = vector["test_signer.pub"].decode().split()[1]
    assert base64.b64decode(encoded)[-32:] == key


@pytest.mark.parametrize("offset", [0, 1000, 2151])
def test_one_byte_changed_anywhere_in_release_json_is_refused(vector, offset):
    key = release_signature.parse_signers(vector["allowed_signers"].decode())
    body = bytearray(vector["release.json"])
    body[offset] ^= 0x01
    assert not release_signature.verify(key, bytes(body), vector["release.json.sig"])


def test_a_byte_added_or_removed_is_refused(vector):
    key = release_signature.parse_signers(vector["allowed_signers"].decode())
    assert not release_signature.verify(key, vector["release.json"] + b"\n", vector["release.json.sig"])
    assert not release_signature.verify(key, vector["release.json"][:-1], vector["release.json.sig"])


def test_a_signature_of_a_generated_key_verifies_and_only_with_that_key():
    signer, other = TestKey(), TestKey()
    signature = signer.sign(MESSAGE)
    assert release_signature.verify(signer.public, MESSAGE, signature)
    assert not release_signature.verify(other.public, MESSAGE, signature)


def test_another_key_signing_is_refused(vector):
    key = release_signature.parse_signers(vector["allowed_signers"].decode())
    assert not release_signature.verify(key, vector["release.json"], TestKey().sign(vector["release.json"]))


@pytest.mark.parametrize("namespace", [b"edtech-release-v2", b"file", b"edtech-features-v1", b""])
def test_the_wrong_namespace_is_refused(namespace):
    signer = TestKey()
    assert not release_signature.verify(signer.public, MESSAGE, signer.sign(MESSAGE, namespace=namespace))


def test_another_hash_algorithm_is_refused():
    signer = TestKey()
    assert not release_signature.verify(signer.public, MESSAGE, signer.sign(MESSAGE, hash_name=b"sha256"))


@pytest.mark.parametrize(
    "change",
    [
        {"magic": b"SSHSIH"},
        {"version": 2},
        {"trailing": b"\x00"},
        {"key_blob": b"\x00\x00\x00\x07ssh-rsa\x00\x00\x00\x01\x01"},
    ],
)
def test_a_malformed_blob_is_refused(change):
    signer = TestKey()
    assert not release_signature.verify(signer.public, MESSAGE, signer.sign(MESSAGE, **change))


def _armor_variants(signature: bytes) -> list[bytes]:
    lines = signature.split(b"\n")
    return [
        b"",
        signature.replace(b"-----BEGIN SSH SIGNATURE-----", b"-----BEGIN SSH SIG-----"),
        signature.replace(b"-----END SSH SIGNATURE-----", b"-----END-----"),
        signature.replace(b"\n", b"\r\n"),
        b"\n" + signature,
        b"\n".join([*lines[:1], lines[1] + b"!", *lines[2:]]),  # not base64
        b"\n".join([*lines[:1], lines[1][:-1], *lines[2:]]),  # base64 cut short
        b"\n".join([lines[0], lines[-2], b""]),  # no body at all
        signature + b"trailing text\n",
        b"-----BEGIN SSH SIGNATURE-----\n" + b"A" * release_signature.MAX_SIGNATURE,
        b"-----BEGIN SSH SIGNATURE-----\n" * 2,
    ]


def test_a_malformed_armor_is_refused(vector):
    key = release_signature.parse_signers(vector["allowed_signers"].decode())
    for variant in _armor_variants(vector["release.json.sig"]):
        assert not release_signature.verify(key, vector["release.json"], variant), variant[:60]


def test_the_armor_without_its_final_newline_still_verifies(vector):
    key = release_signature.parse_signers(vector["allowed_signers"].decode())
    assert release_signature.verify(key, vector["release.json"], vector["release.json.sig"].rstrip(b"\n"))


@pytest.mark.parametrize("value", [None, "text", 3])
def test_wrong_types_are_refused_never_raised(vector, value):
    key = release_signature.parse_signers(vector["allowed_signers"].decode())
    assert not release_signature.verify(key, value, vector["release.json.sig"])
    assert not release_signature.verify(key, vector["release.json"], value)


# --- RELEASE_SIGNERS ------------------------------------------------------------------------------------------------


def test_one_allowed_signers_line_parses_with_or_without_a_final_newline():
    signer = TestKey()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert release_signature.parse_signers(signer.signers_line()) == signer.public
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert release_signature.parse_signers(signer.signers_line() + "\n") == signer.public


@pytest.mark.parametrize(
    "make",
    [
        lambda k: k.signers_line(principal="someone-else"),
        lambda k: k.signers_line(namespace="edtech-release-v2"),
        lambda k: k.signers_line().replace("ssh-ed25519", "ssh-rsa"),
        lambda k: k.signers_line() + " a-comment",
        lambda k: k.signers_line() + "\n" + k.signers_line(),
        lambda k: " " + k.signers_line(),
        lambda k: k.signers_line().replace('namespaces="edtech-release-v1"', "namespaces=edtech-release-v1"),
        lambda k: k.signers_line()[:-8],
        lambda k: (
            'edtech-release namespaces="edtech-release-v1" ssh-ed25519 '
            + base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x10" + b"k" * 16).decode()
        ),
        lambda k: "",
    ],
)
def test_anything_but_that_one_line_is_refused(make):
    with pytest.raises(release_signature.SignersError):
        release_signature.parse_signers(make(TestKey()))


def test_the_setting_is_optional_and_a_bad_one_is_never_taken_for_none(monkeypatch):
    monkeypatch.delenv(release_signature.SIGNERS_ENV, raising=False)
    assert release_signature.pinned_key() is None
    monkeypatch.setenv(release_signature.SIGNERS_ENV, "  ")
    assert release_signature.pinned_key() is None
    signer = TestKey()
    monkeypatch.setenv(release_signature.SIGNERS_ENV, signer.signers_line())
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert release_signature.pinned_key() == signer.public
    monkeypatch.setenv(release_signature.SIGNERS_ENV, "edtech-release ssh-ed25519 not-a-key-sentinel")
    with pytest.raises(release_signature.SignersError) as caught:
        release_signature.pinned_key()
    assert "sentinel" not in str(caught.value)  # the message is fixed, never the value


def test_the_bounds_match_the_models_and_deploy_sh():
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert release_signature.MAX_RELEASE_JSON == models.MAX_RELEASE_JSON == 1048576
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert release_signature.MAX_SIGNATURE == models.MAX_RELEASE_SIG == 16384


def test_this_module_only_verifies():
    text = Path(release_signature.__file__).read_text(encoding="utf-8")
    assert "Ed25519PublicKey" in text and "PrivateKey" not in text and ".sign(" not in text
