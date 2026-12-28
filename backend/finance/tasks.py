"""Celery tasks of finance. Arguments are ids only (ARCHITECTURE.md §3)."""

from celery import shared_task

from . import charges, corrections, invoices, monthly, sales_reconciliation, server_costs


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


@shared_task(ignore_result=True)
def generate_invoice_drafts() -> None:
    """Beat, on the 3rd of each month at 06:00 (Cairo): one draft per client for the month that just closed
    (design/finance.md §4.1). Idempotent: an issued invoice and an adjusted draft are left as they are."""
    invoices.generate_drafts()


@shared_task(ignore_result=True)
def sweep_overdue_invoices() -> None:
    """Beat, daily (Cairo): issued invoices whose due date has passed become overdue (design/finance.md §4.5), with
    the "invoice overdue" warning and, from the Settings' overdue days, the suspension proposal to Owners (§5; F6)."""
    invoices.sweep_overdue()


@shared_task(ignore_result=True)
def sweep_waiting_charges() -> None:
    """Beat, daily (Cairo): the "service charge waits for a contract" alert, opened or cleared for each client
    (design/finance.md §4.6)."""
    charges.sweep_waiting()


@shared_task(ignore_result=True)
def reconcile_sales() -> None:
    """Beat, every 5 minutes: compares each month's current sales totals again, so a report that arrived before its
    events is compared once they are here, or alerts after an hour. Idempotent; nothing is corrected."""
    sales_reconciliation.evaluate_all()


@shared_task(ignore_result=True)
def check_invoice_corrections() -> None:
    """Beat, every 15 minutes: issued invoices whose month has newer numbers since (design/finance.md §2.4). Idempotent;
    no invoice, draft or amount is changed."""
    corrections.evaluate_all()
