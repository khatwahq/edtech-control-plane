"""The ssh-worker's panel-endpoints tasks (GAP 15, deployments.endpoints), on the ``ssh`` queue only.

The argument is the job's id, nothing else; no result (``ignore_result``). ``deployments.endpoints`` claims the job
(every check again, the values still the panel's own) and records what happened from the result line; this module only
calls ``remote.services``. Nothing here retries: a busy server (exit 3) is the Owner's to send again."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

SHOW_SOFT_LIMIT = services.TIMEOUTS[RemoteAction.ENDPOINTS_SHOW] + 60
SET_SOFT_LIMIT = services.TIMEOUTS[RemoteAction.ENDPOINTS_UPDATE] + 60


def _run(job_id: str, action: str, call) -> None:
    claim = deployments.endpoints.claim(job_id)
    if claim is None or claim.action != action:
        return
    outcome, refusal = None, ""
    try:
        outcome = call(claim.server_id, claim.job_id)
    except services.RemoteRefused as exc:  # refused before or at the connection: nothing ran
        refusal = exc.code
    except Exception as exc:  # the soft time limit or a worker error: never assumed done
        logger.error("endpoints job %s stopped in the worker (%s)", claim.job_id, type(exc).__name__)
        refusal = "worker_error"
    deployments.endpoints.record(claim.job_id, outcome, refusal=refusal)


@shared_task(ignore_result=True, soft_time_limit=SHOW_SOFT_LIMIT, time_limit=SHOW_SOFT_LIMIT + 60)
def show(job_id: str) -> None:
    _run(job_id, "show", services.endpoints_show)


@shared_task(ignore_result=True, soft_time_limit=SET_SOFT_LIMIT, time_limit=SET_SOFT_LIMIT + 60)
def update(job_id: str) -> None:
    _run(job_id, "set", services.endpoints_update)
