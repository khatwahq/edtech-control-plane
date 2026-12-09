"""``finance_cost_months --month YYYY-MM``: compute (or re-compute) every server's cost for one closed Cairo month now,
the manual run of the beat job of the 2nd (design/finance.md §1.6, PR F3):

    docker compose -f deploy/compose.prod.yml run --rm web python manage.py finance_cost_months --month 2026-11

The month's rows are replaced in one transaction. Audited as ``finance.cost_months_computed`` (actor host), with the
month and the number of rows. It prints the number of rows only, never an amount.
"""

from django.core.management.base import BaseCommand, CommandError

from ... import server_costs


class Command(BaseCommand):
    help = "Compute every server's cost for one closed month (Cairo), replacing that month's rows."

    def add_arguments(self, parser):
        parser.add_argument("--month", required=True, help="the month, YYYY-MM (it must have ended in Cairo)")

    def handle(self, *args, month, **options):
        try:
            first_day = server_costs.parse_month(month)
            rows = server_costs.compute_month(first_day, actor="host")
        except ValueError as error:  # a malformed month, or one not closed yet (MonthNotClosed)
            raise CommandError(str(error)) from None
        self.stdout.write(f"server cost for {first_day:%Y-%m}: {rows} row(s) written")
