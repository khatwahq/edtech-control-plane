"""The GHCR mirror's rules (decision 34; SECURITY_AND_PERMISSIONS.md §4.3 "Mirror rules"; WORKFLOWS.md §1 step 8):
copies a release's images from the platform's GHCR namespace into the panel's Zot, by digest. Nothing here touches a
client server. The network and skopeo are ``releases.mirror``; this module decides.

The ``Release`` row can be written by ``web``, so the mirror trusts only its **tag**:

1. It re-fetches the release, its ``release.json`` and its ``release.json.sig`` (P10) from GitHub itself, from one
   asset listing (``mirror.fetch_release_pair``), and stores the pair byte for byte (``Release.release_json``,
   ``release_json_sig``, ``release_json_sha256``): remote.services sends it to deploy.sh on stdin.

   - **The signature.** With the release key pinned (``RELEASE_SIGNERS``, releases.release_signature) a signature
     must verify before anything is stored (``verified``). One that does not is the platform's upload race
     (build-client uploads release.json, then the .sig): fetched once more after a pause, then the run fails as
     ``release_signature_mismatch`` (a warning). Failing on :data:`SIGNATURE_FAILURES_CRITICAL` consecutive runs is no
     longer a race: the critical integrity alert ``release_signature_persistently_invalid`` (``signature_failures`` on
     the row; only a run whose pair verified resets it). With the key pinned, a .sig gone from a release that had one
     fails the same way. Without the key the pair is stored as fetched (``signature_unverified``); a
     release with no .sig is stored ``unsigned``.
   - **A re-published release.json** (the sha256 differs from the stored one) is accepted only when the key is pinned,
     the new pair verifies, and :func:`client_change` finds the platform's one-client change (one slug added or
     replaced, everything else equal as parsed JSON). An ADDED client, or a replaced one the panel never mirrored for
     this release, is stored at once: audited ``releases.release_json_changed`` (a replaced one also opens the warning
     ``release.client_rebuilt``). A REPLACED client the panel did mirror is a **rebuild** (GAP 8b, below). Anything
     else → refused, critical alert (``release_json_changed``), as before.
   - **The same release.json with a new signature** (or one where there was none) is accepted only if it verifies,
     audited ``releases.release_json_resigned``; without the key it is refused (``release_signature_changed``,
     critical). A signature that went away never removes the stored one.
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

**A rebuild** (GAP 8b; agreed with the platform, INBOX_CP "CP → Platform 01:05"): the version tag stays immutable. The
rebuilt client's images as the panel recorded them (the release's stored pair, equal to its ``ReleaseImage`` rows, else
``rebuild_base_unrecorded``) must sit under their tag in Zot (the version tag, or an accepted rebuild's): only checked,
never copied (absent: ``rebuild_base_missing``; another digest: ``tag_exists``; all critical). The new images are copied
under the derived tag ``<version>-r<N>`` (N = 1, 2, ... per release and client, past any ``-r<N>`` Zot already holds
with other images: a run that died before recording its row leaves such an orphan tag, never overwritten; one holding
these very images is reused), after every other image. The release
keeps its pair and its ``ReleaseImage`` rows (every deploy keeps sending the old pair, so servers keep the old digests);
the new verified pair is kept on a pending ``ReleaseRebuild`` row, audited ``releases.client_rebuild_mirrored``, with a
warning to the Owners (``release.client_rebuild_pending``) until one of them accepts it (releases.rebuilds). A later run
of the same file records nothing new; a run that finds another file supersedes every pending rebuild but the new one
(``releases.client_rebuild_superseded``). Once a rebuild is accepted, that client's images are expected under its
derived tag. A second change on top of a pending rebuild (one more client changed against the pending rebuild's file)
is refused as ``rebuild_pending_blocks``: a warning, not an integrity refusal. The release stays ``mirrored`` (its
stored pair and images are untouched, every client's deploys of them go on) and the newer file is not mirrored until
an Owner accepts the pending rebuild (or the platform supersedes it); the next run after that mirrors it as usual.
Only then are the pair, its sha256 and the digests recorded (``ReleaseImage``), in one transaction, and the release
marked ``mirrored``, with the audit event
``release.mirrored``; a refusal or a failure is ``release.mirror_refused`` (a fixed ``refusal`` code; ``integrity``
says whether a mirror rule refused it). Details are flat: the tag, repositories and digests; never a credential.
A failure (network, configuration) opens a warning alert; a refusal by a rule opens a critical one, one per cause.

**One run at a time.** A run marks the release as under way (``mirror_run_id``, ``mirror_started_at``) and only the run
that holds the mark records a state, so a failing run never moves ``mirrored`` back to ``failed``; a second run (or an
API request) is refused while it is held (``mirror_running``). The task's soft time limit is a failure
(``time_limit``); a run its hard limit kills is failed by the sweep (``no_result``), which also removes the auth file
directory it left behind.

Who: the poll queues a run of each new stable release, and of the newest verified one when clients of the panel
appeared that it lacks (releases.auto_mirror, owner request R2); a holder of ``releases.manage`` asks for a run
("Mirror now": ``request_mirror``, the API, audited ``release.mirror_requested``). The ``worker`` runs both
(``releases.tasks.mirror_release``, the release id only). **A task run with the release key pinned mirrors only a
verified pair**: an unsigned release, or one whose signature does not verify, is refused before any copy
(``signature_not_verified``, a warning alert linked to the release; or ``release_signature_mismatch`` as above). The
host commands ``mirror_release <tag>`` and ``mirror_needed`` (every tag a client is pinned to or a server runs:
deploy/RESTORE.md), run in the ``worker`` container, keep the rules above only (an Owner on the host decides).

A run records its progress on the release (``mirror_images_done`` of ``mirror_images_total``) and, when it ends badly,
its fixed code (``mirror_error``); the Releases page polls them while a run is queued or under way.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import timedelta

from celery.exceptions import SoftTimeLimitExceeded
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from audit import services as audit
from fleet.models import RESERVED_SLUGS, Client, Server
from notifications import services as alerts
from notifications.models import OWNERS, Severity, Subject
from rbac import services as rbac

from . import mirror, release_signature
from .exceptions import Conflict, Forbidden, NotFound
from .models import (
    MirrorState,
    Release,
    ReleaseImage,
    ReleaseRebuild,
    SignatureState,
    accepted_rebuild_tags,
    rebuild_tag,
)

logger = logging.getLogger(__name__)
HOST, SYSTEM = audit.HOST, audit.SYSTEM
REFUSED_ALERT, FAILED_ALERT = "release.mirror_refused", "release.mirror_failed"
SIGNATURE_MISMATCH = "release_signature_mismatch"
PERSISTENTLY_INVALID = "release_signature_persistently_invalid"
# a warning: a re-published release.json replaced the images of a client the panel never mirrored for this release
REBUILT_ALERT = "release.client_rebuilt"
# GAP 8b: a verified rebuild of a client the panel mirrored, kept under ``<version>-r<N>``: a warning to the Owners
# until one of them accepts it (releases.rebuilds)
REBUILD_ALERT = "release.client_rebuild_pending"
# a task run (automatic, or "Mirror now") with the release key pinned found no verified pair: nothing is copied
NOT_VERIFIED = "signature_not_verified"
BASE_MISSING = "rebuild_base_missing"  # a rebuilt client's recorded image is not under its tag in Zot (critical)
BASE_UNRECORDED = "rebuild_base_unrecorded"  # the panel's record of that client's images is not the stored pair's
# one more client changed on top of a pending rebuild: a warning; the release stays mirrored, the newer file waits
PENDING_BLOCKS = "rebuild_pending_blocks"
# how many derived tags past the rows' highest N a run looks at for a free one (orphans of runs that died)
ORPHAN_PROBES = 20
# The platform's build-client uploads release.json, then release.json.sig (``gh release upload --clobber``): for a
# moment a new file can sit beside the old signature. A pair that does not verify is fetched once more after this
# pause, then the run fails as ``release_signature_mismatch`` (a warning, never the integrity alert).
SIGNATURE_RETRY_SECONDS = 10
# The race resolves within a run or the next; a release whose pair fails to verify on this many consecutive runs is
# treated as tampering: the critical integrity alert (``release_signature_persistently_invalid``), opened once, then
# seen again on each further failing run. A run that stores the pair resets the count.
SIGNATURE_FAILURES_CRITICAL = 3
_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_HEX64 = re.compile(r"sha256:[0-9a-f]{64}")
_DEPLOYABLE = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")  # what deploy.sh takes (remote.actions)
# what an audit detail may repeat of a refused value: the panel's own repository paths and digests only
_SAFE_REPOSITORY = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*(/[a-z0-9]+(-[a-z0-9]+)*){0,2}")
# The task's limits (releases.tasks.mirror_release): the soft one is recorded as a failure (``time_limit``) and the run
# ends through its ``finally``; the hard one SIGKILLs it, and the sweep fails a run still marked past STALE_AFTER.
HARD_LIMIT = timedelta(minutes=30)
SOFT_LIMIT = HARD_LIMIT - timedelta(minutes=3)
STALE_AFTER = HARD_LIMIT + timedelta(minutes=2)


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
    tag: str = ""  # its tag in Zot: the release's, or an accepted rebuild's ``<version>-r<N>`` (set by ``run``)
    # ``base``: a rebuilt client's image as the panel recorded it, only checked where it is (never copied: a rebuild
    # never creates or changes the version tag); ``rebuild``: its new image, copied under the derived tag; neither is
    # recorded as a ``ReleaseImage`` by the run (an Owner's acceptance does that)
    role: str = ""


@dataclass
class Outcome:
    tag: str
    images: list[Image] = field(default_factory=list)
    copied: int = 0
    present: int = 0
    skipped_clients: int = 0
    verification: str = ""  # the stored pair's SignatureState
    changed: Change | None = None  # a re-published release.json accepted by this run (the platform's build-client)

    def as_details(self, release: Release) -> dict:
        return {
            "release_id": str(release.pk),
            "tag": self.tag,
            "repositories": [image.repository for image in self.images],
            "digests": [image.digest for image in self.images],
            "copied": self.copied,
            "present": self.present,
            "skipped_clients": self.skipped_clients,
            "verification": self.verification,
        }


@dataclass(frozen=True)
class Change:
    """The one client a re-published release.json changed: ``added`` or ``replaced``, with that client's image digests
    before (empty when added) and after, in the order frontend, dashboard."""

    slug: str
    kind: str
    old_digests: tuple[str, ...]
    new_digests: tuple[str, ...]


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


def _parse(body: bytes) -> dict:
    try:
        data = json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError):
        raise Refused("invalid_release_json") from None
    if not isinstance(data, dict):
        raise Refused("invalid_release_json")
    return data


def _client_digests(entry) -> tuple[str, ...]:
    if not isinstance(entry, dict):
        return ()
    found = []
    for app in ("frontend", "dashboard"):
        digest = entry.get(app, {}).get("digest") if isinstance(entry.get(app), dict) else None
        if isinstance(digest, str) and _HEX64.fullmatch(digest):
            found.append(digest)
    return tuple(found)


def client_change(old_body: bytes, new_body: bytes) -> Change:
    """The rule for a re-published ``release.json`` (agreed with the platform, INBOX_CP "Platform → CP 21:40"): the
    platform's build-client changes ONE client per run and re-serialises the file, so the two are compared as parsed
    JSON, never as bytes. Accepted only when every top-level field but ``images`` and ``skipped_clients`` is equal,
    ``images`` differs only under ``clients``, exactly one slug there was added or replaced and every other slug is
    deep-equal, and ``skipped_clients`` only lost that slug's entries. Anything else is :class:`Refused`
    (``release_json_changed``, critical). The signature is checked by the caller first."""
    old, new = _parse(old_body), _parse(new_body)
    refused = Refused("release_json_changed")
    if {k: v for k, v in old.items() if k not in ("images", "skipped_clients")} != {
        k: v for k, v in new.items() if k not in ("images", "skipped_clients")
    }:
        raise refused
    old_images, new_images = old.get("images"), new.get("images")
    if not isinstance(old_images, dict) or not isinstance(new_images, dict):
        raise refused
    if {k: v for k, v in old_images.items() if k != "clients"} != {
        k: v for k, v in new_images.items() if k != "clients"
    }:
        raise refused
    old_clients, new_clients = old_images.get("clients", {}), new_images.get("clients", {})
    if not isinstance(old_clients, dict) or not isinstance(new_clients, dict):
        raise refused
    if set(old_clients) - set(new_clients):
        raise refused  # a client was removed: build-client never does that
    differing = [slug for slug in new_clients if slug not in old_clients or old_clients[slug] != new_clients[slug]]
    if len(differing) != 1:
        raise refused
    (slug,) = differing
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug) or len(slug) > 50:
        raise refused
    old_skipped, new_skipped = old.get("skipped_clients", []), new.get("skipped_clients", [])
    if not isinstance(old_skipped, list) or not isinstance(new_skipped, list):
        raise refused
    if new_skipped != [s for s in old_skipped if not (isinstance(s, dict) and s.get("client") == slug)]:
        raise refused
    kind = "replaced" if slug in old_clients else "added"
    return Change(slug, kind, _client_digests(old_clients.get(slug)), _client_digests(new_clients[slug]))


def _clients() -> dict[str, Client]:
    # guard: unscoped-ok: the mirror job (a system action) copies the images of every client that is not archived
    rows = Client.objects.exclude(status=Client.Status.ARCHIVED)
    return {c.slug: c for c in rows if c.slug not in RESERVED_SLUGS and _SLUG.fullmatch(c.slug or "")}


def client_slugs() -> set[str]:
    """The slugs of the panel's clients whose images a run copies (releases.auto_mirror)."""
    return set(_clients())


