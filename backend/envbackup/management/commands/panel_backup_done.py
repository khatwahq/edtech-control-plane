"""Run by deploy/scripts/backup.sh on the host after each verified backup: marks that the panel has one."""

from django.core.management.base import BaseCommand

from envbackup import panel_backup


class Command(BaseCommand):
    help = "Marks that the panel's database was backed up just now (deploy/scripts/backup.sh runs it)."

    def handle(self, *args, **options):
        panel_backup.done()
        self.stdout.write("marked")
