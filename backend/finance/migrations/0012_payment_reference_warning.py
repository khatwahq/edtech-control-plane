# FQ13 (decision 45): a repeated reference is a warning the person confirms with a reason, matched by kind and a
# normalised reference in the service (finance/payments.py), no longer a database refusal per (client, method,
# reference). The ``finance_payment_duplicate_reason`` check already allows a confirmed row of either kind.

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0011_candidate_triggers"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="payment",
            name="finance_payment_reference_once",
        ),
    ]
