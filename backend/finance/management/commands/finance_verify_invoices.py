"""``manage.py finance_verify_invoices``: checks every issued invoice and credit note again (design/finance.md §4.3,
§9.2).

For each: the snapshot's SHA-256 against the row, and the issuing event (``finance.invoice_issued`` or
``finance.credit_note_issued``) in the hash-chained audit log with the same hash. Prints numbers and problems only,
never an amount. Exits non-zero when any fails."""

from django.core.management.base import BaseCommand, CommandError

from finance import invoices


class Command(BaseCommand):
    help = "Check every issued invoice's and credit note's snapshot hash against the audit log again."

    def handle(self, *args, **options):
        result = invoices.verify_issued()
        for line in result.failures:
            self.stderr.write(f"FAILED {line}")
        summary = f"{result.checked} issued document(s) checked, {len(result.failures)} failed"
        if result.failures:
            raise CommandError(summary)
        self.stdout.write(f"OK: {summary}")
