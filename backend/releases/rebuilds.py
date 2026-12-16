"""An Owner accepts a client's rebuild under the same version (GAP 8b; releases.mirroring mirrors it, pending).

Until then every deploy of the release sends the release's own stored pair (``remote.services``: the old
``release.json``, which names the old digests), so the client's servers keep the old images. :func:`accept` makes the
rebuild's verified pair the release's pair, in one transaction:

- ``Release.release_json``, ``release_json_sig``, ``release_json_sha256`` become the rebuild's (``verified``); the
  rebuilt client's two ``ReleaseImage`` rows take the new digests. The new pair differs from the old one only in that
  client's entry (the one-client rule, checked again here), so every other client's deploys pull the same images as
  before; that client's pull the new digests, which the registry holds under the derived tag ``<version>-r<N>``;
- the rebuild becomes ``accepted`` (who, when), its warning is resolved; audited ``releases.client_rebuild_accepted``.

**Who:** an Owner only (``owner_required``), with a fresh step-up (purpose ``releases.accept_rebuild``), on the
rebuild's ``version`` (``stale_version``). **Refused** (409, audited) when the rebuild is ``superseded`` or already
``accepted``; when the release's pair is no longer the one the rebuild replaced (``release_changed``); when the
rebuild's pair does not verify NOW with the pinned release key, or its file is not that one-client change any more
(``not_verified``); while a mirror run of the release is under way (``mirror_running``) or a deploy job of the client
for this release is active (``deploy_in_progress``: its dry-run and its run send one pair); for a withdrawn or alerted
release (``release_not_available``). Nothing is ever accepted automatically.

Lock order: the actor, the client, the release, the rebuild (the deploy request's order for the first two; the mirror
locks only the release).
"""

from __future__ import annotations

import hashlib

from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from deployments.models import DeployJob
from fleet.models import Client
from notifications import services as alerts
from rbac import services as rbac

from . import mirroring, release_signature
from .exceptions import Conflict, Forbidden, NotFound, StaleVersion, VersionRequired
from .models import Release, ReleaseImage, ReleaseRebuild, SignatureState

PURPOSE = "releases.accept_rebuild"


class Refused(Conflict):
    """A 409 that the audit log records as a refusal (``audit.security_refusal``)."""

    audited = True


def _verified(release: Release, rebuild: ReleaseRebuild) -> None:
    """The rebuild's pair verifies now with the pinned key, and against the release's stored pair it is still exactly
    the one-client change the mirror recorded (that client replaced, these digests)."""
    refused = Refused("The rebuilt release.json no longer verifies; nothing was changed.", "not_verified")
    try:
        key = release_signature.pinned_key()
    except release_signature.SignersError:
        raise refused from None
    body, signature = bytes(rebuild.release_json), bytes(rebuild.release_json_sig)
    # guard: not-a-secret: a release signature and digests are public (P10), not secrets
    if key is None or hashlib.sha256(body).hexdigest() not in (rebuild.release_json_sha256,):
        raise refused
    if not release_signature.verify(key, body, signature):
        raise refused
    try:
        change = mirroring.client_change(bytes(release.release_json), body)
    except mirroring.Refused:
        raise refused from None
    expected = (
        rebuild.slug,
        "replaced",
        (rebuild.old_frontend_digest, rebuild.old_dashboard_digest),
        (rebuild.new_frontend_digest, rebuild.new_dashboard_digest),
    )
    if (change.slug, change.kind, change.old_digests, change.new_digests) != expected:
        raise refused


