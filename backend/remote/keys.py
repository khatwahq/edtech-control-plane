"""Generating a per-server SSH key (SECURITY_AND_PERMISSIONS.md §4.1): Ed25519, in the ssh-worker, encrypted at once.

``generate`` returns the private key (OpenSSH format) to its callers, the host command ``ssh_key`` and
``deployments.ssh_keys.make`` (the ssh-worker's ``make_keys`` task). They hand it straight to
``fleet.services.add_ssh_key`` (encrypted there with SSH_KEK) and keep only the public line and the fingerprint.
Nothing here logs or prints.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


@dataclass(frozen=True)
class NewKey:
    public_key: str  # "ssh-ed25519 AAAA... <comment>"
    fingerprint: str  # "SHA256:<43 characters>", as `ssh-keygen -lf` prints it
    private_key: bytes  # OpenSSH private key, unencrypted: only ever passed to fleet.services.add_ssh_key

    def __repr__(self) -> str:  # never the private key, even in a traceback's locals
        return f"NewKey({self.fingerprint})"


def fingerprint(public_line: str) -> str:
    """OpenSSH's SHA256 fingerprint of a public key line: base64 of the SHA-256 of the key blob, unpadded."""
    blob = base64.b64decode(public_line.split()[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def generate(comment: str) -> NewKey:
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    public_line = f"{public.decode()} {comment}"
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
    )
    return NewKey(public_line, fingerprint(public_line), private)
