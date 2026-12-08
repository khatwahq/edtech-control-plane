"""``features_key``: the Owner's host command for the panel's features signing key (decision 36; design/signer.md §3,
§6). Never an API. Run it in the signer container, the one with SIGN_KEK (deploy/RUNBOOK.md step 14b):

    docker compose -f deploy/compose.prod.yml run --rm signer python manage.py features_key generate
    ... features_key generate --next             # the next key of a planned rotation (rotation files: P-ROT, not built)
    ... features_key show
    ... features_key retire <fingerprint>
    ... features_key add-external <public key>   # the owner's old public key, verify-only (§6.4)

It prints public keys and fingerprints only. The private key is generated inside ``features.signer``, encrypted with
SIGN_KEK at once and never printed, logged or written anywhere else. System checks are skipped: the signer has no
DATA_KEK by design, which the vault check would report.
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
}


class Command(BaseCommand):
    help = "Generate, show, retire or add (verify-only) the features signing key. Public parts only. In the signer."
    requires_system_checks: list = []

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["generate", "show", "retire", "add-external"])
        parser.add_argument("value", nargs="?", help="retire: the fingerprint; add-external: the public key")
        parser.add_argument("--next", action="store_true", dest="next_key", help="generate: the next key")

    def handle(self, *args, action, value, next_key, **options):
        if action == "show":
            return self._show()
        try:
            if action == "generate":
                if value:
                    raise CommandError("generate takes no value")
                if not signer.sign_kek_configured():
                    raise CommandError("SIGN_KEK is not set here: run this command in the signer container")
                row = signer.generate_key(next_key=next_key)
                self.stdout.write(f"{row.state} features signing key, fingerprint {row.fingerprint}")
                self.stdout.write(f"public key (FEATURES_PUBLIC_KEY): {row.public_key}")
                self.stdout.write("Copy SIGN_KEK offline (RUNBOOK step 10) before the first signing.")
            elif action == "retire":
                row = signer.retire_key(self._value(value))
                self.stdout.write(f"retired {row.fingerprint}: never used to sign again; still verifies old files")
            else:
                row = signer.add_external_key(self._value(value))
                self.stdout.write(f"external (verify-only) key {row.fingerprint} stored")
        except signer.Refusal as refusal:
            raise CommandError(MESSAGES.get(refusal.code, refusal.code)) from None
        return None

    def _value(self, value):
        if not value:
            raise CommandError("give the fingerprint (retire) or the public key (add-external)")
        return value

    def _show(self):
        # guard: unscoped-ok: host command lists the keys (public parts only)
        rows = SigningKey.objects.order_by("created_at")
        for row in rows:
            self.stdout.write(f"{row.state} {row.fingerprint} {row.public_key}")
        if not rows:
            self.stdout.write("no keys")
