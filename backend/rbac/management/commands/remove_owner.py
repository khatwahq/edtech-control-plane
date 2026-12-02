"""Host-side: move an Owner to another role (or to none). The only way an Owner stops being one, apart from the
database itself. Refused for the last active Owner (checked under row locks, SECURITY §6.1 rule 5)."""

from django.core.management.base import BaseCommand, CommandError

from rbac import services
from rbac.exceptions import HostError
from rbac.models import Role


class Command(BaseCommand):
    help = "Move an Owner to another role (host only). The last active Owner cannot be removed."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--role", help="the name of the new role")
        group.add_argument("--no-role", action="store_true", help="leave the user with no role")

    def handle(self, *args, email, role, no_role, **options):
        user = services.active_owners().filter(email=email.strip().lower()).first()
        if user is None:
            raise CommandError("no active Owner with this email")
        new_role = None
        if not no_role:
            # guard: unscoped-ok: host-side command, no request user
            new_role = Role.objects.filter(name__iexact=role.strip(), is_system=False).first()
            if new_role is None:
                raise CommandError("no such role (the Owner role is not a valid target)")
        try:
            services.remove_owner_on_host(user, new_role)
        except HostError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"{user.email} is no longer an Owner; their sessions were revoked if they lost permissions.")
