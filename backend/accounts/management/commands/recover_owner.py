"""Host-side last-Owner recovery (SECURITY_AND_PERMISSIONS.md §5.3). Prints the single-use links to this terminal
only; they are not logged, emailed or sent anywhere else."""

from django.core.management.base import BaseCommand, CommandError

from accounts import services


class Command(BaseCommand):
    help = "Recover the last Owner who lost both TOTP and recovery codes (host only)."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--reset-password", action="store_true")

    def handle(self, *args, email, reset_password, **options):
        try:
            enrol_url, password_url = services.recover_owner(email, reset_password=reset_password)
        except services.HostCommandError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("Sessions revoked, TOTP and recovery codes cleared, dangerous permissions suspended 48 h.")
        self.stdout.write("Single-use links, valid 30 minutes. Open them yourself; do not paste them anywhere.")
        if password_url:
            self.stdout.write(f"1. Set the password:   {password_url}")
        self.stdout.write(f"{'2' if password_url else '1'}. Enrol the authenticator: {enrol_url}")
