"""Development only: fill the database with the invented demo fleet of ``monitoring.demo`` so the status pages can be
shown before any real agent reports (docs/DEVELOPMENT.md, "Status pages demo").

Refused unless ``DEBUG`` is on and the settings are not the production ones. Also refused, with nothing written, when
a client or server with one of the demo's names exists without the demo's mark (``demo.MARK`` in its notes): it never
overwrites a row it did not create. Running it again replaces the demo's own rows (nothing is duplicated).
It creates no user and no password: sign in with your own account. It sets each demo client's business source by the
app's own rule (audited as the system) and writes 30 days of business numbers for every client that has one.
``--follow`` keeps adding one minute of monitoring data a minute, so the values stay fresh while the page is shown
(stop it with Ctrl-C); the business numbers stay as seeded.
"""

import argparse
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from monitoring import demo


def allowed() -> bool:
    module = getattr(settings, "SETTINGS_MODULE", "") or ""
    return bool(settings.DEBUG) and not module.endswith(".prod")


class Command(BaseCommand):
    help = "Development only: seed an invented fleet for the status pages (refused unless DEBUG is on)."

    def add_arguments(self, parser):
        parser.add_argument("--follow", action="store_true", help="add one minute of data every minute")
        parser.add_argument("--minutes", type=int, default=0, help=argparse.SUPPRESS)  # tests: stop after this many

    def handle(self, *args, follow=False, minutes=0, **options):
        if not allowed():
            raise CommandError(
                "seed_status_demo runs only in development: DJANGO_DEBUG must be on and the settings must not be "
                "the production ones. Nothing was written."
            )
        try:
            seeded = demo.seed()
        except demo.Unmarked as exc:
            raise CommandError(
                "seed_status_demo writes only rows it created, and these exist without its mark: "
                f"{', '.join(exc.names)}. Rename or remove them first. Nothing was written."
            ) from None
        days = sum(seeded.business.values())
        self.stdout.write(
            f"Seeded {len(seeded.servers)} demo servers of {len(seeded.clients)} demo clients, and {days} days of "
            f"business numbers for {len(seeded.business)} of them. Open /fleet/status or /business in the panel."
        )
        if not follow:
            return
        self.stdout.write("Adding a minute of data every minute; Ctrl-C to stop.")
        rounds = 0
        try:
            while minutes == 0 or rounds < minutes:
                time.sleep(60 if minutes == 0 else 0)
                demo.tick()
                rounds += 1
        except KeyboardInterrupt:
            self.stdout.write("Stopped.")
