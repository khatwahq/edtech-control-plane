"""Celery tasks of notifications. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def deliver(notification_id: str) -> None:
    """Queued after the commit that wrote the row: sends it now. If this task is lost, ``deliver_due`` sends it."""
    services.deliver(notification_id)


@shared_task(ignore_result=True)
def deliver_due() -> None:
    """Beat, every minute: every pending notification that is due (new rows whose task was lost, and retries)."""
    services.deliver_due()


@shared_task(ignore_result=True)
def send_audit_anchor() -> None:
    """Beat, daily: the audit chain head to Telegram (once per day)."""
    services.queue_audit_anchor()
