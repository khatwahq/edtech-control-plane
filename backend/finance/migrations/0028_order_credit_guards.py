# What is given back for reversed orders (design/finance.md §3.6), guarded by the database with the credit notes included,
# whoever writes. Migration 0027 counted credit lines only, and added them up without a lock. Now:
#
# - for each billed invoice, the credits of its lines on issued and overdue invoices plus its credit notes with
#   for_reversed_orders true never exceed what its per-order commission lines billed for the orders reversed since (each
#   line: the smaller of its amount and its reversed orders at the amount per order). Checked when an invoice with credit
#   lines is issued, and when such a note is written;
# - such a note is only on an issued or overdue invoice that has billed orders.
#
# **The database guards "never more than was billed for reversed orders".** Only the service (finance.order_credits)
# guards the tighter "never more than is owed": what the month would have cost without those orders after the minimum and
# the cap, an order paid again inside the billed days, and the other notes on the invoice.
#
# Every writer takes the client's row lock first (building, issuing and voiding an invoice, a credit note, and the sales
# receiver that stores the events), so what the service reads does not change under it. For a writer that does not, these
# triggers lock the billed invoice's commission lines, by ascending id, before they add up: the second of two waits, and
# then sees the first. FOR NO KEY UPDATE, not FOR UPDATE: inserting a credit line or a billed order holds the weaker KEY
# SHARE of its foreign key, and with FOR UPDATE two such writers would each wait for the other.

from django.db import migrations

FORWARD = """
-- the most that may be given back for the orders of an invoice
CREATE FUNCTION finance_orders_limit(source uuid) RETURNS numeric LANGUAGE sql STABLE AS $$
    SELECT COALESCE(SUM(LEAST(line.amount_minor, (line.basis->>'per_order_minor')::numeric * (
        SELECT COUNT(*) FROM finance_billedorder o JOIN finance_salesevent paid ON paid.id = o.event_id
        WHERE o.line_id = line.id AND EXISTS (
            SELECT 1 FROM finance_salesevent later
            WHERE later.client_id = paid.client_id AND later.order_ref = paid.order_ref AND later.kind = 'reversed'
                AND later.seq > paid.seq)))), 0)
    FROM finance_invoiceline line
    WHERE line.invoice_id = source AND line.kind = 'commission' AND line.basis->>'model' = 'per_order'
$$;

-- what was given back: by issued and overdue invoices (and the one being issued), and by credit notes for the orders
CREATE FUNCTION finance_orders_given_back(source uuid, issuing uuid) RETURNS numeric LANGUAGE sql STABLE AS $$
    SELECT COALESCE((
        SELECT -SUM(credit.amount_minor) FROM finance_invoiceline credit
            JOIN finance_invoiceline billed ON billed.id = credit.corrects_id
            JOIN finance_invoice i ON i.id = credit.invoice_id
        WHERE billed.invoice_id = source AND (i.status IN ('issued', 'overdue') OR i.id = issuing)), 0)
    + COALESCE((
        SELECT SUM(amount_minor) FROM finance_creditnote WHERE invoice_id = source AND for_reversed_orders), 0)
$$;

CREATE OR REPLACE FUNCTION finance_order_credit_limit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM finance_invoiceline WHERE kind = 'commission' AND invoice_id IN (
            SELECT billed.invoice_id FROM finance_invoiceline line
                JOIN finance_invoiceline billed ON billed.id = line.corrects_id WHERE line.invoice_id = NEW.id)
        ORDER BY id FOR NO KEY UPDATE;
    IF EXISTS (
        SELECT 1 FROM (
            SELECT DISTINCT billed.invoice_id AS source FROM finance_invoiceline line
                JOIN finance_invoiceline billed ON billed.id = line.corrects_id WHERE line.invoice_id = NEW.id) c
        WHERE finance_orders_given_back(c.source, NEW.id) > finance_orders_limit(c.source)) THEN
        RAISE EXCEPTION 'credits for reversed orders never exceed what the invoice billed for them'
            USING ERRCODE = 'check_violation';
    END IF;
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

CREATE FUNCTION finance_order_note_limit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM finance_invoiceline WHERE kind = 'commission' AND invoice_id = NEW.invoice_id
        ORDER BY id FOR NO KEY UPDATE;
    IF NOT EXISTS (
        SELECT 1 FROM finance_billedorder billed
            JOIN finance_invoiceline line ON line.id = billed.line_id
            JOIN finance_invoice i ON i.id = line.invoice_id
        WHERE i.id = NEW.invoice_id AND i.status IN ('issued', 'overdue')) THEN
        RAISE EXCEPTION 'a credit note for reversed orders is on an issued invoice that billed orders'
            USING ERRCODE = 'check_violation';
    END IF;
    IF finance_orders_given_back(NEW.invoice_id, NULL) + NEW.amount_minor > finance_orders_limit(NEW.invoice_id) THEN
        RAISE EXCEPTION 'credits for reversed orders never exceed what the invoice billed for them'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE OR REPLACE FUNCTION finance_order_credit_keeps_source() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM finance_invoiceline WHERE kind = 'commission' AND invoice_id = NEW.id
        ORDER BY id FOR NO KEY UPDATE;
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

CREATE TRIGGER finance_order_note_limit BEFORE INSERT ON finance_creditnote
    FOR EACH ROW WHEN (NEW.for_reversed_orders) EXECUTE FUNCTION finance_order_note_limit();
"""

# Back to the functions of migration 0027.
BACKWARD = """
DROP TRIGGER finance_order_note_limit ON finance_creditnote;
DROP FUNCTION finance_order_note_limit();

CREATE OR REPLACE FUNCTION finance_order_credit_limit() RETURNS trigger LANGUAGE plpgsql AS $$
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

CREATE OR REPLACE FUNCTION finance_order_credit_keeps_source() RETURNS trigger LANGUAGE plpgsql AS $$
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

DROP FUNCTION finance_orders_given_back(uuid, uuid);
DROP FUNCTION finance_orders_limit(uuid);
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0027_order_credit_triggers")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
