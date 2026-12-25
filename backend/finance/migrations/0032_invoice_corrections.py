# Issued invoices whose month has newer numbers (design/finance.md §2.4). Additive: two new append-only tables; no
# invoice, report, credit note or adjustment is read or changed here, and nothing of the release before writes to them.
# In the database too, whatever the client:
#
# - a correction and a decision are never changed, deleted or truncated;
# - a correction names an issued or overdue invoice and takes its next number;
# - a decision is on its invoice's newest correction, which has a difference; the document that settles it is of the
#   same client and currency, was made after the difference was found and goes in its direction.
#
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

import uuid

import django.db.models.deletion
import django.db.models.expressions
from django.conf import settings
from django.db import migrations, models

FORWARD = """
CREATE FUNCTION finance_correction_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'invoice corrections are immutable: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_correction_next() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM finance_invoice i WHERE i.id = NEW.invoice_id AND i.status IN ('issued', 'overdue'))
        OR NEW.number <> 1 + (SELECT count(*) FROM finance_invoicecorrection c WHERE c.invoice_id = NEW.invoice_id) THEN
        RAISE EXCEPTION 'a correction names an issued invoice and takes its next number'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_correction_closing_valid() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    found finance_invoicecorrection%ROWTYPE;
    bill finance_invoice%ROWTYPE;
BEGIN
    SELECT * INTO found FROM finance_invoicecorrection WHERE id = NEW.correction_id;
    SELECT * INTO bill FROM finance_invoice WHERE id = found.invoice_id;
    IF bill.id IS NULL OR bill.status NOT IN ('issued', 'overdue') OR found.difference_minor = 0
        OR EXISTS (SELECT 1 FROM finance_invoicecorrection c
            WHERE c.invoice_id = found.invoice_id AND c.number > found.number) THEN
        RAISE EXCEPTION 'a decision is on the open correction of an issued invoice' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.credit_note_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM finance_creditnote n JOIN finance_invoice i ON i.id = n.invoice_id
        WHERE n.id = NEW.credit_note_id AND i.client_id = bill.client_id AND n.currency = bill.currency
            AND n.created_at > found.found_at AND n.for_reversed_orders IS NOT TRUE AND found.difference_minor < 0) THEN
        RAISE EXCEPTION 'this credit note does not settle this correction' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.adjustment_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM finance_adjustment a
        WHERE a.id = NEW.adjustment_id AND a.client_id = bill.client_id AND a.currency = bill.currency
            AND a.created_at > found.found_at AND (a.amount_minor > 0) = (found.difference_minor > 0)) THEN
        RAISE EXCEPTION 'this adjustment does not settle this correction' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_correction_next BEFORE INSERT ON finance_invoicecorrection
    FOR EACH ROW EXECUTE FUNCTION finance_correction_next();
CREATE TRIGGER finance_correction_no_change BEFORE UPDATE OR DELETE ON finance_invoicecorrection
    FOR EACH ROW EXECUTE FUNCTION finance_correction_refuse_change();
CREATE TRIGGER finance_correction_no_truncate BEFORE TRUNCATE ON finance_invoicecorrection
    FOR EACH STATEMENT EXECUTE FUNCTION finance_correction_refuse_change();
CREATE TRIGGER finance_correction_closing_valid BEFORE INSERT ON finance_correctionclosing
    FOR EACH ROW EXECUTE FUNCTION finance_correction_closing_valid();
CREATE TRIGGER finance_correction_closing_no_change BEFORE UPDATE OR DELETE ON finance_correctionclosing
    FOR EACH ROW EXECUTE FUNCTION finance_correction_refuse_change();
CREATE TRIGGER finance_correction_closing_no_truncate BEFORE TRUNCATE ON finance_correctionclosing
    FOR EACH STATEMENT EXECUTE FUNCTION finance_correction_refuse_change();
"""

