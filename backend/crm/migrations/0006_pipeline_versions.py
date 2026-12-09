# PR C7 (docs/design/crm.md §2.2, §11 CQ1): the pipeline's stages, lost reasons and sources become editable. Each row
# gets the version every edit names (428 without it, 409 when stale), starting at 1. The two system stages move to
# their fixed places after every open stage (``crm.models.SYSTEM_ORDER``), so a reorder of the open stages never has
# to move them and they always show last.

from django.db import migrations, models

SYSTEM_ORDER = {"converted": 1000, "lost": 1010}


def place_system_stages(apps, schema_editor):
    Stage = apps.get_model("crm", "Stage")
    for slug, order in SYSTEM_ORDER.items():
        Stage.objects.filter(slug=slug).update(order=order)


def unplace_system_stages(apps, schema_editor):
    Stage = apps.get_model("crm", "Stage")
    for slug, order in {"converted": 80, "lost": 90}.items():  # the seeded places (0002)
        Stage.objects.filter(slug=slug).update(order=order)


class Migration(migrations.Migration):
    dependencies = [
        ("crm", "0005_followup_reminded_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="stage",
            name="version",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="lostreason",
            name="version",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="source",
            name="version",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.RunPython(place_system_stages, unplace_system_stages),
    ]
