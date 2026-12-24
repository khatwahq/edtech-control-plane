# Which service money is for (design/finance.md §1.8). Additive: a new append-only table beside the payments (no payment
# row is read or written), and the adjustments' service, "lms" for the rows already there (a column default: no UPDATE
# runs on them). In the database too, whatever the client: a tag is never changed, deleted or truncated, names a payment
# or a refund (never a reversal, which follows its row), and takes the next number of its payment.

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

FORWARD = """
CREATE FUNCTION finance_payment_tag_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'payment service tags are immutable: % on % is refused (add a newer tag)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_payment_tag_next() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM finance_payment p WHERE p.id = NEW.payment_id AND p.kind = 'reversal')
        OR NEW.number <> 1 + (SELECT count(*) FROM finance_paymentservicetag t WHERE t.payment_id = NEW.payment_id) THEN
        RAISE EXCEPTION 'a service tag names a payment or a refund and takes its next number'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_payment_tag_next BEFORE INSERT ON finance_paymentservicetag
    FOR EACH ROW EXECUTE FUNCTION finance_payment_tag_next();
CREATE TRIGGER finance_payment_tag_no_change BEFORE UPDATE OR DELETE ON finance_paymentservicetag
    FOR EACH ROW EXECUTE FUNCTION finance_payment_tag_refuse_change();
CREATE TRIGGER finance_payment_tag_no_truncate BEFORE TRUNCATE ON finance_paymentservicetag
    FOR EACH STATEMENT EXECUTE FUNCTION finance_payment_tag_refuse_change();
"""

# Unapplying exists only so a development database can go back (it drops the new table).
BACKWARD = """
DROP TRIGGER finance_payment_tag_no_truncate ON finance_paymentservicetag;
DROP TRIGGER finance_payment_tag_no_change ON finance_paymentservicetag;
DROP TRIGGER finance_payment_tag_next ON finance_paymentservicetag;
DROP FUNCTION finance_payment_tag_next();
DROP FUNCTION finance_payment_tag_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0022_service_charge_triggers"),
        ("fleet", "0012_client_offsite_backup_waived"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PaymentServiceTag",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.PositiveIntegerField()),
                (
                    "service",
                    models.CharField(
                        blank=True,
                        choices=[("lms", "Lms"), ("khatwa_ai", "Khatwa Ai"), ("vstream", "Vstream")],
                        default="",
                        max_length=9,
                    ),
                ),
            ],
            options={
                "ordering": ["payment_id", "number"],
            },
        ),
        migrations.AddField(
            model_name="adjustment",
            name="service",
            field=models.CharField(
                choices=[("lms", "Lms"), ("khatwa_ai", "Khatwa Ai"), ("vstream", "Vstream")],
                default="lms",
                max_length=9,
            ),
        ),
        migrations.AddConstraint(
            model_name="adjustment",
            constraint=models.CheckConstraint(
                condition=models.Q(("service__in", ["lms", "khatwa_ai", "vstream"])),
                name="finance_adjustment_service_known",
            ),
        ),
        migrations.AddField(
            model_name="paymentservicetag",
            name="payment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="service_tags", to="finance.payment"
            ),
        ),
        migrations.AddField(
            model_name="paymentservicetag",
            name="tagged_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddConstraint(
            model_name="paymentservicetag",
            constraint=models.UniqueConstraint(fields=("payment", "number"), name="finance_payment_tag_number"),
        ),
        migrations.AddConstraint(
            model_name="paymentservicetag",
            constraint=models.CheckConstraint(
                condition=models.Q(("number__gt", 0)), name="finance_payment_tag_number_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="paymentservicetag",
            constraint=models.CheckConstraint(
                condition=models.Q(("service__in", ["", "lms", "khatwa_ai", "vstream"])),
                name="finance_payment_tag_service_known",
            ),
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
