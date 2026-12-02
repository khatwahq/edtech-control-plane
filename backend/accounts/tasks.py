"""Celery tasks of accounts. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def send_password_reset(user_id: str) -> None:
    """Creates the reset link and emails it. A random id (unknown email) does nothing, by design."""
    services.send_password_reset_email(user_id)
