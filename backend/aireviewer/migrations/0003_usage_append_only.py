# Recorded usage is append-only in the database too (owner's rule: no purge of usage data), as the audit log and
# finance's records are: whatever the client, UPDATE, DELETE and TRUNCATE on it raise.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION aireviewer_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'recorded AI usage is append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER aireviewer_usage_no_update BEFORE UPDATE ON aireviewer_aiusagemonth
    FOR EACH ROW EXECUTE FUNCTION aireviewer_refuse_change();
CREATE TRIGGER aireviewer_usage_no_delete BEFORE DELETE ON aireviewer_aiusagemonth
    FOR EACH ROW EXECUTE FUNCTION aireviewer_refuse_change();
CREATE TRIGGER aireviewer_usage_no_truncate BEFORE TRUNCATE ON aireviewer_aiusagemonth
    FOR EACH STATEMENT EXECUTE FUNCTION aireviewer_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER aireviewer_usage_no_truncate ON aireviewer_aiusagemonth;
DROP TRIGGER aireviewer_usage_no_delete ON aireviewer_aiusagemonth;
DROP TRIGGER aireviewer_usage_no_update ON aireviewer_aiusagemonth;
DROP FUNCTION aireviewer_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("aireviewer", "0002_aiusagemonth")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
