"""The dispatcher's release check (docs/design/panel-release-signing.md): a commit without the owner's signature of
exactly that commit is refused ``unsigned_release``, and nothing from the checkout runs for it. Same harness and the
same kind of throwaway key as test_deploy_cp_update.py; no real key is read."""

from __future__ import annotations

import pytest

from releases import release_signature
from tests.test_deploy_cp_update import (
    DISPATCHER,
    REQUEST_ID,
    Host,
    pin_line,
    pytestmark,  # noqa: F401  (the same tools are needed)
    release_message,
    ssh_sign,
    throwaway_key,
)


@pytest.fixture
def host(tmp_path):
    tmp_path.chmod(0o755)
    return Host(tmp_path)


def answer(host: Host, line: str | None = None) -> dict:
    host.put(line or host.preview(host.current))
    done = host.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert list((host.base / "taken").iterdir()) == []  # the fetched signature is not left behind
    return host.result()


def assert_unsigned(host: Host, line: str | None = None) -> None:
    result = answer(host, line)
    assert (result["state"], result["code"]) == ("refused", "unsigned_release")
    assert host.dry_runs() == []  # update.sh never ran


def test_a_signed_commit_is_accepted(host):
    assert answer(host)["code"] == "ok"


@pytest.mark.parametrize("mode", ["preview", "run"])
def test_a_commit_without_a_signature_is_refused(host, mode):
    host.git(host.upstream, "commit", "-q", "--allow-empty", "-m", "nobody signed this")
    target = host.git(host.upstream, "rev-parse", "HEAD")
    line = host.preview(target) if mode == "preview" else f"v1 {REQUEST_ID} run {host.current} {target}\n"
    assert_unsigned(host, line)


@pytest.mark.parametrize(
    "wrong",
    ["another-key", "another-commit", "client-namespace", "client-release", "not-a-signature", "oversize", "empty"],
)
def test_a_wrong_signature_is_refused(host, wrong):
    message = release_message(host.current)
    if wrong == "another-key":
        signature = ssh_sign(throwaway_key(host.root / "other_key"), message)
    elif wrong == "another-commit":
        signature = ssh_sign(host.key, release_message(host.old))
    elif wrong == "client-namespace":  # the right key and message, signed as a client release is
        signature = ssh_sign(host.key, message, "edtech-release-v1")
    elif wrong == "client-release":  # a client's real kind of signature, copied over
        signature = ssh_sign(host.key, b'{"schema": 1, "version": "v1.0.0"}\n', "edtech-release-v1")
    elif wrong == "not-a-signature":
        signature = b"-----BEGIN SSH SIGNATURE-----\nAAAA\n-----END SSH SIGNATURE-----\n"
    elif wrong == "oversize":
        signature = ssh_sign(host.key, message) + b"\n" * 20000
    else:
        signature = b""
    host.publish_signature(host.current, signature)
    assert_unsigned(host)


def test_a_panel_signature_is_not_a_client_release_signature(host):
    """The other direction of the domain separation, with the panel's own verifier of client releases."""
    message = release_message(host.current)
    public = release_signature.parse_signers(pin_line(host.key).replace("edtech-panel-release", "edtech-release"))
    assert release_signature.verify(public, message, ssh_sign(host.key, message, "edtech-release-v1"))
    assert not release_signature.verify(public, message, ssh_sign(host.key, message))


def test_a_tag_that_is_not_a_blob_is_refused(host):
    host.git(host.upstream, "update-ref", f"refs/tags/panel-release/{host.current}", host.current)
    assert_unsigned(host)


def test_a_signature_removed_from_origin_is_not_used_from_the_earlier_fetch(host):
    assert answer(host)["code"] == "ok"
    ref = f"refs/tags/panel-release/{host.current}"
    assert host.git(host.repo, "rev-parse", "--verify", ref)  # fetched and still here
    host.git(host.upstream, "update-ref", "-d", ref)
    (host.outbox / f"{REQUEST_ID}.result").unlink()
    host.calls.unlink()

    assert_unsigned(host)


@pytest.mark.parametrize(
    "pin",
    [
        "absent",
        "empty",
        "link",
        "group-writable",
        "folder-writable",
        "second-key",
        "client-line",
        "authority",
        "no-namespace",
    ],
)
def test_without_exactly_the_pinned_key_in_a_root_only_file_nothing_is_signed(host, pin):
    good = pin_line(host.key)
    if pin == "absent":
        host.pin.unlink()
    elif pin == "empty":
        host.pin.write_text("")
    elif pin == "link":
        real = host.pin.with_name("real")
        host.pin.rename(real)
        host.pin.symlink_to(real)
    elif pin == "group-writable":
        host.pin.chmod(0o664)
    elif pin == "folder-writable":
        host.pin.parent.chmod(0o777)
    elif pin == "second-key":
        host.pin.write_text(good + pin_line(throwaway_key(host.root / "other_key")))
    elif pin == "client-line":
        host.pin.write_text(good.replace("edtech-panel-release", "edtech-release"))
    elif pin == "authority":
        host.pin.write_text(good.replace(" ssh-ed25519", ",cert-authority ssh-ed25519"))
    else:
        host.pin.write_text(good.replace(' namespaces="edtech-panel-release-v1"', ""))

    assert_unsigned(host)
    assert "no usable release key" in host.logged()


def test_a_key_and_a_checker_brought_by_the_target_commit_change_nothing(host):
    """The check reads the pinned file and runs the installed dispatcher: what the new commit carries is only data."""
    other = throwaway_key(host.root / "other_key")
    host.key = other  # every commit from here on is signed by the other key
    target = host.commit(
        "a commit that brings its own trust",
        {
            "deploy/host/release_signers": pin_line(other),
            "deploy/host/cp-update-dispatch": "#!/bin/sh\nexit 0\n",
        },
    )

    assert_unsigned(host, host.preview(target))


def test_the_shipped_script_checks_the_fixed_pin_before_it_lets_a_request_on():
    text = DISPATCHER.read_text()
    for line in (
        "readonly SIGNERS=/etc/cp-update/release_signers",
        "readonly RELEASE_IDENTITY=edtech-panel-release",
        "readonly RELEASE_NAMESPACE=edtech-panel-release-v1",
    ):
        assert f"\n{line}\n" in text
    assert "release_is_signed || { REFUSAL=unsigned_release; return 1; }" in text
