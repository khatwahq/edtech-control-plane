"""Celery tasks of monitoring. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import provider_sync, services


@shared_task(ignore_result=True)
def probe_cycle() -> None:
    """Beat, every minute: probe every watched server, record its health and raise or clear its alerts."""
    services.run_cycle()


@shared_task(ignore_result=True)
def prune() -> None:
    """Beat, daily: blank the secret hash of report tokens revoked a year ago; no row is deleted (design §4)."""
    services.prune()


@shared_task(ignore_result=True)
def rollup() -> None:
    """Beat, hourly: MetricHour for the last hours and MetricDay for yesterday and today."""
    services.rollup()


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=270)
def read_provider() -> None:
    """Beat, every minute: read the tagged Contabo instances if a read is due (decision 49). Sends nothing while the
    Contabo settings are unset."""
    provider_sync.run()
