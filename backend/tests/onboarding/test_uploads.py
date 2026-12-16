import re

import pytest

from onboarding import services
from onboarding.models import OnboardingAsset

from .conftest import ONBOARDER, asset_url, ico_bytes, png_bytes, sign_in, start, svg_bytes, upload_asset

pytestmark = pytest.mark.django_db


def assert_refused(response, code):
    assert response.status_code == 400, response.content
    body = response.json()
    assert body["code"] in {code}
    message = body["message"]
    assert message.strip()
    assert not re.search(r"[/\\{}\[\]]|\b(?:json|schema|keyword|doctype|namespace|entity)\b", message, re.I)
    assert "sample." not in message.lower()


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        pytest.param("sample.gif", b"GIF89a", "asset_type", id="gif"),
        pytest.param("sample.exe", b"MZ", "asset_type", id="exe"),
        pytest.param("sample.avif", b"ftypavif", "asset_type", id="avif"),
        pytest.param("sample.png", b"", "asset_empty", id="empty"),
        pytest.param("sample.png", png_bytes().ljust(services.MAX_UPLOAD + 1, b"0"), "asset_too_big", id="upload-size"),
        pytest.param("sample.svg", svg_bytes().ljust(100_001, b" "), "asset_too_big", id="svg-size"),
        pytest.param("sample.png", b"<html><body>Sample</body></html>", "asset_refused", id="wrong-content"),
    ],
)
def test_upload_refuses_invalid_files_before_storage(clock, name, data, code):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)

    assert_refused(upload_asset(actor, draft, "logo", name, data), code)
    assert not OnboardingAsset.objects.filter(onboarding_id=draft["id"]).exists()


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(svg_bytes().replace(b"</svg>", b"<script/></svg>"), id="script"),
        pytest.param(svg_bytes().replace(b"<rect", b'<rect onload="0"'), id="event-handler"),
        pytest.param(svg_bytes().replace(b"</svg>", b"<foreignObject/></svg>"), id="foreign-object"),
        pytest.param(
            svg_bytes().replace(b"</svg>", b'<image href="https://example.test/mark.png"/></svg>'),
            id="external-href",
        ),
        pytest.param(b'<!DOCTYPE svg [<!ENTITY sample "Sample">]>' + svg_bytes(), id="entity"),
        pytest.param(
            svg_bytes().replace(b"</svg>", b'<image href="data:text/plain;base64,U2FtcGxl"/></svg>'),
            id="other-data-href",
        ),
        pytest.param(
            svg_bytes().replace(b"</svg>", b'<s:script xmlns:s="http://www.w3.org/2000/svg"/></svg>'),
            id="prefixed-script",
        ),
    ],
)
def test_upload_refuses_svg_with_disallowed_content(clock, data):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)

    assert_refused(upload_asset(actor, draft, "logo", "sample.svg", data), "asset_refused")
    assert not OnboardingAsset.objects.filter(onboarding_id=draft["id"]).exists()


@pytest.mark.parametrize(
    ("extension", "data", "suffix", "content_type"),
    [
        ("png", png_bytes(), ".png", "image/png"),
        ("jpg", b"\xff\xd8\xff\xd9", ".jpg", "image/jpeg"),
        ("jpeg", b"\xff\xd8\xff\xd9", ".jpg", "image/jpeg"),
        ("webp", b"RIFF\x04\x00\x00\x00WEBP", ".webp", "image/webp"),
        ("ico", ico_bytes(), ".ico", "image/x-icon"),
        ("svg", svg_bytes(), ".svg", "image/svg+xml"),
    ],
    ids=["png", "jpg", "jpeg", "webp", "ico", "svg"],
)
def test_upload_and_serve_allowed_image_types(clock, extension, data, suffix, content_type):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)

    uploaded = upload_asset(actor, draft, "logo", f"sample.{extension}", data)
    assert uploaded.status_code == 201, uploaded.content
    assert uploaded.json()["assets"]["logo"] == {"present": True, "size": len(data), "suffix": suffix}
    stored = OnboardingAsset.objects.get(onboarding_id=draft["id"], role="logo")
    assert (stored.suffix, bytes(stored.content)) == (suffix, data)

    image = actor.get(asset_url(draft, "logo"))
    assert image.status_code == 200
    assert image.content == data
    assert image["Content-Type"] == content_type
    assert image["X-Content-Type-Options"] == "nosniff"
    assert image["Content-Security-Policy"].startswith("sandbox")
    assert image["Cache-Control"] == "no-store"


def test_replacing_and_removing_an_asset(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)
    assert upload_asset(actor, draft, "logo", "sample.png", png_bytes()).status_code == 201
    assert upload_asset(actor, draft, "favicon", "sample.ico", ico_bytes()).status_code == 201

    replaced = upload_asset(actor, draft, "logo", "sample.svg", svg_bytes())
    assert replaced.status_code == 201, replaced.content
    rows = OnboardingAsset.objects.filter(onboarding_id=draft["id"])
    (logo,) = rows.filter(role="logo")
    assert (logo.suffix, bytes(logo.content)) == (".svg", svg_bytes())
    assert actor.get(asset_url(draft, "logo")).content == svg_bytes()

    removed = actor.send("delete", asset_url(draft, "logo"))
    assert removed.status_code == 200
    assert removed.json()["assets"]["logo"] == {"present": False, "size": 0, "suffix": ""}
    assert list(rows.values_list("role", flat=True)) == ["favicon"]
    assert actor.get(asset_url(draft, "logo")).status_code == 404
    missing = actor.send("delete", asset_url(draft, "logo"))
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")


def test_unknown_asset_role_is_not_found(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)

    for response in (
        upload_asset(actor, draft, "other", "sample.png", png_bytes()),
        actor.get(asset_url(draft, "other")),
        actor.send("delete", asset_url(draft, "other")),
    ):
        assert (response.status_code, response.json()["code"]) == (404, "not_found")
    assert not OnboardingAsset.objects.filter(onboarding_id=draft["id"]).exists()
