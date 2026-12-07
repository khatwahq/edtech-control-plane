"""Celery tasks of fleet. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def end_expired_maintenance() -> None:
    """Beat, every minute: maintenance windows past their planned end close, and their servers are ready again."""
    services.end_expired_maintenance()


@shared_task(ignore_result=True)
def settle_business_sources() -> None:
    """Beat, every 5 minutes: the business-source rule on every client that may need it (design/observability.md §7.3):
    a retired source is cleared, and a client without one gets its only ready server; also the backfill of old rows."""
    services.settle_business_sources()
