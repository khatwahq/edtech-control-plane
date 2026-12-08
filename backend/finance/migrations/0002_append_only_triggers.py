# Contract versions and their commission terms are append-only in the database too (design/finance.md §1.1), as the
# audit log is (audit migration 0002): whatever the client, UPDATE, DELETE and TRUNCATE on them raise. An insert of a
# version must be the contract's next number and start after its newest version (strictly increasing starts_on), so
# no two versions of a contract are in force on one day. A contract is never deleted or truncated; its client and
# number never change, and its end, once set, never changes.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION finance_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'finance contract terms are append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION finance_version_in_order() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    newest_version integer;
    newest_start date;
BEGIN
    SELECT version, starts_on INTO newest_version, newest_start
        FROM finance_contractversion WHERE contract_id = NEW.contract_id ORDER BY version DESC LIMIT 1;
    IF newest_version IS NULL THEN
        IF NEW.version <> 1 THEN
            RAISE EXCEPTION 'the first version of a contract is version 1' USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.version <> newest_version + 1 OR NEW.starts_on <= newest_start THEN
        RAISE EXCEPTION 'a contract version follows the newest one and starts after it'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_contract_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.client_id <> OLD.client_id OR NEW.number <> OLD.number
        OR (OLD.ends_on IS NOT NULL AND NEW.ends_on IS DISTINCT FROM OLD.ends_on) THEN
        RAISE EXCEPTION 'a contract keeps its client and number, and its end once set'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER finance_version_order BEFORE INSERT ON finance_contractversion
    FOR EACH ROW EXECUTE FUNCTION finance_version_in_order();
CREATE TRIGGER finance_version_no_update BEFORE UPDATE ON finance_contractversion
    FOR EACH ROW EXECUTE FUNCTION finance_refuse_change();
CREATE TRIGGER finance_version_no_delete BEFORE DELETE ON finance_contractversion
    FOR EACH ROW EXECUTE FUNCTION finance_refuse_change();
CREATE TRIGGER finance_version_no_truncate BEFORE TRUNCATE ON finance_contractversion
    FOR EACH STATEMENT EXECUTE FUNCTION finance_refuse_change();

CREATE TRIGGER finance_terms_no_update BEFORE UPDATE ON finance_commissionterms
    FOR EACH ROW EXECUTE FUNCTION finance_refuse_change();
CREATE TRIGGER finance_terms_no_delete BEFORE DELETE ON finance_commissionterms
    FOR EACH ROW EXECUTE FUNCTION finance_refuse_change();
CREATE TRIGGER finance_terms_no_truncate BEFORE TRUNCATE ON finance_commissionterms
    FOR EACH STATEMENT EXECUTE FUNCTION finance_refuse_change();

CREATE TRIGGER finance_contract_fixed BEFORE UPDATE ON finance_contract
    FOR EACH ROW EXECUTE FUNCTION finance_contract_fixed();
CREATE TRIGGER finance_contract_no_delete BEFORE DELETE ON finance_contract
    FOR EACH ROW EXECUTE FUNCTION finance_refuse_change();
CREATE TRIGGER finance_contract_no_truncate BEFORE TRUNCATE ON finance_contract
    FOR EACH STATEMENT EXECUTE FUNCTION finance_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER finance_contract_no_truncate ON finance_contract;
DROP TRIGGER finance_contract_no_delete ON finance_contract;
DROP TRIGGER finance_contract_fixed ON finance_contract;
DROP TRIGGER finance_terms_no_truncate ON finance_commissionterms;
DROP TRIGGER finance_terms_no_delete ON finance_commissionterms;
DROP TRIGGER finance_terms_no_update ON finance_commissionterms;
DROP TRIGGER finance_version_no_truncate ON finance_contractversion;
DROP TRIGGER finance_version_no_delete ON finance_contractversion;
DROP TRIGGER finance_version_no_update ON finance_contractversion;
DROP TRIGGER finance_version_order ON finance_contractversion;
DROP FUNCTION finance_contract_fixed();
DROP FUNCTION finance_version_in_order();
DROP FUNCTION finance_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
