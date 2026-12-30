"""Whether a release may be deployed, as far as the release's own rows say: the one rule, used by the deploy pre-checks
(``deployments.prechecks._check_release``, every time a deployment is requested, confirmed and run) and by the releases
list (``ready``). A change here changes both, so the list never offers what the request then refuses.

What depends on the client or the server (the pin, the version it runs, its features file, a busy server...) is the
pre-checks' alone. The list asks for what every client needs, the strictest one included: a verified signature (a
``live`` client only takes a signed release) and at least one client, not archived, whose images are mirrored. So a
release it calls not ready with ``release_not_signed`` may still go to a UAT client. Read only."""

from __future__ import annotations

import re
from collections import defaultdict

from fleet.models import Client

from .models import MirrorState, Release, ReleaseImage, SignatureState

STABLE_TAG = re.compile(
    r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
)  # the same as deployments.exitmap.VERSION
NOT_AVAILABLE, NOT_SIGNED = "release_not_available", "release_not_signed"
NOT_MIRRORED, NOT_BUILT = "release_not_mirrored", "release_not_built_for_client"
REASONS = (NOT_AVAILABLE, NOT_SIGNED, NOT_MIRRORED, NOT_BUILT)

Images = set[tuple[str, object]]  # (app, client id; None for the backend)


def refusal(release: Release, *, live: bool) -> str:
    """The pre-checks' refusal code from the release row alone, or "". ``live``: for a ``live`` client."""
    if release.withdrawn or release.integrity_alert or release.prerelease or not STABLE_TAG.fullmatch(release.tag):
        return NOT_AVAILABLE
    if live and release.release_signature not in (SignatureState.VERIFIED,):
        return NOT_SIGNED
    if release.mirror_state != MirrorState.MIRRORED:
        return NOT_MIRRORED
    return ""


def images(release_ids) -> dict[object, Images]:
    """The mirrored images of each release, in one query."""
    found: dict[object, Images] = defaultdict(set)
    # guard: unscoped-ok: the mirrored images of releases the caller already read, for the deploy rule
    rows = ReleaseImage.objects.filter(release__in=list(release_ids)).values_list("release_id", "app", "client_id")
    for release_id, app, client_id in rows:
        found[release_id].add((app, client_id))
    return found


def built_for(mirrored: Images, client_id) -> bool:
    return {("backend", None), ("frontend", client_id), ("dashboard", client_id)} <= mirrored


def not_ready_reasons(releases) -> dict[object, str]:
    """For the list: each release's id to its refusal code, "" when it is ready."""
    releases = list(releases)
    mirrored = images(release.pk for release in releases)
    named = {client_id for have in mirrored.values() for _, client_id in have if client_id is not None}
    # guard: unscoped-ok: the ids of archived clients, which no release may go to; nothing of them is shown
    archived = set(Client.objects.filter(pk__in=named, status=Client.Status.ARCHIVED).values_list("pk", flat=True))
    answer = {}
    for release in releases:
        have = mirrored.get(release.pk, set())
        clients = {client_id for _, client_id in have if client_id is not None} - archived
        built = any(built_for(have, client_id) for client_id in clients)
        answer[release.pk] = refusal(release, live=True) or ("" if built else NOT_BUILT)
    return answer
