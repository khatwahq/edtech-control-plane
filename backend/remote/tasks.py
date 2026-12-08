"""Celery tasks of remote. Every one runs on the ``ssh`` queue (config/settings/base.py CELERY_TASK_ROUTES), so only in
the ssh-worker. No argument and no result: the registry's tasks read what they need themselves, and a password is never
a task argument or result (design/registry.md §1)."""

from __future__ import annotations

import logging

from celery import shared_task
from celery.signals import worker_ready

from . import registry

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def registry_sweep() -> None:
    """Beat, every minute: pull passwords past design/phase-3.md §5.2's deadline are revoked."""
    if registry.configured():
        registry.sweep()


@shared_task(ignore_result=True)
def registry_sync() -> None:
    """Beat, every 10 minutes, and sent at commit when a client is added, archived or restored: Zot's access rules and
    tag retention follow the clients."""
    if registry.configured():
        registry.sync_access()


@worker_ready.connect
def _sync_on_start(sender=None, **_kwargs) -> None:
    """The ssh-worker writes Zot's configuration when it starts, before Zot (which waits for it) reads it."""
    if not registry.configured():
        return
    try:
        registry.sync_access()
    except Exception as exc:  # the beat task retries; never stop the worker
        logger.error("registry: the access rules could not be written at start (%s)", type(exc).__name__)
