"""Celery tasks of monitoring. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def probe_cycle() -> None:
    """Beat, every minute: probe every watched server, record its health and raise or clear its alerts."""
    services.run_cycle()


@shared_task(ignore_result=True)
def prune() -> None:
    """Beat, daily: every monitoring table past its retention (design/observability.md §4)."""
    services.prune()


@shared_task(ignore_result=True)
def rollup() -> None:
    """Beat, hourly: MetricHour for the last hours and MetricDay for yesterday and today."""
    services.rollup()
