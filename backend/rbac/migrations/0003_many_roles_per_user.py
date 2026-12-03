"""Preserve assignment rows and their provenance while allowing distinct roles for each user."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rbac", "0002_owner_role"),
        ("accounts", "0002_owner_role_replaces_flag"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="userrole",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE, related_name="rbac_roles", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.RenameField(model_name="userrole", old_name="granted_by", new_name="assigned_by"),
        migrations.RenameField(model_name="userrole", old_name="granted_at", new_name="assigned_at"),
        migrations.AddField(
            model_name="userrole",
            name="retained_scopes",
            field=models.JSONField(default=dict, blank=True),
        ),
        migrations.AddField(
            model_name="rolepermission",
            name="retained_holder_scopes",
            field=models.JSONField(default=dict, blank=True),
        ),
        migrations.AddConstraint(
            model_name="userrole",
            constraint=models.UniqueConstraint(fields=("user", "role"), name="rbac_user_role_unique"),
        ),
    ]
