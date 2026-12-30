"""The API: the switch, who may do what, the draft, the pictures and the reads."""

from __future__ import annotations

import json
import uuid

import pytest

from audit.models import AuditEvent
from content import catalog, services
from content.models import MAX_PICTURE_BYTES, ContentAsset, ContentDraft
from tests.accounts.conftest import new_client
from tests.content.kit import LANDING, answer, drawn, path, refused, save, upload
from tests.fleet.conftest import make_client
from tests.rbac.conftest import as_request, sign_in

pytestmark = pytest.mark.django_db
READS = ("", f"assets/{'a' * 64}/", "versions/", "versions/1/", "changes/")
WRITES = (("patch", "draft/"), ("post", "assets/"))
NO_CATALOG = catalog.of_client  # the real one, before the fixture replaces it
EMPTY = {"strings": {"ar": {}, "en": {}}, "contacts": {}, "page": {"ar": {}, "en": {}}, "landing": None, "assets": {}}


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


# --- the switch and the permissions ---------------------------------------------------------------------------------


def test_off_by_default_and_then_every_route_is_404(owner, client_row, settings):
    from config.settings import base

    assert base.CLIENT_CONTENT_ENABLED is False
    settings.CLIENT_CONTENT_ENABLED = False
    for method, tail in (*(("get", tail) for tail in READS), *WRITES):
        assert answer(owner.send(method, path(client_row, tail))) == (404, "not_found"), (method, tail)
        assert new_client().get(path(client_row, tail)).status_code == 401
    assert events("content.draft_saved") == []


def test_reading_needs_view_and_writing_needs_edit(viewer, client_row, clock):
    only_edit = sign_in(clock, "content.only-edit@example.test", {"content.edit": "all", "clients.view": "all"})
    assert [viewer.get(path(client_row, tail)).status_code for tail in READS] == [200, 404, 200, 404, 200]
    assert {only_edit.get(path(client_row, tail)).status_code for tail in READS} == {403}
    assert save(only_edit, client_row, 0, page={"en": {"title": "One"}}).status_code == 200


def test_a_refused_write_is_403_before_the_input_is_read_and_is_audited(viewer):
    for method, tail in WRITES:
        response = viewer.send(method, f"/api/content/clients/{uuid.uuid4()}/{tail}")
        assert answer(response) == (403, "permission_denied")
    for action in ("content.draft_saved", "content.picture_added"):
        (event,) = events(action)
        assert (event.outcome, event.details) == ("refused", {"refusal": "permission_denied"})


def test_no_role_holds_the_keys_at_install():
    from rbac import catalog as permissions
    from rbac.models import RolePermission

    # guard: unscoped-ok: test
    assert not RolePermission.objects.filter(permission__startswith="content.").exists()
    assert [permissions.get(f"content.{name}").dangerous for name in ("view", "edit", "publish")] == [
        False,
        False,
        True,
    ]


def test_an_unknown_client_is_404_and_an_archived_one_is_read_only(editor, client_row):
    missing = f"/api/content/clients/{uuid.uuid4()}/"
    assert answer(editor.get(missing)) == (404, "not_found")
    assert answer(editor.send("patch", f"{missing}draft/", {"version": 0, "contacts": {}})) == (404, "not_found")
    save(editor, client_row, 0, page={"en": {"title": "One"}})
    type(client_row).objects.filter(pk=client_row.pk).update(status="archived")  # guard: unscoped-ok: test
    assert answer(save(editor, client_row, 1, contacts={})) == (409, "client_archived")
    assert answer(upload(editor, client_row, drawn())) == (409, "client_archived")
    assert editor.get(path(client_row)).json()["draft"]["version"] == 1


# --- a release with no catalog --------------------------------------------------------------------------------------


def test_without_a_catalog_the_draft_is_read_and_every_edit_refused(editor, client_row, monkeypatch):
    save(editor, client_row, 0, page={"en": {"title": "One"}})
    monkeypatch.setattr(catalog, "of_client", NO_CATALOG)  # what every client has today
    found = editor.get(path(client_row)).json()
    assert found["catalog"] is None and found["draft"]["document"]["page"]["en"] == {"title": "One"}
    assert editor.get(path(client_row, "changes/")).status_code == 200
    assert answer(save(editor, client_row, 1, contacts={})) == (409, "no_content_catalog")
    assert answer(upload(editor, client_row, drawn())) == (409, "no_content_catalog")
    assert not ContentAsset.objects.exists()  # guard: unscoped-ok: test


# --- the draft ------------------------------------------------------------------------------------------------------


