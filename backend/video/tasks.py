"""Celery tasks of video, on the default worker. The ssh-worker's one is ``remote.video_jobs``."""

from celery import shared_task

from . import library_jobs, usage


@shared_task(ignore_result=True)
def library_tick() -> None:
    """Beat, every minute: ends the library jobs past their deadline and puts the ended ones in the audit log.
    Then opens and closes the alerts about libraries whose use nobody reads."""
    try:
        library_jobs.tick()
    finally:  # neither stops the other
        usage.watch()
