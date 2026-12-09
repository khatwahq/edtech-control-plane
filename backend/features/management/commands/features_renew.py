"""``features_renew <client slug>``: renew one client's features file now (PR 3h; design/phase-3.md §3.6). The manual
run of the hourly renewal, for one client, whatever its days left. Run it in the signer container, the one with
SIGN_KEK:

    docker compose -f deploy/compose.prod.yml run --rm signer python manage.py features_renew <client slug>

The signer re-signs the verified set of the client's confirmed file (only version, issued_at and expires_at change) with
every re-check of a renewal, and the default worker delivers it to the client's servers within a minute, then again
every hour until it is confirmed. Audited as ``features.renewal_requested`` (actor system), then the signer's own
events. It prints the request's state and the new version only. System checks are skipped: the signer has no
DATA_KEK by design.
"""

from django.core.management.base import BaseCommand, CommandError

from ... import signer
from ...models import FeatureFile

MESSAGES = {
    "unknown_client": "no client has this slug",
    "client_archived": "the client is archived",
    "nothing_to_renew": "the client has no confirmed features file to renew",
    "request_pending": "a renewal of this client is already waiting for the signer",
    "file_pending": "a newer file of this client is waiting for its confirmation: its delivery is retried every hour",
    "newer_file_removed": (
        "a newer file of this client left out a module its confirmed file has, and that newer file failed: a renewal "
        "would bring the module back. Sign the set the client should have from the panel"
    ),
    "base_not_genuine": "the client's confirmed file does not verify with a known key (an alert was raised)",
}


class Command(BaseCommand):
    help = "Renew one client's features file now (the manual run of the hourly renewal). In the signer."
    requires_system_checks: list = []

    def add_arguments(self, parser):
        parser.add_argument("client", help="the client's slug")

    def handle(self, *args, client, **options):
        if not signer.sign_kek_configured():
            raise CommandError("SIGN_KEK is not set here: run this command in the signer container")
        try:
            row = signer.renew_client(client)
        except signer.Refusal as refusal:
            raise CommandError(MESSAGES.get(refusal.code, refusal.code)) from None
        if row.state != "signed":
            raise CommandError(f"the signer refused the renewal: {row.refusal or row.state}")
        # guard: unscoped-ok: host command reads the file it just signed
        version = FeatureFile.objects.filter(request=row).values_list("version", flat=True).first()
        self.stdout.write(
            f"renewal signed for {client}: version {version}. The panel delivers it within a minute, then every hour "
            "until the server confirms it."
        )
