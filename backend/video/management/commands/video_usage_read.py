"""Reads and keeps the video use of every linked client (``video.usage_reader``).

Run hourly from cron **in the web container** (deploy/RUNBOOK.md step 16c): only web holds the credential it reads with,
so this is not a Celery task. Prints one line of counts and fixed codes. Exit 1: a library could not be read. Settings
that could not be read are named in the line and do not change the exit code."""

from django.core.management.base import BaseCommand, CommandError

from video import services, usage_client, usage_reader


def _codes(codes: list[str]) -> str:
    return f"{len(codes)} ({', '.join(sorted(set(codes)))})" if codes else "0"


class Command(BaseCommand):
    help = "Record the hosted-video use of every linked client."

    def handle(self, *args, **options):
        if not services.enabled():
            self.stdout.write("video usage: video billing is off here, nothing read")
            return
        if not usage_client.key_given():
            self.stdout.write(f"video usage: {usage_client.KEY_ENV} is not set here, nothing read")
            return
        report = usage_reader.run()
        if report is None:
            self.stdout.write("video usage: another run is still going, nothing read")
            return
        summary = (
            f"video usage: {report.read} read, {report.stored} rows stored, {report.without_storage} without storage, "
            f"{report.skipped} skipped, {report.finished} finished, {report.lowered} days lowered, "
            f"settings not read: {_codes(report.settings_failed)}, "
            f"failed: {_codes(report.failed)}"
        )
        if report.failed:
            raise CommandError(summary)
        self.stdout.write(summary)
