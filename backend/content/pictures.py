"""An uploaded picture, made safe: read, checked and **written again by the panel**, so nothing of the uploaded file but
its pixels is kept (no location, no camera, no text, no colour profile, nothing hidden after the end of the picture).

**What a file is comes from its own first bytes**, never from its name or the type the browser says: PNG, JPEG or WebP.
SVG is not one of them (it can carry script). The size in pixels is read from the header and checked **before** the
picture is unpacked, so a small file that unpacks to gigabytes costs nothing.

This is the only module that imports Pillow (import-linter), and it lets Pillow try the one format the bytes name."""

from __future__ import annotations

import io
import struct
import warnings
import zlib
from dataclasses import dataclass

from PIL import Image, ImageOps

from .catalog import SIDE_MAX
from .exceptions import Invalid
from .models import MAX_PICTURE_BYTES, MAX_UPLOAD_BYTES, ContentAsset

MAX_PIXELS = 8_000_000  # 32 MB unpacked; web's container has 640 MB for its three processes
QUALITIES = (90, 80)  # of a JPEG or a lossy WebP: the second only when the first is above the cap
FileType = ContentAsset.FileType
CONTENT_TYPES = {FileType.PNG: "image/png", FileType.JPEG: "image/jpeg", FileType.WEBP: "image/webp"}
_ALPHA = ("LA", "PA", "RGBA")
_MODES = ("1", "L", "P", "RGB", "CMYK", *_ALPHA)  # not 16-bit or float pixels, which Pillow would clip
_BROKEN = (OSError, ValueError, SyntaxError, EOFError, OverflowError, struct.error, zlib.error, KeyError, IndexError)


@dataclass(frozen=True)
class Picture:
    file_type: str
    content: bytes
    width: int
    height: int


def detect(data: bytes) -> str | None:
    """The type the file's own first bytes give, or None (the rule of ``expenses.receipts``, without its PDF)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return FileType.PNG
    if data.startswith(b"\xff\xd8\xff"):
        return FileType.JPEG
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and data[12:16] in (b"VP8 ", b"VP8L", b"VP8X"):
        return FileType.WEBP
    return None


def too_big() -> Invalid:
    return Invalid("This picture is too big. A picture has to be below 1 MB (990 KB at most).", "picture_too_big")


def _unreadable() -> Invalid:
    return Invalid("This picture cannot be read. Export it again.", "picture_unreadable")


def _pixels(data: bytes, kind: str) -> Image.Image:
    """The picture's pixels alone, upright, in a new image that carries nothing else."""
    with Image.open(io.BytesIO(data), formats=[kind.upper()]) as image:
        width, height = image.size
        if width > SIDE_MAX or height > SIDE_MAX or width * height > MAX_PIXELS:
            raise Invalid("This picture has too many pixels. Make it smaller.", "picture_dimensions")
        if getattr(image, "is_animated", False):
            raise Invalid("Use a picture that does not move.", "picture_animated")
        if image.mode not in _MODES:
            raise _unreadable()
        image.load()
        upright = ImageOps.exif_transpose(image)
        clear = upright.mode in _ALPHA or "transparency" in upright.info
        mode = "RGBA" if clear else "L" if upright.mode in ("1", "L") else "RGB"
        converted = upright.convert(mode)
        clean = Image.new(mode, converted.size)
        clean.paste(converted)
        return clean


def _written(image: Image.Image, kind: str, lossless: bool) -> bytes:
    if kind == FileType.PNG:
        tries = [{"optimize": True}]
    elif lossless:
        tries = [{"lossless": True}]
    else:
        tries = [{"quality": quality} for quality in QUALITIES]
    for options in tries:
        out = io.BytesIO()
        image.save(out, format=kind.upper(), **options)
        if out.tell() <= MAX_PICTURE_BYTES:
            return out.getvalue()
    raise too_big()


def clean(data: bytes) -> Picture:
    if not data:
        raise Invalid("This file is empty.", "picture_empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise too_big()
    kind = detect(data)
    if kind is None:
        raise Invalid("Use a PNG, JPEG or WebP picture.", "picture_type")
    lossless = kind == FileType.WEBP and b"VP8L" in data[:4096]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)  # the limits here are far lower
            image = _pixels(data, kind)
            content = _written(image, kind, lossless)
    except Image.DecompressionBombError:
        raise Invalid("This picture has too many pixels. Make it smaller.", "picture_dimensions") from None
    except _BROKEN:
        raise _unreadable() from None
    return Picture(kind, content, *image.size)
