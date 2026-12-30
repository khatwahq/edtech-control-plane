"""A client's editable content: the draft, its pictures and the frozen versions (docs/design/client-content.md §4).
Nothing here signs, sends or reaches a server.

**Who.** Reading needs ``content.view``. The draft and the pictures need ``content.edit``. A version is made only by
``freeze``, with ``content.publish``: no route calls it yet, the publishing PR will, after its own step-up.

**The rules** on what may be written are in ``content.checks`` and run for every save and every freeze, against the
catalog of the client's running release (``content.catalog.of_client``). Without a catalog the draft can be read and
every edit is refused (``no_content_catalog``).

**Audit.** Events name keys, slots and hashes, never the words, an address or a number.

**Locks** (DEVELOPMENT.md, "Lock order"): the actor (step 1), the client (step 2b), under which its draft, pictures and
versions are written (step 2j), the session (step 3), and the audit event last."""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from audit import services as audit
from fleet.models import Client
from rbac import services as rbac

from . import catalog as catalogs
from . import checks, documents, payload, pictures
from .exceptions import Conflict, ContentRefused, Forbidden, NotFound, StaleVersion, VersionRequired
from .models import EDIT, PUBLISH, VIEW, ContentAsset, ContentDraft, ContentVersion

MAX_NEW_PICTURES_A_DAY = 100  # per client: a picture is never deleted
MAX_AUDITED_NAMES = 100
_SHA256 = re.compile(r"[0-9a-f]{64}")


def enabled() -> bool:
    return settings.CLIENT_CONTENT_ENABLED


def _require(permissions, key: str) -> None:
    if key not in permissions:
        raise Forbidden("You do not have permission to do this.", "permission_denied")


# Checked by the view before it reads the request or looks anything up (403, audited); checked again under the locks.
@audit.refusals("content.draft_saved", target_type="client")
def may_edit(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor), EDIT)


@audit.refusals("content.picture_added", target_type="client")
def may_add_picture(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor), EDIT)


def _catalog(client: Client) -> catalogs.Catalog:
    found = catalogs.of_client(client)
    if found is None:
        raise Conflict("The release this client runs does not offer content to edit.", "no_content_catalog")
    return found


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion(current)


# --- reads ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Detail:
    client: Client
    draft: ContentDraft | None
    pictures: list[ContentAsset]  # without their bytes
    latest: ContentVersion | None
    catalog: catalogs.Catalog | None

    @property
    def document(self) -> dict:
        return self.draft.document if self.draft is not None else documents.empty()

    @property
    def version(self) -> int:
        return self.draft.version if self.draft is not None else 0  # 0: never edited


def client_of(actor, client_id) -> Client:
    _require(rbac.effective_permissions(actor), VIEW)
    # guard: unscoped-ok: the client the caller named; every content permission is scope all, checked above
    client = Client.objects.filter(pk=client_id).first()
    if client is None:
        raise NotFound("This client does not exist.", "not_found")
    return client


def _pictures(actor, key: str, client: Client):
    return ContentAsset.objects.for_user(actor, key).filter(client=client).defer("content")


def _detail(actor, key: str, client: Client) -> Detail:
    return Detail(
        client=client,
        draft=ContentDraft.objects.for_user(actor, key).select_related("updated_by").filter(client=client).first(),
        pictures=list(_pictures(actor, key, client)),
        latest=versions_of(actor, key, client).first(),
        catalog=catalogs.of_client(client),
    )


def detail(actor, client_id) -> Detail:
    return _detail(actor, VIEW, client_of(actor, client_id))


def versions_of(actor, key: str, client: Client):
    """Newest first, without their documents."""
    rows = ContentVersion.objects.for_user(actor, key).filter(client=client)
    return rows.select_related("created_by").defer("document").order_by("-number")


def versions(actor, client_id) -> list[ContentVersion]:
    return list(versions_of(actor, VIEW, client_of(actor, client_id)))


def version(actor, client_id, number: int) -> ContentVersion:
    rows = ContentVersion.objects.for_user(actor, VIEW).filter(client=client_of(actor, client_id), number=number)
    row = rows.select_related("created_by").first()
    if row is None:
        raise NotFound("This version does not exist.", "not_found")
    return row


def picture(actor, client_id, sha256: str) -> ContentAsset:
    """One picture with its bytes, only through the client it belongs to."""
    client = client_of(actor, client_id)
    if not _SHA256.fullmatch(sha256):
        raise NotFound("This picture does not exist.", "not_found")
    row = ContentAsset.objects.for_user(actor, VIEW).filter(client=client, sha256=sha256).first()
    if row is None:
        raise NotFound("This picture does not exist.", "not_found")
    return row


def changes(actor, client_id) -> tuple[int, int, dict[str, list[dict]]]:
    """The draft against the newest version: the draft's version, that version's number (0: none) and the changes."""
    found = detail(actor, client_id)
    published = version(actor, client_id, found.latest.number).document if found.latest is not None else {}
    number = found.latest.number if found.latest is not None else 0
    return found.version, number, documents.changes(published, found.document)


# --- writes ---------------------------------------------------------------------------------------------------------


