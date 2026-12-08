"""Celery tasks of deployments, on the default worker (never the ssh-worker: they write the audit chain and open
alerts). Arguments are ids only; no results. The ssh-worker's tasks are ``remote.deploy_jobs``."""

from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def chain_events() -> None:
    """Sent by the ssh-worker at commit (and run by every tick): its deploy events become audit events and alerts."""
    services.chain_events()


@shared_task(ignore_result=True)
def tick() -> None:
    """Beat, every minute: chain the events, expire unconfirmed deployments, verify, observe unknown ones."""
    services.tick()
