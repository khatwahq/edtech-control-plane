from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0018_sales_totals")]

    operations = [
        migrations.AddField(
            model_name="contractversion",
            name="upfront_minor",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="contractversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("upfront_minor__isnull", True), ("upfront_minor__gte", 0), _connector="OR"),
                name="finance_upfront_not_negative",
            ),
        ),
    ]
