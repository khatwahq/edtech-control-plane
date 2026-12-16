"""The ssh-worker's "prepare a new server" tasks (GAP 4, docs/design/prepare-server.md), on the ``ssh`` queue only.

The argument is the prepare's id, nothing else; no result (``ignore_result``). ``deployments.provisioning`` claims the
step (re-validating it) and records what happened; this module only calls ``remote.services``:

- ``scan``: the host key the server presents (no login, nothing runs);
- ``run``: the release's checked scripts on stdin and ``edtech-ops-setup.sh`` as root with the provisioning key; when
  the setup ended ``ok``, the same job removes the panel's root key line at once (``close``'s work);
- ``close``: that removal again, when the Owner asks (``key_left``).
"""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

RUN_SOFT_LIMIT = services.TIMEOUTS[RemoteAction.PREPARE] + services.TIMEOUTS[RemoteAction.PREPARE_CLOSE] + 2 * 60
CLOSE_SOFT_LIMIT = services.TIMEOUTS[RemoteAction.PREPARE_CLOSE] + 60


@shared_task(ignore_result=True, soft_time_limit=120, time_limit=180)
def scan(prepare_id: str) -> None:
    claim = deployments.prepare.claim_scan(prepare_id)
    if claim is None:
        return
    try:
        presented = services.prepare_scan(claim.server_id, claim.prepare_id)
    except services.RemoteRefused as exc:
        deployments.prepare.record_scan(claim.prepare_id, None, refusal=exc.code)
        return
    except Exception as exc:  # a scan changes nothing: a failure here is a failed scan
        logger.error("host-key scan of prepare %s failed in the worker (%s)", claim.prepare_id, type(exc).__name__)
        deployments.prepare.record_scan(claim.prepare_id, None, refusal="worker_error")
        return
    deployments.prepare.record_scan(claim.prepare_id, presented)


def _close(prepare_id) -> None:
    claim = deployments.prepare.claim_close(prepare_id)
    if claim is None:
        return
    removed, refusal = False, ""
    try:
        removed = services.prepare_close(claim.server_id, claim.prepare_id)
    except Exception as exc:  # never assumed removed
        logger.error("key removal of prepare %s stopped in the worker (%s)", claim.prepare_id, type(exc).__name__)
        refusal = "worker_error"
    deployments.prepare.record_close(claim.prepare_id, removed, refusal=refusal)


@shared_task(ignore_result=True, soft_time_limit=RUN_SOFT_LIMIT, time_limit=RUN_SOFT_LIMIT + 60)
def run(prepare_id: str) -> None:
    claim = deployments.prepare.claim_run(prepare_id)
    if claim is None:
        return
    outcome, refusal = None, ""
    try:
        outcome = services.prepare(claim.server_id, claim.prepare_id, claim.release_id)
    except services.RemoteRefused as exc:  # refused before or at the connection: nothing ran
        refusal = exc.code
    except Exception as exc:  # the soft time limit or a worker error: never assumed done
        logger.error("prepare %s stopped in the worker (%s)", claim.prepare_id, type(exc).__name__)
        refusal = "worker_error"
    if deployments.prepare.record_run(claim.prepare_id, outcome, refusal=refusal):
        _close(claim.prepare_id)


@shared_task(ignore_result=True, soft_time_limit=CLOSE_SOFT_LIMIT, time_limit=CLOSE_SOFT_LIMIT + 60)
def close(prepare_id: str) -> None:
    _close(prepare_id)
