# Plans, settings and budgets are append-only in the database too, as recorded usage is (migration 0003): a report of
# an earlier month must find the value of its day.

from django.db import migrations

TABLES = ("aiplan", "aisettings", "aiproviderbudget")

FORWARD = """
CREATE FUNCTION aireviewer_refuse_record_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'this AI record is append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;
""" + "".join(
    f"""
CREATE TRIGGER aireviewer_{table}_no_change BEFORE UPDATE OR DELETE ON aireviewer_{table}
    FOR EACH ROW EXECUTE FUNCTION aireviewer_refuse_record_change();
CREATE TRIGGER aireviewer_{table}_no_truncate BEFORE TRUNCATE ON aireviewer_{table}
    FOR EACH STATEMENT EXECUTE FUNCTION aireviewer_refuse_record_change();
"""
    for table in TABLES
)

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = (
    "".join(
        f"""
DROP TRIGGER aireviewer_{table}_no_truncate ON aireviewer_{table};
DROP TRIGGER aireviewer_{table}_no_change ON aireviewer_{table};
"""
        for table in TABLES
    )
    + "DROP FUNCTION aireviewer_refuse_record_change();"
)


class Migration(migrations.Migration):
    dependencies = [("aireviewer", "0004_plans_settings_budgets")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
