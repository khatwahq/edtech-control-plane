"""deploy.sh's P10 stdin frame (platform docs/DEPLOY_SCRIPT.md "Stdin"), as ``remote.services`` writes it, against the
platform's shared vector (vectors/deploy_frame: platform PR 182, copied verbatim and pinned by sha256 here). The
network is faked (``conftest.fake``): what reaches the transport is recorded, nothing connects."""

from __future__ import annotations

import hashlib
import json
import logging

import pytest

from audit.models import AuditEvent
from fleet import services as fleet
from releases.models import SignatureState
from remote import services as remote

from .conftest import VECTOR, VECTOR_SHA256, add_key, make_release, read_vector, ready_server

PASSWORD = b"Test-Only-Registry-Pw-0123456789"
SIZES = {"frame.bin": 2519, "release.json": 2152, "release.json.sig": 314, "token.txt": 43}


# --- the vector itself -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(VECTOR_SHA256))
def test_every_vector_file_is_the_platforms_byte_for_byte(name):
    data = (VECTOR / name).read_bytes()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert hashlib.sha256(data).hexdigest() == VECTOR_SHA256[name]
    if name in SIZES:
        assert len(data) == SIZES[name]


def test_the_vector_readme_names_the_platform_pr_and_commit():
    text = (VECTOR / "README.md").read_text(encoding="utf-8")
    assert "platform PR 182" in text and "c329fde5c97d0be7e8aec6ba42b191b35376d56d" in text


# --- the writer ------------------------------------------------------------------------------------------------------


def test_the_writer_turns_the_vectors_token_release_json_and_signature_into_frame_bin(vector):
    built = remote._frame(vector["token.txt"], vector["release.json"], vector["release.json.sig"])
    assert built == vector["frame.bin"]


def test_the_frame_layout_byte_by_byte(vector):
    """The offsets of the vector's README: L counts BYTES (the file has non-ASCII text), release.json's own final
    newline is one of its L bytes, nothing separates the parts and nothing follows the signature."""
    body, sig = vector["release.json"], vector["release.json.sig"]
    assert len(body.decode("utf-8")) == 2139 and len(body) == 2152  # characters are not bytes
    built = remote._frame(vector["token.txt"], body, sig)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert built[:43] == vector["token.txt"] and built[43:44] == b"\n"
    assert built[44:49] == b"2152\n" and built[49:2201] == body and built[2200:2201] == b"\n"
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert built[2201:2205] == b"314\n" and built[2205:] == sig
    assert b"\r" not in built and not built.startswith(b"\n") and built.endswith(b"-----END SSH SIGNATURE-----\n")


def test_without_a_signature_the_frame_is_the_token_line_alone():
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert remote._frame(PASSWORD, None, None) == PASSWORD + b"\n"
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert remote._frame(PASSWORD, b'{"schema": 1}\n', None) == PASSWORD + b"\n"


def test_an_empty_token_line_is_one_newline_then_the_frame(vector):
    built = remote._frame(b"", vector["release.json"], vector["release.json.sig"])
    assert built == b"\n" + vector["frame.bin"][44:]


@pytest.mark.parametrize("token", [b"two\nlines-0123456789", b"carriage-return-0123\r"])
def test_a_token_that_would_break_the_framing_is_refused(vector, token):
    with pytest.raises(remote.RemoteRefused, match="invalid_password"):
        remote._frame(token, vector["release.json"], vector["release.json.sig"])


@pytest.mark.parametrize(
    ("body", "sig"),
    [
        (None, b"sig"),
        (b"", b"sig"),
        (b"x" * (remote.MAX_RELEASE_JSON + 1), b"sig"),
        (b"{}\n", b""),
        (b"{}\n", b"s" * (remote.MAX_SIG + 1)),
    ],
)
def test_a_part_outside_deploy_shs_bounds_is_never_sent(body, sig):
    with pytest.raises(remote.RemoteRefused, match="release_json_mismatch"):
        remote._frame(PASSWORD, body, sig)


def test_the_bounds_are_deploy_shs():
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert (remote.MAX_RELEASE_JSON, remote.MAX_SIG) == (1048576, 16384)
    remote._frame(PASSWORD, b"x" * remote.MAX_RELEASE_JSON, b"s" * remote.MAX_SIG)  # inclusive


