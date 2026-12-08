"""The ssh-worker's features delivery task (PR 3h; design/phase-3.md §3.6), on the ``ssh`` queue only.

The argument is the delivery's id, nothing else; no result (``ignore_result``). ``deployments.services`` claims the
delivery (re-validating everything, ARCHITECTURE.md §3) and records what happened from the installer's one result line;
this module only calls ``remote.services.install_features``. The file's bytes are read from the database by
``remote.services`` and go to stdin only: never a task argument or result, a log line or an exception's text."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

SOFT_LIMIT = services.TIMEOUTS[RemoteAction.INSTALL_FEATURES] + 60


@shared_task(ignore_result=True, soft_time_limit=SOFT_LIMIT, time_limit=SOFT_LIMIT + 60)
def install(delivery_id: str) -> None:
    claim = deployments.claim_delivery(delivery_id)
    if claim is None:
        return
    outcome, refusal = None, ""
    try:
        outcome = services.install_features(claim.server_id, claim.file_id)
    except services.RemoteRefused as exc:  # refused before or at the connection: nothing was installed
        refusal = exc.code
    except Exception as exc:  # the soft time limit or a worker error during the call: unknown, never assumed
        logger.error("features delivery %s stopped in the worker (%s)", claim.delivery_id, type(exc).__name__)
    deployments.record_delivery(claim.delivery_id, outcome, refusal=refusal)