# --- one run ----------------------------------------------------------------------------------------------------------


def _copy_all(images: list[Image], outcome: Outcome, progress=None) -> None:
    """Rule 3 for each image, in order, each under its own tag; stops at the first refusal (every refusal here is
    critical). A ``base`` image (a rebuilt client's, as the panel recorded it) is only checked: missing from Zot is
    ``rebuild_base_missing``, never copied. ``progress(done)`` is called before each image and after the last."""
    with mirror.session() as skopeo:
        for done, image in enumerate(images):
            if progress is not None:
                progress(done)
            existing = skopeo.digest_of(image.repository, image.tag)
            if existing is not None:
                if existing not in (image.digest,):
                    raise Refused("tag_exists", repository=image.repository, digest=existing)
                outcome.present += 1
                continue
            if image.role in ("base",):
                raise Refused(BASE_MISSING, repository=image.repository, digest=image.digest)
            try:
                written = skopeo.copy(image.source, image.repository, image.tag)
            except mirror.MirrorError as exc:
                # Zot refuses a push the mirror may not make (an overwrite: V3); a concurrent run may have copied it
                written = skopeo.digest_of(image.repository, image.tag)
                if written is None:
                    raise exc from None
            read_back = skopeo.digest_of(image.repository, image.tag)
            if written not in (image.digest,) or read_back not in (image.digest,):
                raise Refused("digest_mismatch", repository=image.repository, digest=read_back or written or "")
            outcome.copied += 1
        if progress is not None:
            progress(len(images))


