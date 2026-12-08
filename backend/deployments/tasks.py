"""Celery tasks of deployments, on the default worker (never the ssh-worker: they write the audit chain and open
alerts). Arguments are ids only; no results. The ssh-worker's tasks are ``remote.deploy_jobs`` and
``remote.feature_jobs``."""

from celery import shared_task

from . import delivery, services


@shared_task(ignore_result=True)
def chain_events() -> None:
    """Sent by the ssh-worker at commit (and run by every tick): its deploy events become audit events and alerts."""
    services.chain_events()


@shared_task(ignore_result=True)
def tick() -> None:
    """Beat, every minute: chain the events, expire unconfirmed deployments, verify, observe unknown ones."""
    services.tick()


@shared_task(ignore_result=True)
def features_chain() -> None:
    """Sent by the ssh-worker at commit (and run by every features tick): its delivery events become audit events and
    alerts (PR 3h)."""
    delivery.chain_events()


@shared_task(ignore_result=True)
def features_tick() -> None:
    """Beat, every minute (PR 3h): chain the delivery events, end deliveries that wait too long, confirm lost ones from
    the server's report, deliver renewals and files signed after their hold (and retry renewals hourly), and the
    renewal alerts."""
    delivery.tick()