def test_a_draft_starts_empty_and_a_patch_changes_what_it_names(editor, client_row):
    start = editor.get(path(client_row)).json()
    assert start["draft"] == {"version": 0, "document": EMPTY, "updated_at": None, "updated_by_name": ""}
    assert start["latest_version"] is None and start["catalog"]["strings"]["home.title"]["en"] == "Welcome"

    first = save(
        editor,
        client_row,
        0,
        strings={"en": {"home.title": "Hello", "home.newBadge": "Hot"}, "ar": {"home.title": "أهلاً"}},
        contacts={"phone": "+10000000000", "email": "hello@academy.example"},
        landing=LANDING,
    )
    assert first.status_code == 200 and first.json()["draft"]["version"] == 1
    second = save(
        editor,
        client_row,
        1,
        strings={"en": {"home.newBadge": None, "home.greeting": "Hi {{name}}"}},
        contacts={"phone": None},
    )
    draft = second.json()["draft"]
    assert draft["version"] == 2 and draft["document"] == {
        **EMPTY,
        "strings": {"en": {"home.title": "Hello", "home.greeting": "Hi {{name}}"}, "ar": {"home.title": "أهلاً"}},
        "contacts": {"email": "hello@academy.example"},
        "landing": LANDING,
    }
    assert save(editor, client_row, 2, landing=None).json()["draft"]["document"]["landing"] is None
    assert editor.get(path(client_row)).json()["draft"]["version"] == 3


def test_a_text_equal_to_the_built_in_one_is_not_kept(editor, client_row):
    found = save(editor, client_row, 0, strings={"en": {"home.title": "Welcome", "home.newBadge": "Hot"}}).json()
    assert found["draft"]["document"]["strings"]["en"] == {"home.newBadge": "Hot"}


def test_a_save_names_the_version_it_was_made_on(editor, client_row):
    body = {"page": {"en": {"title": "One"}}}
    assert answer(editor.send("patch", path(client_row, "draft/"), body)) == (428, "version_required")
    stale = save(editor, client_row, 1, **body)
    assert (*answer(stale), stale.json()["version"]) == (409, "stale_version", 0)
    assert save(editor, client_row, 0, **body).status_code == 200
    assert answer(save(editor, client_row, 0, **body)) == (409, "stale_version")


def test_a_save_that_changes_nothing_makes_no_version(editor, client_row):
    save(editor, client_row, 0, page={"en": {"title": "One"}})
    assert save(editor, client_row, 1, page={"en": {"title": "One"}}).json()["draft"]["version"] == 1
    assert len(events("content.draft_saved")) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"version": 0},
        {"version": 0, "contacts": None},
        {"version": 0, "contacts": ["phone"]},
        {"version": 0, "contacts": {}, "revision": 5},
        {"version": "0", "contacts": {}},
        {"version": True, "contacts": {}},
        [],
    ],
)
def test_the_input_is_closed(editor, client_row, body):
    assert answer(editor.send("patch", path(client_row, "draft/"), body or [1]))[0] == 400


def test_a_refusal_names_the_key_and_never_the_words(editor, client_row):
    bad = {
        "strings": {"en": {"home.title": "<b>SECRETWORDS</b>"}},
        "contacts": {"phone": "SECRETWORDS", "SECRET WORDS": "x"},
    }
    response = save(editor, client_row, 0, **bad)
    assert refused(response) == {
        "strings.en.home.title": "html",
        "contacts.phone": "phone",
        "contacts.?": "unknown_key",
    }
    assert b"SECRET" not in response.content
    assert not ContentDraft.objects.exists()  # guard: unscoped-ok: test
    assert refused(save(editor, client_row, 0, strings={"fr": {}, "en": 5})) == {
        "strings.fr": "unknown_key",
        "strings.en": "not_an_object",
    }


def test_the_audit_names_keys_never_words(editor, client_row):
    words = {"strings": {"en": {"home.title": "Hello there"}}, "contacts": {"phone": "+10000000000"}}
    save(editor, client_row, 0, **words)
    (event,) = events("content.draft_saved")
    changed = ["contacts.phone", "strings.en.home.title"]
    assert event.details == {"version": 1, "changed": changed, "changed_count": 2}


def test_a_document_above_the_cap_is_refused(editor, client_row, monkeypatch):
    from content import checks

    monkeypatch.setattr(checks, "MAX_DOCUMENT_BYTES", 60)
    assert refused(save(editor, client_row, 0, page={"en": {"title": "a" * 60}})) == {"document": "too_big"}


# --- pictures -------------------------------------------------------------------------------------------------------


