"""What the content tests share. Every client, word, address and number is invented; every picture is drawn here."""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from content import catalog

VECTOR = Path(__file__).resolve().parent / "vector"
CATALOG = catalog.parse((VECTOR / "content-catalog.json").read_bytes())
LANDING = {
    "template": "a",
    "headline": {"ar": "ذاكر صح", "en": "Study well"},
    "accent": "#0a7f5a",
    "showPrices": False,
    "action": {"label": {"ar": "ابدأ", "en": "Start"}, "link": "/register"},
    "steps": [{"text": {"ar": "سجّل", "en": "Sign up"}}],
}


def path(client, tail: str = "") -> str:
    return f"/api/content/clients/{client.pk}/{tail}"


def drawn(file_type: str = "png", size=(4, 3), mode: str = "RGB", **options) -> bytes:
    """A picture of two colours."""
    image = Image.new(mode, size)
    image.paste(Image.new(mode, (max(size[0] // 2, 1), size[1]), "white"), (0, 0))
    out = io.BytesIO()
    image.save(out, format=file_type.upper(), **options)
    return out.getvalue()


def chunk(name: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def png_header(width: int, height: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))


def flat_png(width: int, height: int, colour: bytes) -> bytes:
    """The same bytes with every version of zlib: the pixels are kept, not compressed (one stored block)."""
    rows = b"".join(b"\0" + colour * width for _ in range(height))
    stored = b"\x01" + struct.pack("<HH", len(rows), len(rows) ^ 0xFFFF) + rows
    data = b"\x78\x01" + stored + struct.pack(">I", zlib.adler32(rows))
    return png_header(width, height) + chunk(b"IDAT", data) + chunk(b"IEND", b"")


def upload(actor, client, data: bytes, name: str = "picture.png", **extra):
    file = SimpleUploadedFile(name, data, content_type="application/octet-stream")
    return actor.client.post(path(client, "assets/"), {"file": file, **extra})


def save(actor, client, version: int = 0, **parts):
    return actor.send("patch", path(client, "draft/"), {"version": version, **parts})


def answer(response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def refused(response) -> dict[str, str]:
    """``{place: problem}`` of a refused save."""
    assert answer(response) == (400, "content_refused"), response.content
    return {row["key"]: row["code"] for row in response.json()["problems"]}
