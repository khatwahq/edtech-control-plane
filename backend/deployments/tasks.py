"""Celery tasks of deployments, on the default worker (never the ssh-worker: they write the audit chain and open
alerts). Arguments are ids only; no results. The ssh-worker's tasks are ``remote.deploy_jobs`` and
``remote.feature_jobs``."""

from celery import shared_task

from . import (
    delivery,
    endpoints,
    env_copies,
    golive,
    provisioning,
    purge,
    server_logins,
    services,
    site_changes,
    site_settings,
)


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


@shared_task(ignore_result=True, soft_time_limit=8 * 60, time_limit=9 * 60)
def prepare_fetch(prepare_id: str) -> None:
    """Sent at commit when an Owner runs a prepare (GAP 4): the release's server scripts, fetched from its commit and
    checked against the signed sha256 here, on the default worker (the one with the GitHub token); the ssh-worker's
    run follows."""
    provisioning.fetch(prepare_id)


@shared_task(ignore_result=True)
def prepare_tick() -> None:
    """Beat, every minute (GAP 4): a prepare step past its deadline ends; a root key left behind is followed."""
    provisioning.tick()


@shared_task(ignore_result=True)
def endpoints_tick() -> None:
    """Beat, every minute (GAP 15): a panel-endpoints job past its deadline ends ``timeout``."""
    endpoints.tick()


@shared_task(ignore_result=True)
def finish_golive(purge_id: str) -> None:
    """Sent when the last server of a demo purge is done: the client goes live, or stays in UAT and says why."""
    golive.finish(purge_id)


@shared_task(ignore_result=True)
def purge_tick() -> None:
    purge.tick()
    golive.watch()


@shared_task(ignore_result=True)
def site_settings_tick() -> None:
    """Beat, every minute: a read or a change of a site's contact and payment values past its deadline ends; a server
    whose last change is unclear is read again."""
    site_settings.tick()
    site_changes.tick()


@shared_task(ignore_result=True)
def server_logins_tick() -> None:
    """Beat, every minute: a read or a change of whose SSH key may log in past its deadline ends; a server whose last
    change is unclear is read again; the ends go into the audit log, and a removal that failed is an alert."""
    server_logins.tick()


@shared_task(ignore_result=True)
def env_copies_tick() -> None:
    """Beat, every minute: each server in service is asked for its sealed env files once a day, and soon after a job
    that changed them; the warning about a server that gives none."""
    env_copies.tick()
