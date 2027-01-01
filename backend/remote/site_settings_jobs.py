"""The ssh-worker's reads and changes of a client site's contact and payment values (``deployments.site_settings``,
``deployments.site_changes``), on the ``ssh`` queue only. The argument is the job's id, nothing else; no result. Nothing
here retries."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

SHOW_LIMIT = services.TIMEOUTS[RemoteAction.CLIENT_CONFIG_SHOW] + 60
SET_LIMIT = SHOW_LIMIT + services.TIMEOUTS[RemoteAction.CLIENT_CONFIG_CHANGE] + 60


def _call(claim, session):
    """The session's outcome, or the panel's own code for why there is none."""
    try:
        return session(claim.server_id, claim.job_id), ""
    except services.RemoteRefused as exc:  # refused before or at the connection: nothing ran
        return None, exc.code
    except Exception as exc:  # the soft time limit or a worker error: never assumed done, never assumed not done
        logger.error("site settings job %s stopped in the worker (%s)", claim.job_id, type(exc).__name__)
        return None, "worker_error"


@shared_task(ignore_result=True, soft_time_limit=SHOW_LIMIT, time_limit=SHOW_LIMIT + 60)
def show(job_id: str) -> None:
    settings = deployments.site_settings
    claim = settings.claim(job_id)
    if claim is None:
        return
    outcome, refusal = _call(claim, services.client_config_show)
    settings.record(claim.job_id, outcome, refusal=refusal)


@shared_task(ignore_result=True, soft_time_limit=SET_LIMIT, time_limit=SET_LIMIT + 60)
def change(job_id: str) -> None:
    changes = deployments.site_changes
    claim = changes.claim(job_id)
    if claim is None:
        return
    outcome, refusal = _call(claim, services.client_config_show)
    if changes.prepare(claim.job_id, outcome, refusal=refusal):
        outcome, refusal = _call(claim, services.client_config_change)
        changes.record(claim.job_id, outcome, refusal=refusal)
