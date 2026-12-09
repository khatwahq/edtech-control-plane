"""Development only: fill every page and tab of a LOCAL panel with realistic, made-up data (``monitoring.panel_demo``;
docs/DEVELOPMENT.md, "Panel demo seed"). Safe to run any number of times: a second run creates nothing new.

Refused unless ``DEBUG`` is on and the settings are not the production ones (the guard of ``seed_status_demo``):
nothing is written then. Never run it against a shared or production host. It acts as the demo Owner that already
exists (``DEMO_OWNER_EMAIL``, else the first active Owner), read only: it creates or changes no password, TOTP or role.
It writes only rows it created and marked, and reports any other row in its way. There is no flag to override the
guard (the Supervisor's ruling on demo seeds, APPROVALS "Platform #180").
"""

from django.core.management.base import BaseCommand, CommandError

from monitoring import demo, panel_demo


class Command(BaseCommand):
    help = "Development only: seed the whole local panel with made-up data (refused unless DEBUG is on)."

    def handle(self, *args, **options):
        if not panel_demo.allowed():
            raise CommandError(
                "seed_panel_demo runs only in development: DJANGO_DEBUG must be on and the settings must not be "
                "the production ones. Nothing was written."
            )
        try:
            context = panel_demo.seed(stdout=self.stdout)
        except panel_demo.NoOwner as exc:
            named = f" named by {panel_demo.OWNER_ENV} ({exc})" if str(exc) else ""
            raise CommandError(
                f"seed_panel_demo acts as the demo Owner and found no active Owner{named}. Create one first "
                "(python manage.py create_owner --email <you>@example.test --name <name>, then sign in once to "
                f"enrol its TOTP) or set {panel_demo.OWNER_ENV} to an existing Owner's email. Nothing was written."
            ) from None
        except demo.Unmarked as exc:
            raise CommandError(
                "seed_panel_demo writes only rows it created, and these exist without the status demo's mark: "
                f"{', '.join(exc.names)}. Rename or remove them first. Nothing was written."
            ) from None
        made = ", ".join(f"{count} {area}" for area, count in sorted(context.made.items())) or "nothing new"
        self.stdout.write(f"Seeded the panel demo as {context.actor.email}: {made}. Open the panel and look around.")
        if context.skipped:
            self.stdout.write(
                "Left alone, not the seed's own (same name or key, without the seed's mark), and what hangs on them "
                f"not seeded: {'; '.join(context.skipped)}."
            )
