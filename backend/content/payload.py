"""The bytes of ``edtech-content/1`` (docs/design/client-content.md §2). Pure: no key, no database, no network.

The signer container will sign ``signed_bytes(payload)`` and put the result in ``envelope`` (a later PR). The prefix is
this format's own, so a signature of the features file never verifies here, nor the reverse. The shared test vector is
``tests/content/vector/``."""

from __future__ import annotations

import base64
import hashlib
import json
import re

FORMAT = "edtech-content/1"
SIGNING_PREFIX = b"edtech-content/1\n"
MAX_FILE_BYTES = 512 * 1024  # the whole envelope, as the installer reads it
# Of the content alone. The envelope carries the payload as base64 (a third longer), and the payload has the header
# fields too: 390,000 bytes always fit.
MAX_DOCUMENT_BYTES = 390_000
MAX_INT = 2**63 - 1
PARTS = ("strings", "contacts", "page", "landing", "assets")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
RELEASE = re.compile(r"v(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")


def canonical(data) -> bytes:
    """Compact JSON, keys sorted by code point at every depth, UTF-8 with no ``\\u`` escape for Arabic."""
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def sha256_of(document: dict) -> str:
    return hashlib.sha256(canonical(document)).hexdigest()


def build_payload(
    document: dict, *, client: str, server: str, revision: int, issued_at: int, min_platform: str
) -> bytes:
    """The payload of a frozen document (``ContentVersion.document``) for one server."""
    if set(document) - set(PARTS):
        raise ValueError("the document has a part the format does not know")
    if not _NAME.fullmatch(client) or not _NAME.fullmatch(server):
        raise ValueError("client and server are short lower-case names")
    if not RELEASE.fullmatch(min_platform):
        raise ValueError("min_platform is a release: vX.Y.Z")
    for number in (revision, issued_at):
        if type(number) is not int or not 1 <= number <= MAX_INT:
            raise ValueError("revision and issued_at are whole numbers from 1")
    header = {
        "client": client,
        "server": server,
        "revision": revision,
        "issued_at": issued_at,
        "min_platform": min_platform,
    }
    return canonical({**document, **header})


def signed_bytes(payload: bytes) -> bytes:
    return SIGNING_PREFIX + payload


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def envelope(payload: bytes, signature: bytes) -> bytes:
    """The file: the features file's form, an indent of 2 and a final newline."""
    body = {"format": FORMAT, "payload": _b64url(payload), "signature": _b64url(signature)}
    data = (json.dumps(body, indent=2) + "\n").encode("ascii")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("the content file is above 512 KB")
    return data
