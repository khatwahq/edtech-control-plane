"""Celery tasks of fleet. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def end_expired_maintenance() -> None:
    """Beat, every minute: maintenance windows past their planned end close, and their servers are ready again."""
    services.end_expired_maintenance()
