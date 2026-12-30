"""The files the panel keeps as proof of money (a receipt of an expense, a receipt of a payment): the one check both
use, and the headers both are downloaded with.

**What a file is comes from its own first bytes**, never from its name or the type the browser says. Four types are
taken: PDF, PNG, JPG and WebP. A file is refused when

- its bytes are none of the four (``receipt_type``);
- its name or its declared type says another one (``receipt_mismatch``);
- it also carries the mark of a second format: a PDF header, page markup near the start, or a ZIP directory at the end
  (``receipt_mixed``), so one file cannot be a picture here and something else elsewhere;
- it is empty or above 5 MB.

Only these marks are looked for. Nothing here decodes, renders or converts a file."""

from __future__ import annotations

MAX_BYTES = 5 * 1024 * 1024
PDF, PNG, JPG, WEBP = "pdf", "png", "jpg", "webp"

CONTENT_TYPES = {
    PDF: "application/pdf",
    PNG: "image/png",
    JPG: "image/jpeg",
    WEBP: "image/webp",
}
_DECLARED = {**{value: key for key, value in CONTENT_TYPES.items()}, "image/jpg": JPG}
_SUFFIXES = {"pdf": PDF, "png": PNG, "jpg": JPG, "jpeg": JPG, "webp": WEBP}
_UNDECLARED = ("", "application/octet-stream")  # what a browser sends when it does not know

_HEAD = 1024  # where PDF readers look for the header and browsers sniff for markup
_MARKUP = (b"<!doctype", b"<html", b"<head", b"<body", b"<script", b"<iframe", b"<svg", b"<?php")
_ZIP_END, _ZIP_END_SIZE, _ZIP_COMMENT_MAX = b"PK\x05\x06", 22, 0xFFFF


def detect(data: bytes) -> str | None:
    """The type the file's own bytes give, or None."""
    if data.startswith(b"%PDF-"):
        return PDF
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return PNG
    if data.startswith(b"\xff\xd8\xff"):
        return JPG
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and data[12:16] in (b"VP8 ", b"VP8L", b"VP8X"):
        return WEBP
    return None


def _is_zip(data: bytes) -> bool:
    """A ZIP directory's end record whose comment runs exactly to the end of the file."""
    at = data.rfind(_ZIP_END, max(0, len(data) - _ZIP_END_SIZE - _ZIP_COMMENT_MAX))
    if at < 0 or at + _ZIP_END_SIZE > len(data):
        return False
    return at + _ZIP_END_SIZE + int.from_bytes(data[at + 20 : at + 22], "little") == len(data)


def _mixed(data: bytes, kind: str) -> bool:
    head = data[:_HEAD].lower()
    if kind != PDF and b"%pdf-" in head:
        return True
    return any(mark in head for mark in _MARKUP) or _is_zip(data)


def checked_type(data: bytes, name: str, declared: str, refusal: type[Exception]) -> str:
    """The file's type, or ``refusal(message, code)``, the calling app's own 400."""
    if not data:
        raise refusal("This file is empty.", "receipt_empty")
    if len(data) > MAX_BYTES:
        raise refusal("This file is too big. A receipt can be up to 5 MB.", "receipt_too_big")
    kind = detect(data)
    if kind is None:
        raise refusal("Use a PDF, PNG, JPG or WebP file.", "receipt_type")
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    declared = declared.split(";")[0].strip().lower()
    if (suffix and _SUFFIXES.get(suffix) != kind) or (declared not in _UNDECLARED and _DECLARED.get(declared) != kind):
        raise refusal("The file is not the type its name says. Export it again.", "receipt_mismatch")
    if _mixed(data, kind):
        raise refusal("This file holds more than one format. Export it again.", "receipt_mixed")
    return kind


def download_headers(sha256: str) -> dict[str, str]:
    """For the answer that carries the file: not sniffed, not stored by the browser or a proxy, and sandboxed. The view
    adds the attachment's name, which the panel makes."""
    return {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
        "Content-Security-Policy": "sandbox; default-src 'none'; frame-ancestors 'none'",
        "Cross-Origin-Resource-Policy": "same-origin",
        "X-Content-SHA256": sha256,
    }
