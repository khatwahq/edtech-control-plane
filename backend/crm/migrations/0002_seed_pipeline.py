"""The seeded pipeline (docs/design/crm.md §2.2): the neutral default list of open stages (CQ2 option 1, until the
owner answers), the two system stages, the lost reasons and the sources. Editing them is PR C7 (CQ1); until then this
list is changed by a migration."""

import uuid

from django.db import migrations

STAGES = [
    # slug, name, colour, kind
    ("new", "New", "neutral", "open"),
    ("contacted", "Contacted", "info", "open"),
    ("qualified", "Qualified", "primary", "open"),
    ("demo_scheduled", "Demo booked", "warning", "open"),
    ("demo_done", "Demo done", "warning", "open"),
    ("offer_sent", "Offer sent", "primary", "open"),
    ("negotiating", "Negotiating", "warning", "open"),
    ("converted", "Converted", "success", "won"),
    ("lost", "Lost", "danger", "lost"),
]
LOST_REASONS = [
    ("not_interested", "Not interested", False),
    ("price", "Price", False),
    ("chose_other_provider", "Chose another provider", False),
    ("no_response", "No response", False),
    ("not_a_fit", "Not a fit", False),
    ("timing", "Timing", False),
    ("other", "Other", True),
]
SOURCES = [
    ("referral", "Referral"),
    ("facebook", "Facebook"),
    ("instagram", "Instagram"),
    ("whatsapp", "WhatsApp"),
    ("website", "Website"),
    ("event", "Event"),
    ("outreach", "Outreach"),
    ("other", "Other"),
]


def seed(apps, schema_editor):
    Stage = apps.get_model("crm", "Stage")
    LostReason = apps.get_model("crm", "LostReason")
    Source = apps.get_model("crm", "Source")
    for order, (slug, name, color, kind) in enumerate(STAGES, start=1):
        Stage.objects.create(
            id=uuid.uuid4(),
            slug=slug,
            name=name,
            order=order * 10,
            color=color,
            kind=kind,
            is_system=kind != "open",
        )
    for order, (slug, name, requires_description) in enumerate(LOST_REASONS, start=1):
        LostReason.objects.create(
            id=uuid.uuid4(), slug=slug, name=name, order=order * 10, requires_description=requires_description
        )
    for order, (slug, name) in enumerate(SOURCES, start=1):
        Source.objects.create(id=uuid.uuid4(), slug=slug, name=name, order=order * 10)


def unseed(apps, schema_editor):
    for name, rows in (("Stage", STAGES), ("LostReason", LOST_REASONS), ("Source", SOURCES)):
        apps.get_model("crm", name).objects.filter(slug__in=[row[0] for row in rows]).delete()


class Migration(migrations.Migration):
    dependencies = [("crm", "0001_initial")]

    operations = [migrations.RunPython(seed, unseed)]
