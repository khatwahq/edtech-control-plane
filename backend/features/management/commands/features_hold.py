"""``features_hold``: put clients on features hold (design/phase-3.md §3.5; deploy/RESTORE.md step 8a). A held client
gets no renewal and no change: only an explicit suspend or un-suspend is signed for it.

    docker compose -f deploy/compose.prod.yml run --rm signer python manage.py features_hold --all   # after a restore
    ... features_hold <client slug>
    ... features_hold --list

**A mandatory step of the panel restore**, before the workers start: a restored database has lost what happened after
the backup, and a renewal could re-sign an old set with a higher version. Releasing a hold needs the server's features
version, read through the detailed health answer (§3.6 (2)): that comes with PR 3h, so there is no release here yet.
It writes the database only (a features.SignEvent per client newly held, chained into the audit log by the worker), so
it runs in any backend container; system checks are skipped for the signer, which has no DATA_KEK.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fleet.models import Client

from ... import signer
from ...models import FeaturesHold


class Command(BaseCommand):
    help = "Put one client, or every client (--all, after a panel restore), on features hold. No release yet (3h)."
    requires_system_checks: list = []

    def add_arguments(self, parser):
        parser.add_argument("client", nargs="?", help="the client's slug")
        parser.add_argument("--all", action="store_true", dest="every", help="every client that is not archived")
        parser.add_argument("--list", action="store_true", dest="listing", help="list the clients on hold")

    def handle(self, *args, client, every, listing, **options):
        if listing:
            # guard: unscoped-ok: host command lists the holds
            for hold in FeaturesHold.objects.select_related("client").order_by("client__slug"):
                self.stdout.write(f"{hold.client.slug} {hold.reason} since {hold.created_at:%Y-%m-%d %H:%M %Z}")
            return
        if every == bool(client):
            raise CommandError("give one client's slug, or --all")
        # guard: unscoped-ok: host command resolves the clients the Owner named on the host
        clients = Client.objects.exclude(status=Client.Status.ARCHIVED)
        if client:
            clients = clients.filter(slug=client)
            if not clients.exists():
                raise CommandError("no client with this slug (or it is archived)")
        reason = FeaturesHold.Reason.RESTORE if every else FeaturesHold.Reason.MANUAL
        added = 0
        for row in clients.order_by("slug"):
            with transaction.atomic():
                # guard: unscoped-ok: the host command's hold row for this client
                _, created = FeaturesHold.objects.get_or_create(client=row, defaults={"reason": reason})
                if created:
                    signer.record_hold(row, reason)
                    added += 1
        self.stdout.write(f"{added} client(s) newly on hold. Releasing a hold comes with PR 3h (the health read).")
