# The EGP rate of a payment, as entered (design/finance.md §1.3). Expand only: a nullable column, no default, no
# backfill, so every existing row stays valid with no rate and no UPDATE runs on the immutable table (migration 0007).
# The reversal trigger's function is replaced so that a reversal carries the rate of the row it cancels: another rate is
# refused, and a missing one is copied. The copy is for the code before this migration, which does not know the column
# and must still be able to record and reverse on the new database.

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
        OR original.method <> NEW.method
        OR original.purpose IS DISTINCT FROM NEW.purpose{refuse} THEN
        RAISE EXCEPTION 'a reversal cancels a payment or refund of its client, with its amount, currency and method'
            USING ERRCODE = 'check_violation';
    END IF;{copy}
    RETURN NEW;
END
$$;
"""

FORWARD = FUNCTION.format(
    refuse="\n        OR (NEW.fx_rate IS NOT NULL AND original.fx_rate IS DISTINCT FROM NEW.fx_rate)",
    copy="\n    NEW.fx_rate := original.fx_rate;",
)
BACKWARD = FUNCTION.format(refuse="", copy="")  # as migration 0020 made it


class Migration(migrations.Migration):
    dependencies = [("finance", "0030_invoice_footer")]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="fx_rate",
            field=models.DecimalField(blank=True, decimal_places=10, max_digits=20, null=True),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("fx_rate__isnull", True),
                    models.Q(("fx_rate__gt", 0), models.Q(("currency", "EGP"), _negated=True)),
                    _connector="OR",
                ),
                name="finance_payment_fx_rate",
            ),
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
