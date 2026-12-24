# What a payment is for, classified or corrected after it was recorded (design/finance.md §1.3). Additive: a new
# append-only table beside the payments; no payment row is read or written. In the database too, whatever the client: a
# tag is never changed, deleted or truncated, names a payment or a refund (never a reversal, which follows its row), and
# takes the next number of its payment, as the service tags do (migration 0024).

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

FORWARD = """
CREATE FUNCTION finance_payment_purpose_tag_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'payment purpose tags are immutable: % on % is refused (add a newer tag)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_payment_purpose_tag_next() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM finance_payment p WHERE p.id = NEW.payment_id AND p.kind = 'reversal')
        OR NEW.number <> 1 + (SELECT count(*) FROM finance_paymentpurposetag t WHERE t.payment_id = NEW.payment_id) THEN
        RAISE EXCEPTION 'a purpose tag names a payment or a refund and takes its next number'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_payment_purpose_tag_next BEFORE INSERT ON finance_paymentpurposetag
    FOR EACH ROW EXECUTE FUNCTION finance_payment_purpose_tag_next();
CREATE TRIGGER finance_payment_purpose_tag_no_change BEFORE UPDATE OR DELETE ON finance_paymentpurposetag
    FOR EACH ROW EXECUTE FUNCTION finance_payment_purpose_tag_refuse_change();
CREATE TRIGGER finance_payment_purpose_tag_no_truncate BEFORE TRUNCATE ON finance_paymentpurposetag
    FOR EACH STATEMENT EXECUTE FUNCTION finance_payment_purpose_tag_refuse_change();
"""

# Unapplying exists only so a development database can go back (it drops the new table).
BACKWARD = """
DROP TRIGGER finance_payment_purpose_tag_no_truncate ON finance_paymentpurposetag;
DROP TRIGGER finance_payment_purpose_tag_no_change ON finance_paymentpurposetag;
DROP TRIGGER finance_payment_purpose_tag_next ON finance_paymentpurposetag;
DROP FUNCTION finance_payment_purpose_tag_next();
DROP FUNCTION finance_payment_purpose_tag_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0024_payment_service"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PaymentPurposeTag",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.PositiveIntegerField()),
                (
                    "purpose",
                    models.CharField(
                        blank=True,
                        choices=[("upfront", "Upfront"), ("revenue_share", "Revenue Share"), ("other", "Other")],
                        default="",
                        max_length=13,
                    ),
                ),
                (
                    "payment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="purpose_tags", to="finance.payment"
                    ),
                ),
                (
                    "tagged_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "ordering": ["payment_id", "number"],
                "constraints": [
                    models.UniqueConstraint(fields=("payment", "number"), name="finance_payment_purpose_tag_number"),
                    models.CheckConstraint(
                        condition=models.Q(("number__gt", 0)), name="finance_payment_purpose_tag_positive"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("purpose__in", ["", "upfront", "revenue_share", "other"])),
                        name="finance_payment_purpose_tag_known",
                    ),
                ],
            },
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
