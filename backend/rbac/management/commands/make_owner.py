from django.core.management.base import BaseCommand, CommandError

from accounts.models import StaffUser
from rbac import services
from rbac.exceptions import HostError


class Command(BaseCommand):
    help = "Replace an active staff user's roles with Owner on the host."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)

    def handle(self, *args, email, **options):
        try:
            # guard: unscoped-ok: host command resolves the supplied email without a request actor
            user = StaffUser.objects.get_by_natural_key(email)
        except StaffUser.DoesNotExist as exc:
            raise CommandError("no staff user with this email") from exc
        try:
            replaced = services.promote_owner_on_host(user)
        except HostError as exc:
            raise CommandError(str(exc)) from exc
        message = f"{user.email} is now an Owner."
        if replaced:
            message += f" Replaced roles: {', '.join(sorted(replaced))}."
        self.stdout.write(message)