# --- what reaches the server -----------------------------------------------------------------------------------------


def signed_release(vector, tag="v1.4.0", **fields):
    defaults = {
        "release_json": vector["release.json"],
        "release_json_sig": vector["release.json.sig"],
        "release_json_sha256": hashlib.sha256(vector["release.json"]).hexdigest(),
        "release_signature": SignatureState.VERIFIED,
    }
    return make_release(tag, **{**defaults, **fields})


@pytest.fixture
def server(ssh_kek):
    server = ready_server()
    add_key(server)
    return server


@pytest.mark.django_db
def test_a_deploy_sends_exactly_frame_bin_for_the_vectors_release_and_token(server, fake, vector):
    release = signed_release(vector)
    remote.deploy(server.pk, release.pk, vector["token.txt"])
    (call,) = fake.calls
    assert call["command"] == "deploy v1.4.0" and call["stdin"] == vector["frame.bin"]


@pytest.mark.django_db
def test_a_dry_run_sends_the_same_frame_with_an_empty_token_line(server, fake, vector):
    release = signed_release(vector)
    remote.dry_run(server.pk, release.pk)
    (call,) = fake.calls
    assert call["command"] == "deploy v1.4.0 --dry-run"
    assert call["stdin"] == b"\n" + vector["frame.bin"][44:]  # no token on a dry-run; the frame follows at once


@pytest.mark.django_db
@pytest.mark.parametrize("state", [SignatureState.UNVERIFIED, SignatureState.VERIFIED])
def test_any_stored_signature_is_sent_the_server_verifies_it(server, fake, vector, state):
    release = signed_release(vector, release_signature=state)
    remote.deploy(server.pk, release.pk, PASSWORD)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert fake.calls[0]["stdin"] == remote._frame(PASSWORD, vector["release.json"], vector["release.json.sig"])


@pytest.mark.django_db
@pytest.mark.parametrize("stored", [False, True])
def test_a_release_without_a_signature_sends_the_token_line_only_and_a_dry_run_nothing(server, fake, vector, stored):
    fields = {}
    if stored:  # mirrored, but the release has no release.json.sig (an older or unsigned release)
        fields = {
            "release_json": vector["release.json"],
            "release_json_sha256": hashlib.sha256(vector["release.json"]).hexdigest(),
            "release_signature": SignatureState.UNSIGNED,
        }
    release = make_release("v1.4.1", **fields)
    remote.deploy(server.pk, release.pk, PASSWORD)
    remote.dry_run(server.pk, release.pk)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert [call["stdin"] for call in fake.calls] == [PASSWORD + b"\n", b""]


@pytest.mark.django_db
def test_a_pair_whose_sha256_is_not_the_recorded_one_is_never_sent(server, fake, vector):
    """The row can be written by web (T5): a release.json swapped beside a genuine signature is not sent."""
    release = signed_release(vector, release_json_sha256="0" * 64)
    for call in (lambda: remote.deploy(server.pk, release.pk, PASSWORD), lambda: remote.dry_run(server.pk, release.pk)):
        with pytest.raises(remote.RemoteRefused, match="release_json_mismatch"):
            call()
    assert fake.calls == []
    fleet.chain_ssh_events()
    refusals = [e.details["refusal"] for e in AuditEvent.objects.filter(action="remote.command_run")]
    assert refusals == ["release_json_mismatch", "release_json_mismatch"]


@pytest.mark.django_db
def test_the_frame_and_the_token_are_never_logged_or_audited(server, fake, vector, caplog):
    caplog.set_level(logging.DEBUG)
    release = signed_release(vector)
    remote.deploy(server.pk, release.pk, vector["token.txt"])
    remote.dry_run(server.pk, release.pk)
    fleet.chain_ssh_events()
    stored = json.dumps([event.details for event in AuditEvent.objects.all()])
    token = vector["token.txt"].decode()
    sig_line = vector["release.json.sig"].decode().splitlines()[1]
    for text in (caplog.text, stored):
        assert token not in text and sig_line not in text and "changelog_markdown" not in text and "2152" not in text


def test_the_vector_helper_reads_the_six_pinned_files():
    assert set(read_vector()) == set(VECTOR_SHA256)
