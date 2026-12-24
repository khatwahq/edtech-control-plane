# A fixed amount per paid order (owner, 24 Dec; design/finance.md §3.5). Additive: a nullable column with no default,
# two checks no stored row can break (none has the new model) and no UPDATE on the append-only table (migration 0002).
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0022_service_charge_triggers"),
    ]

    operations = [
        migrations.AddField(
            model_name="commissionterms",
            name="per_order_minor",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="commissionterms",
            name="model",
            field=models.CharField(
                choices=[
                    ("percent", "Percent"),
                    ("flat", "Flat"),
                    ("tiered", "Tiered"),
                    ("hybrid", "Hybrid"),
                    ("student_band", "Student Band"),
                    ("per_order", "Per Order"),
                ],
                max_length=12,
            ),
        ),
        migrations.AlterField(
            model_name="financesettings",
            name="commission_model",
            field=models.CharField(
                blank=True,
                choices=[
                    ("percent", "Percent"),
                    ("flat", "Flat"),
                    ("tiered", "Tiered"),
                    ("hybrid", "Hybrid"),
                    ("student_band", "Student Band"),
                    ("per_order", "Per Order"),
                ],
                max_length=12,
                null=True,
            ),
        ),
        migrations.AddConstraint(
            model_name="commissionterms",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("per_order_minor__isnull", True),
                    models.Q(("model", "per_order"), ("per_order_minor__gte", 0)),
                    _connector="OR",
                ),
                name="finance_terms_per_order_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="commissionterms",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("model", "per_order"), _negated=True),
                    models.Q(("bands__isnull", True), ("rate_bp__isnull", True), ("tiers__isnull", True)),
                    _connector="OR",
                ),
                name="finance_terms_per_order_alone",
            ),
        ),
    ]
