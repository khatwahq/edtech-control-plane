# Exchange rates are append-only in the database too (design/finance.md §1.7, PR F8), as payments are (finance
# migration 0007): whatever the client, UPDATE, DELETE and TRUNCATE on them raise. A change of a month's rate is a new
# row; the newest wins. Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION finance_fxrate_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'finance exchange rates are append-only: % on % is refused (enter a new rate)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER finance_fxrate_no_update BEFORE UPDATE ON finance_fxrate
    FOR EACH ROW EXECUTE FUNCTION finance_fxrate_refuse_change();
CREATE TRIGGER finance_fxrate_no_delete BEFORE DELETE ON finance_fxrate
    FOR EACH ROW EXECUTE FUNCTION finance_fxrate_refuse_change();
CREATE TRIGGER finance_fxrate_no_truncate BEFORE TRUNCATE ON finance_fxrate
    FOR EACH STATEMENT EXECUTE FUNCTION finance_fxrate_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER finance_fxrate_no_truncate ON finance_fxrate;
DROP TRIGGER finance_fxrate_no_delete ON finance_fxrate;
DROP TRIGGER finance_fxrate_no_update ON finance_fxrate;
DROP FUNCTION finance_fxrate_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0013_suspension_proposals")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