def _progress(release: Release, done: int, total: int) -> None:
    """The run's progress on its release, for the Releases page: two counters only, written on the row the run claimed
    (no lock: the run's own results are recorded under the lock by ``_finish_*``; a counter a superseded run writes
    late is only a number, reset by the next run)."""
    release.mirror_images_done, release.mirror_images_total = min(done, total), total
    release.save(update_fields=["mirror_images_done", "mirror_images_total"])


def _alert(release: Release, kind: str, severity: str, text: str, cause: str = "") -> None:
    """``cause``: a refusal's code, so each cause has its own alert (a later ``release_json_changed`` is never only
    another sighting of an open ``tag_exists``); a failure has one alert per release, which a success resolves."""
    dedupe = f"{kind}:{release.pk}:{cause}" if cause else f"{kind}:{release.pk}"
    alerts.open_alert(
        kind, severity, subject_type=Subject.PANEL, text=text, dedupe=dedupe[:200], link=f"/releases/{release.pk}"
    )


def _claim(release_id) -> tuple[Release, uuid.UUID | None]:
    """Marks the release's run as under way (its id and start, under the row lock) and returns both. A run still
    under way refuses this one (``mirror_running``): two runs never write the release's state over each other. A
    marker older than :data:`STALE_AFTER` is a run the hard time limit killed: this run takes its place. The id is None
    when another run is under way."""
    with transaction.atomic():
        # guard: unscoped-ok: the mirror job locks the release it was asked for, by id (a system action)
        row = Release.objects.select_for_update(no_key=True).filter(pk=release_id).first()
        if row is None:
            raise NotFound("This release no longer exists.", "not_found")
        now = timezone.now()
        if row.mirror_run_id is not None and row.mirror_started_at > now - STALE_AFTER:
            if row.mirror_queued_at is not None:  # this request is answered (refused): it no longer waits
                row.mirror_queued_at = None
                row.save(update_fields=["mirror_queued_at", "updated_at"])
            return row, None
        row.mirror_run_id, row.mirror_started_at = uuid.uuid4(), now
        # the queued request is now this run; its progress and error start again
        row.mirror_queued_at, row.mirror_images_done, row.mirror_images_total, row.mirror_error = None, 0, 0, ""
        row.save(
            update_fields=[
                "mirror_run_id",
                "mirror_started_at",
                "mirror_queued_at",
                "mirror_images_done",
                "mirror_images_total",
                "mirror_error",
                "updated_at",
            ]
        )
    return row, row.mirror_run_id


