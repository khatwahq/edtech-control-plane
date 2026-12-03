"""Celery tasks of releases. Arguments are ids only (ARCHITECTURE.md §3)."""

from contextlib import suppress

from celery import shared_task

from . import services
from .exceptions import CoolingDown, PollFailed


@shared_task(ignore_result=True)
def poll_releases() -> None:
    """Beat, daily: the same poll as the command and the API, as ``system``. A failure is recorded in the poll state
    (a fixed code); there is no retry until the next run."""
    with suppress(CoolingDown, PollFailed):
        services.poll(services.SYSTEM)
