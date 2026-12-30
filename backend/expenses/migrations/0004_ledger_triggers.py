"""Expenses and their allocation lines are immutable from creation in the database too: UPDATE, DELETE and TRUNCATE
raise. A reversal is inserted only for a row that is not itself a reversal, and copies it. At commit an expense has
exactly ``allocation_count`` lines, adding up to its amount (so no line can be added later either). Only DDL by the
table owner gets past these."""

from django.db import migrations

FORWARD = """
CREATE FUNCTION expenses_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'expenses are immutable: % on % is refused (record a reversal)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION expenses_reversal_matches() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    original expenses_expense%ROWTYPE;
BEGIN
    IF NEW.reverses_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO original FROM expenses_expense WHERE id = NEW.reverses_id;
    IF NOT FOUND OR original.kind = 'reversal'
        OR (original.spent_on, original.vendor_id, original.category_id, original.amount_minor, original.currency,
            original.fx_rate, original.fx_currency, original.cycle, original.allocation_count)
        IS DISTINCT FROM (NEW.spent_on, NEW.vendor_id, NEW.category_id, NEW.amount_minor, NEW.currency,
            NEW.fx_rate, NEW.fx_currency, NEW.cycle, NEW.allocation_count) THEN
        RAISE EXCEPTION 'a reversal cancels an expense and copies it' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION expenses_lines_add_up() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target uuid;
    expected expenses_expense%ROWTYPE;
    lines bigint;
    total numeric;
BEGIN
    IF TG_TABLE_NAME = 'expenses_expense' THEN
        target := NEW.id;
    ELSE
        target := NEW.expense_id;
    END IF;
    SELECT * INTO expected FROM expenses_expense WHERE id = target;
    SELECT count(*), coalesce(sum(amount_minor), 0) INTO lines, total
        FROM expenses_expenseallocation WHERE expense_id = target;
    IF lines <> expected.allocation_count OR (lines > 0 AND total <> expected.amount_minor) THEN
        RAISE EXCEPTION 'the allocation lines of an expense are fixed and add up to its amount'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END
$$;

CREATE TRIGGER expenses_expense_reversal_matches BEFORE INSERT ON expenses_expense
    FOR EACH ROW EXECUTE FUNCTION expenses_reversal_matches();
CREATE CONSTRAINT TRIGGER expenses_expense_lines AFTER INSERT ON expenses_expense
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION expenses_lines_add_up();
CREATE CONSTRAINT TRIGGER expenses_allocation_lines AFTER INSERT ON expenses_expenseallocation
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION expenses_lines_add_up();
CREATE TRIGGER expenses_expense_no_update BEFORE UPDATE ON expenses_expense
    FOR EACH ROW EXECUTE FUNCTION expenses_refuse_change();
CREATE TRIGGER expenses_expense_no_delete BEFORE DELETE ON expenses_expense
    FOR EACH ROW EXECUTE FUNCTION expenses_refuse_change();
CREATE TRIGGER expenses_expense_no_truncate BEFORE TRUNCATE ON expenses_expense
    FOR EACH STATEMENT EXECUTE FUNCTION expenses_refuse_change();
CREATE TRIGGER expenses_allocation_no_update BEFORE UPDATE ON expenses_expenseallocation
    FOR EACH ROW EXECUTE FUNCTION expenses_refuse_change();
CREATE TRIGGER expenses_allocation_no_delete BEFORE DELETE ON expenses_expenseallocation
    FOR EACH ROW EXECUTE FUNCTION expenses_refuse_change();
CREATE TRIGGER expenses_allocation_no_truncate BEFORE TRUNCATE ON expenses_expenseallocation
    FOR EACH STATEMENT EXECUTE FUNCTION expenses_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER expenses_allocation_no_truncate ON expenses_expenseallocation;
DROP TRIGGER expenses_allocation_no_delete ON expenses_expenseallocation;
DROP TRIGGER expenses_allocation_no_update ON expenses_expenseallocation;
DROP TRIGGER expenses_expense_no_truncate ON expenses_expense;
DROP TRIGGER expenses_expense_no_delete ON expenses_expense;
DROP TRIGGER expenses_expense_no_update ON expenses_expense;
DROP TRIGGER expenses_allocation_lines ON expenses_expenseallocation;
DROP TRIGGER expenses_expense_lines ON expenses_expense;
DROP TRIGGER expenses_expense_reversal_matches ON expenses_expense;
DROP FUNCTION expenses_lines_add_up();
DROP FUNCTION expenses_reversal_matches();
DROP FUNCTION expenses_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("expenses", "0003_expense_expenseallocation_and_more")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
