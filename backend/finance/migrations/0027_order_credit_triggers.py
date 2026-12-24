# Billed orders and order credits (design/finance.md §3.6) in the database too, whatever the client:
#
# - a billed order is never changed, deleted or truncated; it names a paid event of the client, on a commission line of
#   an invoice that is issued, and no other issued or overdue invoice bills the same event;
# - a credit line corrects a commission line of another invoice of its client and currency;
# - an invoice is not issued with a credit that corrects a void invoice, or that takes a line's credits (on issued and
#   overdue invoices) over what the line billed;
# - an invoice whose orders an issued or overdue invoice credits is not voided.
#
# The service holds the client's row lock for each of these writes, so what a trigger reads does not change under it.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION finance_billed_order_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'finance billed orders are kept: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_billed_order_valid() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM finance_invoiceline line
            JOIN finance_invoice invoice ON invoice.id = line.invoice_id
            JOIN finance_salesevent event ON event.id = NEW.event_id
        WHERE line.id = NEW.line_id AND line.kind = 'commission' AND invoice.status IN ('issued', 'overdue')
            AND event.kind = 'paid' AND event.client_id = invoice.client_id) THEN
        RAISE EXCEPTION 'a billed order is a paid event of the client, on an issued commission line'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM finance_billedorder other
            JOIN finance_invoiceline line ON line.id = other.line_id
            JOIN finance_invoice invoice ON invoice.id = line.invoice_id
        WHERE other.event_id = NEW.event_id AND invoice.status IN ('issued', 'overdue')) THEN
        RAISE EXCEPTION 'a paid order is billed once' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_order_credit_matches() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM finance_invoiceline billed
            JOIN finance_invoice source ON source.id = billed.invoice_id
            JOIN finance_invoice invoice ON invoice.id = NEW.invoice_id
        WHERE billed.id = NEW.corrects_id AND billed.kind = 'commission' AND source.id <> invoice.id
            AND source.client_id = invoice.client_id AND source.currency = invoice.currency) THEN
        RAISE EXCEPTION 'an order credit corrects a commission line of another invoice of its client and currency'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_order_credit_limit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM finance_invoiceline line
            JOIN finance_invoiceline billed ON billed.id = line.corrects_id
            JOIN finance_invoice source ON source.id = billed.invoice_id
        WHERE line.invoice_id = NEW.id AND (
            source.status NOT IN ('issued', 'overdue')
            OR billed.amount_minor + line.amount_minor + COALESCE((
                SELECT SUM(other.amount_minor) FROM finance_invoiceline other
                    JOIN finance_invoice i ON i.id = other.invoice_id
                WHERE other.corrects_id = billed.id AND other.invoice_id <> NEW.id
                    AND i.status IN ('issued', 'overdue')), 0) < 0)) THEN
        RAISE EXCEPTION 'order credits never exceed what the line they correct billed'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_order_credit_keeps_source() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM finance_invoiceline billed
            JOIN finance_invoiceline credit ON credit.corrects_id = billed.id
            JOIN finance_invoice i ON i.id = credit.invoice_id
        WHERE billed.invoice_id = NEW.id AND i.status IN ('issued', 'overdue')) THEN
        RAISE EXCEPTION 'an invoice whose orders another invoice credits is not voided'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_billed_order_no_change BEFORE UPDATE OR DELETE ON finance_billedorder
    FOR EACH ROW EXECUTE FUNCTION finance_billed_order_refuse_change();
CREATE TRIGGER finance_billed_order_no_truncate BEFORE TRUNCATE ON finance_billedorder
    FOR EACH STATEMENT EXECUTE FUNCTION finance_billed_order_refuse_change();
CREATE TRIGGER finance_billed_order_valid BEFORE INSERT ON finance_billedorder
    FOR EACH ROW EXECUTE FUNCTION finance_billed_order_valid();
CREATE TRIGGER finance_order_credit_matches BEFORE INSERT OR UPDATE ON finance_invoiceline
    FOR EACH ROW WHEN (NEW.corrects_id IS NOT NULL) EXECUTE FUNCTION finance_order_credit_matches();
CREATE TRIGGER finance_order_credit_limit BEFORE UPDATE ON finance_invoice
    FOR EACH ROW WHEN (OLD.status = 'draft' AND NEW.status IN ('issued', 'overdue'))
    EXECUTE FUNCTION finance_order_credit_limit();
CREATE TRIGGER finance_order_credit_keeps_source BEFORE UPDATE ON finance_invoice
    FOR EACH ROW WHEN (OLD.status IN ('issued', 'overdue') AND NEW.status = 'void')
    EXECUTE FUNCTION finance_order_credit_keeps_source();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER finance_order_credit_keeps_source ON finance_invoice;
DROP TRIGGER finance_order_credit_limit ON finance_invoice;
DROP TRIGGER finance_order_credit_matches ON finance_invoiceline;
DROP TRIGGER finance_billed_order_valid ON finance_billedorder;
DROP TRIGGER finance_billed_order_no_truncate ON finance_billedorder;
DROP TRIGGER finance_billed_order_no_change ON finance_billedorder;
DROP FUNCTION finance_order_credit_keeps_source();
DROP FUNCTION finance_order_credit_limit();
DROP FUNCTION finance_order_credit_matches();
DROP FUNCTION finance_billed_order_valid();
DROP FUNCTION finance_billed_order_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0026_order_credits")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
