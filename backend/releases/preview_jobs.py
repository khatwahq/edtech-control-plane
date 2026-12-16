"""The brand preview's records and its worker job (W-1b). ``run`` is the one place that fetches and unpacks a bundle
(the ``worker`` runs it: the egress and the writable preview volume are there); ``newest_ok`` and ``wanting`` are
database reads for the wizard and the sweep. Every outcome is a fixed code on ``ReleasePreview``."""

from __future__ import annotations

from django.db import transaction

from . import mirror, preview
from .models import Release, ReleasePreview, SignatureState

State = ReleasePreview.State
# A fetch that failed because of what the release says (not the network): refused, not asked again. Every other
# MirrorError is the network's or the configuration's: recorded as ``failed`` and tried again by the sweep.
_REFUSED_FETCH = {"asset_missing": "bad_field", "asset_too_large": "too_big", "bad_tag": "bad_field"}


def _record(release: Release, state: str, code: str = "", **values) -> ReleasePreview:
    defaults = {"state": state, "code": code, "sha256": "", "archive_size": 0, "files": 0, "unpacked_bytes": 0}
    defaults.update(values)
    # guard: unscoped-ok: a system record of one release's own preview state, written by the worker job
    row, _ = ReleasePreview.objects.update_or_create(release=release, defaults=defaults)
    return row


def run(release_id) -> ReleasePreview | None:
    """Decides one release's preview: reads ``artifacts.brand_preview`` from the stored, VERIFIED release.json (a
    release without it is ``none``), fetches the tarball, checks size and sha256, unpacks under the caps, records the
    result. No transaction is open during the network call."""
    # guard: unscoped-ok: a system job over one release by id
    release = Release.objects.filter(pk=release_id).first()
    if release is None or release.release_json is None:
        return None
    if release.release_signature not in (SignatureState.VERIFIED,):
        return _record(release, State.REFUSED, "unsigned_release")
    try:
        field = preview.read_field(bytes(release.release_json))
    except preview.Refusal as exc:
        return _record(release, State.REFUSED, exc.code)
    if field is None:
        return _record(release, State.NONE)
    try:
        data = mirror.fetch_release_asset(release.tag, field.file, preview.MAX_ARCHIVE)
    except mirror.MirrorError as exc:
        if exc.code in _REFUSED_FETCH:  # the release itself is wrong: asking again changes nothing
            return _record(release, State.REFUSED, _REFUSED_FETCH[exc.code])
        return _record(release, State.FAILED, exc.code if exc.code in preview.CODES else "bad_response")
    try:
        preview.verify(data, field)
        unpacked = preview.unpack(data, release.tag, field.sha256)
    except preview.Refusal as exc:
        return _record(release, State.REFUSED, exc.code)
    return _record(
        release,
        State.OK,
        sha256=field.sha256,
        archive_size=field.size,
        files=unpacked.files,
        unpacked_bytes=unpacked.bytes,
    )


def newest_ok() -> ReleasePreview | None:
    """The newest release (by publication, then tag) that is not withdrawn and whose preview is ``ok``."""
    # guard: unscoped-ok: public facts about which bundles the panel serves; the caller holds its own permission
    return (
        ReleasePreview.objects.select_related("release")
        .filter(state=State.OK, release__withdrawn=False)
        .order_by("-release__published_at", "-release__tag")
        .first()
    )


def serving(tag: str) -> ReleasePreview | None:
    """The preview of release ``tag`` if (and only if) it is ``ok``: what /preview/<tag>/ may serve."""
    # guard: unscoped-ok: /preview/ is public by design (the files are the platform's public sample)
    return ReleasePreview.objects.select_related("release").filter(release__tag=tag, state=State.OK).first()


def wanting(limit: int = 5) -> list[Release]:
    """Verified, mirrored, not withdrawn releases with no preview record yet, newest first: the ones to ask for."""
    # guard: unscoped-ok: a system sweep over releases
    return list(
        Release.objects.filter(
            withdrawn=False,
            release_signature=SignatureState.VERIFIED,
            release_json__isnull=False,
            preview__isnull=True,
        ).order_by("-published_at", "-tag")[:limit]
    )


def failed_to_retry(limit: int = 3) -> list[Release]:
    """Releases whose last fetch failed for a transient reason: asked again by the sweep."""
    # guard: unscoped-ok: a system sweep over releases
    return list(
        Release.objects.filter(withdrawn=False, preview__state=State.FAILED).order_by("-published_at", "-tag")[:limit]
    )


def request_missing() -> int:
    """Queues the job for every release that wants one (and the failed ones). Idempotent: ``run`` re-decides."""
    from . import tasks  # here: tasks imports this module

    ids = [str(release.pk) for release in [*wanting(), *failed_to_retry()]]
    for release_id in ids:
        transaction.on_commit(lambda release_id=release_id: tasks.fetch_preview.delay(release_id))
    return len(ids)


def status() -> dict:
    """What the wizard shows: the newest bundle that is ``ok`` ({state: ok, version, url}), or why there is none
    ({state: none, reason}): ``none`` (the newest release has no preview), a refusal or failure code, or ``pending``
    (the panel has not looked yet; the job is queued). Asking also queues the job for releases that want one."""
    request_missing()
    best = newest_ok()
    if best is not None:
        tag = best.release.tag
        return {"state": State.OK, "version": tag, "url": f"/preview/{tag}/"}
    # guard: unscoped-ok: public facts about which release the panel has looked at
    latest = (
        Release.objects.filter(withdrawn=False, release_json__isnull=False)
        .select_related("preview")
        .order_by("-published_at", "-tag")
        .first()
    )
    row = getattr(latest, "preview", None) if latest is not None else None
    reason = (row.code or row.state) if row is not None else ("pending" if latest is not None else "none")
    return {"state": "none", "reason": reason}
