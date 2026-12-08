"""The GHCR mirror's rules (decision 34; SECURITY_AND_PERMISSIONS.md §4.3 "Mirror rules"; WORKFLOWS.md §1 step 8):
copies a release's images from the platform's GHCR namespace into the panel's Zot, by digest. Nothing here touches a
client server. The network and skopeo are ``releases.mirror``; this module decides.

The ``Release`` row can be written by ``web``, so the mirror trusts only its **tag**:

1. It re-fetches the release and its ``release.json`` from GitHub itself (``mirror.fetch_release_json``). If the
   release was mirrored before and the file's sha256 differs from the one recorded then → refused, critical alert.
2. Every ``ref`` must be ``ghcr.io/<platform owner>/<repo>@sha256:<64 hex>`` with the entry's ``digest`` equal to it;
   ``<platform owner>`` is the owner of ``RELEASES_GITHUB_REPO`` (worker env, never the database); ``<repo>`` is
   ``edtech-backend`` for the backend and ``edtech-frontend-<slug>`` / ``edtech-dashboard-<slug>`` for the client
   ``<slug>`` under which the entry is listed. Anything else → the whole run is refused, critical alert. A client of
   ``release.json`` that is not one of the panel's clients (not archived, not a reserved name) is not mirrored: no
   image of it is copied (counted as ``skipped_clients``).
3. Each image goes to ``edtech/<repo>:<tag>`` in Zot. A tag that already exists there with the same digest is left as
   it is; with another digest → refused (immutable tags), critical alert: the mirror never overwrites a tag (and the
   ``mirror`` account has no ``update`` right, so Zot refuses it too: check V3). After a copy the digest is read back
   from Zot; a difference → refused, critical alert.

Only then are the digests recorded (``ReleaseImage``) and the release marked ``mirrored``, with the audit event
``release.mirrored``; a refusal or a failure is ``release.mirror_refused`` (a fixed ``refusal`` code; ``integrity``
says whether a mirror rule refused it). Details are flat: the tag, repositories and digests; never a credential.
A failure (network, configuration) opens a warning alert; a refusal by a rule opens a critical one.

Who: a holder of ``releases.manage`` asks for a run (``request_mirror``: the API, audited
``release.mirror_requested``), which the ``worker`` runs (``releases.tasks.mirror_release``, the release id only); or
the host commands
``mirror_release <tag>`` and ``mirror_needed`` (every tag a client is pinned to or a server runs: deploy/RESTORE.md),
run in the ``worker`` container. Nothing mirrors automatically on poll (design/registry.md §6 does not ask for it).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from audit import services as audit
from fleet.models import RESERVED_SLUGS, Client, Server
from notifications import services as alerts
from notifications.models import Severity, Subject
from rbac import services as rbac

from . import mirror
from .exceptions import Conflict, Forbidden, NotFound
from .models import MirrorState, Release, ReleaseImage

logger = logging.getLogger(__name__)
HOST, SYSTEM = audit.HOST, audit.SYSTEM
REFUSED_ALERT, FAILED_ALERT = "release.mirror_refused", "release.mirror_failed"
_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_HEX64 = re.compile(r"sha256:[0-9a-f]{64}")
# what an audit detail may repeat of a refused value: the panel's own repository paths and digests only
_SAFE_REPOSITORY = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*(/[a-z0-9]+(-[a-z0-9]+)*){0,2}")


class Refused(Exception):
    """A mirror rule refused the run (critical alert), or the release cannot be mirrored (``integrity`` False)."""

    def __init__(self, code: str, *, integrity: bool = True, repository: str = "", digest: str = ""):
        super().__init__(code)
        self.code, self.integrity = code, integrity
        self.repository = repository if _SAFE_REPOSITORY.fullmatch(repository or "") else ""
        self.digest = digest if _HEX64.fullmatch(digest or "") else ""


@dataclass(frozen=True)
class Image:
    app: str  # backend, frontend or dashboard
    slug: str | None  # the client, None for the backend
    source: str  # ghcr.io/<owner>/<repo>@sha256:...
    digest: str
    repository: str  # edtech/<repo>, in Zot


@dataclass
class Outcome:
    tag: str
    images: list[Image] = field(default_factory=list)
    copied: int = 0
    present: int = 0
    skipped_clients: int = 0

    def as_details(self, release: Release) -> dict:
        return {
            "release_id": str(release.pk),
            "tag": self.tag,
            "repositories": [image.repository for image in self.images],
            "digests": [image.digest for image in self.images],
            "copied": self.copied,
            "present": self.present,
            "skipped_clients": self.skipped_clients,
        }


# --- the rules on release.json --------------------------------------------------------------------------------------


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _image(entry, app: str, slug: str | None, owner: str) -> Image:
    """One image entry of release.json, checked against rule 2."""
    repo = "edtech-backend" if slug is None else f"edtech-{app}-{slug}"
    if not isinstance(entry, dict):
        raise Refused("invalid_release_json")
    ref, digest = entry.get("ref"), entry.get("digest")
    if not isinstance(ref, str) or not isinstance(digest, str):
        raise Refused("invalid_release_json")
    expected = re.compile(rf"ghcr\.io/{re.escape(owner)}/{re.escape(repo)}@(sha256:[0-9a-f]{{64}})")
    match = expected.fullmatch(ref)
    if match is None:
        raise Refused("foreign_ref", repository=f"edtech/{repo}")
    if match.group(1) not in (digest,):
        raise Refused("digest_disagrees", repository=f"edtech/{repo}", digest=match.group(1))
    if entry.get("app") not in (None, app):
        raise Refused("invalid_release_json", repository=f"edtech/{repo}")
    return Image(app, slug, ref, match.group(1), f"edtech/{repo}")


def plan(body: bytes, tag: str, owner: str, clients: set[str]) -> tuple[list[Image], int]:
    """The images to mirror from ``release.json`` (rule 2), backend first, then each of the panel's clients in order;
    and how many listed clients are not the panel's. Raises :class:`Refused`."""
    try:
        data = json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError):
        raise Refused("invalid_release_json") from None
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise Refused("invalid_release_json")
    if data.get("version") != tag or data.get("stable") is not True:
        raise Refused("not_this_release")
    images = data.get("images")
    if not isinstance(images, dict) or not isinstance(images.get("clients", {}), dict):
        raise Refused("invalid_release_json")
    planned = [_image(images.get("backend"), "backend", None, owner)]
    listed = images.get("clients", {})
    skipped = 0
    for slug in sorted(listed, key=str):
        if not isinstance(slug, str) or not _SLUG.fullmatch(slug) or len(slug) > 50:
            raise Refused("foreign_ref")  # no repository can be named after it
        if slug not in clients:
            skipped += 1  # not one of the panel's clients: nothing of it is copied
            continue
        entry = listed[slug]
        if not isinstance(entry, dict):
            raise Refused("invalid_release_json")
        for app in ("frontend", "dashboard"):
            planned.append(_image(entry.get(app), app, slug, owner))
    return planned, skipped


