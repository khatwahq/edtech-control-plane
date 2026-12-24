# The orders an issued per-order commission line billed, and the line that credits one reversed later (design/finance.md
# §3.6). Additive: a new table, nullable columns and a wider kind; no stored line has the new kind.

import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0025_payment_purpose_tag"),
    ]

    operations = [
        migrations.CreateModel(
            name="BilledOrder",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "ordering": ["line_id", "id"],
            },
        ),
        migrations.RemoveConstraint(
            model_name="invoiceline",
            name="finance_invoice_line_kind",
        ),
        migrations.RemoveConstraint(
            model_name="invoiceline",
            name="finance_invoice_line_shape",
        ),
        migrations.AddField(
            model_name="invoiceline",
            name="corrects",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="credit_lines",
                to="finance.invoiceline",
            ),
        ),
        migrations.AlterField(
            model_name="invoiceline",
            name="kind",
            field=models.CharField(
                choices=[
                    ("base_fee", "Base Fee"),
                    ("commission", "Commission"),
                    ("adjustment", "Adjustment"),
                    ("charge", "Charge"),
                    ("order_credit", "Order Credit"),
                ],
                max_length=12,
            ),
        ),
        migrations.AddConstraint(
            model_name="invoiceline",
            constraint=models.UniqueConstraint(fields=("invoice", "corrects"), name="finance_invoice_line_one_credit"),
        ),
        migrations.AddConstraint(
            model_name="invoiceline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("amount_minor__lt", 0), ("corrects__isnull", False), ("kind", "order_credit")),
                    models.Q(models.Q(("kind", "order_credit"), _negated=True), ("corrects__isnull", True)),
                    _connector="OR",
                ),
                name="finance_invoice_line_credit",
            ),
        ),
        migrations.AddConstraint(
            model_name="invoiceline",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["base_fee", "commission", "adjustment", "charge", "order_credit"])),
                name="finance_invoice_line_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="invoiceline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("adjustment__isnull", False), ("charge__isnull", True), ("kind", "adjustment")),
                    models.Q(
                        ("adjustment__isnull", True),
                        ("amount_minor__gt", 0),
                        ("charge__isnull", False),
                        ("kind", "charge"),
                    ),
                    models.Q(("adjustment__isnull", True), ("charge__isnull", True), ("kind", "order_credit")),
                    models.Q(
                        models.Q(("kind__in", ["adjustment", "charge", "order_credit"]), _negated=True),
                        ("adjustment__isnull", True),
                        ("amount_minor__gte", 0),
                        ("charge__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="finance_invoice_line_shape",
            ),
        ),
        migrations.AddField(
            model_name="billedorder",
            name="event",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to="finance.salesevent"
            ),
        ),
        migrations.AddField(
            model_name="billedorder",
            name="line",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="billed_orders", to="finance.invoiceline"
            ),
        ),
        migrations.AddConstraint(
            model_name="billedorder",
            constraint=models.UniqueConstraint(fields=("line", "event"), name="finance_billed_order_once_per_line"),
        ),
        migrations.AddField(
            model_name="creditnote",
            name="for_reversed_orders",
            field=models.BooleanField(blank=True, null=True),
        ),
    ]
