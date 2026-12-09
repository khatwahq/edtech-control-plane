"""``manage.py finance_verify_reports``: checks every stored monthly report again (design/finance.md §1.4, §9.1).

For each report: the payload's SHA-256, the Ed25519 signature with the key that signed it, the payload against the
row, and the accepted event in the hash-chained audit log. Prints ids, periods and problems only, never an amount.
Exits non-zero when any report fails. Reports signed by a key revoked since are listed, not failed."""

from django.core.management.base import BaseCommand, CommandError

from finance import monthly


class Command(BaseCommand):
    help = "Check every stored monthly report's hash, signature and audit event again."

    def handle(self, *args, **options):
        result = monthly.verify_stored()
        for line in result.failures:
            self.stderr.write(f"FAILED {line}")
        for report_id in result.revoked:
            self.stdout.write(f"signed by a revoked key: {report_id}")
        summary = f"{result.checked} monthly report(s) checked, {len(result.failures)} failed"
        if result.failures:
            raise CommandError(summary)
        self.stdout.write(f"OK: {summary}, {len(result.revoked)} signed by a revoked key")
