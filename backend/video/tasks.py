"""Celery tasks of video, on the default worker. The ssh-worker's are in ``remote.video_jobs`` and
``remote.video_setup_jobs``."""

from celery import shared_task

from . import library_jobs, library_setup, usage


@shared_task(ignore_result=True)
def library_tick() -> None:
    """Beat, every minute: erases pasted keys past their time, ends the library jobs past their
    deadline and puts the ended ones in the audit log.
    Then opens and closes the alerts about libraries whose use nobody reads."""
    try:
        library_setup.tick()  # first: a pasted key must not outlive its time because of anything below
    finally:  # none stops another
        try:
            library_jobs.tick()
        finally:
            usage.watch()
