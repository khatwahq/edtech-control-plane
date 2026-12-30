# Which invoices a payment pays (design/finance.md §1.9). Additive: a new append-only table; no payment or invoice is
# read or written here, so every existing invoice reads as unpaid until a person links its payment. In the database too,
# whatever the client:
#
# - an allocation is never changed, deleted or truncated; it is cancelled once, by a row that copies it;
# - it names a payment (never a refund or a reversal) that is not reversed, and an issued or overdue invoice of the same
#   client and currency;
# - the allocations that count (not cancelled, their payment not reversed) never exceed the payment's amount, nor what
#   the invoice has left after its credit notes;
# - an invoice with an allocation that counts is not voided.
#
# The insert locks the invoice, then the payment, so two writers that skip the client's lock never both fit. A payment
# reversed, or a credit note written, meanwhile needs no lock: both are allowed after an allocation too.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

FORWARD = """
CREATE FUNCTION finance_allocation_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'payment allocations are immutable: % on % is refused (cancel it)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_allocation_valid() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    bill finance_invoice%ROWTYPE;
    money finance_payment%ROWTYPE;
    named finance_paymentallocation%ROWTYPE;
    used numeric;
BEGIN
    IF NEW.cancels_id IS NOT NULL THEN
        SELECT * INTO named FROM finance_paymentallocation WHERE id = NEW.cancels_id;
        IF NOT FOUND OR named.cancels_id IS NOT NULL OR named.payment_id <> NEW.payment_id
            OR named.invoice_id <> NEW.invoice_id OR named.amount_minor <> NEW.amount_minor THEN
            RAISE EXCEPTION 'a cancellation names an allocation and copies its payment, invoice and amount'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    SELECT * INTO bill FROM finance_invoice WHERE id = NEW.invoice_id FOR NO KEY UPDATE;
    SELECT * INTO money FROM finance_payment WHERE id = NEW.payment_id FOR NO KEY UPDATE;
    IF bill.id IS NULL OR money.id IS NULL OR money.kind <> 'payment' OR bill.status NOT IN ('issued', 'overdue')
        OR bill.client_id <> money.client_id OR bill.currency <> money.currency
        OR EXISTS (SELECT 1 FROM finance_payment r WHERE r.reverses_id = money.id) THEN
        RAISE EXCEPTION 'an allocation links a standing payment and an issued invoice of one client and currency'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(SUM(a.amount_minor), 0) INTO used FROM finance_paymentallocation a
        WHERE a.payment_id = money.id AND a.cancels_id IS NULL
            AND NOT EXISTS (SELECT 1 FROM finance_paymentallocation c WHERE c.cancels_id = a.id);
    IF used + NEW.amount_minor > money.amount_minor THEN
        RAISE EXCEPTION 'the allocations of a payment never exceed its amount' USING ERRCODE = 'check_violation';
    END IF;
    IF finance_invoice_paid(bill.id) + NEW.amount_minor > bill.total_minor - COALESCE((
            SELECT SUM(n.amount_minor) FROM finance_creditnote n WHERE n.invoice_id = bill.id), 0) THEN
        RAISE EXCEPTION 'the allocations of an invoice never exceed what is open on it'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

-- what is paid on an invoice: its allocations that are not cancelled and whose payment is not reversed. VOLATILE (the
-- default) on purpose: called after a lock was waited for, it must see what the other writer committed.
CREATE FUNCTION finance_invoice_paid(bill uuid) RETURNS numeric LANGUAGE sql VOLATILE AS $$
    SELECT COALESCE(SUM(a.amount_minor), 0) FROM finance_paymentallocation a
    WHERE a.invoice_id = bill AND a.cancels_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM finance_paymentallocation c WHERE c.cancels_id = a.id)
        AND NOT EXISTS (SELECT 1 FROM finance_payment r WHERE r.reverses_id = a.payment_id)
$$;

CREATE FUNCTION finance_paid_invoice_kept() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF finance_invoice_paid(NEW.id) > 0 THEN
        RAISE EXCEPTION 'an invoice that a payment is allocated to is not voided' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_allocation_valid BEFORE INSERT ON finance_paymentallocation
    FOR EACH ROW EXECUTE FUNCTION finance_allocation_valid();
CREATE TRIGGER finance_allocation_no_change BEFORE UPDATE OR DELETE ON finance_paymentallocation
    FOR EACH ROW EXECUTE FUNCTION finance_allocation_refuse_change();
CREATE TRIGGER finance_allocation_no_truncate BEFORE TRUNCATE ON finance_paymentallocation
    FOR EACH STATEMENT EXECUTE FUNCTION finance_allocation_refuse_change();
CREATE TRIGGER finance_paid_invoice_kept BEFORE UPDATE ON finance_invoice
    FOR EACH ROW WHEN (OLD.status <> 'void' AND NEW.status = 'void') EXECUTE FUNCTION finance_paid_invoice_kept();
"""

# Unapplying exists only so a development database can go back (it drops the new table).
BACKWARD = """
DROP TRIGGER finance_paid_invoice_kept ON finance_invoice;
DROP TRIGGER finance_allocation_no_truncate ON finance_paymentallocation;
DROP TRIGGER finance_allocation_no_change ON finance_paymentallocation;
DROP TRIGGER finance_allocation_valid ON finance_paymentallocation;
DROP FUNCTION finance_paid_invoice_kept();
DROP FUNCTION finance_allocation_valid();
DROP FUNCTION finance_invoice_paid(uuid);
DROP FUNCTION finance_allocation_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0028_order_credit_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PaymentAllocation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("amount_minor", models.BigIntegerField()),
                ("reason", models.CharField(blank=True, default="", max_length=500)),
                ("recorded_at", models.DateTimeField()),
                (
                    "cancels",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cancelled_by",
                        to="finance.paymentallocation",
                    ),
                ),
                (
                    "invoice",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="allocations", to="finance.invoice"
                    ),
                ),
                (
                    "payment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="allocations", to="finance.payment"
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "ordering": ["recorded_at", "id"],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("amount_minor__gt", 0)), name="finance_allocation_amount_positive"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("cancels__isnull", True), ("reason", "")),
                            models.Q(("cancels__isnull", False), models.Q(("reason", ""), _negated=True)),
                            _connector="OR",
                        ),
                        name="finance_allocation_cancel_shape",
                    ),
                ],
            },
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
