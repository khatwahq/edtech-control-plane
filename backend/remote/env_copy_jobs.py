"""The ssh-worker's fetch of a server's sealed env files (``deployments.env_copies``), on the ``ssh`` queue only. The
arguments are the row's id and the try's, nothing else; no result. Nothing here retries: the tick asks again."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

LIMIT = services.TIMEOUTS[RemoteAction.SERVER_ENV_SEAL] + 60


@shared_task(ignore_result=True, soft_time_limit=LIMIT, time_limit=LIMIT + 60)
def fetch(row_id: str, request: str) -> None:
    copies = deployments.env_copies
    claim = copies.claim(row_id, request)
    if claim is None:
        return
    try:
        outcome = services.server_env_seal(claim.server_id, claim.row_id)
    except services.RemoteRefused:  # refused before or at the connection: nothing ran
        outcome = None
    except Exception as exc:  # the soft time limit or a worker error; sealing again is harmless
        logger.error("the env copy fetch of server %s stopped in the worker (%s)", claim.server_id, type(exc).__name__)
        outcome = None
    copies.record(claim, outcome)
