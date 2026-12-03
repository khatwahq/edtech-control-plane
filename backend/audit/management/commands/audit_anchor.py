"""Prints ONE line, ``seq=<n> at=<UTC time> head=<hash>``: the chain head to store OFF this server (SECURITY §7).
Later events chain from it, so a host-level rewrite of anything up to that seq no longer matches the stored line.
A Telegram sink for this line arrives with the Phase 3 alerts (PHASES.md)."""

from django.core.management.base import BaseCommand

from audit import services


class Command(BaseCommand):
    help = "Print the audit chain head (seq, UTC time, hash) to store off the server."

    def handle(self, *args, **options):
        self.stdout.write(services.anchor_line())
