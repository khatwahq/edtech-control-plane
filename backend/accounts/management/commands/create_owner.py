"""Host-side: create the first Owner. The password is typed at a prompt (twice), never passed as an argument, so it
is not in shell history or the process list. Refused when an active Owner exists."""

import getpass

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from accounts import services
from core.security import constant_time_equals


class Command(BaseCommand):
    help = "Create the first Owner (host only). Further Owners are invited from the app."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", required=True)

    def handle(self, *args, email, name, **options):
        password = getpass.getpass("Password: ")
        if not constant_time_equals(password, getpass.getpass("Password (again): ")):
            raise CommandError("The passwords differ.")
        try:
            user = services.create_owner(email, name, password)
        except services.HostCommandError as exc:
            raise CommandError(str(exc)) from exc
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        self.stdout.write(
            f"Owner {user.email} created. Sign in at the control plane: the first sign-in enrols the authenticator "
            "and shows the recovery codes once."
        )
