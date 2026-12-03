"""Recomputes the audit chain from the genesis (or from ``--from-seq``) with every key of the DATA_KEK ring and
reports the first break. Exits non-zero on any break (SECURITY_AND_PERMISSIONS.md §7, DEVELOPMENT.md "Audit log")."""

from django.core.management.base import BaseCommand, CommandError

from audit import services


class Command(BaseCommand):
    help = "Verify the audit log's hash chain; exit 1 at the first broken seq."

    def add_arguments(self, parser):
        parser.add_argument("--from-seq", type=int, default=1, help="start here (the row before it is trusted)")
        parser.add_argument("--prev-hash", default=None, help="the trusted hash of seq FROM_SEQ - 1 (an anchor line)")

    def handle(self, *args, from_seq: int, prev_hash: str | None, **options):
        if from_seq < 1:
            raise CommandError("--from-seq starts at 1")
        report = services.verify_chain(from_seq, prev_hash)
        if not report.ok:
            first = report.breaks[0]
            raise CommandError(f"audit chain BROKEN at seq {first.seq}: {first.problem} ({report.checked} rows read)")
        self.stdout.write(f"audit chain OK: {report.checked} events checked, last seq {report.last_seq}")
