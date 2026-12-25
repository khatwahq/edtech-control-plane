from django.db import migrations, models


def keep_place(apps, schema_editor):
    """Of the old 10 steps only Brand could be open, so a wizard with an unfinished Brand step resumes there. One with
    a finished Brand step was on no step: it stays empty and opens on the first step its records do not show as done.
    Nothing the person entered is touched, and neither are ``version`` and ``updated_at``."""
    Onboarding = apps.get_model("onboarding", "Onboarding")
    rows = Onboarding.objects.using(schema_editor.connection.alias)
    rows.filter(brand_done_at__isnull=True, current_step="").update(current_step="brand")


class Migration(migrations.Migration):
    """The wizard's 12 steps. The step list lives in the code; the old 10 map to it so: client, contract, server,
    domain, brand, prepare and deploy keep their keys; package, support and live are no longer steps (they never held
    anything). New: payment, server_setup, server_confirm, team_access, recovery_key.

    Additive, with a database default: the release before it can read and write the table after this migration."""

    dependencies = [("onboarding", "0002_brand_edit")]

    operations = [
        migrations.AddField(
            model_name="onboarding",
            name="current_step",
            field=models.CharField(blank=True, db_default="", default="", max_length=20),
        ),
        migrations.RunPython(keep_place, migrations.RunPython.noop, elidable=True),
    ]
