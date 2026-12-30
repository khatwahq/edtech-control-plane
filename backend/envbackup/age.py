"""Checks of an ASCII-armored age file sealed to the company recovery key. Parsing only: this module decrypts nothing
and imports no cryptography.

What a pass proves: the text is one well-formed armored age v1 file and nothing else; its header has exactly one
recipient stanza, of type ssh-ed25519, whose 4-byte tag is that of the configured public key; the payload has a length
age can produce; no private-key marker and no ``NAME=value`` line shows in the text or in the decoded bytes.

What it cannot prove, without the private key: that the file can be decrypted at all (the header MAC, the wrapped file
key and the payload are not verifiable); that it was sealed to that key and not merely labelled with its tag (the tag
is a public hash of a public key); or what the plaintext is. Only a restore drill proves those.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass

MAX_ARMORED = 256 * 1024

BEGIN = "-----BEGIN AGE ENCRYPTED FILE-----"
END = "-----END AGE ENCRYPTED FILE-----"
_VERSION_LINE = b"age-encryption.org/v1"
_CHUNK = 64 * 1024 + 16
_NONCE, _TAG = 16, 16
_B64 = re.compile(rb"^[A-Za-z0-9+/]*$")
_MARKERS = ("private key", "age-secret-key-", "openssh-key-v1")
# Pasted plaintext: any NAME=value line. A base64 line only ever ends in "=" padding, which this does not match.
_TEXT_ENV = re.compile(r"(?m)^[ \t]*(?:export[ \t]+)?[A-Za-z_][A-Za-z0-9_]*[ \t]*=(?!=*[ \t\r]*$)")
# Plaintext hidden in the binary. Stricter, so that random ciphertext practically never matches.
_BINARY_ENV = re.compile(rb"(?:\A|\n)(?:export )?[A-Z][A-Z0-9_]{4,}=[^\x00\r\n]")


class Refused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Sealed:
    text: str  # canonical: LF line ends and one final newline, the bytes ``age -a`` writes
    sha256: str
    size: int


def _malformed() -> Refused:
    return Refused("not_age", "This is not a complete ASCII-armored age file (age -a).")


def _raw_b64(value: bytes) -> bytes:
    """age's unpadded, canonical base64."""
    if not _B64.match(value) or len(value) % 4 == 1:
        raise _malformed()
    data = base64.b64decode(value + b"=" * (-len(value) % 4))
    if base64.b64encode(data).rstrip(b"=") != value:
        raise _malformed()
    return data


def fingerprint(public_key: str) -> str:
    """As ``ssh-keygen -l`` shows it, ``SHA256:...``: for a person to compare. ValueError as ``recipient_tag``."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(_wire(public_key)).digest()).decode().rstrip("=")


def _wire(public_key: str) -> bytes:
    """The wire form of an ``ssh-ed25519 AAAA... [comment]`` public key. ValueError for anything else (the message never
    carries the value)."""
    parts = public_key.split()
    if len(parts) < 2 or parts[0] != "ssh-ed25519":
        raise ValueError("not an ssh-ed25519 public key")
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except binascii.Error:
        raise ValueError("not an ssh-ed25519 public key") from None
    prefix = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
    if len(blob) != len(prefix) + 32 or not blob.startswith(prefix):
        raise ValueError("not an ssh-ed25519 public key")
    return blob


def recipient_tag(public_key: str) -> str:
    """The stanza tag of the key: the first 4 bytes of the SHA-256 of its wire form, as age writes it."""
    return base64.b64encode(hashlib.sha256(_wire(public_key)).digest()[:4]).decode().rstrip("=")


def _dearmor(text: str) -> bytes:
    lines = text.split("\n")
    if len(lines) < 4 or lines[0] != BEGIN or lines[-2] != END or lines[-1] != "":
        raise _malformed()
    body = lines[1:-2]
    if any(len(line) != 64 for line in body[:-1]) or not 0 < len(body[-1]) <= 64 or len(body[-1]) % 4:
        raise _malformed()
    joined = "".join(body)
    try:
        data = base64.b64decode(joined, validate=True)
    except (binascii.Error, ValueError):
        raise _malformed() from None
    if base64.b64encode(data).decode() != joined:
        raise _malformed()
    return data


def _line(data: bytes, start: int) -> tuple[bytes, int]:
    end = data.find(b"\n", start)
    if end < 0:
        raise _malformed()
    return data[start:end], end + 1


def _check_binary(data: bytes, expected_tag: str) -> None:
    version, at = _line(data, 0)
    if version != _VERSION_LINE:
        raise _malformed()
    stanzas: list[tuple[list[bytes], bytes]] = []
    while True:
        line, at = _line(data, at)
        if line.startswith(b"--- "):
            if len(_raw_b64(line[4:])) != 32:
                raise _malformed()
            break
        if not line.startswith(b"-> ") or len(stanzas) >= 8:
            raise _malformed()
        args, body = line[3:].split(b" "), b""
        while True:
            part, at = _line(data, at)
            if len(part) > 64 or len(body) > 2048:
                raise _malformed()
            body += part
            if len(part) < 64:
                break
        stanzas.append((args, _raw_b64(body)))
    if len(stanzas) != 1 or stanzas[0][0][0] != b"ssh-ed25519":
        raise Refused(
            "wrong_recipient",
            "Seal the file to the company recovery key only (one ssh-ed25519 recipient).",
        )
    args, body = stanzas[0]
    if len(args) != 3 or len(_raw_b64(args[1])) != 4 or len(_raw_b64(args[2])) != 32 or len(body) != 32:
        raise _malformed()
    if args[1] != expected_tag.encode():
        raise Refused("wrong_recipient", "This file is sealed to another key, not the company recovery key.")
    sealed = len(data) - at - _NONCE  # the chunks: each up to 64 KiB of plaintext and its 16-byte tag
    rest = sealed % _CHUNK
    if sealed <= _TAG or 0 < rest <= _TAG:
        raise _malformed()


def _refuse_plaintext(text: str, env: re.Pattern, haystack) -> None:
    if any(marker in text for marker in _MARKERS):
        raise Refused("private_key", "This holds a private key. Never upload a private key: the panel stores none.")
    if env.search(haystack):
        raise Refused("plaintext", "This holds readable NAME=value lines. Upload only the age-encrypted file.")


def check(blob: str, expected_tag: str) -> Sealed:
    """``blob`` as the armored file sealed to the key of ``expected_tag``, or ``Refused``."""
    if len(blob) > MAX_ARMORED:
        raise Refused("too_large", f"The file is larger than {MAX_ARMORED // 1024} KiB.")
    if not blob.isascii():
        raise _malformed()
    text = blob.replace("\r\n", "\n")
    _refuse_plaintext(text.lower(), _TEXT_ENV, text)
    if not text.endswith("\n"):
        text += "\n"
    data = _dearmor(text)
    _refuse_plaintext(data.decode("latin-1").lower(), _BINARY_ENV, data)
    _check_binary(data, expected_tag)
    encoded = text.encode("ascii")
    return Sealed(text=text, sha256=hashlib.sha256(encoded).hexdigest(), size=len(encoded))
