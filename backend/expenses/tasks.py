"""Celery tasks of expenses."""

from celery import shared_task

from . import reminders


@shared_task(ignore_result=True)
def remind_vendor_due() -> None:
    """Beat, daily (Cairo): the reminders before each vendor's due date, and after it when nothing was recorded."""
    reminders.remind()
