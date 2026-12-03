from django.db import migrations, models

# The catalog's dangerous keys when this migration was written, frozen here: a migration must not read the running
# catalog, or a key reclassified later would be marked dangerous here without its own data migration and wait
# (SECURITY_AND_PERMISSIONS.md §6.1a).
DANGEROUS_AT_0004 = ("roles.manage", "sessions.revoke_any", "users.manage")


def snapshot_catalog(apps, schema_editor):
    rows = apps.get_model("rbac", "RolePermission").objects.using(schema_editor.connection.alias)
    rows.filter(permission__in=DANGEROUS_AT_0004).update(dangerous=True)


class Migration(migrations.Migration):
    dependencies = [("rbac", "0003_many_roles_per_user")]
    operations = [
        migrations.AddField(model_name="rolepermission", name="dangerous", field=models.BooleanField(default=False)),
        migrations.RunPython(snapshot_catalog, migrations.RunPython.noop),
    ]