@audit.refusals("releases.client_rebuild_accepted", target_type="release", target_arg="release")
def accept(actor, release: Release, rebuild_id, *, version=None, request=None) -> ReleaseRebuild:
    """The Owner's acceptance of one pending rebuild (module docstring)."""
    with transaction.atomic():
        actor, _ = rbac.lock_actor(actor)
        if not rbac.is_owner(actor):
            raise Forbidden("Only an Owner can accept a client's rebuild.", "owner_required")
        # guard: unscoped-ok: the rebuild of the release the view found through for_user, read to lock its client
        found = ReleaseRebuild.objects.filter(pk=rebuild_id, release_id=release.pk).values("client_id").first()
        if found is None:
            raise NotFound("This rebuild does not exist.", "not_found")
        # guard: unscoped-ok: the rebuild's client, locked first (the deploy request's lock order)
        client = Client.objects.select_for_update(no_key=True).filter(pk=found["client_id"]).first()
        # guard: unscoped-ok: the release the view found through for_user, locked
        row = Release.objects.select_for_update(no_key=True).get(pk=release.pk)
        # guard: unscoped-ok: the rebuild the Owner named, locked
        rebuild = ReleaseRebuild.objects.select_for_update(no_key=True).get(pk=rebuild_id)
        if version is None:
            raise VersionRequired("Send the version of the rebuild you reviewed.", "version_required")
        if version != rebuild.version:
            raise StaleVersion()
        if rebuild.state == ReleaseRebuild.State.SUPERSEDED:
            raise Refused("A newer rebuild replaced this one; it can no longer be accepted.", "superseded")
        if rebuild.state == ReleaseRebuild.State.ACCEPTED:
            raise Refused("This rebuild is already accepted.", "already_accepted")
        if row.withdrawn or row.integrity_alert:
            raise Refused("A withdrawn or alerted release takes no rebuild.", "release_not_available")
        if row.mirror_run_id is not None and row.mirror_started_at > timezone.now() - mirroring.STALE_AFTER:
            raise Refused("A mirror run of this release is under way; accept once it ends.", "mirror_running")
        if row.release_json is None or row.release_json_sha256 not in (rebuild.base_sha256,):
            raise Refused("The release changed since this rebuild was mirrored.", "release_changed")
        _verified(row, rebuild)
        # guard: unscoped-ok: the client's active deploy job of this release, under the client's lock
        if DeployJob.objects.filter(client=client, release=row, state=DeployJob.State.ACTIVE).exists():
            raise Refused("A deployment of this release to the client is under way.", "deploy_in_progress")
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)

        old_sha256 = row.release_json_sha256
        row.release_json = bytes(rebuild.release_json)
        row.release_json_sig = bytes(rebuild.release_json_sig)
        row.release_json_sha256 = rebuild.release_json_sha256
        row.release_signature = SignatureState.VERIFIED
        row.save(
            update_fields=["release_json", "release_json_sig", "release_json_sha256", "release_signature", "updated_at"]
        )
        now = timezone.now()
        for app, digest in (("frontend", rebuild.new_frontend_digest), ("dashboard", rebuild.new_dashboard_digest)):
            # guard: unscoped-ok: the rebuilt client's image rows of the locked release
            ReleaseImage.objects.filter(release=row, client=client, app=app).update(
                digest=digest, mirrored_at=now, updated_at=now
            )
        rebuild.state, rebuild.accepted_by, rebuild.accepted_at = ReleaseRebuild.State.ACCEPTED, actor, now
        rebuild.version += 1
        rebuild.save(update_fields=["state", "accepted_by", "accepted_at", "version", "updated_at"])
        # an earlier accepted rebuild of the client stays a record; the newest accepted one names the images' tag
        alerts.resolve_alert(mirroring.rebuild_dedupe(rebuild))
        audit.record(
            "releases.client_rebuild_accepted",
            actor=actor,
            target_type="release",
            target_id=row.pk,
            request=request,
            details={
                "release_id": str(row.pk),
                "tag": row.tag,
                "slug": rebuild.slug,
                "rebuild_id": str(rebuild.pk),
                "number": rebuild.number,
                "derived_tag": rebuild.tag,
                "old_sha256": old_sha256,
                "new_sha256": rebuild.release_json_sha256,
                "old_digests": [rebuild.old_frontend_digest, rebuild.old_dashboard_digest],
                "new_digests": [rebuild.new_frontend_digest, rebuild.new_dashboard_digest],
            },
        )
    return rebuild
