"""The ssh-worker's deploy tasks (PR 3f): the deploy engine's dry-run and run, on the ``ssh`` queue only.

The argument is the deployment's id, nothing else; no result (``ignore_result``). ``deployments.services`` claims the
deployment (re-validating everything, ARCHITECTURE.md §3) and records what happened; this module only calls
``remote.services`` and, for a run, the registry writer:

1. ``registry.set_password(slug)``: a pull password for the client's account, made here, in this process;
2. ``services.deploy(server, release, password)``: sent on stdin, never anywhere else;
3. ``registry.revoke(slug, password)`` in ``finally``: **whatever the result**, a refusal, an exception or the soft
   time limit included. Its confirmation (Zot refuses the old password) is recorded as
   ``deployment.pull_password_revoked``; a revoke that is not confirmed opens a critical alert, and the registry's
   sweep revokes any password past design/phase-3.md §5.2's deadline (a SIGKILL skips ``finally``: the default
   worker's tick then finds the run with no result, records the revoke as not confirmed and opens the critical alert,
   which only a later confirmed revoke of the client's account resolves; ``deployments.services``).

The password is a local variable of :func:`run` only: never a task argument or result, a log line, a database value
or an exception's text, on every path, a server that echoes it back included (tests/deployments/test_leak.py)."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import registry, services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

RUN_SOFT_LIMIT = services.TIMEOUTS[RemoteAction.DEPLOY] + 2 * 60  # after the transport's own 25 min timeout


@shared_task(ignore_result=True)
def dry_run(deployment_id: str) -> None:
    claim = deployments.claim_dry_run(deployment_id)
    if claim is None:
        return
    try:
        outcome = services.dry_run(claim.server_id, claim.release_id)
    except services.RemoteRefused as exc:
        deployments.record_dry_run(claim.deployment_id, None, refusal=exc.code)
        return
    except Exception as exc:  # a dry-run changes nothing: a failure here is just a failed dry-run
        logger.error("dry-run of deployment %s failed in the worker (%s)", claim.deployment_id, type(exc).__name__)
        deployments.record_dry_run(claim.deployment_id, None, refusal="worker_error")
        return
    deployments.record_dry_run(claim.deployment_id, outcome)


def _revoke(slug: str, password: bytes) -> bool:
    try:
        registry.revoke(slug, password)
    except Exception as exc:  # recorded and alerted by the caller; the sweep retries
        logger.error("registry: the pull password of %s could not be confirmed revoked (%s)", slug, type(exc).__name__)
        return False
    return True


@shared_task(ignore_result=True, soft_time_limit=RUN_SOFT_LIMIT, time_limit=RUN_SOFT_LIMIT + 60)
def run(deployment_id: str) -> None:
    claim = deployments.claim_run(deployment_id)
    if claim is None:
        return
    outcome, refusal, revoked = None, "", None
    password = None
    try:
        password = registry.set_password(claim.slug)
        outcome = services.deploy(claim.server_id, claim.release_id, password)
    except registry.RegistryRefused as exc:  # nothing ran (set_password revokes what it set itself)
        refusal = f"registry_{exc.code}"[:48]
    except services.RemoteRefused as exc:  # refused before the connection: nothing ran
        refusal = exc.code
    except Exception as exc:  # the soft time limit or a worker error during the run: unknown, never assumed
        logger.error("run of deployment %s stopped in the worker (%s)", claim.deployment_id, type(exc).__name__)
    finally:
        if password is not None:
            revoked = _revoke(claim.slug, password)
        password = None
    deployments.record_run(claim.deployment_id, outcome, refusal=refusal, revoked=revoked)
