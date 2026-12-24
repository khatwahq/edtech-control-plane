"""A readable number on every ledger row (``EXP-0043``), in one gapless series, and the counter that gives it.

The rows already recorded are numbered here in ``recorded_at`` order. The ledger refuses UPDATE by a trigger
(migration 0004), so this one statement runs with that trigger off, and only that one: it is switched back on in the
same transaction, under the table lock the new column already holds, so no other session ever sees the table without
it. The statement writes the new column alone: ``updated_at`` stays too. The counter only moves up by
one, as finance's does (finance migration 0009); with no row to number yet, the first expense makes it."""

from django.db import migrations, models

NUMBER_THE_ROWS = """
ALTER TABLE expenses_expense DISABLE TRIGGER expenses_expense_no_update;
UPDATE expenses_expense AS row
SET number = 'EXP-' || CASE WHEN given.n < 10000 THEN lpad(given.n::text, 4, '0') ELSE given.n::text END
FROM (
    SELECT id, row_number() OVER (ORDER BY recorded_at, created_at, id) AS n FROM expenses_expense
) AS given
WHERE given.id = row.id;
SET CONSTRAINTS ALL IMMEDIATE;
SET CONSTRAINTS ALL DEFERRED;
ALTER TABLE expenses_expense ENABLE TRIGGER expenses_expense_no_update;
INSERT INTO expenses_expensecounter (id, last) SELECT 1, count(*) FROM expenses_expense HAVING count(*) > 0;
"""

PROTECT_THE_COUNTER = """
CREATE FUNCTION expenses_counter_up_by_one() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id <> OLD.id OR NEW.last <> OLD.last + 1 THEN
        RAISE EXCEPTION 'the expense counter only moves up by one' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER expenses_counter_up_by_one BEFORE UPDATE ON expenses_expensecounter
    FOR EACH ROW EXECUTE FUNCTION expenses_counter_up_by_one();
CREATE TRIGGER expenses_counter_no_delete BEFORE DELETE ON expenses_expensecounter
    FOR EACH ROW EXECUTE FUNCTION expenses_refuse_change();
CREATE TRIGGER expenses_counter_no_truncate BEFORE TRUNCATE ON expenses_expensecounter
    FOR EACH STATEMENT EXECUTE FUNCTION expenses_refuse_change();
"""

# Unapplying drops the numbers; it exists only so a development database can go back.
UNPROTECT_THE_COUNTER = """
DROP TRIGGER expenses_counter_no_truncate ON expenses_expensecounter;
DROP TRIGGER expenses_counter_no_delete ON expenses_expensecounter;
DROP TRIGGER expenses_counter_up_by_one ON expenses_expensecounter;
DROP FUNCTION expenses_counter_up_by_one();
"""


class Migration(migrations.Migration):
    dependencies = [("expenses", "0009_vendor_billing")]

    operations = [
        migrations.CreateModel(
            name="ExpenseCounter",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
                ("last", models.PositiveIntegerField(default=0)),
            ],
            options={
                "constraints": [models.CheckConstraint(condition=models.Q(("id", 1)), name="expenses_counter_once")]
            },
        ),
        migrations.AddField("expense", "number", models.CharField(max_length=14, null=True)),
        migrations.RunSQL(NUMBER_THE_ROWS, migrations.RunSQL.noop),
        migrations.AlterField("expense", "number", models.CharField(max_length=14, unique=True)),
        migrations.AddConstraint(
            model_name="expense",
            constraint=models.CheckConstraint(
                condition=models.Q(("number__regex", "^EXP-[0-9]{4,10}$")), name="expenses_expense_number_shape"
            ),
        ),
        migrations.RunSQL(PROTECT_THE_COUNTER, UNPROTECT_THE_COUNTER),
    ]
