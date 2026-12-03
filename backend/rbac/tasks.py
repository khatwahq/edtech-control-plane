"""Celery tasks of rbac. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def record_effective_grants() -> None:
    """Beat: writes grant.became_effective once for each delayed grant whose 24 h have passed."""
    services.record_effective_grants()
