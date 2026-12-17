"""Celery tasks of releases. Arguments are ids only (ARCHITECTURE.md §3)."""

import logging
from contextlib import suppress

from celery import shared_task

from onboarding import services as onboarding

from . import github, mirror, mirroring, services
from .exceptions import CoolingDown, NotFound, PollFailed

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def poll_releases() -> None:
    """Beat, hourly: the same poll as the command and the API, as ``system``; it queues the automatic mirror runs
    (releases.auto_mirror). A failure is recorded in the poll state (a fixed code); there is no retry until the next
    run."""
    with suppress(CoolingDown, PollFailed):
        services.poll(services.SYSTEM)


@shared_task(
    ignore_result=True,
    soft_time_limit=int(mirroring.SOFT_LIMIT.total_seconds()),
    time_limit=int(mirroring.HARD_LIMIT.total_seconds()),
)
def mirror_release(release_id: str) -> None:
    """The GHCR mirror of one release (releases.mirroring), on the default queue: the ``worker``, the one service with
    the GHCR credential and the registry's ``mirror`` password. The argument is the release id only; there is no
    result. Queued by the poll (releases.auto_mirror) or by "Mirror now" (``request_mirror``); with the release key
    pinned it mirrors a verified pair only (``signature_not_verified`` otherwise). A refusal or a failure is recorded
    (audit, alert, the release's ``mirror_state`` and ``mirror_error``) and not retried here: a holder of
    ``releases.manage`` asks again once the cause is fixed. The soft time limit (27 min) is such a failure
    (``time_limit``); a run the hard one (30 min) kills is failed by :func:`mirror_sweep`."""
    with suppress(mirroring.Refused, mirror.MirrorError, NotFound):
        mirroring.run(release_id, mirroring.SYSTEM, verified_only=True)


@shared_task(ignore_result=True)
def mirror_sweep() -> None:
    """Beat, every 5 minutes: a mirror run killed by the hard time limit becomes ``failed`` with the warning alert,
    and the run directories such runs left on the worker's tmpfs are removed (releases.mirroring.sweep)."""
    mirroring.sweep()


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=270)
def brand_edit_tick() -> None:
    """Beat, every minute, and asked for by name when an edit is requested or confirmed (W-2): the brand-edit bot
    (onboarding.brand_edits.tick) with the platform repository's client. While CLIENT_BRAND_EDIT is off it returns
    before any client is made: nothing reaches GitHub. An unusable setup (no token, no repository) is the fixed code
    ``not_configured``, logged, and the edits wait (each has its own deadline)."""
    if not onboarding.brand_edit_enabled():
        return
    try:
        repo = github.PlatformRepo()
    except github.FetchError as exc:
        logger.warning("brand edit bot: %s", exc.code)
        return
    onboarding.brand_edit_tick(repo)
