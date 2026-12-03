# The audit log is append-only in the database too (SECURITY_AND_PERMISSIONS.md §7): whatever the client, UPDATE,
# DELETE and TRUNCATE on the event table raise. The chain head (one row, id 1, created here with the genesis hash)
# cannot be deleted or truncated, and an update must move it forward to an existing event with that seq and hash
# (an update that changes nothing is let through).
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these; see the limits in §7.

from django.db import migrations

GENESIS = "0" * 64

FORWARD = f"""
INSERT INTO audit_auditchainhead (id, seq, hash, updated_at) VALUES (1, 0, '{GENESIS}', NULL);

CREATE FUNCTION audit_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the audit log is append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION audit_head_forward_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id = OLD.id AND NEW.seq = OLD.seq AND NEW.hash = OLD.hash THEN
        RETURN NEW;  -- a no-op (a test framework re-saving the row): nothing moves
    END IF;
    IF NEW.id <> OLD.id OR NEW.seq <= OLD.seq OR NOT EXISTS (
        SELECT 1 FROM audit_auditevent WHERE seq = NEW.seq AND hash = NEW.hash
    ) THEN
        RAISE EXCEPTION 'the audit chain head only moves forward, to an existing event'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER audit_event_no_update BEFORE UPDATE ON audit_auditevent
    FOR EACH ROW EXECUTE FUNCTION audit_refuse_change();
CREATE TRIGGER audit_event_no_delete BEFORE DELETE ON audit_auditevent
    FOR EACH ROW EXECUTE FUNCTION audit_refuse_change();
CREATE TRIGGER audit_event_no_truncate BEFORE TRUNCATE ON audit_auditevent
    FOR EACH STATEMENT EXECUTE FUNCTION audit_refuse_change();

CREATE TRIGGER audit_head_forward BEFORE UPDATE ON audit_auditchainhead
    FOR EACH ROW EXECUTE FUNCTION audit_head_forward_only();
CREATE TRIGGER audit_head_no_delete BEFORE DELETE ON audit_auditchainhead
    FOR EACH ROW EXECUTE FUNCTION audit_refuse_change();
CREATE TRIGGER audit_head_no_truncate BEFORE TRUNCATE ON audit_auditchainhead
    FOR EACH STATEMENT EXECUTE FUNCTION audit_refuse_change();
"""

# Unapplying drops the protection and the tables' rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER audit_head_no_truncate ON audit_auditchainhead;
DROP TRIGGER audit_head_no_delete ON audit_auditchainhead;
DROP TRIGGER audit_head_forward ON audit_auditchainhead;
DROP TRIGGER audit_event_no_truncate ON audit_auditevent;
DROP TRIGGER audit_event_no_delete ON audit_auditevent;
DROP TRIGGER audit_event_no_update ON audit_auditevent;
DROP FUNCTION audit_head_forward_only();
DROP FUNCTION audit_refuse_change();
DELETE FROM audit_auditchainhead;
"""


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
