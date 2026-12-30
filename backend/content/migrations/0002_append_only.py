# A picture and a published version are never changed or deleted, by the application or by hand in SQL.

from django.db import migrations

TABLES = ("content_contentasset", "content_contentversion")

FORWARD = """
CREATE FUNCTION content_refuse_record_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'this content record is append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;
""" + "".join(
    f"""
CREATE TRIGGER {table}_no_change BEFORE UPDATE OR DELETE ON {table}
    FOR EACH ROW EXECUTE FUNCTION content_refuse_record_change();
CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}
    FOR EACH STATEMENT EXECUTE FUNCTION content_refuse_record_change();
"""
    for table in TABLES
)

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = (
    "".join(f"DROP TRIGGER {table}_no_truncate ON {table}; DROP TRIGGER {table}_no_change ON {table};" for table in TABLES)
    + "DROP FUNCTION content_refuse_record_change();"
)


class Migration(migrations.Migration):
    dependencies = [("content", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
