import io
import json
import zipfile

import pytest

from onboarding.brand_rules import SCHEMA_PATH, Checker

from .conftest import (
    ONBOARDER,
    detail_url,
    finish_brand,
    good_values,
    ico_bytes,
    make_client,
    png_bytes,
    save_brand,
    sign_in,
    start,
    svg_bytes,
    upload_asset,
    upload_required_assets,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("with_iconmark", [False, True], ids=["logo-fallback", "custom-iconmark"])
def test_finished_brand_zip_contains_the_validated_brand_and_its_assets(clock, with_iconmark):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    client = make_client("sample-export", "Sample Export")
    saved = save_brand(actor, start(actor, client), good_values())
    assert saved.status_code == 200, saved.content
    draft = upload_required_assets(actor, saved.json())

    expected_entries = {
        "public/student/logo.png": png_bytes(),
        "public/student/favicon.ico": ico_bytes(),
        "public/dashboard/favicon.ico": ico_bytes(),
    }
    iconmark_path = "/logo.png"
    if with_iconmark:
        uploaded = upload_asset(actor, draft, "iconmark", "sample.svg", svg_bytes())
        assert uploaded.status_code == 201, uploaded.content
        draft = uploaded.json()
        iconmark_path = "/iconmark.svg"
        expected_entries["public/student/iconmark.svg"] = svg_bytes()

    finished = finish_brand(actor, draft)
    assert finished.status_code == 200, finished.content
    assert finished.json()["brand_done"] is True

    response = actor.get(f"{detail_url(draft)}brand.zip")
    assert response.status_code == 200, response.content
    assert response["Content-Type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert "landing.json" not in archive.namelist()
        assert sorted(archive.namelist()) == sorted(["brand.json", *expected_entries])
        assert {name: archive.read(name) for name in expected_entries} == expected_entries
        brand = json.loads(archive.read("brand.json"))
        assert brand["assets"] == {"logoDark": "/logo.png", "iconmark": iconmark_path, "favicon": "/favicon.ico"}
        assert all(f"public/student{path}" in archive.namelist() for path in brand["assets"].values())
        assert f"public/dashboard{brand['assets']['favicon']}" in archive.namelist()

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert Checker(schema).errors(schema, brand) == []
    assert brand["schema"] == "edtech-brand/1"
    assert brand["slug"] == client.slug
    assert brand["apiOrigin"] is None


def test_export_is_refused_while_brand_has_problems(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = upload_required_assets(actor, start(actor))
    saved = save_brand(actor, draft, {**good_values(), "email": "missing-domain"})
    assert saved.status_code == 200, saved.content
    assert set(saved.json()["problems"]) == {"email"}

    response = actor.get(f"{detail_url(draft)}brand.zip")
    assert (response.status_code, response.json()["code"]) == (400, "brand_has_problems")
    assert response.json()["problems"] == saved.json()["problems"]
