import pytest
from django.test import Client as DjangoClient

from fleet.models import Client
from onboarding import brand_form
from onboarding.models import Onboarding
from onboarding.readiness import CHECKS
from rbac import catalog
from rbac.models import RolePermission

from .conftest import (
    ONBOARDER,
    URL,
    detail_url,
    finish_brand,
    good_values,
    ico_bytes,
    make_client,
    png_bytes,
    save_brand,
    sign_in,
    start,
    upload_asset,
    upload_required_assets,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", ""),
        ("post", ""),
        ("get", "clients/"),
        ("get", "{id}/"),
        ("put", "{id}/step/"),
        ("put", "{id}/brand/"),
        ("post", "{id}/brand/finish/"),
        ("get", "{id}/assets/logo/"),
        ("post", "{id}/assets/logo/"),
        ("delete", "{id}/assets/logo/"),
        ("get", "{id}/brand.zip"),
    ],
)
@pytest.mark.parametrize(
    ("perms", "status"),
    [
        pytest.param(None, 401, id="anonymous"),
        pytest.param({}, 403, id="no-permissions"),
        pytest.param({"clients.manage": "all", "crm.view": "all", "crm.manage": "all"}, 403, id="clients-and-crm"),
    ],
)
def test_every_route_requires_onboard_permission(clock, method, path, perms, status):
    client = DjangoClient() if perms is None else sign_in(clock, "reader@example.test", perms).client
    row = Onboarding.objects.create(client=make_client())
    response = getattr(client, method)(URL + path.format(id=row.pk))
    assert response.status_code == status, response.content


def test_onboard_permission_is_registered_without_a_default_grant():
    permission = catalog.get("clients.onboard")
    assert permission.dangerous is False
    assert permission.scopes == ("all",)
    assert not RolePermission.objects.filter(permission="clients.onboard").exists()


