"""Adds ``StaffUser.activated_at`` (null: an invited account). Every account that exists before invitations counts as
activated when it was created. Literals only: this migration imports no application code."""

from django.db import migrations, models


def mark_existing_accounts_activated(apps, schema_editor):
    StaffUser = apps.get_model("accounts", "StaffUser")
    StaffUser._base_manager.filter(activated_at__isnull=True).update(activated_at=models.F("created_at"))


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0004_link_attempt_budget"),
    ]

    operations = [
        migrations.AddField(
            model_name="staffuser",
            name="activated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(mark_existing_accounts_activated, migrations.RunPython.noop),
    ]
