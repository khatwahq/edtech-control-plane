"""``features_key``: the Owner's host command for the panel's features signing key (decision 36; design/signer.md §3,
§6). Never an API. Run it in the signer container, the one with SIGN_KEK (deploy/RUNBOOK.md step 14b):

    docker compose -f deploy/compose.prod.yml run --rm signer python manage.py features_key generate
    ... features_key generate --next             # the next key of a planned rotation (design/signer.md §6.2)
    ... features_key rotate --client <slug>      # one rotation request (P-ROT), held 1 h by the signer
    ... features_key rotate --all                # one per client whose server installed a panel file
    ... features_key show
    ... features_key retire <fingerprint>
    ... features_key add-external -- <public key>   # the owner's old public key, verify-only (§6.4)
    ... features_key mac-retired <fingerprint>   # the owner destroyed the Mac key (§6.4 step 4): the LAST step

It prints public keys and fingerprints only. The private key is generated inside ``features.signer``, encrypted with
SIGN_KEK at once and never printed, logged or written anywhere else. ``rotate`` writes rotation requests only: the
signer holds each one for ``FEATURES_HOLD_MINUTES`` (every Owner told), then signs the rotation file with the active key
and the paired features file with the next key. Delivering a rotation is not built (the platform has not agreed how
two envelopes go on one stdin, P-ROT Q7(b)). ``mac-retired`` records, in the audit trail, that the owner destroyed the
Mac key: the panel never held it, and a fingerprint of one of the panel's own keys is refused. GAP 7 (design/signer.md
§6.6): it is refused while any client may still trust only the Mac key (every server of every client in service must
have confirmed a panel-signed file, and no move to the panel's key may be under way); when it passes, the panel stops
verifying anything with the stored Mac key and accepts no rotation it signed. System checks are skipped: the signer has
no DATA_KEK by design, which the vault check would report.
"""

from django.core.management.base import BaseCommand, CommandError

from ... import signer
from ...models import SigningKey

MESSAGES = {
    "active_key_exists": "an active key exists: give --next for the next key of a rotation",
    "no_active_key": "there is no active key yet: generate one without --next",
    "next_key_exists": "a next key exists already",
    "unknown_key": "no key has this fingerprint",
    "not_retirable": "only an active or next key can be retired",
    "bad_public_key": "not a public key (32 bytes, base64 or base64url)",
    "key_known": "this public key is already stored",
    "no_next_key": "there is no next key: run generate --next first",
    "unknown_client": "no client has this slug",
    "client_archived": "the client is archived",
    "nothing_to_rotate": "the client's server has installed no panel file yet: nothing to rotate",
    "request_pending": "a signing request of this client is waiting (pending or held): decide or cancel it first",
    "bad_fingerprint": "not a key fingerprint (sha256: and 64 lowercase hex characters)",
    "panel_key": "this fingerprint is one of the panel's own keys, not the Mac key: nothing was recorded",
}


class Command(BaseCommand):
    help = "Generate, show, retire or add (verify-only) the features signing key. Public parts only. In the signer."
    requires_system_checks: list = []

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["generate", "show", "retire", "add-external", "rotate", "mac-retired"])
        parser.add_argument(
            "value", nargs="?", help="retire, mac-retired: the fingerprint; add-external: the public key"
        )
        parser.add_argument("--next", action="store_true", dest="next_key", help="generate: the next key")
        parser.add_argument("--client", dest="client", help="rotate: the client's slug")
        parser.add_argument("--all", action="store_true", dest="every", help="rotate: every client with a panel file")

    def handle(self, *args, action, value, next_key, client=None, every=False, **options):
        if action == "show":
            return self._show()
        if (client or every) and action != "rotate":
            raise CommandError("--client and --all go with rotate only")
        try:
            if action == "rotate":
                return self._rotate(value, client, every)
            if action == "generate":
                if value:
                    raise CommandError("generate takes no value")
                if not signer.sign_kek_configured():
                    raise CommandError("SIGN_KEK is not set here: run this command in the signer container")
                row = signer.generate_key(next_key=next_key)
                self.stdout.write(f"{row.state} features signing key, fingerprint {row.fingerprint}")
                self.stdout.write(f"public key (FEATURES_PUBLIC_KEY): {row.public_key}")
                self.stdout.write("Copy SIGN_KEK offline (RUNBOOK step 10) before the first signing.")
            elif action == "mac-retired":
                signer.record_mac_retired(self._value(value))
                self.stdout.write(
                    f"recorded: the Mac key {value.strip()} was destroyed. The panel verifies nothing with it any more."
                )
            elif action == "retire":
                row = signer.retire_key(self._value(value))
                self.stdout.write(f"retired {row.fingerprint}: never used to sign again; still verifies old files")
            else:
                row = signer.add_external_key(self._value(value))
                self.stdout.write(f"external (verify-only) key {row.fingerprint} stored")
        except signer.MacRetiredRefused as refusal:
            raise CommandError(
                "these clients may still trust only the Mac key: " + ", ".join(refusal.slugs) + ". Move each to the "
                "panel's key (its Features file screen) and wait until every server confirms it. Nothing was recorded."
            ) from None
        except signer.RotationRefused as refusal:
            message = MESSAGES.get(refusal.code, refusal.code)
            raise CommandError(f"client {refusal.slug}: {message}. No rotation request was created.") from None
        except signer.Refusal as refusal:
            raise CommandError(MESSAGES.get(refusal.code, refusal.code)) from None
        return None

    def _rotate(self, value, client, every):
        if value or bool(client) == every:
            raise CommandError("give --client <slug> or --all")
        if not signer.sign_kek_configured():
            raise CommandError("SIGN_KEK is not set here: run this command in the signer container")
        rows = signer.request_rotation(slug=None if every else client)
        for row in rows:
            self.stdout.write(f"rotation requested for {row.client.slug} (request {row.pk})")
        minutes = signer.hold_minutes(signer.Kind.ROTATION)
        self.stdout.write(
            f"{len(rows)} rotation request(s). Each is held {minutes} min (every Owner is told), then "
            "signed. Delivery and the switch of keys come with PR 3h."
        )

    def _value(self, value):
        if not value:
            raise CommandError("give the fingerprint (retire, mac-retired) or the public key (add-external)")
        return value

    def _show(self):
        # guard: unscoped-ok: host command lists the keys (public parts only)
        rows = SigningKey.objects.order_by("created_at")
        for row in rows:
            self.stdout.write(f"{row.state} {row.fingerprint} {row.public_key}")
        if not rows:
            self.stdout.write("no keys")
