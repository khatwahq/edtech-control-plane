# A prospect's activities are append-only in the database too (docs/design/crm.md §2.3), as the audit log (audit
# migration 0002) and finance's contract versions (finance migration 0002) are: whatever the client, UPDATE, DELETE
# and TRUNCATE on them raise. A correction is a new note. Erasure (PR C8, §2.7) will empty an activity's text; that PR
# narrows this trigger for it, in its own migration.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION crm_activity_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'prospect activities are append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER crm_activity_no_update BEFORE UPDATE ON crm_prospectactivity
    FOR EACH ROW EXECUTE FUNCTION crm_activity_refuse_change();
CREATE TRIGGER crm_activity_no_delete BEFORE DELETE ON crm_prospectactivity
    FOR EACH ROW EXECUTE FUNCTION crm_activity_refuse_change();
CREATE TRIGGER crm_activity_no_truncate BEFORE TRUNCATE ON crm_prospectactivity
    FOR EACH STATEMENT EXECUTE FUNCTION crm_activity_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER crm_activity_no_truncate ON crm_prospectactivity;
DROP TRIGGER crm_activity_no_delete ON crm_prospectactivity;
DROP TRIGGER crm_activity_no_update ON crm_prospectactivity;
DROP FUNCTION crm_activity_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("crm", "0003_activities_followups")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
