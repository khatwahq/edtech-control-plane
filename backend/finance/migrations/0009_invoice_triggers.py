# Issued invoices, their lines and credit notes never change in the database either (design/finance.md §1.2, §9.2),
# whatever the client, as contract versions and payments do (finance migrations 0002 and 0007):
#
# - an invoice that is not a draft keeps every column but its status, the void's own fields and its version; the
#   status moves only issued -> overdue and issued/overdue -> void, and a void invoice never changes again. Only a
#   draft is deleted (it has no number);
# - an invoice line is written, changed or deleted only while its invoice is a draft;
# - a credit note is never changed or deleted;
# - an adjustment never changes, except being carried by an issued invoice (its invoice set once, or moved off an
#   invoice that was voided); it is never deleted;
# - a document counter only moves up by one, so a number is never given twice or skipped.
#
# TRUNCATE is refused on all of them. Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past.

from django.db import migrations

FORWARD = """
CREATE FUNCTION finance_invoice_refuse() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'finance invoices are kept: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_invoice_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    movable text[] := ARRAY['status', 'voided_by_id', 'voided_at', 'void_reason', 'void_reason_code', 'version',
                            'updated_at'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'an issued invoice is never deleted' USING ERRCODE = 'insufficient_privilege';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status = 'draft' THEN
        RETURN NEW;
    END IF;
    IF OLD.status = 'void' AND (to_jsonb(NEW) - 'updated_at') <> (to_jsonb(OLD) - 'updated_at') THEN
        RAISE EXCEPTION 'a void invoice never changes' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF (to_jsonb(NEW) - movable) <> (to_jsonb(OLD) - movable)
        OR (NEW.status <> OLD.status AND NOT ((OLD.status = 'issued' AND NEW.status IN ('overdue', 'void'))
                                             OR (OLD.status = 'overdue' AND NEW.status = 'void'))) THEN
        RAISE EXCEPTION 'an issued invoice never changes: % on % is refused', TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_invoice_line_draft_only() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    parent_status text;
BEGIN
    SELECT status INTO parent_status FROM finance_invoice
        WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.invoice_id ELSE NEW.invoice_id END;
    IF FOUND AND parent_status <> 'draft' THEN
        RAISE EXCEPTION 'the lines of an issued invoice never change: % on % is refused', TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.invoice_id <> OLD.invoice_id THEN
        SELECT status INTO parent_status FROM finance_invoice WHERE id = OLD.invoice_id;
        IF FOUND AND parent_status <> 'draft' THEN
            RAISE EXCEPTION 'the lines of an issued invoice never change' USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_adjustment_carried_once() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    carrier_status text;
BEGIN
    IF (to_jsonb(NEW) - ARRAY['invoice_id', 'updated_at']) <> (to_jsonb(OLD) - ARRAY['invoice_id', 'updated_at']) THEN
        RAISE EXCEPTION 'an adjustment never changes' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.invoice_id IS NOT NULL AND NEW.invoice_id IS DISTINCT FROM OLD.invoice_id THEN
        SELECT status INTO carrier_status FROM finance_invoice WHERE id = OLD.invoice_id;
        IF NOT FOUND OR carrier_status <> 'void' THEN
            RAISE EXCEPTION 'an adjustment carried by an issued invoice stays on it'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_counter_up_by_one() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.series <> OLD.series OR NEW.year <> OLD.year OR NEW.last <> OLD.last + 1 THEN
        RAISE EXCEPTION 'a document counter only moves up by one' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_invoice_frozen BEFORE UPDATE OR DELETE ON finance_invoice
    FOR EACH ROW EXECUTE FUNCTION finance_invoice_frozen();
CREATE TRIGGER finance_invoice_no_truncate BEFORE TRUNCATE ON finance_invoice
    FOR EACH STATEMENT EXECUTE FUNCTION finance_invoice_refuse();

CREATE TRIGGER finance_invoice_line_draft_only BEFORE INSERT OR UPDATE OR DELETE ON finance_invoiceline
    FOR EACH ROW EXECUTE FUNCTION finance_invoice_line_draft_only();
CREATE TRIGGER finance_invoice_line_no_truncate BEFORE TRUNCATE ON finance_invoiceline
    FOR EACH STATEMENT EXECUTE FUNCTION finance_invoice_refuse();

CREATE TRIGGER finance_credit_note_no_change BEFORE UPDATE OR DELETE ON finance_creditnote
    FOR EACH ROW EXECUTE FUNCTION finance_invoice_refuse();
CREATE TRIGGER finance_credit_note_no_truncate BEFORE TRUNCATE ON finance_creditnote
    FOR EACH STATEMENT EXECUTE FUNCTION finance_invoice_refuse();

CREATE TRIGGER finance_adjustment_carried_once BEFORE UPDATE ON finance_adjustment
    FOR EACH ROW EXECUTE FUNCTION finance_adjustment_carried_once();
CREATE TRIGGER finance_adjustment_no_delete BEFORE DELETE ON finance_adjustment
    FOR EACH ROW EXECUTE FUNCTION finance_invoice_refuse();
CREATE TRIGGER finance_adjustment_no_truncate BEFORE TRUNCATE ON finance_adjustment
    FOR EACH STATEMENT EXECUTE FUNCTION finance_invoice_refuse();

CREATE TRIGGER finance_counter_up_by_one BEFORE UPDATE ON finance_documentcounter
    FOR EACH ROW EXECUTE FUNCTION finance_counter_up_by_one();
CREATE TRIGGER finance_counter_no_delete BEFORE DELETE ON finance_documentcounter
    FOR EACH ROW EXECUTE FUNCTION finance_invoice_refuse();
CREATE TRIGGER finance_counter_no_truncate BEFORE TRUNCATE ON finance_documentcounter
    FOR EACH STATEMENT EXECUTE FUNCTION finance_invoice_refuse();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER finance_counter_no_truncate ON finance_documentcounter;
DROP TRIGGER finance_counter_no_delete ON finance_documentcounter;
DROP TRIGGER finance_counter_up_by_one ON finance_documentcounter;
DROP TRIGGER finance_adjustment_no_truncate ON finance_adjustment;
DROP TRIGGER finance_adjustment_no_delete ON finance_adjustment;
DROP TRIGGER finance_adjustment_carried_once ON finance_adjustment;
DROP TRIGGER finance_credit_note_no_truncate ON finance_creditnote;
DROP TRIGGER finance_credit_note_no_change ON finance_creditnote;
DROP TRIGGER finance_invoice_line_no_truncate ON finance_invoiceline;
DROP TRIGGER finance_invoice_line_draft_only ON finance_invoiceline;
DROP TRIGGER finance_invoice_no_truncate ON finance_invoice;
DROP TRIGGER finance_invoice_frozen ON finance_invoice;
DROP FUNCTION finance_counter_up_by_one();
DROP FUNCTION finance_adjustment_carried_once();
DROP FUNCTION finance_invoice_line_draft_only();
DROP FUNCTION finance_invoice_frozen();
DROP FUNCTION finance_invoice_refuse();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0008_settings_and_invoices")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
