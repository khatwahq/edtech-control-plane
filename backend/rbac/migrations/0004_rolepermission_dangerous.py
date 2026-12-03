from django.db import migrations, models

from rbac import catalog


def snapshot_catalog(apps, schema_editor):
    rows = apps.get_model("rbac", "RolePermission").objects.using(schema_editor.connection.alias)
    rows.filter(permission__in=[p.key for p in catalog.permissions() if p.dangerous]).update(dangerous=True)


class Migration(migrations.Migration):
    dependencies = [("rbac", "0003_many_roles_per_user")]
    operations = [
        migrations.AddField(model_name="rolepermission", name="dangerous", field=models.BooleanField(default=False)),
        migrations.RunPython(snapshot_catalog, migrations.RunPython.noop),
    ]
