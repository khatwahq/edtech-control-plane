# The record of an import is append-only in the database too (docs/design/crm.md §13), as the prospects' activities are
# (migration 0004): whatever the client, UPDATE, DELETE and TRUNCATE on it raise. It is what makes one file count once.

from django.db import migrations

FORWARD = """
CREATE FUNCTION crm_leadimport_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'lead imports are append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER crm_leadimport_no_change BEFORE UPDATE OR DELETE ON crm_leadimport
    FOR EACH ROW EXECUTE FUNCTION crm_leadimport_refuse_change();
CREATE TRIGGER crm_leadimport_no_truncate BEFORE TRUNCATE ON crm_leadimport
    FOR EACH STATEMENT EXECUTE FUNCTION crm_leadimport_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER crm_leadimport_no_truncate ON crm_leadimport;
DROP TRIGGER crm_leadimport_no_change ON crm_leadimport;
DROP FUNCTION crm_leadimport_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("crm", "0010_lead_import")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
