"""Records every linked client's usage in its current cycle (``aireviewer.services.snapshot_usage``).

Run from cron **in the web container** (deploy/RUNBOOK.md step 16b): only web holds the service's admin key
(decision 52), so this is not a Celery task. Safe to run as often as wanted. Prints counts and error codes only."""

from django.core.management.base import BaseCommand, CommandError

from aireviewer import services


class Command(BaseCommand):
    help = "Record the AI Speaking Reviewer usage of every linked client."

    def handle(self, *args, **options):
        if not services.enabled():
            self.stdout.write("ai usage snapshot: the integration is off here, nothing read")
            return
        added, unchanged, failed = services.snapshot_usage()
        summary = f"ai usage snapshot: {added} recorded, {unchanged} unchanged, {len(failed)} failed"
        if failed:
            raise CommandError(f"{summary} ({', '.join(sorted(set(failed)))})")
        self.stdout.write(summary)
