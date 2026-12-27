# Receipts of a payment or refund (owner, 25 Dec), kept as an expense's are (expenses migrations 0007 and 0008).
# Additive: two new append-only tables; no payment is read or written here. In the database too, whatever the client:
#
# - a receipt and its withdrawal are never changed, deleted or truncated;
# - a receipt is inserted only for a payment or refund (never a reversal), and only when its size and SHA-256 are those
#   of the bytes stored with it.
#
# Only DDL by the table owner gets past these.

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


TABLES = ("finance_paymentreceipt", "finance_paymentreceiptwithdrawal")

FORWARD = """
CREATE FUNCTION finance_receipt_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'payment receipts are kept for good: % on % is refused (withdraw it)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;
CREATE FUNCTION finance_receipt_matches() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.size <> octet_length(NEW.content) OR NEW.sha256 <> encode(sha256(NEW.content), 'hex') THEN
        RAISE EXCEPTION 'a receipt names the size and SHA-256 of its own bytes' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM finance_payment WHERE id = NEW.payment_id AND kind = 'reversal') THEN
        RAISE EXCEPTION 'a receipt goes with a payment, not a reversal' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER finance_paymentreceipt_matches BEFORE INSERT ON finance_paymentreceipt
    FOR EACH ROW EXECUTE FUNCTION finance_receipt_matches();
""" + "".join(
    f"""
CREATE TRIGGER {table}_no_change BEFORE UPDATE OR DELETE ON {table}
    FOR EACH ROW EXECUTE FUNCTION finance_receipt_refuse_change();
CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}
    FOR EACH STATEMENT EXECUTE FUNCTION finance_receipt_refuse_change();
"""
    for table in TABLES
)

# For a development database only: unapplying this migration also drops the tables and the files in them.
BACKWARD = (
    "".join(f"DROP TRIGGER {t}_no_truncate ON {t}; DROP TRIGGER {t}_no_change ON {t};" for t in TABLES)
    + "DROP TRIGGER finance_paymentreceipt_matches ON finance_paymentreceipt;"
    + "DROP FUNCTION finance_receipt_matches(); DROP FUNCTION finance_receipt_refuse_change();"
)


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0032_invoice_corrections'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='PaymentReceipt',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('file_type', models.CharField(choices=[('pdf', 'Pdf'), ('png', 'Png'), ('jpg', 'Jpg'), ('webp', 'Webp')], max_length=4)),
                ('content', models.BinaryField()),
                ('size', models.PositiveIntegerField()),
                ('sha256', models.CharField(max_length=64)),
                ('added_at', models.DateTimeField()),
                ('added_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('payment', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='receipts', to='finance.payment')),
            ],
            options={
                'ordering': ['payment_id', 'added_at', 'id'],
            },
        ),
        migrations.CreateModel(
            name='PaymentReceiptWithdrawal',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('reason', models.CharField(max_length=500)),
                ('withdrawn_at', models.DateTimeField()),
                ('receipt', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='withdrawal', to='finance.paymentreceipt')),
                ('withdrawn_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['withdrawn_at', 'id'],
            },
        ),
        migrations.AddConstraint(
            model_name='paymentreceipt',
            constraint=models.CheckConstraint(condition=models.Q(('file_type__in', ['pdf', 'png', 'jpg', 'webp'])), name='finance_receipt_type_known'),
        ),
        migrations.AddConstraint(
            model_name='paymentreceipt',
            constraint=models.CheckConstraint(condition=models.Q(('size__gte', 1), ('size__lte', 5242880)), name='finance_receipt_size_bounded'),
        ),
        migrations.AddConstraint(
            model_name='paymentreceiptwithdrawal',
            constraint=models.CheckConstraint(condition=models.Q(('reason', ''), _negated=True), name='finance_receipt_withdrawal_reason'),
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
