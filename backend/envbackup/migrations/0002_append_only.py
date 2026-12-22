# Recovery copies and restore drills are append-only in the database too: UPDATE, DELETE and TRUNCATE raise, whatever
# the client. Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

TABLES = ("envbackup_sealedcopy", "envbackup_restoredrill")

FORWARD = """
CREATE FUNCTION envbackup_refuse() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'sealed env backups are append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;
""" + "".join(
    f"""
CREATE TRIGGER {table}_no_change BEFORE UPDATE OR DELETE ON {table}
    FOR EACH ROW EXECUTE FUNCTION envbackup_refuse();
CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}
    FOR EACH STATEMENT EXECUTE FUNCTION envbackup_refuse();
"""
    for table in TABLES
)

REVERSE = (
    "".join(f"DROP TRIGGER {t}_no_change ON {t}; DROP TRIGGER {t}_no_truncate ON {t};" for t in TABLES)
    + "DROP FUNCTION envbackup_refuse();"
)


class Migration(migrations.Migration):
    dependencies = [("envbackup", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
