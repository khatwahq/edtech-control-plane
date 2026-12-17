"""Automatic mirroring (owner request R2, 17 Dec: "no manual mirror ever again"). Decided at the end of every poll
(``services.record_releases``: beat hourly, the API's "Check now" and the host command), inside the poll's transaction,
on the release rows the poll holds locked. No network here: the run itself (``tasks.mirror_release``) fetches the
``release.json`` pair and refuses one that does not verify against the pinned release key (``RELEASE_SIGNERS``) before
anything is copied (``signature_not_verified``, a warning alert, nothing retried).

Two causes queue a run, as ``system``, at most once each (``Release.auto_mirror_cause``):

1. **A new stable release** (``new``): ``vX.Y.Z`` (no pre-release part, not marked a pre-release on GitHub), not
   withdrawn, no integrity alert, never mirrored, no run queued or under way, and newer than every release the panel
   has a pair of (so an old release never mirrored is not dug up; with none at all, only the newest). Without a pinned
   release key nothing is queued: a warning alert per release says it was not mirrored automatically (opened when the
   poll first records the release, so no repeat every poll).
2. **Clients the newest verified release lacks** (``clients:<sha256>``): the newest stable release whose stored pair
   verified with the pinned key lists clients of the panel (not archived) that its last successful run did not cover
   (``Release.mirror_clients``): a client created after the mirror, or one brought back from the archive. The cause is
   the set of those clients: the same set is queued once; another client later makes another set, so another run.

A run that fails or is refused keeps its cause: the next poll does not queue it again. Its alert (warning or critical,
linked to the release) asks a person to look, then press "Mirror now".
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from django.utils import timezone

from notifications import services as alerts
from notifications.models import Severity, Subject

from . import release_signature
from .mirroring import STALE_AFTER, client_slugs
from .models import MirrorState, Release, SignatureState

NEW = "new"
SKIPPED_ALERT = "release.auto_mirror_skipped"
_STABLE = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
VERIFIED_PAIR = SignatureState.VERIFIED


@dataclass
class Decision:
    queued: list[Release] = field(default_factory=list)  # runs to queue after the commit (rows already marked)
    skipped: list[Release] = field(default_factory=list)  # new stable releases not queued: no usable release key
    key_state: str = ""  # PINNED, UNSET or INVALID (RELEASE_SIGNERS)


def version_of(tag: str) -> tuple[int, int, int] | None:
    """The numbers of a stable ``vX.Y.Z`` tag; None for a pre-release tag."""
    match = _STABLE.fullmatch(tag or "")
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def stable(row: Release) -> bool:
    return not row.prerelease and version_of(row.tag) is not None and not row.withdrawn and not row.integrity_alert


def busy(row: Release, now) -> bool:
    """A run of the release is queued or under way (and not yet older than the sweep's limit)."""
    since = now - STALE_AFTER
    running = row.mirror_run_id is not None and row.mirror_started_at is not None and row.mirror_started_at > since
    return running or (row.mirror_queued_at is not None and row.mirror_queued_at > since)


def listed_clients(row: Release) -> set[str]:
    """The client slugs the release's stored ``release.json`` lists (none when nothing is stored or it is not JSON)."""
    if row.release_json is None:
        return set()
    try:
        data = json.loads(bytes(row.release_json).decode("utf-8"))
        listed = data["images"]["clients"]
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        return set()
    return {slug for slug in listed if isinstance(slug, str)} if isinstance(listed, dict) else set()


def missing_clients(row: Release, panel: set[str]) -> list[str]:
    """The panel's clients the release lists whose images its last successful run did not cover."""
    covered = {slug for slug in (row.mirror_clients or []) if isinstance(slug, str)}
    return sorted((listed_clients(row) & panel) - covered)


def clients_cause(slugs: list[str]) -> str:
    return "clients:" + hashlib.sha256(",".join(sorted(slugs)).encode()).hexdigest()[:55]


PINNED, UNSET, INVALID = "pinned", "unset", "invalid"


def key_state() -> str:
    """Whether ``RELEASE_SIGNERS`` holds a usable release key. A bad value verifies nothing: never automatic (a run
    fails as not_configured anyway)."""
    try:
        return PINNED if release_signature.pinned_key() is not None else UNSET
    except release_signature.SignersError:
        return INVALID


def _mark(row: Release, cause: str, now) -> None:
    row.auto_mirror_cause, row.mirror_queued_at = cause, now
    row.save(update_fields=["auto_mirror_cause", "mirror_queued_at", "updated_at"])


def decide(rows: list[Release], new_ids: set) -> Decision:
    """The automatic runs for the releases a poll holds locked (``rows``; ``new_ids``: the ones it inserted). Marks the
    rows it queues (``auto_mirror_cause``, ``mirror_queued_at``) under those locks: a second poll, or a person's "Mirror
    now", sees them queued."""
    now = timezone.now()
    decision = Decision()
    candidates = sorted((row for row in rows if stable(row)), key=lambda row: version_of(row.tag))
    stored = [version_of(row.tag) for row in candidates if row.release_json is not None]
    newest_stored = max(stored, default=None)
    first = [
        row
        for row in candidates
        if row.release_json is None
        and row.mirror_state in (MirrorState.NONE,)
        and not row.auto_mirror_cause
        and not busy(row, now)
        and (newest_stored is None or version_of(row.tag) > newest_stored)
    ]
    if newest_stored is None:
        first = first[-1:]  # nothing mirrored yet: the newest release only, never the whole history
    decision.key_state = key_state()
    if decision.key_state not in (PINNED,):
        decision.skipped = [row for row in first if row.pk in new_ids]
        return decision
    for row in first:
        _mark(row, NEW, now)
        decision.queued.append(row)
    if decision.queued:
        return decision  # the newer release's own run covers every client it lists
    verified = [row for row in candidates if row.release_signature in (VERIFIED_PAIR,)]
    if not verified or busy(verified[-1], now):
        return decision
    newest = verified[-1]
    missing = missing_clients(newest, client_slugs())
    if missing and newest.auto_mirror_cause not in (clients_cause(missing),):
        _mark(newest, clients_cause(missing), now)
        decision.queued.append(newest)
    return decision


def alert_skipped(row: Release, state: str = UNSET) -> None:
    """The warning for a new stable release that was not mirrored automatically: no usable release key."""
    why = (
        "The panel's release key setting (RELEASE_SIGNERS) is invalid, so it cannot check that the release is the "
        "platform's. Fix the setting (deploy/RUNBOOK.md; deploy/scripts/check-env.sh says what is wrong)."
        if state in (INVALID,)
        else "The panel has no release key (RELEASE_SIGNERS), so it cannot check that the release is the platform's. "
        "Set the key (deploy/RUNBOOK.md), or, if you are sure of this release, use Mirror now on the Releases page."
    )
    alerts.open_alert(
        SKIPPED_ALERT,
        Severity.WARNING,
        subject_type=Subject.PANEL,
        text=f"{row.tag} was not auto-mirrored: signature not verified. {why}",
        dedupe=f"{SKIPPED_ALERT}:{row.pk}",
        link=f"/releases/{row.pk}",
    )
