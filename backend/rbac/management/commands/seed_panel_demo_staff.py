"""Part of ``seed_panel_demo`` (development only; run that command, not this one): roles and made-up staff.

Three roles (``Sample Sales``, ``Sample Finance``, ``Sample Support``; no dangerous permission) and five staff users
(``demo-seed-staff1@example.test`` ...), invited through
``rbac.staff.invite``. Nobody gets a password or a TOTP: an invited
account has none, and its link goes to the development mail backend only.

The two sellers must be able to hold leads (an assignee needs ``crm.view`` now, and an invited account holds
nothing until it is activated). Activating is the invitee's own step (a password and a TOTP of their own), so the seed
marks those two accounts activated directly (``activated_at``): the one direct write here. Their password stays
unusable and they have no TOTP, so nobody can sign in as them. One more invitation is cancelled (a deactivated row).

Only the seed's own rows: a role is the seed's when its description ends with the seed's mark, a staff user when its
address has the reserved ``demo-seed-`` prefix and its name is the seed's. Any other row with one of these names or
addresses is left alone and reported.
"""

import argparse

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import StaffUser
from rbac import services, staff
from rbac.models import Role

ROLES = (
    ("Sample Sales", "Sells: sees every lead, works on their own.", {"crm.view": "all", "crm.manage": "own"}),
    (
        "Sample Finance",
        "Keeps the books: reads finance, records payments.",
        {"finance.view": "all", "finance.record_payment": "all", "clients.view": "all"},
    ),
    (
        "Sample Support",
        "Watches the fleet and its alerts.",
        {"clients.view": "all", "servers.view": "all", "alerts.view": "all", "alerts.ack": "all"},
    ),
)
STAFF = (
    # email, name, role, what happens after the invitation
    ("demo-seed-staff1@example.test", "Sample Seller A", "Sample Sales", "activated"),
    ("demo-seed-staff2@example.test", "Sample Seller B", "Sample Sales", "activated"),
    ("demo-seed-staff3@example.test", "Sample Accountant", "Sample Finance", "invited"),
    ("demo-seed-staff4@example.test", "Sample Support Agent", "Sample Support", "invited"),
    ("demo-seed-staff5@example.test", "Sample Former Staff", "Sample Support", "cancelled"),
)


MARK = "seed_panel_demo: made-up data of the local demo."  # ends the description of each of the seed's roles


def allowed() -> bool:
    module = getattr(settings, "SETTINGS_MODULE", "") or ""
    return bool(settings.DEBUG) and not module.endswith(".prod")


class Command(BaseCommand):
    help = "Part of seed_panel_demo (development only): run seed_panel_demo, not this command."

    def add_arguments(self, parser):
        parser.add_argument("--context", default=None, help=argparse.SUPPRESS)  # given by seed_panel_demo only

    def handle(self, *args, context=None, **options):
        if context is None or isinstance(context, str) or not allowed():
            raise CommandError("Run seed_panel_demo (development only), not this part of it. Nothing was written.")
        actor, request, mark = context.actor, context.request, MARK
        roles = {}
        for name, description, permissions in ROLES:
            role = context.mine(Role, "role", {"name__iexact": name}, lambda row: row.description.endswith(mark))
            if role is None:
                role = services.create_role(
                    actor, name=name, description=f"{description} {mark}", permissions=permissions, request=request
                )
                context.count("roles")
            roles[name] = role
        for email, name, role_name, then in STAFF:
            user = context.mine(
                StaffUser, "staff user", {"email__iexact": email}, lambda row, name=name: row.name == name
            )
            if user is not None or not isinstance(roles[role_name], Role):
                continue
            user = staff.invite(actor, email=email, name=name, roles=[roles[role_name]], request=request)
            context.count("staff")
            if then == "activated":
                # guard: unscoped-ok: the seed's own invited account (module docstring); no password, no TOTP
                StaffUser.objects.filter(pk=user.pk, activated_at__isnull=True).update(activated_at=timezone.now())
            elif then == "cancelled":
                staff.cancel(actor, user, request=request)