# Unapplying exists only so a development database can go back (it drops the new tables).
BACKWARD = """
DROP TRIGGER finance_correction_closing_no_truncate ON finance_correctionclosing;
DROP TRIGGER finance_correction_closing_no_change ON finance_correctionclosing;
DROP TRIGGER finance_correction_closing_valid ON finance_correctionclosing;
DROP TRIGGER finance_correction_no_truncate ON finance_invoicecorrection;
DROP TRIGGER finance_correction_no_change ON finance_invoicecorrection;
DROP TRIGGER finance_correction_next ON finance_invoicecorrection;
DROP FUNCTION finance_correction_closing_valid();
DROP FUNCTION finance_correction_next();
DROP FUNCTION finance_correction_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0031_payment_fx_rate"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="InvoiceCorrection",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.PositiveIntegerField()),
                ("sales_invoiced_minor", models.BigIntegerField(blank=True, null=True)),
                ("sales_now_minor", models.BigIntegerField(blank=True, null=True)),
                ("orders_invoiced", models.PositiveIntegerField(blank=True, null=True)),
                ("orders_now", models.PositiveIntegerField(blank=True, null=True)),
                ("invoiced_minor", models.BigIntegerField()),
                ("now_minor", models.BigIntegerField()),
                ("order_credits_minor", models.BigIntegerField(db_default=0, default=0)),
                ("settled_minor", models.BigIntegerField(db_default=0, default=0)),
                ("difference_minor", models.BigIntegerField()),
                ("since", models.DateTimeField()),
                ("found_at", models.DateTimeField()),
                (
                    "invoice",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="corrections", to="finance.invoice"
                    ),
                ),
                (
                    "report",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="finance.monthlyreport",
                    ),
                ),
                (
                    "sales_totals",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="finance.salestotalsreport",
                    ),
                ),
            ],
            options={
                "ordering": ["invoice_id", "number"],
            },
        ),
        migrations.CreateModel(
            name="CorrectionClosing",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "outcome",
                    models.CharField(choices=[("settled", "Settled"), ("dismissed", "Dismissed")], max_length=9),
                ),
                ("reason", models.CharField(blank=True, db_default="", default="", max_length=500)),
                ("closed_at", models.DateTimeField()),
                (
                    "adjustment",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="settles",
                        to="finance.adjustment",
                    ),
                ),
                (
                    "closed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "credit_note",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="settles",
                        to="finance.creditnote",
                    ),
                ),
                (
                    "correction",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="closing",
                        to="finance.invoicecorrection",
                    ),
                ),
            ],
            options={
                "ordering": ["closed_at", "id"],
            },
        ),
        migrations.AddConstraint(
            model_name="invoicecorrection",
            constraint=models.UniqueConstraint(fields=("invoice", "number"), name="finance_correction_number"),
        ),
        migrations.AddConstraint(
            model_name="invoicecorrection",
            constraint=models.CheckConstraint(
                condition=models.Q(("number__gt", 0)), name="finance_correction_number_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="invoicecorrection",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "now_minor",
                        django.db.models.expressions.CombinedExpression(
                            django.db.models.expressions.CombinedExpression(
                                django.db.models.expressions.CombinedExpression(
                                    models.F("invoiced_minor"), "+", models.F("order_credits_minor")
                                ),
                                "+",
                                models.F("settled_minor"),
                            ),
                            "+",
                            models.F("difference_minor"),
                        ),
                    ),
                    ("order_credits_minor__lte", 0),
                ),
                name="finance_correction_adds_up",
            ),
        ),
        migrations.AddConstraint(
            model_name="correctionclosing",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("adjustment__isnull", True),
                        ("credit_note__isnull", False),
                        ("outcome", "settled"),
                        ("reason", ""),
                    ),
                    models.Q(
                        ("adjustment__isnull", False),
                        ("credit_note__isnull", True),
                        ("outcome", "settled"),
                        ("reason", ""),
                    ),
                    models.Q(
                        ("adjustment__isnull", True),
                        ("credit_note__isnull", True),
                        ("outcome", "dismissed"),
                        models.Q(("reason", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="finance_correction_closing_shape",
            ),
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
