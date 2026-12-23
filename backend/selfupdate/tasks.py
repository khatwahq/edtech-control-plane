"""The default worker's task: the only process with the host's request folders."""

from celery import shared_task

from . import worker


@shared_task(name="selfupdate.tasks.tick", ignore_result=True)
def tick() -> None:
    worker.tick()
