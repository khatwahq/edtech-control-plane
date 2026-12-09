"""Celery tasks of finance. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import monthly, server_costs


@shared_task(ignore_result=True)
def check_monthly_reports() -> None:
    """Beat, hourly: the "monthly report missing" warning for each client whose last month's report has not arrived
    by the 3rd (Cairo; design/finance.md §2.5), for finance readers and Owners only."""
    monthly.check_missing()


@shared_task(ignore_result=True)
def compute_server_cost_months() -> None:
    """Beat, on the 2nd of each month (Cairo): every server's cost for the month that just closed (design/finance.md
    §1.6). A re-run replaces the month's rows, so a second run the same day changes nothing."""
    server_costs.compute_month(server_costs.last_closed_month(), actor="system")
