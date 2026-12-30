"""The ssh-worker's "prepare a new server" tasks (GAP 4, docs/design/prepare-server.md), on the ``ssh`` queue only.

The argument is the prepare's id, nothing else; no result (``ignore_result``). ``deployments.provisioning`` claims the
step (re-validating it) and records what happened; this module only calls ``remote.services``:

- ``scan``: the host key the server presents (no login, nothing runs);
- ``run``: the release's checked scripts on stdin and, as root with the provisioning key, first the platform's
  ``server-baseline.sh --swap 4`` (GAP 4b), then, only when it ended ``ok``, ``edtech-ops-setup.sh``; then the steps
  of ``STAGES`` that the release brings (``server-app.sh``, ``server-env.sh``, ``server-sites.sh``,
  ``server-harden.sh``), each only when the one before ended ``ok``; when the last one did, the same job removes the
  panel's root key line at once (``close``'s work);
- ``make_keys``: the server's missing SSH keys, generated and encrypted here (no connection);
- ``close``: that removal again, when the Owner asks (``key_left``).
"""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments
from vault import services as vault

from . import keys, services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

RUN_SOFT_LIMIT = (
    services.TIMEOUTS[RemoteAction.PREPARE_BASELINE]
    + services.TIMEOUTS[RemoteAction.PREPARE]
    + services.TIMEOUTS[RemoteAction.PREPARE_APP]
    + services.TIMEOUTS[RemoteAction.PREPARE_ENV]
    + services.TIMEOUTS[RemoteAction.PREPARE_SITES]
    + services.TIMEOUTS[RemoteAction.PREPARE_PING]
    + services.TIMEOUTS[RemoteAction.PREPARE_HARDEN]
    + services.TIMEOUTS[RemoteAction.PREPARE_CLOSE]
    + 3 * 60
)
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


def _session(step, claim):
    """One root session (``services.prepare_baseline`` or ``services.prepare``): its outcome, or None and a code."""
    try:
        return step(claim.server_id, claim.prepare_id, claim.release_id), ""
    except services.RemoteRefused as exc:  # refused before or at the connection: nothing ran
        return None, exc.code
    except Exception as exc:  # the soft time limit or a worker error: never assumed done
        logger.error("prepare %s stopped in the worker (%s)", claim.prepare_id, type(exc).__name__)
        return None, "worker_error"


def _baseline(prepare_id) -> bool:
    """GAP 4b: the baseline first. True when it ended ``ok`` (or this attempt is already past it: a repeated task)."""
    claim = deployments.prepare.claim_baseline(prepare_id)
    if claim is None:
        return True  # not at the baseline: claim_run decides whether anything is left to do
    outcome, refusal = _session(services.prepare_baseline, claim)
    return deployments.prepare.record_baseline(claim.prepare_id, outcome, refusal=refusal)


# The root steps after the setup, in the order of ``deployments.provisioning.STAGES`` (a test compares them).
STAGES = {"app": "prepare_app", "env": "prepare_env", "sites": "prepare_sites", "harden": "prepare_harden"}


def _stage(prepare_id, name: str) -> bool:
    """One step after the setup. True when it ended ``ok``, or is not this prepare's (an older release)."""
    claim = deployments.prepare.claim_stage(prepare_id, name)
    if claim is None:
        return True  # not at this step: claim_close decides whether anything is left to do
    outcome, refusal = _session(getattr(services, STAGES[name]), claim)
    return deployments.prepare.record_stage(claim.prepare_id, name, outcome, refusal=refusal)


@shared_task(ignore_result=True, soft_time_limit=RUN_SOFT_LIMIT, time_limit=RUN_SOFT_LIMIT + 60)
def run(prepare_id: str) -> None:
    if not _baseline(prepare_id):
        return
    claim = deployments.prepare.claim_run(prepare_id)
    if claim is None:
        return
    outcome, refusal = _session(services.prepare, claim)
    if not deployments.prepare.record_run(claim.prepare_id, outcome, refusal=refusal):
        return
    if all(_stage(claim.prepare_id, name) for name in STAGES):
        _close(claim.prepare_id)


@shared_task(ignore_result=True, soft_time_limit=CLOSE_SOFT_LIMIT, time_limit=CLOSE_SOFT_LIMIT + 60)
def close(prepare_id: str) -> None:
    _close(prepare_id)


@shared_task(ignore_result=True, soft_time_limit=60, time_limit=90)
def make_keys(request_id: str) -> None:
    """Its argument is the key request's id. Nothing of a key is logged or returned."""
    if not vault.ssh_kek_configured():
        deployments.server_keys.fail(request_id, "not_ssh_worker")
        return
    try:
        deployments.server_keys.make(request_id, keys.generate)
    except Exception as exc:  # rolled back: no key was kept
        logger.error("SSH keys of request %s failed in the worker (%s)", request_id, type(exc).__name__)
        deployments.server_keys.fail(request_id, "worker_error")
