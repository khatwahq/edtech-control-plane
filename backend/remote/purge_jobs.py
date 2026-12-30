"""The ssh-worker's demo purge task (deployments.purge), on the ``ssh`` queue only.

The argument is the id of one server's row, nothing else; no result. ``ready``: ``set-stage check``, before anything is
deleted on any server; ``check``: the same, asked for by a person before go-live. ``run``, sent once every server is
ready: a dry run, the apply with its digest, then a dry run that must find nothing left. ``set_live``, sent once every
server is purged: ``set-stage live``.
``deployments.purge`` claims the row, reads each result line and keeps what happened; this module only calls
``remote.services``. Nothing here retries: the Owner asks for go-live again."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

DRY_RUN, APPLY = (services.TIMEOUTS[step] for step in (RemoteAction.PURGE_DEMO_DRY_RUN, RemoteAction.PURGE_DEMO_APPLY))
SOFT_LIMIT = 2 * DRY_RUN + APPLY + 120
    2 * services.TIMEOUTS[RemoteAction.PURGE_DEMO_DRY_RUN] + services.TIMEOUTS[RemoteAction.PURGE_DEMO_APPLY] + 120
)


def _call(claim, session):
    """The session's outcome, or the panel's own code for why there is none."""
    try:
        return session(claim.server_id, claim.row_id), ""
    except services.RemoteRefused as exc:  # refused before or at the connection: nothing ran
        return None, exc.code
    except Exception as exc:  # the soft time limit or a worker error: never assumed done
        logger.error("demo purge row %s stopped in the worker (%s)", claim.row_id, type(exc).__name__)
        return None, "worker_error"


CHECK_LIMIT = services.TIMEOUTS[RemoteAction.SET_STAGE_CHECK] + 60


@shared_task(ignore_result=True, soft_time_limit=CHECK_LIMIT, time_limit=CHECK_LIMIT + 60)
def check(row_id: str) -> None:
    purge = deployments.purge
    claim = purge.claim_check(row_id)
    if claim is None:
        return
    outcome, refusal = _call(claim, services.set_stage_check)
    purge.record_check(claim.row_id, outcome, refusal=refusal)


@shared_task(ignore_result=True, soft_time_limit=CHECK_LIMIT, time_limit=CHECK_LIMIT + 60)
def ready(row_id: str) -> None:
    purge = deployments.purge
    claim = purge.claim(row_id, ready=False)
    if claim is None:
        return
    outcome, refusal = _call(claim, services.set_stage_check)
    purge.record_ready(claim.row_id, outcome, refusal=refusal)


@shared_task(ignore_result=True, soft_time_limit=SOFT_LIMIT, time_limit=SOFT_LIMIT + 60)
def run(row_id: str) -> None:
    purge = deployments.purge
    claim = purge.claim(row_id)
    if claim is None:
        return
    outcome, refusal = _call(claim, services.purge_demo_dry_run)
    if purge.record_dry_run(claim.row_id, outcome, refusal=refusal):
        outcome, refusal = _call(claim, services.purge_demo_apply)
        if purge.record_apply(claim.row_id, outcome, refusal=refusal):
            outcome, refusal = _call(claim, services.purge_demo_dry_run)
            purge.record_left(claim.row_id, outcome, refusal=refusal)


@shared_task(
    ignore_result=True,
    soft_time_limit=services.TIMEOUTS[RemoteAction.SET_STAGE_LIVE] + 60,
    time_limit=services.TIMEOUTS[RemoteAction.SET_STAGE_LIVE] + 120,
)
def set_live(row_id: str) -> None:
    purge = deployments.purge
    claim = purge.claim(row_id, purged=True)
    if claim is None:
        return
    outcome, refusal = _call(claim, services.set_stage_live)
    purge.record_stage(claim.row_id, outcome, refusal=refusal)
