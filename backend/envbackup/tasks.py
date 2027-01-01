from celery import shared_task

from . import panel_backup, services


@shared_task
def check_drills() -> None:
    services.check_drills()


@shared_task
def check_panel_backup() -> None:
    panel_backup.check()
