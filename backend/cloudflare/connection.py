"""Settings, Integrations, Cloudflare (decision 50): "Test connection", its last result, and how many zones are set up.

The web side only records that an Owner asked and queues the task: it has no token and never calls Cloudflare. The
default worker, the only process with the token, runs :func:`run`: reads only, and it stores one fixed code and the
time. The task's argument is the request's random id.

A result speaks for the token and account it was made with. The worker keeps their keyed fingerprint beside it, and its
timed job (``services.tick``, every five minutes) drops the result once they were replaced: "not tested" again. While
a worker with the old token still runs beside the new one, either may drop the other's result; the next test settles it.

``ok`` says that Cloudflare calls the token active and that it may read the account's zones (and the DNS records of one,
when there is one). Whether it may also WRITE them cannot be known without a write, so it is not claimed.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from audit import services as audit
from rbac import services as rbac

from . import services
from .api import ApiError, Cloudflare, setup_mark
from .exceptions import Conflict
from .models import ConnectionTest, DomainSetup

logger = logging.getLogger(__name__)

TASK = "cloudflare.tasks.test_connection"
# A message waits at most EXPIRES, then a run takes at most HARD_LIMIT; both together are under STUCK, so a test that
# counts as unanswered can no longer be running when it is asked for again.
EXPIRES = timedelta(minutes=2)
SOFT_LIMIT = timedelta(seconds=80)
HARD_LIMIT = timedelta(seconds=90)
STUCK = timedelta(minutes=5)

OK = "ok"
NO_ANSWER = "no_answer"  # never stored: a request the worker did not finish in time
RESULTS = (
    OK,
    "not_configured",  # the worker has no usable token
    "token_rejected",  # Cloudflare does not accept it
    "token_inactive",  # accepted, but disabled or expired
    "zones_refused",  # active, but it may not read the account's zones
    "dns_refused",  # it may not read DNS records
    "rate_limited",
    "network",
    "bad_response",
    "timeout",
    "worker_error",
)
REFUSED = ("unauthorized", "rejected")
S = ConnectionTest.State


def _busy(row: ConnectionTest) -> bool:
    return row.state != S.IDLE


def _overdue(row: ConnectionTest) -> bool:
    return _busy(row) and (row.requested_at is None or timezone.now() - row.requested_at >= STUCK)


def state() -> dict:
    """What the page shows. While a test runs, ``test`` is still the result before it."""
    # guard: unscoped-ok: the system's own single row, for an Owner (checked by the view)
    row = ConnectionTest.objects.filter(pk=1).first() or ConnectionTest()
    result, at = row.result, row.tested_at
    if _overdue(row):
        result, at = NO_ANSWER, row.requested_at
    if not services.enabled():
        status = "off"
    elif _busy(row) and not _overdue(row):
        status = "testing"
    elif not result:
        status = "not_tested"
    else:
        status = "connected" if result == OK else "failed"
    # guard: unscoped-ok: two counts for an Owner (checked by the view)
    zones = DomainSetup.objects.exclude(zone_id="").aggregate(
        set_up=Count("zone_id", distinct=True),
        active=Count("zone_id", distinct=True, filter=Q(zone_status=services.ACTIVE)),
    )
    return {"enabled": services.enabled(), "status": status, "test": {"code": result, "at": at}, "zones": zones}


def request_test(user, *, request=None) -> None:
    """An Owner asks for a test. It only reads at Cloudflare, so there is no step-up (as for a domain's "check")."""
    if not services.enabled():
        raise Conflict("Cloudflare is not set up on this panel.", "cloudflare_disabled")
    with transaction.atomic():
        user, _ = rbac.lock_actor(user)
        if not rbac.is_owner(user):
            raise rbac.Forbidden("Only an Owner can do this.", "owner_only")
        # guard: unscoped-ok: the system's own single row, written for an Owner
        ConnectionTest.objects.get_or_create(pk=1)
        # guard: unscoped-ok: the same row, locked
        row = ConnectionTest.objects.select_for_update().get(pk=1)
        if _busy(row) and not _overdue(row):
            raise Conflict("A test is still running: wait for it to finish.", "busy")
        rbac.require_session(user, request)
        if _overdue(row):  # the last test gave no answer: the result before it must not come back as today's
            row.result, row.tested_at, row.made_with = "", None, ""
        row.state, row.run, row.requested_at, row.requested_by = S.QUEUED, uuid.uuid4(), timezone.now(), user
        row.save()
        audit.record(
            "cloudflare.test_requested", actor=user, target_type="cloudflare_connection", target_id=1, request=request
        )
    # committed: the worker finds the request, and a message that cannot be sent is the caller's answer (not a hook's)
    _send(str(row.run))


def _send(run_id: str) -> None:
    from celery import current_app

    try:
        current_app.send_task(TASK, args=[run_id], expires=int(EXPIRES.total_seconds()))
    except Exception as exc:
        logger.error("cloudflare connection test not queued: %s", type(exc).__name__)  # never its text
        # guard: unscoped-ok: the request just made, which no worker will ever see
        ConnectionTest.objects.filter(pk=1, run=run_id, state=S.QUEUED).update(state=S.IDLE)
        raise Conflict("The test could not be started. Try again in a minute.", "not_started") from None


# --- the worker's side ---------------------------------------------------------------------------------------------


def run(run_id: str, api_factory=Cloudflare) -> None:
    """Runs one requested test, once: a second delivery, or a message of an older request, finds nothing to claim."""
    # guard: unscoped-ok: the worker claims the one request its message names
    mine = ConnectionTest.objects.filter(pk=1, run=run_id)
    if not mine.filter(state=S.QUEUED).update(state=S.RUNNING):
        return
    made_with = setup_mark(settings.CLOUDFLARE_ACCOUNT_ID)
    try:
        result = _test(api_factory, settings.CLOUDFLARE_ACCOUNT_ID)
    except SoftTimeLimitExceeded:
        result = "timeout"
    except Exception as exc:
        logger.error("cloudflare connection test failed: %s", type(exc).__name__)  # never its text
        result = "worker_error"
    with transaction.atomic():
        row = mine.select_for_update().filter(state=S.RUNNING).first()
        if row is None:
            return
        row.state, row.result, row.tested_at, row.made_with = S.IDLE, result, timezone.now(), made_with
        row.save()
        audit.record(
            "cloudflare.tested", actor=row.requested_by or "system", target_type="cloudflare_connection", target_id=1,
            details={"result": result},
        )  # fmt: skip


def forget_replaced() -> None:
    """The worker's timed job: a result made with another token or account says nothing about today's."""
    # guard: unscoped-ok: the system's own single row
    old = ConnectionTest.objects.filter(pk=1, state=S.IDLE).exclude(result="")
    old.exclude(made_with=setup_mark(settings.CLOUDFLARE_ACCOUNT_ID)).update(result="", tested_at=None, made_with="")


def _test(api_factory, account: str) -> str:
    refused = "token_rejected"
    try:
        api = api_factory()
        if api.verify_token(account) != "active":  # guard: not-a-secret: a status word, not the token
            return "token_inactive"
        refused = "zones_refused"
        zone = api.any_zone(account)
        refused = "dns_refused"
        if zone is not None:
            api.read_dns(zone)
    except ApiError as exc:
        reason = exc.code
        if reason in REFUSED:
            return refused
        return reason if reason in RESULTS else "worker_error"
    return OK
