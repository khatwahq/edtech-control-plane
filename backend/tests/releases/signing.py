"""Test-only SSH signatures (PROTOCOL.sshsig), made with a key generated in the test and never written anywhere: what
the platform's ``ssh-keygen -Y sign -n edtech-release-v1`` produces, with knobs to break each part."""

from __future__ import annotations

import base64
import hashlib
import struct

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def _wire(*parts: bytes) -> bytes:
    return b"".join(struct.pack(">I", len(part)) + part for part in parts)


class TestKey:
    """A throwaway Ed25519 release key (its private half lives in this object only)."""

    __test__ = False  # not a pytest class

    def __init__(self):
        self._private = Ed25519PrivateKey.generate()
        self.public = self._private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    def key_blob(self) -> bytes:
        return _wire(b"ssh-ed25519", self.public)

    def signers_line(self, principal: str = "edtech-release", namespace: str = "edtech-release-v1") -> str:
        encoded = base64.b64encode(self.key_blob()).decode()
        return f'{principal} namespaces="{namespace}" ssh-ed25519 {encoded}'

    def sign(
        self,
        message: bytes,
        *,
        namespace: bytes = b"edtech-release-v1",
        hash_name: bytes = b"sha512",
        magic: bytes = b"SSHSIG",
        version: int = 1,
        trailing: bytes = b"",
        key_blob: bytes | None = None,
    ) -> bytes:
        digest = hashlib.sha512(message).digest() if hash_name == b"sha512" else hashlib.sha256(message).digest()
        signed = magic + _wire(namespace, b"", hash_name, digest)
        raw = self._private.sign(signed)
        blob = (
            magic
            + struct.pack(">I", version)
            + _wire(key_blob or self.key_blob(), namespace, b"", hash_name, _wire(b"ssh-ed25519", raw))
            + trailing
        )
        encoded = base64.b64encode(blob).decode()
        lines = [encoded[i : i + 70] for i in range(0, len(encoded), 70)]
        return ("-----BEGIN SSH SIGNATURE-----\n" + "\n".join(lines) + "\n-----END SSH SIGNATURE-----\n").encode()
