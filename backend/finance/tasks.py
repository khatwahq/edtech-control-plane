"""Celery tasks of finance. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import server_costs


@shared_task(ignore_result=True)
def compute_server_cost_months() -> None:
    """Beat, on the 2nd of each month (Cairo): every server's cost for the month that just closed (design/finance.md
    §1.6). A re-run replaces the month's rows, so a second run the same day changes nothing."""
    server_costs.compute_month(server_costs.last_closed_month(), actor="system")
