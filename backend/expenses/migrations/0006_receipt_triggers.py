"""Receipts and their withdrawals are append-only in the database too, with the refusal of migration 0004: UPDATE,
DELETE and TRUNCATE raise. A receipt is inserted only for an expense (never a reversal), and only when its size and
SHA-256 are those of the bytes stored with it. Only DDL by the table owner gets past these."""

from django.db import migrations

TABLES = ("expenses_expensereceipt", "expenses_expensereceiptwithdrawal")

FORWARD = """
CREATE FUNCTION expenses_receipt_matches() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.size <> octet_length(NEW.content) OR NEW.sha256 <> encode(sha256(NEW.content), 'hex') THEN
        RAISE EXCEPTION 'a receipt names the size and SHA-256 of its own bytes' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM expenses_expense WHERE id = NEW.expense_id AND kind = 'reversal') THEN
        RAISE EXCEPTION 'a receipt goes with an expense, not a reversal' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER expenses_expensereceipt_matches BEFORE INSERT ON expenses_expensereceipt
    FOR EACH ROW EXECUTE FUNCTION expenses_receipt_matches();
""" + "".join(
    f"""
CREATE TRIGGER {table}_no_change BEFORE UPDATE OR DELETE ON {table}
    FOR EACH ROW EXECUTE FUNCTION expenses_refuse_change();
CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}
    FOR EACH STATEMENT EXECUTE FUNCTION expenses_refuse_change();
"""
    for table in TABLES
)

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = (
    "".join(f"DROP TRIGGER {t}_no_truncate ON {t}; DROP TRIGGER {t}_no_change ON {t};" for t in TABLES)
    + "DROP TRIGGER expenses_expensereceipt_matches ON expenses_expensereceipt;"
    + "DROP FUNCTION expenses_receipt_matches();"
)


class Migration(migrations.Migration):
    dependencies = [("expenses", "0005_expense_receipts")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
