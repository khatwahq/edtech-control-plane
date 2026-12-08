"""Celery tasks of finance. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import monthly


@shared_task(ignore_result=True)
def check_monthly_reports() -> None:
    """Beat, hourly: the "monthly report missing" warning for each client whose last month's report has not arrived
    by the 3rd (Cairo; design/finance.md §2.5), for finance readers and Owners only."""
    monthly.check_missing()