@contextmanager
def _changing(actor, client_id, key: str):
    """One change of one client: yields the actor and the client under their locks."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, key)
        # guard: unscoped-ok: the client the caller named; every content permission is scope all, checked above
        client = Client.objects.select_for_update(no_key=True).filter(pk=client_id).first()
        if client is None:
            raise NotFound("This client does not exist.", "not_found")
        if client.status == Client.Status.ARCHIVED:
            raise Conflict("This client is archived.", "client_archived")
        yield actor, client


def _checked(document: dict, catalog: catalogs.Catalog, stored: list[ContentAsset]) -> dict:
    """The published form of a draft document that passes every rule, or ``ContentRefused``."""
    by_hash = {row.sha256: row for row in stored}
    found = checks.problems(document, catalog, by_hash)
    if found:
        raise ContentRefused(found)
    published = documents.published(document, by_hash)
    found = checks.size_problem(published)
    if found:
        raise ContentRefused(found)
    return published


@audit.refusals("content.draft_saved", target_type="client")
def save_draft(actor, client_id, *, patch: dict, version: int | None, request=None) -> Detail:
    """Applies ``patch`` to the draft (``documents.merged``). The whole document is checked, not the patch alone: a
    key the client's release no longer offers has to be taken away before anything else is saved."""
    with _changing(actor, client_id, EDIT) as (actor, client):
        before = _detail(actor, EDIT, client)
        _check_version(version, before.version)
        catalog = _catalog(client)
        document, wrong = documents.merged(before.document, patch)
        if wrong:
            raise ContentRefused(wrong[: checks.MAX_PROBLEMS])
        _checked(document, catalog, before.pictures)
        document = documents.without_built_in(document, catalog)
        changed = sorted(row["key"] for rows in documents.changes(before.document, document).values() for row in rows)
        rbac.require_session(actor, request)
        if not changed:
            return before
        if before.draft is None:
            draft = ContentDraft.objects.create(client=client, document=document, updated_by=actor)
        else:
            draft = before.draft
            draft.document, draft.version, draft.updated_by = document, before.version + 1, actor
            draft.save(update_fields=["document", "version", "updated_by", "updated_at"])
        audit.record(
            "content.draft_saved",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={
                "version": draft.version,
                "changed": changed[:MAX_AUDITED_NAMES],
                "changed_count": len(changed),
            },
        )
        return _detail(actor, EDIT, client)


@audit.refusals("content.picture_added", target_type="client")
def add_picture(actor, client_id, *, data: bytes, request=None) -> tuple[ContentAsset, bool]:
    """Keeps a picture, written again by the panel (``content.pictures``), and says whether it is new: the same
    picture twice is one row. It is used only once a draft names its hash in a slot."""
    with _changing(actor, client_id, EDIT) as (_, client):  # before any work on the file
        _catalog(client)
    made = pictures.clean(data)  # with no lock held
    digest = hashlib.sha256(made.content).hexdigest()
    with _changing(actor, client_id, EDIT) as (actor, client):
        rbac.require_session(actor, request)
        rows = ContentAsset.objects.for_user(actor, EDIT).filter(client=client)
        kept = rows.defer("content").filter(sha256=digest).first()
        if kept is not None:
            return kept, False
        if rows.filter(created_at__gt=timezone.now() - timedelta(days=1)).count() >= MAX_NEW_PICTURES_A_DAY:
            raise Conflict("Too many new pictures for this client today. Try again tomorrow.", "too_many_pictures")
        row = ContentAsset.objects.create(
            client=client,
            sha256=digest,
            file_type=made.file_type,
            content=made.content,
            size=len(made.content),
            width=made.width,
            height=made.height,
            uploaded_by=actor,
        )
        audit.record(
            "content.picture_added",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={
                "sha256": digest,
                "file_type": str(row.file_type),
                "size": row.size,
                "width": row.width,
                "height": row.height,
            },
        )
        return row, True


@audit.refusals("content.version_frozen", target_type="client")
def freeze(actor, client_id, *, version: int | None, request=None) -> ContentVersion:
    """Makes the draft (its ``version``) the client's next version, for good. **For the publishing service only**: it
    checks ``content.publish`` and the session, but asks for no step-up, which is its caller's to do.

    Everything is checked again: the client's release may have changed since the draft was saved. A draft equal to the
    newest version makes no new one (the same content, sent to a second server): that version is the answer."""
    with _changing(actor, client_id, PUBLISH) as (actor, client):
        draft = ContentDraft.objects.for_user(actor, PUBLISH).filter(client=client).first()
        _check_version(version, draft.version if draft is not None else 0)
        if draft is None:
            raise Conflict("This client has no content to publish.", "nothing_to_publish")
        catalog = _catalog(client)
        current = documents.without_built_in(draft.document, catalog)
        document = _checked(current, catalog, list(_pictures(actor, PUBLISH, client)))
        digest, lowest = payload.sha256_of(document), documents.min_platform(current, catalog)
        rbac.require_session(actor, request)
        rows = ContentVersion.objects.for_user(actor, PUBLISH).filter(client=client)
        newest = rows.order_by("-number").first()
        # guard: not-a-secret: the public hash of a document, compared to see whether it changed
        if newest is not None and (newest.sha256, newest.min_platform) == (digest, lowest):
            return newest
        row = ContentVersion.objects.create(
            client=client,
            number=(rows.aggregate(last=Max("number"))["last"] or 0) + 1,
            document=document,
            sha256=digest,
            min_platform=lowest,
            draft_version=draft.version,
            created_by=actor,
        )
        audit.record(
            "content.version_frozen",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={
                "number": row.number,
                "draft_version": row.draft_version,
                "sha256": digest,
                "min_platform": lowest,
            },
        )
        return row