def _clients() -> dict[str, Client]:
    # guard: unscoped-ok: the mirror job (a system action) copies the images of every client that is not archived
    rows = Client.objects.exclude(status=Client.Status.ARCHIVED)
    return {c.slug: c for c in rows if c.slug not in RESERVED_SLUGS and _SLUG.fullmatch(c.slug or "")}


# --- one run ----------------------------------------------------------------------------------------------------------


def _copy_all(images: list[Image], tag: str, outcome: Outcome) -> None:
    """Rule 3 for each image, in order; stops at the first refusal."""
    with mirror.session() as skopeo:
        for image in images:
            existing = skopeo.digest_of(image.repository, tag)
            if existing is not None:
                if existing not in (image.digest,):
                    raise Refused("tag_exists", repository=image.repository, digest=existing)
                outcome.present += 1
                continue
            try:
                written = skopeo.copy(image.source, image.repository, tag)
            except mirror.MirrorError as exc:
                # Zot refuses a push the mirror may not make (an overwrite: V3); a concurrent run may have copied it
                written = skopeo.digest_of(image.repository, tag)
                if written is None:
                    raise exc from None
            read_back = skopeo.digest_of(image.repository, tag)
            if written not in (image.digest,) or read_back not in (image.digest,):
                raise Refused("digest_mismatch", repository=image.repository, digest=read_back or written or "")
            outcome.copied += 1


def _alert(release: Release, kind: str, severity: str, text: str) -> None:
    alerts.open_alert(kind, severity, subject_type=Subject.PANEL, text=text, dedupe=f"{kind}:{release.pk}"[:200])


def _finish_refused(release: Release, actor, exc: Exception) -> None:
    integrity = isinstance(exc, Refused) and exc.integrity
    code = exc.code if isinstance(exc, (Refused, mirror.MirrorError)) else "error"
    details = {"release_id": str(release.pk), "tag": release.tag, "integrity": integrity}
    if isinstance(exc, Refused):
        details.update(repository=exc.repository, digest=exc.digest)
    with transaction.atomic():
        # guard: unscoped-ok: the mirror job's own write on the release it ran for (a system action)
        Release.objects.filter(pk=release.pk).update(
            mirror_state=MirrorState.REFUSED if isinstance(exc, Refused) else MirrorState.FAILED,
            updated_at=timezone.now(),
        )
        if integrity:
            where = f" ({exc.repository})" if exc.repository else ""
            _alert(
                release,
                REFUSED_ALERT,
                Severity.CRITICAL,
                f"The mirror of release {release.tag} was refused: {code}{where}. Nothing was overwritten; check the "
                "release on GitHub and the registry before deploying it.",
            )
        elif not isinstance(exc, Refused):
            _alert(
                release,
                FAILED_ALERT,
                Severity.WARNING,
                f"The mirror of release {release.tag} failed: {code}. Run it again once the cause is fixed.",
            )
        audit.record(
            "release.mirror_refused",
            actor=actor,
            target_type="release",
            target_id=release.pk,
            outcome=audit.REFUSED,
            details={**details, "refusal": code},
        )
    logger.warning("release mirror refused: %s (integrity %s)", code, integrity)  # fixed codes only