def test_start_creates_only_one_onboarding_per_client(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    client = make_client()
    draft = start(actor, client)
    assert draft["client"] == {"id": str(client.pk), "name": client.name, "slug": client.slug}

    duplicate = actor.send("post", URL, {"client": str(client.pk)})
    assert (duplicate.status_code, duplicate.json()["code"]) == (409, "already_started")
    assert [str(pk) for pk in Onboarding.objects.filter(client=client).values_list("pk", flat=True)] == [draft["id"]]


@pytest.mark.parametrize("fields", [{"status": Client.Status.ARCHIVED}, {"kind": Client.Kind.INTERNAL}])
def test_start_rejects_ineligible_clients(clock, fields):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    client = make_client(**fields)

    response = actor.send("post", URL, {"client": str(client.pk)})
    assert (response.status_code, response.json()["code"]) == (404, "client_not_found")
    assert not Onboarding.objects.filter(client=client).exists()


def test_list_and_client_choices(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    client = make_client()
    available = make_client("sample-other", "Sample Other")
    make_client("sample-archived", "Sample Archived", status=Client.Status.ARCHIVED)
    make_client("sample-internal", "Sample Internal", kind=Client.Kind.INTERNAL)
    assert actor.get(URL).json()["results"] == []

    draft = start(actor, client)
    listed = actor.get(URL)
    assert listed.status_code == 200
    (summary,) = listed.json()["results"]
    assert summary["id"] == draft["id"]
    assert summary["client"] == draft["client"]
    assert (summary["brand_done"], summary["steps_done"], summary["steps_total"]) == (False, 0, 12)
    assert summary["resume_step"] == "client"

    choices = actor.get(f"{URL}clients/")
    assert choices.status_code == 200
    assert choices.json()["results"] == [{"id": str(available.pk), "name": available.name, "slug": available.slug}]


def brand_step(draft):
    (step,) = (step for step in draft["steps"] if step["key"] == "brand")
    return step


def test_detail_describes_the_wizard_and_disabled_brand_request(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    started = start(actor)
    response = actor.get(detail_url(started))
    assert response.status_code == 200
    draft = response.json()

    assert draft == started
    assert [step["key"] for step in draft["steps"]] == [step for step, _ in CHECKS]
    assert len(draft["steps"]) == 12
    assert {step["key"] for step in draft["steps"] if step["live"]} == {"brand"}
    assert all(step["live"] is False for step in draft["steps"] if step["key"] != "brand")
    assert set(draft["brand"]) == brand_form.FIELDS.keys()
    assert set(draft["assets"]) == {"logo", "favicon", "iconmark"}
    assert draft["brand_request"]["enabled"] is False
    assert draft["brand_request"]["reason"].strip()
    assert [step["key"] for step in draft["steps"] if step["state"] == "current"] == ["client"]
    assert brand_step(draft)["state"] == "next"


def test_save_requires_a_version_and_returns_the_current_draft_when_stale(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)
    missing = actor.send("put", f"{detail_url(draft)}brand/", {"values": {"name_primary": "Sample Draft"}})
    assert (missing.status_code, missing.json()["code"]) == (428, "version_required")

    saved = save_brand(actor, draft, {"name_primary": "Sample Draft"})
    assert saved.status_code == 200, saved.content
    assert saved.json()["version"] == draft["version"] + 1

    stale = save_brand(actor, draft, {"name_primary": "Older Draft"})
    assert (stale.status_code, stale.json()["code"]) == (409, "stale_version")
    assert stale.json()["current"] == saved.json()
    assert actor.get(detail_url(draft)).json() == saved.json()


def test_save_rejects_unknown_fields(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)

    response = save_brand(actor, draft, {"unexpected": "Sample"})
    assert (response.status_code, response.json()["code"]) == (400, "unknown_field")
    assert actor.get(detail_url(draft)).json() == draft


def test_save_allows_an_incomplete_draft(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = start(actor)

    response = save_brand(actor, draft, {"name_primary": "Sample Draft"})
    assert response.status_code == 200
    saved = response.json()
    assert saved["brand"]["name_primary"] == "Sample Draft"
    assert saved["problems"]["legal_name"]
    assert saved["brand_done"] is False
    assert actor.get(detail_url(draft)).json() == saved


@pytest.mark.parametrize(
    ("role", "other_role", "other_name", "other_data"),
    [("logo", "favicon", "sample.ico", ico_bytes()), ("favicon", "logo", "sample.png", png_bytes())],
)
def test_finish_requires_both_assets(clock, role, other_role, other_name, other_data):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    saved = save_brand(actor, start(actor), good_values())
    assert saved.status_code == 200, saved.content
    uploaded = upload_asset(actor, saved.json(), other_role, other_name, other_data)
    assert uploaded.status_code == 201, uploaded.content
    draft = uploaded.json()

    response = finish_brand(actor, draft)
    assert (response.status_code, response.json()["code"]) == (400, "brand_has_problems")
    assert set(response.json()["problems"]) == {role}
    assert response.json()["problems"] == draft["problems"]
    assert actor.get(detail_url(draft)).json()["brand_done"] is False


def test_finish_completes_brand_and_an_edit_reopens_it(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    values = good_values()
    assert set(values) == brand_form.FIELDS.keys()
    saved = save_brand(actor, start(actor), values)
    assert saved.status_code == 200, saved.content
    draft = upload_required_assets(actor, saved.json())
    assert draft["problems"] == {}

    response = finish_brand(actor, draft)
    assert response.status_code == 200, response.content
    finished = response.json()
    assert finished["brand_done"] is True
    assert brand_step(finished)["state"] == "done"
    assert finished["steps_done"] == 1
    assert actor.get(detail_url(draft)).json() == finished

    edited = save_brand(actor, finished, {"name_primary": "Sample Revised"})
    assert edited.status_code == 200, edited.content
    reopened = edited.json()
    assert reopened["brand_done"] is False
    assert reopened["steps_done"] == 0
    assert reopened["problems"] == {}
    assert brand_step(reopened)["state"] == "current"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("name_primary", 'Example "Co', id="quote"),
        pytest.param("meta_title", "First\nSecond", id="line-break"),
        pytest.param("legal_name", "Example <Co", id="angle-bracket"),
        pytest.param("address", "1 Sample `Street", id="backtick"),
        pytest.param("meta_description", "Example ${value}", id="interpolation"),
        pytest.param("support_url", "http://example.test/help", id="insecure-link"),
        pytest.param("support_url", "https://localhost", id="unqualified-host"),
        pytest.param("email", "invalid@example", id="email"),
        pytest.param("color_primary", "#zzzzzz", id="colour"),
        pytest.param("font_body", 'Sample "Font', id="font-quote"),
        pytest.param("rights_year", "2101", id="year"),
    ],
)
def test_invalid_typed_text_is_reported_on_its_own_field_and_blocks_finish(clock, field, value):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    draft = upload_required_assets(actor, start(actor))
    saved = save_brand(actor, draft, {**good_values(), field: value})
    assert saved.status_code == 200, saved.content
    assert saved.json()["brand"][field] == value
    assert set(saved.json()["problems"]) == {field}
    assert saved.json()["problems"][field]

    finished = finish_brand(actor, saved.json())
    assert (finished.status_code, finished.json()["code"]) == (400, "brand_has_problems")
    assert finished.json()["problems"] == saved.json()["problems"]
    assert actor.get(detail_url(draft)).json()["brand_done"] is False
