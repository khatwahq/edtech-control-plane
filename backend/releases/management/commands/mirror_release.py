"""Host command: mirror one release's images from GHCR into the panel's registry, by digest (decision 34;
releases.mirroring). Run it in the ``worker`` container, the one service with the GHCR credential and the ``mirror``
password (deploy/RUNBOOK.md):

    docker compose -f deploy/compose.prod.yml exec worker python manage.py mirror_release v1.2.0
"""

from django.core.management.base import BaseCommand, CommandError

from releases import mirror, mirroring
from releases.models import Release


class Command(BaseCommand):
    help = "Copy a release's images from the platform's GHCR namespace into the panel's registry, by digest."

    def add_arguments(self, parser):
        parser.add_argument("tag", help="the release tag, as the panel recorded it (vX.Y.Z)")

    def handle(self, *args, **options):
        # guard: unscoped-ok: a host command (no user); the release is named by its tag
        release = Release.objects.filter(tag=options["tag"]).first()
        if release is None:
            raise CommandError("no such release: poll first (python manage.py poll_releases)")
        try:
            outcome = mirroring.run(release.pk, mirroring.HOST)
        except mirroring.Refused as exc:
            kind = "REFUSED by a mirror rule (critical alert opened)" if exc.integrity else "refused"
            raise CommandError(f"{kind}: {exc.code}") from None  # a fixed code, never a response or a credential
        except mirror.MirrorError as exc:
            raise CommandError(f"failed: {exc.code}") from None
        self.stdout.write(
            f"mirrored {outcome.tag}: images={len(outcome.images)} copied={outcome.copied} "
            f"present={outcome.present} skipped_clients={outcome.skipped_clients}"
        )
