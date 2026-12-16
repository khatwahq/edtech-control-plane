# PR C-A: the CRM's one settings row (rotation OFF), and the narrowing of the activity trigger for a permanent delete
# (docs/design/crm.md §12): a prospect's timeline may still never be updated or truncated; a DELETE is allowed only for
# an activity whose lead is already deleted AND marked ``purge_started_at`` in the same transaction as the purge.
# Whoever deletes a timeline any other way still hits the trigger.

from django.db import migrations

FORWARD = """
CREATE FUNCTION crm_activity_refuse_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM crm_prospect
        WHERE id = OLD.prospect_id AND deleted_at IS NOT NULL AND purge_started_at IS NOT NULL
    ) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'prospect activities are append-only: DELETE on % is refused', TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;
DROP TRIGGER crm_activity_no_delete ON crm_prospectactivity;
CREATE TRIGGER crm_activity_no_delete BEFORE DELETE ON crm_prospectactivity
    FOR EACH ROW EXECUTE FUNCTION crm_activity_refuse_delete();
"""

BACKWARD = """
DROP TRIGGER crm_activity_no_delete ON crm_prospectactivity;
CREATE TRIGGER crm_activity_no_delete BEFORE DELETE ON crm_prospectactivity
    FOR EACH ROW EXECUTE FUNCTION crm_activity_refuse_change();
DROP FUNCTION crm_activity_refuse_delete();
"""


def make_settings(apps, schema_editor):
    apps.get_model("crm", "CrmSettings").objects.get_or_create(singleton=True)


class Migration(migrations.Migration):
    dependencies = [("crm", "0008_lead_lists")]

    operations = [
        migrations.RunPython(make_settings, migrations.RunPython.noop),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