def _finish_mirrored(release: Release, actor, outcome: Outcome, clients: dict[str, Client], sha256: str) -> None:
    now = timezone.now()
    with transaction.atomic():
        # guard: unscoped-ok: the mirror job locks the release it ran for (a system action)
        row = Release.objects.select_for_update(no_key=True).get(pk=release.pk)
        if row.release_json_sha256 and row.release_json_sha256 not in (sha256,):
            raise Refused("release_json_changed")  # a concurrent run recorded another file meanwhile
        for image in outcome.images:
            # guard: unscoped-ok: the mirror job records what it copied (a system action)
            ReleaseImage.objects.update_or_create(
                release=row,
                repository=image.repository,
                defaults={
                    "app": image.app,
                    "client": clients[image.slug] if image.slug else None,
                    "digest": image.digest,
                    "mirrored_at": now,
                },
            )
        row.release_json_sha256 = sha256
        row.mirror_state = MirrorState.MIRRORED
        row.mirrored_at = now
        row.save(update_fields=["release_json_sha256", "mirror_state", "mirrored_at", "updated_at"])
        alerts.resolve_alert(f"{FAILED_ALERT}:{row.pk}")
        audit.record(
            "release.mirrored",
            actor=actor,
            target_type="release",
            target_id=row.pk,
            details=outcome.as_details(row),
        )


def run(release_id, actor=SYSTEM) -> Outcome:
    """Mirrors one release (see the module's text). ``actor``: ``"system"`` (the task) or ``"host"`` (a command).
    Returns the outcome; raises :class:`Refused` or ``mirror.MirrorError`` after recording them."""
    # guard: unscoped-ok: the mirror job reads the release it was asked for, by id (a system action)
    release = Release.objects.filter(pk=release_id).first()
    if release is None:
        raise NotFound("This release no longer exists.", "not_found")
    try:
        if release.withdrawn:
            raise Refused("withdrawn", integrity=False)
        if release.integrity_alert:
            raise Refused("tag_moved", integrity=False)  # the tag's commit changed on GitHub: a human looks first
        owner = mirror.ghcr_owner()
        if not mirror.configured():
            raise mirror.MirrorError("not_configured")
        body = mirror.fetch_release_json(release.tag)
        sha256 = hashlib.sha256(body).hexdigest()
        if release.release_json_sha256 and release.release_json_sha256 not in (sha256,):
            raise Refused("release_json_changed")
        clients = _clients()
        images, skipped = plan(body, release.tag, owner, set(clients))
        outcome = Outcome(release.tag, images, skipped_clients=skipped)
        _copy_all(images, release.tag, outcome)
        _finish_mirrored(release, actor, outcome, clients, sha256)
    except (Refused, mirror.MirrorError) as exc:
        _finish_refused(release, actor, exc)
        raise
    logger.info("release mirrored: %d image(s), %d copied", len(outcome.images), outcome.copied)
    return outcome


# --- asking for a run (the API) ---------------------------------------------------------------------------------------


@audit.refusals("release.mirror_requested", target_type="release", target_arg="release")
def request_mirror(actor, release: Release, *, request=None) -> Release:
    """A holder of ``releases.manage`` asks for a mirror run; the worker runs it after the commit."""
    from . import tasks  # here: tasks imports this module

    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if "releases.manage" not in permissions:
            raise Forbidden("You need the releases.manage permission.", "permission_denied")
        # guard: unscoped-ok: the release the view found through for_user, re-read in the transaction
        release = Release.objects.filter(pk=release.pk).first()
        if release is None:
            raise NotFound("This release no longer exists.", "not_found")
        if release.withdrawn:
            raise Conflict("A withdrawn release is not mirrored.", "withdrawn")
        rbac.require_session(actor, request)
        audit.record(
            "release.mirror_requested",
            actor=actor,
            target_type="release",
            target_id=release.pk,
            request=request,
            details={"release_id": str(release.pk), "tag": release.tag},
        )
        release_id = str(release.pk)
        transaction.on_commit(lambda: tasks.mirror_release.delay(release_id))
    return release


# --- what must be in the registry (after a loss: deploy/RESTORE.md) --------------------------------------------------


def needed() -> list[Release]:
    """Every release a client that is not archived is pinned to, or a server in service of such a client runs, in
    ascending tag order: what a rebuilt registry must hold again."""
    clients = _clients()
    # guard: unscoped-ok: a system action over every client's pin
    pinned = Client.objects.filter(slug__in=list(clients), pinned_release__isnull=False).values_list(
        "pinned_release_id", flat=True
    )
    # guard: unscoped-ok: a system action over what every server in service runs
    running = Server.objects.filter(
        Q(archived_at__isnull=True) & ~Q(status=Server.Status.DECOMMISSIONED),
        client__slug__in=list(clients),
        installed_release__isnull=False,
    ).values_list("installed_release_id", flat=True)
    # guard: unscoped-ok: the releases named by the two lists above
    return sorted(Release.objects.filter(pk__in={*pinned, *running}), key=lambda release: release.tag)
