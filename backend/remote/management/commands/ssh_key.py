"""``ssh_key``: an Owner's host command for a server's SSH keys (design/phase-3.md §0: generating and rotating keys are
host commands, never an API). Run it in the ssh-worker container, the one with SSH_KEK:

    docker compose -f deploy/compose.prod.yml exec ssh-worker python manage.py ssh_key generate --server <label>
    ... ssh_key generate --server <label> --kind bootstrap   # the one-time root key, 24 h from now
    ... ssh_key rotate --server <label>                      # a new edtech-ops key; the old one goes after a dry-run
    ... ssh_key destroy --server <label> --kind bootstrap
    ... ssh_key show --server <label>

It prints public keys and fingerprints only. The private key is generated here, encrypted with SSH_KEK at once and
never printed, logged or written anywhere else.
"""

from django.core.management.base import BaseCommand, CommandError

from fleet import services as fleet
from fleet.models import Server, ServerCredential
from vault import services as vault

from ... import keys

KINDS = {"edtech-ops": ServerCredential.Kind.SSH_EDTECH_OPS, "bootstrap": ServerCredential.Kind.SSH_BOOTSTRAP}


class Command(BaseCommand):
    help = "Generate, rotate, destroy or show a server's SSH keys (public parts only). Run in the ssh-worker."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["generate", "rotate", "destroy", "show"])
        parser.add_argument("--server", required=True, help="the server's label")
        parser.add_argument("--kind", choices=sorted(KINDS), default="edtech-ops")

    def handle(self, *args, action, server, kind, **options):
        # guard: unscoped-ok: host command resolves the server label given by the Owner on the host
        row = Server.objects.filter(label=server).first()
        if row is None:
            raise CommandError("no server with this label")
        kind_value = KINDS[kind]
        if action == "show":
            return self._show(row)
        if action == "destroy":
            active = fleet.active_ssh_key(row.pk, kind_value)
            if active is None or not fleet.destroy_ssh_key(active.pk, reason="owner", actor="host"):
                raise CommandError("this server has no active key of this kind")
            self.stdout.write(f"Destroyed the {kind} key {active.fingerprint} of {row.label}.")
            return None
        if action == "rotate" and kind_value not in (ServerCredential.Kind.SSH_EDTECH_OPS,):
            raise CommandError("only the edtech-ops key rotates; generate a new bootstrap key instead")
        if not vault.ssh_kek_configured():
            raise CommandError("SSH_KEK is not set here: run this command in the ssh-worker container")
        new = keys.generate(f"cp-{kind}-{row.label}")
        try:
            stored = fleet.add_ssh_key(
                row.pk,
                kind_value,
                public_key=new.public_key,
                fingerprint=new.fingerprint,
                private_key=new.private_key,
                replace=action == "rotate" or kind_value in (ServerCredential.Kind.SSH_BOOTSTRAP,),
            )
        except fleet.Conflict as exc:
            raise CommandError(str(exc.detail)) from None
        self.stdout.write(f"{kind} key of {row.label}, fingerprint {stored.fingerprint}:")
        self.stdout.write(stored.public_key)
        if stored.expires_at is not None:
            self.stdout.write(f"It is destroyed at {stored.expires_at:%Y-%m-%d %H:%M %Z} (24 h) whatever happens.")
        if action == "rotate":
            self.stdout.write(
                "Install it as root (BREAK_GLASS.md §5); the old key is destroyed after a dry-run passes."
            )
        return None

    def _show(self, row):
        # guard: unscoped-ok: host command lists one server's keys (public parts only)
        rows = ServerCredential.objects.filter(server=row).order_by("-created_at")
        for credential in rows:
            state = "destroyed" if credential.destroyed_at else "rotated" if credential.rotated_at else "active"
            self.stdout.write(f"{credential.kind} {state} {credential.fingerprint} {credential.public_key}")
        if not rows:
            self.stdout.write("no keys")
