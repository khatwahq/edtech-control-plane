"""Celery tasks of fleet. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def end_expired_maintenance() -> None:
    """Beat, every minute: maintenance windows past their planned end close, and their servers are ready again."""
    services.end_expired_maintenance()


@shared_task(ignore_result=True)
def settle_business_sources() -> None:
    """Beat, every 5 minutes: the business-source rule on every client that may need it (design/observability.md §7.3):
    a retired source is cleared, and a client without one gets its only server in service; also the backfill."""
    services.settle_business_sources()


@shared_task(ignore_result=True)
def destroy_expired_bootstrap_keys() -> None:
    """Beat, every 5 minutes: one-time bootstrap SSH keys past their 24 h are destroyed (WORKFLOWS.md §4)."""
    services.destroy_expired_bootstrap_keys()


@shared_task(ignore_result=True)
def chain_ssh_events() -> None:
    """Beat, every minute, and sent by the ssh-worker at commit: what the ssh-worker did becomes audit events, the
    critical host-key alert and the Owner notices (fleet.models.SshEvent). Runs in the default worker, never in the
    ssh-worker (which has no DATA_KEK)."""
    services.chain_ssh_events()