def _holds(row: Release, run_id) -> bool:
    return run_id is not None and row.mirror_run_id is not None and str(row.mirror_run_id) in (str(run_id),)


def _finish_refused(release: Release, actor, exc: Exception, run_id=None, *, lost_queue: bool = False) -> None:
    """Records a refusal or a failure. Only the run that still holds the release's marker writes its state (and the
    warning of a failure): a run the sweep already failed, or one refused because another was under way, never moves
    a later result (``mirrored`` included) back. A refusal by a mirror rule opens its critical alert whatever run
    found it. A release already ``mirrored`` stays ``mirrored`` after anything but an integrity refusal (a failed
    re-run for new clients, a time limit, a signature race): its images are still in the registry, so its deploys go
    on; only ``mirror_error`` and the alert say what went wrong. ``lost_queue`` (the sweep): a request that was queued
    and never started is recorded as this release's result although no run holds the marker."""
    integrity = isinstance(exc, Refused) and exc.integrity
    code = exc.code if isinstance(exc, (Refused, mirror.MirrorError)) else "error"
    blocked = code in (PENDING_BLOCKS,)  # a warning: the release keeps its state (mirrored) and its pair
    unverified = code in (NOT_VERIFIED,)  # a warning: no verified pair, nothing copied
    details = {"release_id": str(release.pk), "tag": release.tag, "integrity": integrity}
    if isinstance(exc, Refused):
        details.update(repository=exc.repository, digest=exc.digest)
    # audit.batch: a run can open two alerts (a failure's warning and the persistent-signature critical one), each
    # recording its own event; the batch appends every event at the end, so the head lock stays the last lock
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: the mirror job locks the release it ran for (a system action)
        row = Release.objects.select_for_update(no_key=True).get(pk=release.pk)
        current = _holds(row, run_id) or lost_queue
        fields = []
        if current:
            if not blocked:
                if integrity or row.mirror_state not in (MirrorState.MIRRORED,):
                    row.mirror_state = MirrorState.REFUSED if isinstance(exc, Refused) else MirrorState.FAILED
                    fields.append("mirror_state")
                row.mirror_error = code[:40]
                fields.append("mirror_error")
            row.mirror_run_id = row.mirror_started_at = row.mirror_queued_at = None
            fields += ["mirror_run_id", "mirror_started_at", "mirror_queued_at"]
        if code in (SIGNATURE_MISMATCH,):
            row.signature_failures += 1
            fields.append("signature_failures")
        if fields:
            row.save(update_fields=[*fields, "updated_at"])
        if code in (SIGNATURE_MISMATCH,) and row.signature_failures >= SIGNATURE_FAILURES_CRITICAL:
            _alert(
                release,
                REFUSED_ALERT,
                Severity.CRITICAL,
                f"The signature of release {release.tag} has failed to verify with the pinned release key on "
                f"{row.signature_failures} mirror runs in a row. This is no longer an upload in progress: treat the "
                "release on GitHub as tampered with, and do not deploy it until the developer has checked it.",
                cause=PERSISTENTLY_INVALID,
            )
        if integrity:
            where = f" ({exc.repository})" if exc.repository else ""
            _alert(
                release,
                REFUSED_ALERT,
                Severity.CRITICAL,
                f"The mirror of release {release.tag} was refused: {code}{where}. Nothing was overwritten; check the "
                "release on GitHub and the registry before deploying it.",
                cause=code,
            )
        elif blocked:
            _alert(
                release,
                REFUSED_ALERT,
                Severity.WARNING,
                f"Release {release.tag} was re-published again with one more client changed while a client's "
                "rebuild is pending. The panel does not mirror that newer file until an Owner accepts the pending "
                "rebuild on the release's page (or the platform supersedes it). The release stays mirrored and its "
                "deploys go on with the images already mirrored.",
                cause=code,
            )
        elif unverified:
            _alert(
                release,
                REFUSED_ALERT,
                Severity.WARNING,
                f"{release.tag} was not mirrored: signature not verified. Its release.json is not signed with the "
                "panel's release key (RELEASE_SIGNERS), so nothing was copied and its servers cannot be updated to it. "
                "Tell the developer; once the release is signed, use Mirror now on the Releases page.",
                cause=code,
            )
        elif current and not isinstance(exc, Refused) and code in (SIGNATURE_MISMATCH,):
            _alert(
                release,
                FAILED_ALERT,
                Severity.WARNING,
                f"{release.tag} was not mirrored: signature not verified ({code}). Its release.json.sig does not "
                "match the panel's release key; the platform may have been uploading it. Use Mirror now on the "
                "Releases page in a few minutes; if it stays, tell the developer.",
            )
        elif current and not isinstance(exc, Refused):
            _alert(
                release,
                FAILED_ALERT,
                Severity.WARNING,
                f"The mirror of release {release.tag} failed: {code}. Run it again once the cause is fixed; the "
                "images already copied are kept.",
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


@dataclass(frozen=True)
class Fetched:
    """What one run fetched and decided about the release's ``release.json`` pair, before any copy."""

    pair: mirror.Pair
    sha256: str
    verification: str  # SignatureState
    previous_sha256: str  # the row's release_json_sha256 when the run started
    change: Change | None = None
    resigned: str = ""  # "added" or "replaced": the same release.json with a new signature that verified
    previous_sig_sha256: str = ""
    verified: bool = False  # this run's pair from GitHub verified against the pinned key: the failure count resets


@dataclass(frozen=True)
class PlannedRebuild:
    """A verified rebuild of a client the panel mirrored for this release (GAP 8b): its old images (``base``, checked
    where the panel recorded them) and its new ones (``rebuild``, copied under ``tag``). ``existing``: the pending row
    of this very file, when an earlier run already recorded it (nothing new is recorded then)."""

    client: Client
    slug: str
    number: int
    tag: str
    base: tuple[Image, ...]
    new: tuple[Image, ...]
    existing: ReleaseRebuild | None = None


def _finish_mirrored(
    release: Release,
    actor,
    outcome: Outcome,
    clients: dict[str, Client],
    fetched: Fetched,
    run_id,
    rebuild: PlannedRebuild | None = None,
):
    now = timezone.now()
    # audit.batch: a run can resolve and open alerts (each recording its own event) and record its own events; the
    # batch appends every event at the end, so the head lock stays the last lock
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: the mirror job locks the release it ran for (a system action)
        row = Release.objects.select_for_update(no_key=True).get(pk=release.pk)
        # The integrity check comes first: a run the sweep already failed must still raise the critical alert when a
        # later run recorded another release.json (the review of #62), not only a quiet "superseded".
        current = row.release_json_sha256
        if current and current not in (fetched.sha256, fetched.previous_sha256):
            raise Refused("release_json_changed")  # a concurrent run recorded another file meanwhile
        if not _holds(row, run_id):
            # the sweep failed this run (it outlived the hard time limit: a host command has none) and a later run may
            # be under way: its result is the one recorded; this one is not (run it again: nothing is copied twice)
            raise mirror.MirrorError("superseded")
        for image in outcome.images:
            if image.role:
                continue  # a rebuilt client's images: its ReleaseImage rows change only when an Owner accepts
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
        if rebuild is None:
            # the pair, its sha256 and the changed client's images: together, in this one transaction
            row.release_json = fetched.pair.release_json
            row.release_json_sig = fetched.pair.signature
            row.release_signature = fetched.verification
            row.release_json_sha256 = fetched.sha256
        # else: the release keeps its pair (what every deploy sends) until an Owner accepts the rebuild
        if fetched.verified:
            row.signature_failures = 0  # only a pair that verified now ends a run of failures, never a missing .sig
        # the clients this run covered: the automatic re-mirror is for the ones the release lists beyond these
        row.mirror_clients = sorted({image.slug for image in outcome.images if image.slug})
        row.mirror_error = ""
        row.mirror_state = MirrorState.MIRRORED
        row.mirrored_at = now
        row.mirror_run_id = row.mirror_started_at = None
        row.save(
            update_fields=[
                "release_json",
                "release_json_sig",
                "release_signature",
                "release_json_sha256",
                "signature_failures",
                "mirror_clients",
                "mirror_error",
                "mirror_state",
                "mirrored_at",
                "mirror_run_id",
                "mirror_started_at",
                "updated_at",
            ]
        )
        alerts.resolve_alert(f"{FAILED_ALERT}:{row.pk}")
        alerts.resolve_alert(f"{REFUSED_ALERT}:{row.pk}:{PENDING_BLOCKS}")  # the newer file is mirrored now
        alerts.resolve_alert(f"{REFUSED_ALERT}:{row.pk}:{NOT_VERIFIED}")  # a verified pair (or no key) now
        if row.auto_mirror_cause.startswith("clients:"):
            # covered now: the same set of clients, should it be missing again later (archived, then restored), is a
            # new cause; a failed run keeps its cause, so a failure is still never retried automatically
            row.auto_mirror_cause = ""
            row.save(update_fields=["auto_mirror_cause", "updated_at"])
        # a pending rebuild whose file GitHub no longer serves (a newer rebuild, or another change) is never accepted
        _supersede(row, actor, keep_sha256=fetched.sha256 if rebuild is not None else None, now=now)
        if rebuild is not None and rebuild.existing is None:
            _record_rebuild(row, actor, fetched, rebuild)
        elif fetched.change is not None and rebuild is None:
            _record_change(row, actor, fetched)
        if fetched.resigned:
            audit.record(
                "releases.release_json_resigned",
                actor=actor,
                target_type="release",
                target_id=row.pk,
                details={
                    "release_id": str(row.pk),
                    "tag": row.tag,
                    "change": fetched.resigned,
                    "old_sig_sha256": fetched.previous_sig_sha256,
                    "new_sig_sha256": hashlib.sha256(fetched.pair.signature or b"").hexdigest(),
                },
            )
        audit.record(
            "release.mirrored",
            actor=actor,
            target_type="release",
            target_id=row.pk,
            details=outcome.as_details(row),
        )


def rebuild_dedupe(rebuild: ReleaseRebuild) -> str:
    """The warning of one pending rebuild: resolved when an Owner accepts it or it is superseded."""
    return f"{REBUILD_ALERT}:{rebuild.release_id}:{rebuild.pk}"


def _supersede(row: Release, actor, *, keep_sha256: str | None, now) -> None:
    """Every pending rebuild of the release but the one of ``keep_sha256`` (this run's file, when it is a rebuild):
    GitHub no longer serves its file, or the release's own pair changed, so it can never be accepted."""
    # guard: unscoped-ok: the mirror job's own rows for the release it locked (a system action)
    stale = ReleaseRebuild.objects.select_for_update(no_key=True).filter(
        release=row, state=ReleaseRebuild.State.PENDING
    )
    if keep_sha256 is not None:
        stale = stale.exclude(release_json_sha256=keep_sha256)
    for rebuild in stale.order_by("pk"):
        rebuild.state, rebuild.superseded_at = ReleaseRebuild.State.SUPERSEDED, now
        rebuild.version += 1
        rebuild.save(update_fields=["state", "superseded_at", "version", "updated_at"])
        alerts.resolve_alert(rebuild_dedupe(rebuild))
        audit.record(
            "releases.client_rebuild_superseded",
            actor=actor,
            target_type="release",
            target_id=row.pk,
            details={
                "release_id": str(row.pk),
                "tag": row.tag,
                "slug": rebuild.slug,
                "rebuild_id": str(rebuild.pk),
                "number": rebuild.number,
                "derived_tag": rebuild.tag,
            },
        )


def _record_rebuild(row: Release, actor, fetched: Fetched, plan_: PlannedRebuild) -> None:
    """The pending rebuild row (the verified pair, the old and new digests), the warning to the Owners (opened first:
    the lock order), and its audit event."""
    old = {image.app: image.digest for image in plan_.base}
    new = {image.app: image.digest for image in plan_.new}
    # guard: unscoped-ok: the mirror job records the rebuild it mirrored (a system action)
    rebuild = ReleaseRebuild.objects.create(
        release=row,
        client=plan_.client,
        slug=plan_.slug,
        number=plan_.number,
        tag=plan_.tag,
        old_frontend_digest=old["frontend"],
        old_dashboard_digest=old["dashboard"],
        new_frontend_digest=new["frontend"],
        new_dashboard_digest=new["dashboard"],
        base_sha256=fetched.previous_sha256,
        release_json_sha256=fetched.sha256,
        release_json=fetched.pair.release_json,
        release_json_sig=fetched.pair.signature,
    )
    alerts.open_alert(
        REBUILD_ALERT,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=plan_.client.pk,
        text=f"Client {plan_.slug}'s images were rebuilt: accept, then deploy {row.tag} to its servers again. Release "
        f"{row.tag} was re-published with new images for this client only, signed with the release key, and mirrored "
        f"under {plan_.tag}. Its servers keep the old images until an Owner accepts the rebuild on the release's page "
        f"and {row.tag} is deployed to them again.",
        dedupe=rebuild_dedupe(rebuild),
        audience=OWNERS,
        link="/releases",
    )
    audit.record(
        "releases.client_rebuild_mirrored",
        actor=actor,
        target_type="release",
        target_id=row.pk,
        details={
            "release_id": str(row.pk),
            "tag": row.tag,
            "slug": plan_.slug,
            "rebuild_id": str(rebuild.pk),
            "number": plan_.number,
            "derived_tag": plan_.tag,
            "old_sha256": fetched.previous_sha256,
            "new_sha256": fetched.sha256,
            "repositories": [image.repository for image in plan_.new],
            "old_digests": [image.digest for image in plan_.base],
            "new_digests": [image.digest for image in plan_.new],
        },
    )


def _record_change(row: Release, actor, fetched: Fetched) -> None:
    """The audit event of an accepted re-published release.json and, when it REPLACED a client (new digests for what
    that client's servers pull), the warning alert, opened first (the lock order: the audit event comes last)."""
    change = fetched.change
    if change.kind == "replaced":
        _alert(
            row,
            REBUILT_ALERT,
            Severity.WARNING,
            f"Release {row.tag} was re-published with new images for client {change.slug} (a rebuild by the "
            "platform's build-client, signed with the release key). That client's servers will pull the new images "
            "on their next deploy of this version; the audit log has the old and new digests.",
            cause=f"{change.slug}:{fetched.sha256[:16]}",
        )
    audit.record(
        "releases.release_json_changed",
        actor=actor,
        target_type="release",
        target_id=row.pk,
        details={
            "release_id": str(row.pk),
            "tag": row.tag,
            "old_sha256": fetched.previous_sha256,
            "new_sha256": fetched.sha256,
            "slug": change.slug,
            "change": change.kind,
            "old_digests": list(change.old_digests),
            "new_digests": list(change.new_digests),
        },
    )


def _verification(pair: mirror.Pair, key: bytes | None) -> str | None:
    """The pair's SignatureState, or None when a release key is pinned and the signature does not verify."""
    if pair.signature is None:
        return SignatureState.UNSIGNED
    if key is None:
        return SignatureState.UNVERIFIED
    if release_signature.verify(key, pair.release_json, pair.signature):
        return SignatureState.VERIFIED
    return None


def _fetch_pair(release: Release, key: bytes | None) -> tuple[mirror.Pair, str]:
    """The pair as GitHub serves it now, and its SignatureState. With a release key pinned, a signature that does not
    verify (or a changed release.json without one, or a .sig gone from a release that had one) is the build-client
    upload race: fetched once more after
    :data:`SIGNATURE_RETRY_SECONDS`, then the run fails as ``release_signature_mismatch`` (a warning). Nothing of a
    pair that did not verify is stored."""
    for attempt in (1, 2):
        pair = mirror.fetch_release_pair(release.tag)
        verification = _verification(pair, key)
        changed = bool(release.release_json_sha256) and release.release_json_sha256 not in (
            hashlib.sha256(pair.release_json).hexdigest(),
        )
        had_signature = release.release_json_sig is not None
        needs_signature = key is not None and (pair.signature is not None or changed or had_signature)
        # guard: not-a-secret: a release signature and digests are public (P10), not secrets
        if not needs_signature or verification == SignatureState.VERIFIED:
            return pair, verification
        if attempt == 1:
            time.sleep(SIGNATURE_RETRY_SECONDS)
    raise mirror.MirrorError(SIGNATURE_MISMATCH)


def _decide(release: Release, key: bytes | None) -> Fetched:
    """Fetches the pair and applies the rules on a pair the release already has (see the module's text)."""
    pair, verification = _fetch_pair(release, key)
    # guard: not-a-secret: a release signature and digests are public (P10), not secrets
    verified = key is not None and verification == SignatureState.VERIFIED
    sha256 = hashlib.sha256(pair.release_json).hexdigest()
    previous = release.release_json_sha256
    stored_json = None if release.release_json is None else bytes(release.release_json)
    stored_sig = None if release.release_json_sig is None else bytes(release.release_json_sig)
    if previous and previous not in (sha256,):
        # a re-published release.json: only the platform's one-client change, signed with the pinned key
        # guard: not-a-secret: a release signature and digests are public (P10), not secrets
        if key is None or verification != SignatureState.VERIFIED or stored_json is None:
            raise Refused("release_json_changed")
        try:
            change = client_change(stored_json, pair.release_json)
        except Refused:
            if _over_pending(release, pair.release_json):
                raise Refused(PENDING_BLOCKS, integrity=False) from None
            raise
        return Fetched(pair, sha256, verification, previous, change=change, verified=verified)
    if stored_json is None:
        # the first pair stored (a first mirror, or a backfill)
        return Fetched(pair, sha256, verification, previous, verified=verified)
    if pair.signature is None:
        # a signature that went away (only without a pinned key: with one it is a failure, see _fetch_pair) never
        # removes the stored one
        return Fetched(mirror.Pair(pair.release_json, stored_sig), sha256, release.release_signature, previous)
    # guard: not-a-secret: a release signature and digests are public (P10), not secrets
    if stored_sig is not None and stored_sig == pair.signature:
        return Fetched(pair, sha256, verification, previous, verified=verified)
    # the same release.json with a new signature (a re-sign) or one where there was none: only if it verifies
    # guard: not-a-secret: a release signature and digests are public (P10), not secrets
    if verification != SignatureState.VERIFIED:
        raise Refused("release_signature_changed")
    return Fetched(
        pair,
        sha256,
        verification,
        previous,
        verified=verified,
        resigned="added" if stored_sig is None else "replaced",
        previous_sig_sha256=hashlib.sha256(stored_sig).hexdigest() if stored_sig is not None else "",
    )


def _over_pending(release: Release, body: bytes) -> bool:
    """Whether ``body`` is a pending rebuild's file with exactly one more client changed (the platform's next
    build-client run on top of it): ``rebuild_pending_blocks``, a warning, never the integrity refusal."""
    # guard: unscoped-ok: the mirror job reads the pending rebuilds of the release it runs for (a system action)
    pending = ReleaseRebuild.objects.filter(release_id=release.pk, state=ReleaseRebuild.State.PENDING)
    for rebuild in pending.only("release_json", "slug"):
        try:
            change = client_change(bytes(rebuild.release_json), body)
        except Refused:
            continue
        if change.slug not in (rebuild.slug,):
            return True
    return False


def _free_number(release: Release, planned: PlannedRebuild) -> PlannedRebuild:
    """A new rebuild's N: the rows' next one, or past it when Zot already holds that derived tag with other images (an
    orphan of a run that died before recording its row: never overwritten). A tag holding these very images is reused.
    The pending row of this very file keeps its N (a tag of its with other images is ``tag_exists``, critical)."""
    if planned.existing is not None:
        return planned
    with mirror.session() as skopeo:
        for number in range(planned.number, planned.number + ORPHAN_PROBES):
            tag = rebuild_tag(release.tag, number)
            held = [(image, skopeo.digest_of(image.repository, tag)) for image in planned.new]
            if all(digest in (None, image.digest) for image, digest in held):
                new = tuple(replace(image, tag=tag) for image in planned.new)
                return replace(planned, number=number, tag=tag, new=new)
    raise Refused("tag_exists", repository=planned.new[0].repository)


def _plan_rebuild(
    release: Release, fetched: Fetched, images: list[Image], owner: str, clients: dict[str, Client]
) -> PlannedRebuild | None:
    """GAP 8b: a verified re-published release.json that REPLACED one client the panel already mirrored for this
    release. None for anything else (no change, an added client, a client the panel never mirrored for it: those keep
    #101's rule, the new pair stored at once). The old images come from the release's stored pair (the one that
    verified before, and every deploy sends) and must be exactly what the panel recorded (``ReleaseImage``), else
    ``rebuild_base_unrecorded`` (critical). The derived tag is the pending row's of this very file, or the next N."""
    change = fetched.change
    if change is None or change.kind not in ("replaced",) or change.slug not in clients:
        return None
    client = clients[change.slug]
    # guard: unscoped-ok: the mirror job reads what it recorded for this release (a system action)
    rows_recorded = ReleaseImage.objects.filter(release_id=release.pk, client=client)
    recorded = dict(rows_recorded.values_list("repository", "digest"))
    if not recorded:
        return None  # never mirrored for this release: no server of the client can have it (deploy pre-checks)
    if not _DEPLOYABLE.fullmatch(release.tag):
        raise Refused("rebuild_tag_invalid")  # only a deployable vX.Y.Z release gets a derived tag
    stored, _ = plan(bytes(release.release_json), release.tag, owner, set(clients))
    tags = accepted_rebuild_tags(release.pk)
    base = tuple(
        replace(image, tag=tags.get(image.repository, release.tag), role="base")
        for image in stored
        if image.slug == change.slug
    )
    # guard: not-a-secret: image digests are public (P10), not secrets
    if {image.repository: image.digest for image in base} != recorded:
        raise Refused(BASE_UNRECORDED, repository=next(iter(sorted(recorded)), ""))
    # guard: unscoped-ok: the mirror job reads its own rebuild rows for this release and client (a system action)
    rows = ReleaseRebuild.objects.filter(release_id=release.pk, client=client)
    existing = rows.filter(state=ReleaseRebuild.State.PENDING, release_json_sha256=fetched.sha256).first()
    number = existing.number if existing is not None else (max(rows.values_list("number", flat=True), default=0) + 1)
    tag = rebuild_tag(release.tag, number)
    new = tuple(replace(image, tag=tag, role="rebuild") for image in images if image.slug == change.slug)
    if len(base) != 2 or len(new) != 2:
        raise Refused("invalid_release_json")
    return PlannedRebuild(client, change.slug, number, tag, base, new, existing)


def run(release_id, actor=SYSTEM, *, verified_only: bool = False) -> Outcome:
    """Mirrors one release (see the module's text). ``actor``: ``"system"`` (the task) or ``"host"`` (a command).
    ``verified_only`` (the task): with the release key pinned, a pair that is not verified is refused before any copy
    (``signature_not_verified``). Returns the outcome; raises :class:`Refused` or ``mirror.MirrorError`` after recording
    them. The task's soft time limit is a failure (``time_limit``) recorded here, the run's directory removed on the way
    out."""
    release, run_id = _claim(release_id)
    try:
        if run_id is None:
            raise Refused("mirror_running", integrity=False)
        if release.withdrawn:
            raise Refused("withdrawn", integrity=False)
        if release.integrity_alert:
            raise Refused("tag_moved", integrity=False)  # the tag's commit changed on GitHub: a human looks first
        owner = mirror.ghcr_owner()
        if not mirror.configured():
            raise mirror.MirrorError("not_configured")
        try:
            key = release_signature.pinned_key()
        except release_signature.SignersError:
            raise mirror.MirrorError("not_configured") from None
        fetched = _decide(release, key)
        if verified_only and key is not None and fetched.verification not in (SignatureState.VERIFIED,):
            raise Refused(NOT_VERIFIED, integrity=False)  # unsigned: _decide verified every signature it got
        clients = _clients()
        images, skipped = plan(fetched.pair.release_json, release.tag, owner, set(clients))
        tags = accepted_rebuild_tags(release.pk)
        images = [replace(image, tag=tags.get(image.repository, release.tag)) for image in images]
        rebuild = _plan_rebuild(release, fetched, images, owner, clients)
        if rebuild is not None:
            rebuild = _free_number(release, rebuild)
            # every other image first, then the rebuilt client's recorded ones (checked only), then its new ones under
            # the derived tag: a refusal anywhere copies nothing new, and the version tag is never written
            images = [image for image in images if image.slug != rebuild.slug] + [*rebuild.base, *rebuild.new]
        outcome = Outcome(release.tag, images, skipped_clients=skipped, verification=fetched.verification)
        outcome.changed = fetched.change
        _progress(release, 0, len(images))
        _copy_all(images, outcome, lambda done: _progress(release, done, len(images)))
        _finish_mirrored(release, actor, outcome, clients, fetched, run_id, rebuild)
    except (Refused, mirror.MirrorError) as exc:
        _finish_refused(release, actor, exc, run_id)
        raise
    except SoftTimeLimitExceeded:
        failed = mirror.MirrorError("time_limit")
        _finish_refused(release, actor, failed, run_id)
        raise failed from None
    except Exception as exc:  # a bug or the database: recorded as a failure (fixed code), then raised as it was
        _finish_refused(release, actor, exc, run_id)
        raise
    logger.info("release mirrored: %d image(s), %d copied", len(outcome.images), outcome.copied)
    return outcome


def sweep(now=None) -> int:
    """Beat, every 5 minutes, on the default worker: a run still marked under way :data:`STALE_AFTER` after it
    started was killed by the hard time limit (SIGKILL: its own ending never ran). Its release becomes ``failed``
    with the warning alert, audited as the system (``no_result``); the directories such runs left on the tmpfs (their
    auth file inside) are removed. A request queued :data:`STALE_AFTER` ago that no run ever started (its task was
    lost) is answered the same way, its queue mark cleared. A ``mirrored`` release stays ``mirrored`` (see
    :func:`_finish_refused`). Returns how many runs it failed."""
    now = now or timezone.now()
    since = now - STALE_AFTER
    # guard: unscoped-ok: system sweep over the releases whose mirror run outlived the hard time limit
    stale = Release.objects.filter(
        Q(mirror_run_id__isnull=False, mirror_started_at__lt=since)
        | Q(mirror_run_id__isnull=True, mirror_queued_at__lt=since)
    )
    done = 0
    for pk in list(stale.values_list("pk", flat=True)[:200]):
        with transaction.atomic():
            # guard: unscoped-ok: the release of the stale run, locked
            row = Release.objects.select_for_update(no_key=True).get(pk=pk)
            if row.mirror_run_id is not None and row.mirror_started_at < since:
                _finish_refused(row, SYSTEM, mirror.MirrorError("no_result"), row.mirror_run_id)
            elif row.mirror_run_id is None and row.mirror_queued_at is not None and row.mirror_queued_at < since:
                _finish_refused(row, SYSTEM, mirror.MirrorError("no_result"), lost_queue=True)
            else:
                continue  # it ended, started, or another run took its place, meanwhile
            done += 1
    mirror.remove_stale_directories(STALE_AFTER.total_seconds())
    return done


# --- asking for a run (the API) ---------------------------------------------------------------------------------------


@audit.refusals("release.mirror_requested", target_type="release", target_arg="release")
def request_mirror(actor, release: Release, *, request=None) -> Release:
    """A holder of ``releases.manage`` asks for a mirror run ("Mirror now"); the worker runs it after the commit.
    Refused while a run of the release is queued or under way (``mirror_running``; the worker refuses a second run
    anyway). Whether the release is signed is decided by the run, on what GitHub serves now (a release stored
    ``unsigned`` may have been signed since): with the release key pinned it refuses a pair that does not verify
    (``signature_not_verified``), and the page shows why."""
    from . import tasks  # here: tasks imports this module

    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if "releases.manage" not in permissions:
            raise Forbidden("You need the releases.manage permission.", "permission_denied")
        # guard: unscoped-ok: the release the view found through for_user, re-read in the transaction
        release = Release.objects.select_for_update(no_key=True).filter(pk=release.pk).first()
        if release is None:
            raise NotFound("This release no longer exists.", "not_found")
        if release.withdrawn:
            raise Conflict("A withdrawn release is not mirrored.", "withdrawn")
        now = timezone.now()
        running = release.mirror_run_id is not None and release.mirror_started_at > now - STALE_AFTER
        if running or (release.mirror_queued_at is not None and release.mirror_queued_at > now - STALE_AFTER):
            raise Conflict(
                "A mirror run of this release is queued or under way; ask again once it ends.", "mirror_running"
            )
        rbac.require_session(actor, request)
        release.mirror_queued_at = now
        release.save(update_fields=["mirror_queued_at", "updated_at"])
        audit.record(
            "release.mirror_requested",
            actor=actor,
            target_type="release",
            target_id=release.pk,
            request=request,
            details={"release_id": str(release.pk), "tag": release.tag},
        )
        release_id = str(release.pk)
        # robust: a broker error after the commit is logged, never raised into the answer; the queue mark it leaves is
        # answered by the sweep
        transaction.on_commit(lambda: tasks.mirror_release.delay(release_id), robust=True)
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
