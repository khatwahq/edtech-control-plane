"""The default worker's tasks: the only process that holds CLOUDFLARE_API_TOKEN."""

from celery import shared_task

from . import services


@shared_task(
    name="cloudflare.tasks.run",
    ignore_result=True,
    soft_time_limit=int(services.SOFT_LIMIT.total_seconds()),
    time_limit=int(services.HARD_LIMIT.total_seconds()),
)
def run(pk: str) -> None:
    services.run(pk)


@shared_task(name="cloudflare.tasks.tick", ignore_result=True)
def tick() -> None:
    services.tick()
