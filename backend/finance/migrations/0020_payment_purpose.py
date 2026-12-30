# What a payment is for (owner, 24 Dec). Additive: a nullable column, no default, no backfill, so every existing row
# stays "not classified" and no UPDATE runs on the immutable table (migration 0007). The reversal trigger's function is
# replaced so that a reversal also carries the purpose of the row it cancels.

from django.db import migrations, models

FUNCTION = """
CREATE OR REPLACE FUNCTION finance_payment_reversal_matches() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    original finance_payment%ROWTYPE;
BEGIN
    IF NEW.reverses_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO original FROM finance_payment WHERE id = NEW.reverses_id;
    IF NOT FOUND OR original.kind = 'reversal' OR original.client_id <> NEW.client_id
        OR original.amount_minor <> NEW.amount_minor OR original.currency <> NEW.currency
        OR original.method <> NEW.method{purpose} THEN
        RAISE EXCEPTION 'a reversal cancels a payment or refund of its client, with its amount, currency and method'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
"""

FORWARD = FUNCTION.format(purpose="\n        OR original.purpose IS DISTINCT FROM NEW.purpose")
BACKWARD = FUNCTION.format(purpose="")  # as migration 0007 made it


class Migration(migrations.Migration):
    dependencies = [("finance", "0019_contract_upfront")]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="purpose",
            field=models.CharField(
                blank=True,
                choices=[("upfront", "Upfront"), ("revenue_share", "Revenue Share"), ("other", "Other")],
                max_length=13,
                null=True,
            ),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("purpose__isnull", True),
                    ("purpose__in", ["upfront", "revenue_share", "other"]),
                    _connector="OR",
                ),
                name="finance_payment_purpose_known",
            ),
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
