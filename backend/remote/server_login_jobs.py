"""The ssh-worker's reads and changes of whose key may log in to a server (``deployments.server_logins``), on the
``ssh`` queue only. The argument is the job's id, nothing else; no result. Nothing here retries."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

LIMIT = services.TIMEOUTS[RemoteAction.ACCESS_ADD] + 60


@shared_task(ignore_result=True, soft_time_limit=LIMIT, time_limit=LIMIT + 60)
def run(job_id: str) -> None:
    logins = deployments.server_logins
    claim = logins.claim(job_id)
    if claim is None:
        return
    session = {"show": services.access_show, "add": services.access_add, "remove": services.access_remove}[claim.action]
    outcome, refusal = None, ""
    try:
        outcome = session(claim.server_id, claim.job_id)
    except services.RemoteRefused as exc:  # refused before or at the connection: nothing ran
        refusal = exc.code
    except Exception as exc:  # the soft time limit or a worker error: never assumed done, never assumed not done
        logger.error("server login job %s stopped in the worker (%s)", claim.job_id, type(exc).__name__)
        refusal = "worker_error"
    logins.record(claim.job_id, outcome, refusal=refusal)
