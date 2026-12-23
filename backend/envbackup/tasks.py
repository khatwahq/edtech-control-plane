from celery import shared_task

from . import services


@shared_task
def check_drills() -> None:
    services.check_drills()
