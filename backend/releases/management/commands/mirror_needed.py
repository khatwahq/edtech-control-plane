"""Host command: after the registry lost its images (a new server, a lost ``zot-data`` volume: deploy/RESTORE.md),
mirror again every release a client is pinned to or one of its servers runs. Run it in the ``worker`` container:

    docker compose -f deploy/compose.prod.yml exec worker python manage.py mirror_needed

One line per release; exit 1 if any was refused or failed (the others are still mirrored).
"""

from django.core.management.base import BaseCommand, CommandError

from releases import mirror, mirroring


class Command(BaseCommand):
    help = "Mirror every release a client is pinned to or a server runs (after a loss of the registry)."

    def add_arguments(self, parser):
        parser.add_argument("--list", action="store_true", help="only list the tags, mirror nothing")

    def handle(self, *args, **options):
        releases = mirroring.needed()
        if not releases:
            self.stdout.write("nothing needed: no client is pinned to a release and no server runs one")
            return
        problems = 0
        for release in releases:
            if options["list"]:
                self.stdout.write(release.tag)
                continue
            try:
                outcome = mirroring.run(release.pk, mirroring.HOST)
            except (mirroring.Refused, mirror.MirrorError) as exc:
                problems += 1
                self.stdout.write(f"{release.tag}: NOT mirrored ({exc.code})")
                continue
            self.stdout.write(f"{release.tag}: mirrored (copied={outcome.copied} present={outcome.present})")
        if problems:
            raise CommandError(f"{problems} of {len(releases)} release(s) not mirrored")
