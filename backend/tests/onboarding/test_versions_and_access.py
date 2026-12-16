"""Every write names the draft's version (upload, removal and finish too), and the access choice: any holder of
``clients.onboard`` reads and continues a draft another holder started; anyone else gets 403."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from .conftest import (
    ONBOARDER,
    asset_url,
    current_version,
    detail_url,
    finish_brand,
    good_values,
    png_bytes,
    remove_asset,
    save_brand,
    sign_in,
    start,
    upload_asset,
    upload_required_assets,
)

pytestmark = pytest.mark.django_db


def test_a_stale_version_refuses_an_upload_a_removal_and_a_finish(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)
    saved = save_brand(actor, draft, good_values())
    assert saved.status_code == 200, saved.content
    draft = upload_required_assets(actor, saved.json())
    stale = draft["version"] - 1

    uploaded = upload_asset(actor, draft, "logo", "sample.png", png_bytes(), version=stale)
    assert uploaded.status_code == 409 and uploaded.json()["code"] in {"stale_version"}
    assert uploaded.json()["current"]["version"] == draft["version"]
    removed = remove_asset(actor, draft, "logo", version=stale)
    assert removed.status_code == 409 and removed.json()["code"] in {"stale_version"}
    finished = actor.send("post", f"{detail_url(draft)}brand/finish/", {"version": stale})
    assert finished.status_code == 409 and finished.json()["code"] in {"stale_version"}
    assert current_version(draft) == draft["version"]  # nothing changed
    assert finish_brand(actor, draft).status_code == 200


def test_a_missing_version_is_428_and_each_upload_and_removal_raises_the_version(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)
    url = asset_url(draft, "logo")
    body = {"file": SimpleUploadedFile("sample.png", png_bytes())}
    assert actor.client.post(url, body).status_code == 428
    assert actor.send("delete", url).status_code == 428
    first = upload_asset(actor, draft, "logo", "sample.png", png_bytes())
    assert first.status_code == 201 and first.json()["version"] == draft["version"] + 1
    second = remove_asset(actor, first.json(), "logo")
    assert second.status_code == 200 and second.json()["version"] == draft["version"] + 2


def test_a_second_holder_reads_and_continues_a_draft_the_first_started(clock):
    first = sign_in(clock, "first@example.test", ONBOARDER)
    second = sign_in(clock, "second@example.test", ONBOARDER)
    draft = start(first)
    assert second.get(detail_url(draft)).status_code == 200
    assert [row["id"] for row in second.get("/api/onboarding/").json()["results"]] == [draft["id"]]
    saved = save_brand(second, draft, {"name_accent": "Second hand"})
    assert saved.status_code == 200 and saved.json()["brand"]["name_accent"] == "Second hand"
    assert upload_asset(second, saved.json(), "logo", "sample.png", png_bytes()).status_code == 201


def test_a_user_without_the_permission_gets_403_on_a_draft(clock):
    owner = sign_in(clock, "first@example.test", ONBOARDER)
    outsider = sign_in(clock, "outsider@example.test", {"clients.view": "all", "clients.manage": "all"})
    draft = start(owner)
    assert outsider.get(detail_url(draft)).status_code == 403
    assert outsider.get("/api/onboarding/").status_code == 403
    assert save_brand(outsider, draft, {"name_accent": "x"}).status_code == 403
    assert upload_asset(outsider, draft, "logo", "sample.png", png_bytes()).status_code == 403
