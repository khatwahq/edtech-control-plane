import json

import pytest

from audit.models import AuditEvent

from .conftest import (
    ONBOARDER,
    URL,
    asset_url,
    detail_url,
    finish_brand,
    good_values,
    ico_bytes,
    make_client,
    png_bytes,
    save_brand,
    sign_in,
    svg_bytes,
    upload_asset,
)

pytestmark = pytest.mark.django_db


def test_each_onboarding_write_records_one_event_with_safe_details(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    client = make_client()
    marker = "Zzyzx Marker"
    values = {**good_values(), "name_primary": marker}
    events = AuditEvent.objects.filter(action__startswith="onboarding.").order_by("seq")
    seen = list(events.values_list("seq", flat=True))

    def check_event(target_id, action, details):
        rows = list(events.exclude(seq__in=seen).values())
        (event,) = rows
        assert event["action"] == f"onboarding.{action}"
        assert event["target_type"] == "onboarding"
        assert event["target_id"] == target_id
        assert event["actor_id"] == actor.user.pk
        assert event["outcome"] == "success"
        assert event["details"] == details
        serialized_details = json.dumps(event["details"], ensure_ascii=False)
        for value in values.values():
            assert json.dumps(value, ensure_ascii=False) not in serialized_details
        seen.append(event["seq"])

    response = actor.send("post", URL, {"client": str(client.pk)})
    assert response.status_code == 201, response.content
    draft = response.json()
    target_id = draft["id"]
    check_event(target_id, "started", {"client_id": str(client.pk)})

    saved = save_brand(actor, draft, values)
    assert saved.status_code == 200, saved.content
    assert saved.json()["brand"]["name_primary"] == marker
    changed = sorted(field for field, value in values.items() if value != draft["brand"][field])
    check_event(target_id, "brand_saved", {"step": "brand", "fields": changed, "problem_fields": ["favicon", "logo"]})
    draft = saved.json()

    for role, suffix, data in (
        ("logo", "png", png_bytes()),
        ("favicon", "ico", ico_bytes()),
        ("iconmark", "svg", svg_bytes()),
    ):
        uploaded = upload_asset(actor, draft, role, f"sample.{suffix}", data)
        assert uploaded.status_code == 201, uploaded.content
        check_event(target_id, "asset_uploaded", {"step": "brand", "role": role, "suffix": suffix, "size": len(data)})
        draft = uploaded.json()

    removed = actor.send("delete", asset_url(draft, "iconmark"))
    assert removed.status_code == 200, removed.content
    check_event(target_id, "asset_removed", {"step": "brand", "role": "iconmark"})

    finished = finish_brand(actor, removed.json())
    assert finished.status_code == 200, finished.content
    check_event(target_id, "brand_completed", {"step": "brand"})

    downloaded = actor.get(f"{detail_url(draft)}brand.zip")
    assert downloaded.status_code == 200
    check_event(target_id, "brand_downloaded", {"step": "brand"})

    for event in AuditEvent.objects.values():
        assert marker not in json.dumps(event["details"], ensure_ascii=False)
        assert marker not in json.dumps(event, default=str, ensure_ascii=False)
