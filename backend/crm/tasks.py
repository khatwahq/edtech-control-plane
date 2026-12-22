"""Celery tasks of crm. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import rotation


@shared_task(ignore_result=True)
def rotate_untouched() -> None:
    """Beat, every minute: the lead rotation's one sweep (docs/design/crm.md §12). Does nothing while it is switched
    off."""
    rotation.sweep()
