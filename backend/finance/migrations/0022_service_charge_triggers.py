# Service charges (design/finance.md §4.6) in the database too, whatever the client, as payments are (migration 0007):
#
# - a charge and a reversal are never changed, deleted or truncated;
# - a charge on an issued or overdue invoice is not reversed;
# - an invoice line that bills a charge names one of the invoice's client and currency, with its amount;
# - an invoice is not issued with a charge that is reversed or that another issued or overdue invoice carries.
#
# The service holds the client's row lock for each of these writes, so what a trigger reads does not change under it.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION finance_charge_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'finance service charges are kept: % on % is refused (reverse it)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_charge_reversal_open() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM finance_invoiceline line JOIN finance_invoice invoice ON invoice.id = line.invoice_id
               WHERE line.charge_id = NEW.charge_id AND invoice.status IN ('issued', 'overdue')) THEN
        RAISE EXCEPTION 'a charge on an issued invoice is not reversed' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_charge_line_matches() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.charge_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM finance_servicecharge charge JOIN finance_invoice invoice ON invoice.id = NEW.invoice_id
        WHERE charge.id = NEW.charge_id AND charge.client_id = invoice.client_id
            AND charge.currency = invoice.currency AND charge.amount_minor = NEW.amount_minor) THEN
        RAISE EXCEPTION 'a charge line bills a charge of its invoice''s client and currency, with its amount'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_charge_billed_once() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM finance_invoiceline line WHERE line.invoice_id = NEW.id AND line.charge_id IS NOT NULL AND (
            EXISTS (SELECT 1 FROM finance_servicechargereversal r WHERE r.charge_id = line.charge_id)
            OR EXISTS (SELECT 1 FROM finance_invoiceline other JOIN finance_invoice i ON i.id = other.invoice_id
                       WHERE other.charge_id = line.charge_id
                           AND (other.invoice_id <> NEW.id OR other.id <> line.id)
                           AND (other.invoice_id = NEW.id OR i.status IN ('issued', 'overdue'))))) THEN
        RAISE EXCEPTION 'a service charge is billed once, and never after its reversal'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_charge_no_change BEFORE UPDATE OR DELETE ON finance_servicecharge
    FOR EACH ROW EXECUTE FUNCTION finance_charge_refuse_change();
CREATE TRIGGER finance_charge_no_truncate BEFORE TRUNCATE ON finance_servicecharge
    FOR EACH STATEMENT EXECUTE FUNCTION finance_charge_refuse_change();
CREATE TRIGGER finance_charge_reversal_no_change BEFORE UPDATE OR DELETE ON finance_servicechargereversal
    FOR EACH ROW EXECUTE FUNCTION finance_charge_refuse_change();
CREATE TRIGGER finance_charge_reversal_no_truncate BEFORE TRUNCATE ON finance_servicechargereversal
    FOR EACH STATEMENT EXECUTE FUNCTION finance_charge_refuse_change();
CREATE TRIGGER finance_charge_reversal_open BEFORE INSERT ON finance_servicechargereversal
    FOR EACH ROW EXECUTE FUNCTION finance_charge_reversal_open();
CREATE TRIGGER finance_charge_line_matches BEFORE INSERT OR UPDATE ON finance_invoiceline
    FOR EACH ROW EXECUTE FUNCTION finance_charge_line_matches();
CREATE TRIGGER finance_charge_billed_once BEFORE UPDATE ON finance_invoice
    FOR EACH ROW WHEN (OLD.status = 'draft' AND NEW.status IN ('issued', 'overdue'))
    EXECUTE FUNCTION finance_charge_billed_once();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER finance_charge_billed_once ON finance_invoice;
DROP TRIGGER finance_charge_line_matches ON finance_invoiceline;
DROP TRIGGER finance_charge_reversal_open ON finance_servicechargereversal;
DROP TRIGGER finance_charge_reversal_no_truncate ON finance_servicechargereversal;
DROP TRIGGER finance_charge_reversal_no_change ON finance_servicechargereversal;
DROP TRIGGER finance_charge_no_truncate ON finance_servicecharge;
DROP TRIGGER finance_charge_no_change ON finance_servicecharge;
DROP FUNCTION finance_charge_billed_once();
DROP FUNCTION finance_charge_line_matches();
DROP FUNCTION finance_charge_reversal_open();
DROP FUNCTION finance_charge_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0021_service_charges")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
