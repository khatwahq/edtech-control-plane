"""What a picture may be, and what is left of it."""

from __future__ import annotations

import io

import pytest
from PIL import Image, PngImagePlugin

from content import pictures
from content.exceptions import Invalid
from content.models import MAX_PICTURE_BYTES
from tests.content.kit import chunk, drawn, png_header

MARK = b"30.0000N-31.0000E"


def problem(data: bytes) -> str:
    with pytest.raises(Invalid) as refused:
        pictures.clean(data)
    return refused.value.code


@pytest.mark.parametrize("file_type", ["png", "jpeg", "webp"])
def test_the_three_types_are_known_by_their_bytes(file_type):
    made = pictures.clean(drawn(file_type, (40, 30)))
    assert (made.file_type, made.width, made.height) == (file_type, 40, 30)
    assert pictures.detect(made.content) == file_type
    assert pictures.clean(drawn(file_type, (40, 30))) == made  # the same picture, the same bytes


@pytest.mark.parametrize("file_type", ["png", "jpeg", "webp"])
def test_metadata_and_anything_after_the_picture_are_gone(file_type):
    exif = Image.Exif()
    exif[0x010E] = MARK.decode()
    options = {"exif": exif, "icc_profile": b"profile " + MARK}
    if file_type == "png":
        options["pnginfo"] = PngImagePlugin.PngInfo()
        options["pnginfo"].add_text("Comment", MARK.decode())
    data = drawn(file_type, (16, 16), **options) + b"<script>" + MARK
    assert MARK in data
    made = pictures.clean(data)
    assert MARK not in made.content and b"<script>" not in made.content
    with Image.open(io.BytesIO(made.content)) as image:
        assert not image.getexif() and not {"icc_profile", "exif", "Comment", "xmp"} & set(image.info)


def test_a_turned_photo_is_stored_upright():
    exif = Image.Exif()
    exif[0x0112] = 6  # turned a quarter
    made = pictures.clean(drawn("jpeg", (40, 20), exif=exif))
    assert (made.width, made.height) == (20, 40)


@pytest.mark.parametrize(("mode", "kept"), [("RGBA", "RGBA"), ("LA", "RGBA"), ("L", "L"), ("1", "L"), ("P", "RGB")])
def test_transparency_is_kept(mode, kept):
    image = Image.new(mode, (8, 8))
    out = io.BytesIO()
    image.save(out, format="PNG")
    with Image.open(io.BytesIO(pictures.clean(out.getvalue()).content)) as made:
        assert made.mode == kept


@pytest.mark.parametrize(
    "data",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"/>',
        b'<?xml version="1.0"?><svg/>',
        b"GIF89a" + b"\0" * 20,
        b"%PDF-1.7",
        b"BM" + b"\0" * 30,
        b"RIFF\0\0\0\0WAVEfmt ",
        b"x",
    ],
)
def test_no_other_type(data):
    assert problem(data) == "picture_type"


def test_empty_broken_and_too_big():
    assert problem(b"") == "picture_empty"
    assert problem(b"\xff\xd8\xff" + b"\0" * MAX_PICTURE_BYTES) == "picture_too_big"
    good = drawn("png", (64, 64))
    for broken in (good[: len(good) // 2], good[:30], b"\xff\xd8\xff\xe0", b"RIFF\0\0\0\0WEBPVP8 "):
        assert problem(broken) == "picture_unreadable"


def test_a_bomb_is_refused_from_its_header(monkeypatch):
    """The pixels are never asked for: what follows the header is not even a picture."""

    def never(*args, **kwargs):
        raise AssertionError("the picture was unpacked")

    monkeypatch.setattr(PngImagePlugin.PngImageFile, "load", never)
    for width, height in ((60_000, 60_000), (4097, 1), (4000, 2001), (2**31 - 1, 1)):
        bomb = png_header(width, height) + chunk(b"IDAT", b"x") + chunk(b"IEND", b"")
        assert problem(bomb) == "picture_dimensions", (width, height)


def test_a_moving_picture_is_refused():
    frames = [Image.new("RGB", (8, 8), colour) for colour in ("white", "black")]
    for file_type in ("PNG", "WEBP"):
        out = io.BytesIO()
        frames[0].save(out, format=file_type, save_all=True, append_images=frames[1:], duration=100)
        assert problem(out.getvalue()) == "picture_animated"


def test_sixteen_bit_pixels_are_refused():
    out = io.BytesIO()
    Image.new("I;16", (8, 8)).save(out, format="PNG")
    assert problem(out.getvalue()) == "picture_unreadable"


def test_a_picture_that_grows_above_the_cap_is_refused(monkeypatch):
    monkeypatch.setattr(pictures, "MAX_PICTURE_BYTES", 60)
    monkeypatch.setattr(pictures, "detect", lambda data: "png")
    with pytest.raises(Invalid) as refused:
        pictures._written(Image.effect_noise((64, 64), 90), "png", False)
    assert refused.value.code == "picture_too_big"  # guard: not-a-secret: an error code of the API
