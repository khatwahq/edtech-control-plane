# Payments are immutable from creation in the database too (design/finance.md §1.3), as contract versions are (finance
# migration 0002): whatever the client, UPDATE, DELETE and TRUNCATE on them raise. A reversal is inserted only for a
# row of the same client that is not itself a reversal, and copies its amount, currency and method; a row is reversed
# at most once (the unique column ``reverses_id``).
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION finance_payment_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'finance payments are immutable: % on % is refused (record a reversal)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_payment_reversal_matches() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    original finance_payment%ROWTYPE;
BEGIN
    IF NEW.reverses_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO original FROM finance_payment WHERE id = NEW.reverses_id;
    IF NOT FOUND OR original.kind = 'reversal' OR original.client_id <> NEW.client_id
        OR original.amount_minor <> NEW.amount_minor OR original.currency <> NEW.currency
        OR original.method <> NEW.method THEN
        RAISE EXCEPTION 'a reversal cancels a payment or refund of its client, with its amount, currency and method'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_payment_reversal_matches BEFORE INSERT ON finance_payment
    FOR EACH ROW EXECUTE FUNCTION finance_payment_reversal_matches();
CREATE TRIGGER finance_payment_no_update BEFORE UPDATE ON finance_payment
    FOR EACH ROW EXECUTE FUNCTION finance_payment_refuse_change();
CREATE TRIGGER finance_payment_no_delete BEFORE DELETE ON finance_payment
    FOR EACH ROW EXECUTE FUNCTION finance_payment_refuse_change();
CREATE TRIGGER finance_payment_no_truncate BEFORE TRUNCATE ON finance_payment
    FOR EACH STATEMENT EXECUTE FUNCTION finance_payment_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER finance_payment_no_truncate ON finance_payment;
DROP TRIGGER finance_payment_no_delete ON finance_payment;
DROP TRIGGER finance_payment_no_update ON finance_payment;
DROP TRIGGER finance_payment_reversal_matches ON finance_payment;
DROP FUNCTION finance_payment_reversal_matches();
DROP FUNCTION finance_payment_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0006_payments")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
