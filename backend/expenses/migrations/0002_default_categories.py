"""The owner's categories (24 Dec). Editable afterwards: renamed or switched off on screen."""

from django.db import migrations

DEFAULTS = (
    ("servers", "Servers", "الخوادم"),
    ("video", "Video", "الفيديو"),
    ("ai", "AI", "الذكاء الاصطناعي"),
    ("domains", "Domains", "أسماء النطاقات"),
    ("tools", "Tools", "الأدوات"),
    ("salaries", "Salaries", "المرتبات"),
    ("marketing", "Marketing", "التسويق"),
    ("other", "Other", "أخرى"),
)


def seed(apps, schema_editor):
    category = apps.get_model("expenses", "ExpenseCategory")
    for slug, name, name_ar in DEFAULTS:
        category.objects.using(schema_editor.connection.alias).get_or_create(
            slug=slug, defaults={"name": name, "name_ar": name_ar}
        )


class Migration(migrations.Migration):
    dependencies = [("expenses", "0001_initial")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
