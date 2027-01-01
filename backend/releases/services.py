"""Polling GitHub for releases and the staff writes on them (DATA_MODEL.md, "Releases as built";
SECURITY_AND_PERMISSIONS.md §6.2b). Record only: nothing here makes a release deployable (decision 18).

A poll has three steps, and no transaction is open during the network call:

1. **claim** (one short transaction): for a staff user, the actor's account row (lock step 1) and permission; then the
   poll-state row (step 2c), claimed with a conditional update that succeeds only if no poll started in the last
   ``COOLDOWN`` (so concurrent triggers cannot hammer GitHub); then, for a staff user, the session (step 3).
2. **fetch** (``releases.github``, the only network code): one attempt, no retry.
3. **record** (one transaction): each tag in ascending order, inserted inside a savepoint; a unique-constraint
   conflict means another poll inserted it first, so the row is re-read and compared like an existing one. A tag
   whose commit differs from the first one seen is NEVER overwritten: ``integrity_alert`` is set (and audited once).
   Then the automatic mirror runs are decided on the rows still locked (releases.auto_mirror, owner request R2: a new
   stable release, or clients the newest verified one lacks) and queued after the commit. Then the poll-state row,
   then the alerts of releases not mirrored automatically, then the audit events, last (lock order in DEVELOPMENT.md:
   release rows by ascending tag, then the poll-state row, are step 2c; alerts 2d).

Audit details carry only ids, counts and field names: never a tag, a URL, error text or the token.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from audit import services as audit
from rbac import services as rbac

from . import github, readiness, server_files, server_scripts
from .exceptions import Conflict, CoolingDown, Forbidden, NotFound, PollFailed, StaleVersion, VersionRequired
from .models import Release, ReleasePollState

logger = logging.getLogger(__name__)
COOLDOWN = timedelta(seconds=60)
HOST, SYSTEM = audit.HOST, audit.SYSTEM


@dataclass(frozen=True)
class Outcome:
    new: int
    unchanged: int
    ignored: int
    alerts: int

    def as_details(self) -> dict:
        return {"new": self.new, "unchanged": self.unchanged, "ignored": self.ignored, "alerts": self.alerts}


def _require(permissions: dict[str, str], key: str) -> None:
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _is_staff(actor) -> bool:
    return actor not in (HOST, SYSTEM)


def poll_state() -> ReleasePollState:
    # guard: unscoped-ok: the single poll-state row, created on first use; callers check releases.* themselves
    state, _ = ReleasePollState.objects.get_or_create(pk=1)
    return state


# --- polling ---------------------------------------------------------------------------------------------------------


def _claim(actor, request):
    """Step 1 of a poll: authorization (staff only) and the cooldown, atomically."""
    poll_state()
    with transaction.atomic():
        if _is_staff(actor):
            actor, permissions = rbac.lock_actor(actor)
            _require(permissions, "releases.manage")
        now = timezone.now()
        # guard: unscoped-ok: the single poll-state row; a conditional update is the cooldown claim
        claimed = ReleasePollState.objects.filter(
            Q(last_attempt_at__isnull=True) | Q(last_attempt_at__lte=now - COOLDOWN), pk=1
        ).update(last_attempt_at=now)
        if not claimed:
            # guard: unscoped-ok: the single poll-state row, read for the wait time only
            last = ReleasePollState.objects.filter(pk=1).values_list("last_attempt_at", flat=True).get()
            raise CoolingDown(max(1, int((last + COOLDOWN - now).total_seconds()) + 1))
        if _is_staff(actor):
            rbac.require_session(actor, request)
    return now


def _state_of(claimed_at):
    """The poll-state row, only while no newer poll has claimed it: an older poll finishing late changes no state."""
    # guard: unscoped-ok: the single poll-state row
    rows = ReleasePollState.objects.filter(pk=1)
    return rows if claimed_at is None else rows.filter(last_attempt_at=claimed_at)


def _failed(code: str, claimed_at=None) -> None:
    with transaction.atomic():
        _state_of(claimed_at).update(last_error_code=code, consecutive_failures=F("consecutive_failures") + 1)
    logger.warning("release poll failed: %s", code)  # the fixed code only


def _insert(entry: github.Entry) -> Release | None:
    """The new row, or None when the tag exists (inserted earlier, or by a concurrent poll that committed first)."""
    try:
        with transaction.atomic():  # a savepoint: a unique conflict does not break the poll's transaction
            return Release.objects.create(
                tag=entry.tag,
                commit_sha=entry.commit_sha,
                published_at=entry.published_at,
                prerelease=entry.prerelease,
                html_url=entry.html_url,
            )
    except IntegrityError:
        return None


def record_releases(fetched: github.Fetched, actor, request=None, claimed_at=None) -> Outcome:
    """Step 3 of a poll: records what was fetched. Idempotent; safe against a concurrent poll."""
    from . import auto_mirror, tasks  # here: both import the mirror's modules, which the poll itself never needs

    new = unchanged = alerts = 0
    moved: list = []
    rows: list[Release] = []  # every row this poll holds locked (inserted, or re-read with its lock) but a moved tag
    inserted_ids: set = set()
    with transaction.atomic():
        for entry in fetched.entries:  # ascending tag order (github.fetch sorts them): step 2c
            inserted = _insert(entry)
            if inserted is not None:
                new += 1
                rows.append(inserted)
                inserted_ids.add(inserted.pk)
                continue
            # guard: unscoped-ok: the poll compares every recorded tag; the row lock keeps the compare-and-flag atomic
            row = Release.objects.select_for_update(no_key=True).get(tag=entry.tag)
            if row.commit_sha == entry.commit_sha:
                unchanged += 1
                rows.append(row)
                continue
            alerts += 1  # the tag now points at another commit: keep the first sha, raise the alert
            if not row.integrity_alert:
                row.integrity_alert = True
                row.version += 1
                row.save(update_fields=["integrity_alert", "version", "updated_at"])
                moved.append(row.pk)
        auto = auto_mirror.decide(rows, inserted_ids)
        _state_of(claimed_at).update(  # the single poll-state row, after the release rows (step 2c)
            last_success_at=timezone.now(),
            last_error_code=ReleasePollState.ErrorCode.NONE,
            consecutive_failures=0,
            releases_seen=len(fetched.entries),
        )
        outcome = Outcome(new, unchanged, fetched.ignored, alerts)
        for row in auto.skipped:  # no usable release key: a warning per new stable release, once
            auto_mirror.alert_skipped(row, auto.key_state)
        # the audit events come last: no row is locked after the audit head (DEVELOPMENT.md, "Lock order")
        for pk in moved:
            audit.record(
                "release.tag_moved",
                actor=actor,
                target_type="release",
                target_id=pk,
                request=request,
                details={"release_id": str(pk), "fields": ["commit_sha"]},
            )
        for row in auto.queued:
            audit.record(
                "release.mirror_requested",
                actor=SYSTEM,
                target_type="release",
                target_id=row.pk,
                details={"release_id": str(row.pk), "tag": row.tag},
            )
            # robust: a broker error is logged, not raised into the poll; the sweep answers the queue mark it leaves
            transaction.on_commit(lambda release_id=str(row.pk): tasks.mirror_release.delay(release_id), robust=True)
        audit.record(
            "release.poll",
            actor=actor,
            target_type="release_poll",
            target_id=1,
            request=request,
            details=outcome.as_details(),
        )
    return outcome


@audit.refusals("release.poll", target_type="release_poll")
def poll(actor, request=None) -> Outcome:
    """A poll: by a staff user with ``releases.manage`` (the API), ``"host"`` (the command) or ``"system"`` (beat)."""
    claimed_at = _claim(actor, request)
    try:
        fetched = github.fetch()
    except github.FetchError as exc:
        _failed(exc.code, claimed_at)
        raise PollFailed(exc.code) from None
    return record_releases(fetched, actor, request, claimed_at)


# --- withdraw and restore ---------------------------------------------------------------------------------------------


def _set_withdrawn(actor, release: Release, version, request, *, withdrawn: bool) -> Release:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "releases.manage")
        # guard: unscoped-ok: the release the view found through for_user, locked (step 2c)
        release = Release.objects.select_for_update(no_key=True).filter(pk=release.pk).first()
        if release is None:
            raise NotFound("This release no longer exists.", "not_found")
        _check_version(version, release.version)
        if release.withdrawn == withdrawn:
            raise Conflict(
                "The release is already withdrawn." if withdrawn else "The release is not withdrawn.",
                "already_withdrawn" if withdrawn else "not_withdrawn",
            )
        rbac.require_session(actor, request)
        release.withdrawn = withdrawn
        release.version += 1
        release.save(update_fields=["withdrawn", "version", "updated_at"])
        if withdrawn:
            audit.record(
                "release.withdraw",
                actor=actor,
                target_type="release",
                target_id=release.pk,
                request=request,
                details={"release_id": str(release.pk)},
            )
        else:
            audit.record(
                "release.restore",
                actor=actor,
                target_type="release",
                target_id=release.pk,
                request=request,
                details={"release_id": str(release.pk)},
            )
    return release


@audit.refusals("release.withdraw", target_type="release", target_arg="release")
def withdraw(actor, release: Release, *, version: int | None, request=None) -> Release:
    return _set_withdrawn(actor, release, version, request, withdrawn=True)


@audit.refusals("release.restore", target_type="release", target_arg="release")
def restore(actor, release: Release, *, version: int | None, request=None) -> Release:
    return _set_withdrawn(actor, release, version, request, withdrawn=False)


# --- GAP 4: a release's server scripts (docs/design/prepare-server.md §2) ---------------------------------------------
# The one way other apps reach them: deployments (the default worker's fetch) and remote (the ssh-worker's check).

ScriptsRefused = server_scripts.Refused
ScriptsListed = server_scripts.Listed
SCRIPTS_PREFIX = server_scripts.PREFIX
listed_server_scripts = server_scripts.listed
usable_for_prepare = server_files.usable
check_server_script = server_scripts.check_file
check_server_scripts = server_scripts.check_all
FetchError = github.FetchError


def fetch_server_script(listing: server_scripts.Listed, name: str) -> bytes:
    """One listed script from the release's commit (``github.fetch_file``), checked against its signed sha256."""
    content = github.fetch_file(listing.git_sha, server_scripts.PREFIX + name)
    server_scripts.check_file(listing, name, content)
    return content


listed_server_files = server_files.listed  # the files a release's server-app.sh installs, or None (before v1.3.1)


def fetch_server_file(listing: server_scripts.Listed, role: str, path: str) -> bytes:
    """One listed file from the release's commit, checked against its signed sha256."""
    content = github.fetch_file(listing.git_sha, path)
    server_scripts.check_file(listing, role, content)
    return content


# --- whether a release may be deployed (releases.readiness): the list and the deploy pre-checks share one rule ------

NOT_BUILT = readiness.NOT_BUILT
release_refusal = readiness.refusal
mirrored_images = readiness.images
built_for = readiness.built_for
