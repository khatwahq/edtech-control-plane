"""Records every linked client's usage in its current cycle (``aireviewer.services.snapshot_usage``).

Run from cron **in the web container** (deploy/RUNBOOK.md step 16b): only web holds the service's admin key
(decision 52), so this is not a Celery task. Safe to run as often as wanted. Prints counts and error codes only.

Then it checks the providers' monthly budgets, their wallets and Azure's free minutes (``aireviewer.providers``,
``aireviewer.wallets``, ``aireviewer.free_tier``). The exit code and the
summary line are the snapshot's alone: a check that failed adds one line on stderr and changes neither."""

from django.core.management.base import BaseCommand, CommandError

from aireviewer import free_tier, providers, services, wallets


class Command(BaseCommand):
    help = "Record the AI Speaking Reviewer usage of every linked client."

    def handle(self, *args, **options):
        if not services.enabled():
            self.stdout.write("ai usage snapshot: the integration is off here, nothing read")
            return
        added, unchanged, failed = services.snapshot_usage()
        problem = providers.check_budgets_quietly()
        if problem:
            self.stderr.write(f"ai budget check: failed ({problem})")
        problem = wallets.check_quietly()
        if problem:
            self.stderr.write(f"ai wallet check: failed ({problem})")
        problem = free_tier.check_quietly()
        if problem:
            self.stderr.write(f"ai free tier check: failed ({problem})")
        summary = f"ai usage snapshot: {added} recorded, {unchanged} unchanged, {len(failed)} failed"
        if failed:
            raise CommandError(f"{summary} ({', '.join(sorted(set(failed)))})")
        self.stdout.write(summary)
