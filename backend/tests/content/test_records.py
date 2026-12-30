"""The tables, and ``freeze``: the one way a version is made."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction

from audit.models import AuditEvent
from content import catalog, payload, services
from content.exceptions import Conflict, ContentRefused, Forbidden, StaleVersion, VersionRequired
from content.models import AppendOnlyError, ContentAsset, ContentVersion
from tests.content.kit import LANDING, drawn, save, upload
from tests.fleet.conftest import make_client
from tests.rbac.conftest import as_request

pytestmark = pytest.mark.django_db


def make_asset(user, client, **fields) -> ContentAsset:
    given = {"sha256": "a" * 64, "file_type": "png", "content": b"x", "size": 1, "width": 1, "height": 1, **fields}
    return ContentAsset.objects.create(client=client, uploaded_by=user, **given)


def make_version(user, client, **fields) -> ContentVersion:
    given = {"number": 1, "document": {}, "sha256": "a" * 64, "min_platform": "v9.1.0", "draft_version": 1, **fields}
    return ContentVersion.objects.create(client=client, created_by=user, **given)


def freeze(actor, client, version, **more) -> ContentVersion:
    return services.freeze(actor.user, client.pk, version=version, request=as_request(actor.user), **more)


@pytest.mark.parametrize("make", [make_asset, make_version])
def test_a_picture_and_a_version_are_never_changed_or_deleted(owner, client_row, make):
    row = make(owner.user, client_row)
    model = type(row)
    # guard: unscoped-ok: the test tries what must be refused
    everything = model.objects.all()
    row.sha256 = "b" * 64
    for change in (
        row.save,
        row.delete,
        everything.delete,
        lambda: everything.update(sha256="b" * 64),
        lambda: everything.bulk_update([row], ["sha256"]),
        lambda: everything.update_or_create(pk=row.pk, defaults={"sha256": "b" * 64}),
    ):
        with pytest.raises(AppendOnlyError):
            change()
    for statement in ("UPDATE {} SET created_at = now()", "DELETE FROM {}", "TRUNCATE {}"):
        with pytest.raises(DatabaseError) as caught, transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(statement.format(model._meta.db_table))
        assert caught.value.__cause__.sqlstate == "42501", caught.value  # the trigger's own refusal
    assert everything.get().sha256 == "a" * 64


@pytest.mark.parametrize(
    ("make", "fields"),
    [
        (make_asset, {"file_type": "svg"}),
        (make_asset, {"size": 1_500_001}),
        (make_asset, {"width": 0}),
        (make_asset, {"sha256": "A" * 64}),
        (make_version, {"number": 0}),
        (make_version, {"sha256": ""}),
    ],
)
def test_the_database_refuses_a_row_of_another_shape(owner, client_row, make, fields):
    with pytest.raises(IntegrityError), transaction.atomic():
        make(owner.user, client_row, **fields)


def test_a_picture_is_once_per_client_and_a_number_once(owner, client_row):
    for make in (make_asset, make_version):
        make(owner.user, client_row)
        with pytest.raises(IntegrityError), transaction.atomic():
            make(owner.user, client_row)
        make(owner.user, make_client())


# --- freeze ---------------------------------------------------------------------------------------------------------


def test_freeze_makes_the_content_part_of_the_payload(publisher, client_row):
    sha256 = upload(publisher, client_row, drawn("png", (12, 9))).json()["sha256"]
    parts = {
        "strings": {"ar": {"home.newBadge": "حصري"}},
        "contacts": {"phone": "+10000000000"},
        "page": {"en": {"title": "Example Academy"}},
        "assets": {"logo": sha256},
    }
    assert save(publisher, client_row, 0, **parts).status_code == 200
    row = freeze(publisher, client_row, 1)
    picture = ContentAsset.objects.get(sha256=sha256)  # guard: unscoped-ok: test
    assert row.document == {
        **parts,
        "assets": [{"slot": "logo", "sha256": sha256, "bytes": picture.size, "type": "png", "width": 12, "height": 9}],
    }
    assert (row.number, row.draft_version, row.min_platform) == (1, 1, "v9.2.0")
    row.refresh_from_db()
    assert row.sha256 == payload.sha256_of(row.document)  # also as read back from the database
    header = {"client": client_row.slug, "server": "server-1", "revision": 1, "issued_at": 1}
    assert payload.build_payload(row.document, **header, min_platform=row.min_platform)
    (event,) = AuditEvent.objects.filter(action="content.version_frozen")  # guard: unscoped-ok: test
    assert event.details == {"number": 1, "draft_version": 1, "sha256": row.sha256, "min_platform": "v9.2.0"}


def test_the_same_content_is_the_same_version(publisher, client_row):
    save(publisher, client_row, 0, page={"en": {"title": "One"}})
    first = freeze(publisher, client_row, 1)
    save(publisher, client_row, 1, page={"en": {"title": "Two"}})
    save(publisher, client_row, 2, page={"en": {"title": "One"}})
    assert freeze(publisher, client_row, 3).pk == first.pk
    save(publisher, client_row, 3, page={"en": {"title": "Two"}})
    assert freeze(publisher, client_row, 4).number == 2


def test_freeze_needs_the_publish_permission_and_the_drafts_version(publisher, editor, client_row):
    save(editor, client_row, 0, page={"en": {"title": "One"}})
    with pytest.raises(Forbidden):
        freeze(editor, client_row, 1)
    (event,) = AuditEvent.objects.filter(action="content.version_frozen")  # guard: unscoped-ok: test
    assert (event.outcome, event.details) == ("refused", {"refusal": "permission_denied"})
    with pytest.raises(VersionRequired):
        freeze(publisher, client_row, None)
    with pytest.raises(StaleVersion):
        freeze(publisher, client_row, 2)
    with pytest.raises(Conflict) as refused:
        freeze(publisher, make_client(), 0)
    assert refused.value.code == "nothing_to_publish"  # guard: not-a-secret: an error code
    assert not ContentVersion.objects.exists()  # guard: unscoped-ok: test


def test_freeze_checks_the_draft_against_the_release_of_now(publisher, client_row, monkeypatch):
    save(publisher, client_row, 0, landing=LANDING)
    known = catalog.of_client(client_row)
    older = catalog.Catalog(known.since, known.strings, known.slots, {})
    monkeypatch.setattr(catalog, "of_client", lambda client: older)
    with pytest.raises(ContentRefused) as refused:
        freeze(publisher, client_row, 1)
    assert refused.value.extra["problems"] == [{"key": "landing.template", "code": "unknown_template"}]
    monkeypatch.setattr(catalog, "of_client", lambda client: None)
    with pytest.raises(Conflict) as refused:
        freeze(publisher, client_row, 1)
    assert refused.value.code == "no_content_catalog"  # guard: not-a-secret: an error code


def test_freeze_has_no_route():
    from content.urls import urlpatterns

    assert [str(route.pattern).removeprefix("content/clients/<uuid:pk>/") for route in urlpatterns] == [
        "",
        "draft/",
        "assets/",
        "assets/<str:sha256>/",
        "versions/",
        "versions/<int:number>/",
        "changes/",
    ]
