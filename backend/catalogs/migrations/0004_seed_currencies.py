"""The first currencies the forms offer. Codes already there stay as they are, and undoing this keeps every row."""

from django.db import migrations

CODES = ("EGP", "USD", "EUR", "SAR", "AED", "GBP")
DEFAULT = "EGP"


def seed(apps, schema_editor):
    rows = apps.get_model("catalogs", "Currency").objects.using(schema_editor.connection.alias)
    held = set(rows.values_list("name", flat=True))
    order = max(rows.values_list("order", flat=True), default=0)
    has_default = rows.filter(is_default=True).exists()
    for code in CODES:
        if code not in held:
            order += 10
            rows.create(name=code, order=order, is_default=code in (DEFAULT,) and not has_default)


class Migration(migrations.Migration):
    dependencies = [("catalogs", "0003_currency")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
