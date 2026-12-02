"""Phase 1 PR 3: the temporary ``is_owner`` flag is replaced by the Owner role (rbac 0002 moved its holders first).
Adds the "dangerous permissions are back" notice flag; an active suspension gets its notice."""

from django.db import migrations, models
from django.utils import timezone


def pending_notices(apps, schema_editor):
    StaffUser = apps.get_model("accounts", "StaffUser")
    StaffUser.objects.filter(dangerous_suspended_until__gt=timezone.now()).update(dangerous_return_notice_pending=True)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
        ("rbac", "0002_owner_role"),
    ]

    operations = [
        migrations.RemoveField(model_name="staffuser", name="is_owner"),
        migrations.AddField(
            model_name="staffuser",
            name="dangerous_return_notice_pending",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(pending_notices, migrations.RunPython.noop),
    ]
