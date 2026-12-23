# The go-live record is written once, and append-only in the database too (as payments are, finance migration 0007):
# whatever the client, UPDATE, DELETE and TRUNCATE on it raise.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION deployments_golive_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'go-live records are append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER deployments_golive_no_update BEFORE UPDATE ON deployments_golive
    FOR EACH ROW EXECUTE FUNCTION deployments_golive_refuse_change();
CREATE TRIGGER deployments_golive_no_delete BEFORE DELETE ON deployments_golive
    FOR EACH ROW EXECUTE FUNCTION deployments_golive_refuse_change();
CREATE TRIGGER deployments_golive_no_truncate BEFORE TRUNCATE ON deployments_golive
    FOR EACH STATEMENT EXECUTE FUNCTION deployments_golive_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER deployments_golive_no_truncate ON deployments_golive;
DROP TRIGGER deployments_golive_no_delete ON deployments_golive;
DROP TRIGGER deployments_golive_no_update ON deployments_golive;
DROP FUNCTION deployments_golive_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("deployments", "0013_golive")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
