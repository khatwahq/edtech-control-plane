"""The partners' share history and entries are immutable from creation in the database too: UPDATE, DELETE and
TRUNCATE raise. A reversal is inserted only for a row that is not itself a reversal, and copies it. Only DDL by the
table owner gets past these."""

from django.db import migrations

FORWARD = """
CREATE FUNCTION expenses_partner_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'partner records are immutable: % on % is refused (record a reversal or a newer row)',
        TG_OP, TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION expenses_partner_reversal_matches() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    original expenses_partnerentry%ROWTYPE;
BEGIN
    IF NEW.reverses_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO original FROM expenses_partnerentry WHERE id = NEW.reverses_id;
    IF NOT FOUND OR original.reverses_id IS NOT NULL
        OR (original.partner_id, original.kind, original.happened_on, original.amount_minor, original.currency)
        IS DISTINCT FROM (NEW.partner_id, NEW.kind, NEW.happened_on, NEW.amount_minor, NEW.currency) THEN
        RAISE EXCEPTION 'a reversal cancels a partner entry and copies it' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER expenses_partnerentry_reversal_matches BEFORE INSERT ON expenses_partnerentry
    FOR EACH ROW EXECUTE FUNCTION expenses_partner_reversal_matches();
CREATE TRIGGER expenses_partnerentry_no_update BEFORE UPDATE ON expenses_partnerentry
    FOR EACH ROW EXECUTE FUNCTION expenses_partner_refuse_change();
CREATE TRIGGER expenses_partnerentry_no_delete BEFORE DELETE ON expenses_partnerentry
    FOR EACH ROW EXECUTE FUNCTION expenses_partner_refuse_change();
CREATE TRIGGER expenses_partnerentry_no_truncate BEFORE TRUNCATE ON expenses_partnerentry
    FOR EACH STATEMENT EXECUTE FUNCTION expenses_partner_refuse_change();
CREATE TRIGGER expenses_partnershare_no_update BEFORE UPDATE ON expenses_partnershare
    FOR EACH ROW EXECUTE FUNCTION expenses_partner_refuse_change();
CREATE TRIGGER expenses_partnershare_no_delete BEFORE DELETE ON expenses_partnershare
    FOR EACH ROW EXECUTE FUNCTION expenses_partner_refuse_change();
CREATE TRIGGER expenses_partnershare_no_truncate BEFORE TRUNCATE ON expenses_partnershare
    FOR EACH STATEMENT EXECUTE FUNCTION expenses_partner_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER expenses_partnershare_no_truncate ON expenses_partnershare;
DROP TRIGGER expenses_partnershare_no_delete ON expenses_partnershare;
DROP TRIGGER expenses_partnershare_no_update ON expenses_partnershare;
DROP TRIGGER expenses_partnerentry_no_truncate ON expenses_partnerentry;
DROP TRIGGER expenses_partnerentry_no_delete ON expenses_partnerentry;
DROP TRIGGER expenses_partnerentry_no_update ON expenses_partnerentry;
DROP TRIGGER expenses_partnerentry_reversal_matches ON expenses_partnerentry;
DROP FUNCTION expenses_partner_reversal_matches();
DROP FUNCTION expenses_partner_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("expenses", "0005_partners")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
