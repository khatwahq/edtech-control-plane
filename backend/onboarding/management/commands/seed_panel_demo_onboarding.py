"""Part of ``seed_panel_demo``: one wizard in progress with a finished Brand step."""

import argparse
from base64 import b64decode

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from fleet.models import Client
from onboarding import brand_form, services
from onboarding.exceptions import Conflict
from onboarding.models import AssetRole, Onboarding

CLIENT_SLUG = "sample-client-03"
CLIENT_MARK = "seed_panel_demo: made-up data of the local demo. Edit this note and the demo seed leaves the row alone."
MARK = "Sample Brand Demo LLC"
LOGO = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
FAVICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16">'
    b'<rect width="16" height="16" fill="#1f3a8a"/></svg>'
)


def allowed() -> bool:
    module = getattr(settings, "SETTINGS_MODULE", "") or ""
    return bool(settings.DEBUG) and not module.endswith(".prod")


def _existing(context):
    return context.mine(
        Onboarding,
        "onboarding",
        {"client__slug": CLIENT_SLUG},
        lambda row: isinstance(row.brand, dict) and row.brand.get("legal_name") == MARK,
    )


class Command(BaseCommand):
    help = "Part of seed_panel_demo (development only): run seed_panel_demo, not this command."

    def add_arguments(self, parser):
        parser.add_argument("--context", default=None, help=argparse.SUPPRESS)

    def handle(self, *args, context=None, **options):
        if context is None or isinstance(context, str) or not allowed():
            raise CommandError("Run seed_panel_demo (development only), not this part of it. Nothing was written.")

        # guard: unscoped-ok: the seed's own client, by its key and mark
        client = Client.objects.filter(slug=CLIENT_SLUG, notes=CLIENT_MARK, kind=Client.Kind.CUSTOMER).first()
        if client is None or _existing(context) is not None or client.status == Client.Status.ARCHIVED:
            return

        actor, request = context.actor, context.request
        try:
            row = services.start(actor, client.pk, request=request)
        except Conflict:
            return  # started meanwhile by someone else: not the seed's row, left alone

        values = {
            **brand_form.defaults(),
            "name_primary": "Sample Brand",
            "name_accent": "Demo",
            "legal_name": MARK,
            "phone": "+20 100 000 0301",
            "email": "hello@example.test",
            "address": "1 Sample Street, Cairo",
            "meta_title": "Sample Brand Demo",
            "meta_description": "A sample brand for the local demo.",
            "admin_title": "Sample Brand Staff",
            "jurisdiction": "Egypt",
            "effective_date": "2026-12",
            "team_name": "Sample team",
            "rights_year": "2026",
        }
        row = services.save_brand(actor, row, values, version=row.version, request=request)
        services.upload(actor, row, AssetRole.LOGO, "logo.png", LOGO, version=row.version, request=request)
        row.refresh_from_db()
        services.upload(actor, row, AssetRole.FAVICON, "favicon.svg", FAVICON, version=row.version, request=request)
        row.refresh_from_db()
        services.finish_brand(actor, row, version=row.version, request=request)
        context.count("onboardings")
