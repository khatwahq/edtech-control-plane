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

While it runs, the parsed steps are saved as they arrive, for the page only (``remote.live_steps``): never waited for,
its errors logged and ignored, and replaced by ``record_run`` with the steps of the whole output.

**A first gated deploy** (GAP 11b, docs/design/first-gated-deploy.md §4 step 6): when the run ended ``deployed``, the
same job then installs the deployment's features file (``deployments.record_run`` queued the one ``first_deploy``
delivery; :func:`remote.feature_jobs.install` claims, sends and records it here, at once). An error on the way is
recorded at once (``deployments.first_gated_install_failed``), with the critical alert. No
second person's action: the Owner's step-up at the request covered both.

The password is a local variable of :func:`run` only: never a task argument or result, a log line, a database value
or an exception's text, on every path, a server that echoes it back included (tests/deployments/test_leak.py)."""

from __future__ import annotations

import logging

from celery import shared_task

from deployments import services as deployments

from . import feature_jobs, live_steps, registry, services
from .actions import RemoteAction

logger = logging.getLogger(__name__)

# after the transport's own 25 min timeout, and the 2 min of a first gated deploy's features install (GAP 11b)
RUN_SOFT_LIMIT = services.TIMEOUTS[RemoteAction.DEPLOY] + services.TIMEOUTS[RemoteAction.INSTALL_FEATURES] + 2 * 60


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
    live = live_steps.LiveSteps(claim.deployment_id)
    try:
        password = registry.set_password(claim.slug)
        outcome = services.deploy(claim.server_id, claim.release_id, password, on_output=live.feed)
    except registry.RegistryRefused as exc:  # nothing ran (set_password revokes what it set itself)
        refusal = f"registry_{exc.code}"[:48]
    except services.RemoteRefused as exc:  # refused before the connection: nothing ran
        refusal = exc.code
    except Exception as exc:  # the soft time limit or a worker error during the run: unknown, never assumed
        logger.error("run of deployment %s stopped in the worker (%s)", claim.deployment_id, type(exc).__name__)
    finally:
        live.close()  # never waits
        if password is not None:
            revoked = _revoke(claim.slug, password)
        password = None
    deployments.record_run(claim.deployment_id, outcome, refusal=refusal, revoked=revoked)
    _first_gated_install(claim.deployment_id)


def _first_gated_install(deployment_id) -> None:
    """GAP 11b: a first gated deploy that ended ``deployed`` installs its features file now, in this job (``record_run``
    queued its delivery). An error here is recorded at once, with the critical alert, never only logged."""
    try:
        delivery_id = deployments.start_first_gated_delivery(deployment_id)
        if delivery_id is not None:
            feature_jobs.install(str(delivery_id))
    except Exception as exc:
        logger.error("deployment %s: its features install did not run (%s)", deployment_id, type(exc).__name__)
        try:
            deployments.first_gated_install_failed(deployment_id)
        except Exception as again:  # the tick still fails the queued delivery (never_started), with the alert
            logger.error("deployment %s: the failed install was not recorded (%s)", deployment_id, type(again).__name__)