def test_a_picture_is_kept_once_and_only_through_its_client(editor, viewer, client_row):
    data = drawn("png", (12, 9))
    made = upload(editor, client_row, data)
    row = made.json()
    assert made.status_code == 201 and (row["type"], row["width"], row["height"]) == ("png", 12, 9)
    again = upload(editor, client_row, data, name="other.gif")  # the name is not looked at
    assert again.status_code == 200 and again.json() == row
    assert ContentAsset.objects.count() == 1  # guard: unscoped-ok: test
    (event,) = events("content.picture_added")
    assert event.details == {
        "sha256": row["sha256"],
        "file_type": "png",
        "size": row["bytes"],
        "width": 12,
        "height": 9,
    }

    got = viewer.get(path(client_row, f"assets/{row['sha256']}/"))
    assert got.status_code == 200 and len(got.content) == row["bytes"]
    assert {name: got[name] for name in ("Content-Type", "X-Content-Type-Options", "Cache-Control")} == {
        "Content-Type": "image/png",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    assert got["Content-Disposition"] == f'attachment; filename="picture-{row["sha256"][:12]}.png"'
    assert got["Content-Security-Policy"] == "sandbox; default-src 'none'; frame-ancestors 'none'"
    assert got["Cross-Origin-Resource-Policy"] == "same-origin" and got["X-Content-SHA256"] == row["sha256"]

    for wrong in ("x", "A" * 64, "%00"):
        assert answer(viewer.get(path(client_row, f"assets/{wrong}/"))) == (404, "not_found")
    other = make_client()
    assert answer(viewer.get(path(other, f"assets/{row['sha256']}/"))) == (404, "not_found")
    assert refused(save(editor, other, 0, assets={"logo": row["sha256"]})) == {"assets.logo": "unknown_picture"}
    assert save(editor, client_row, 0, assets={"logo": row["sha256"]}).status_code == 200


def test_an_upload_is_one_picture_and_nothing_else(editor, client_row):
    two = {"file": [drawn(), drawn()]}
    assert answer(editor.client.post(path(client_row, "assets/"), {})) == (400, "file_required")
    assert answer(editor.client.post(path(client_row, "assets/"), two)) == (400, "file_required")
    assert answer(upload(editor, client_row, drawn(), slot="logo")) == (400, "file_required")
    assert answer(upload(editor, client_row, b"<svg/>", name="logo.png")) == (400, "picture_type")
    assert answer(upload(editor, client_row, b"\0" * (MAX_PICTURE_BYTES + 1))) == (400, "picture_too_big")


def test_new_pictures_are_limited_by_the_day(editor, client_row, monkeypatch):
    monkeypatch.setattr(services, "MAX_NEW_PICTURES_A_DAY", 1)
    first = drawn("png", (5, 5))
    assert upload(editor, client_row, first).status_code == 201
    assert answer(upload(editor, client_row, drawn("png", (6, 6)))) == (409, "too_many_pictures")
    assert upload(editor, client_row, first).status_code == 200
    assert upload(editor, make_client(), drawn("png", (6, 6))).status_code == 201


# --- versions and changes -------------------------------------------------------------------------------------------


def test_versions_and_what_changed_since(publisher, viewer, client_row):
    save(publisher, client_row, 0, page={"en": {"title": "One"}}, contacts={"phone": "+10000000000"}, landing=LANDING)
    services.freeze(publisher.user, client_row.pk, version=1, request=as_request(publisher.user))
    (listed,) = viewer.get(path(client_row, "versions/")).json()["results"]
    assert (listed["number"], listed["created_by_name"]) == (1, publisher.user.name) and "document" not in listed
    one = viewer.get(path(client_row, "versions/1/")).json()
    assert {name: one[name] for name in listed} == listed and one["document"]["page"] == {"en": {"title": "One"}}
    assert viewer.get(path(client_row)).json()["latest_version"] == listed
    for number in ("0", "2", "9" * 30):
        assert answer(viewer.get(path(client_row, f"versions/{number}/"))) == (404, "not_found")
    assert not any(viewer.get(path(client_row, "changes/")).json()["changes"].values())

    changed = json.loads(json.dumps(LANDING))
    changed["steps"][0]["text"]["en"] = "Join"
    sha256 = upload(publisher, client_row, drawn()).json()["sha256"]
    save(
        publisher,
        client_row,
        1,
        contacts={"phone": "+19999999999"},
        page={"en": {"title": None}},
        landing=changed,
        assets={"logo": sha256},
    )
    assert viewer.get(path(client_row, "changes/")).json() == {
        "draft_version": 2,
        "against_version": 1,
        "changes": {
            "contacts": [{"key": "contacts.phone", "before": "+10000000000", "after": "+19999999999"}],
            "strings": [],
            "page": [{"key": "page.en.title", "before": "One", "after": None}],
            "landing": [{"key": "landing.steps.0.text.en", "before": "Sign up", "after": "Join"}],
            "assets": [{"key": "assets.logo", "before": None, "after": sha256}],
        },
    }
