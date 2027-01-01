"""The ssh-worker's reads of a client site's contact and payment values (``deployments.site_settings``), on the ``ssh``
queue only. The argument is the job's id, nothing else; no result. Nothing here retries: a person reads again."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

SHOW_LIMIT = services.TIMEOUTS[RemoteAction.CLIENT_CONFIG_SHOW] + 60


@shared_task(ignore_result=True, soft_time_limit=SHOW_LIMIT, time_limit=SHOW_LIMIT + 60)
def show(job_id: str) -> None:
    settings = deployments.site_settings
    claim = settings.claim(job_id)
    if claim is None:
        return
    outcome, refusal = None, ""
    try:
        outcome = services.client_config_show(claim.server_id, claim.job_id)
    except services.RemoteRefused as exc:  # refused before or at the connection: nothing ran
        refusal = exc.code
    except Exception as exc:  # the soft time limit or a worker error
        logger.error("site settings job %s stopped in the worker (%s)", claim.job_id, type(exc).__name__)
        refusal = "worker_error"
    settings.record(claim.job_id, outcome, refusal=refusal)
