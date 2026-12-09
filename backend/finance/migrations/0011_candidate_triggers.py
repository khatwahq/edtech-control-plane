# FQ12 (decision 44): a conflicting monthly report is kept as a candidate until a person resolves the conflict.
#
# A candidate keeps the exact bytes its server signed: whatever the client, its content never changes and no candidate
# is deleted or truncated. Only its state moves, once: ``open`` to ``chosen`` or ``rejected`` (the resolution).
#
# A stored monthly report may now also move ``accepted`` to ``rejected``: the person chose a candidate of the same
# version, which becomes a new report row that supersedes it. Every other rule of migration 0004 stays.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE OR REPLACE FUNCTION finance_report_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.payload <> OLD.payload OR NEW.payload_sha256 <> OLD.payload_sha256 OR NEW.signature <> OLD.signature
        OR NEW.signer_id <> OLD.signer_id OR NEW.client_id <> OLD.client_id OR NEW.server_id <> OLD.server_id
        OR NEW.period <> OLD.period OR NEW.version <> OLD.version OR NEW.received_at <> OLD.received_at
        OR NEW.late <> OLD.late OR NEW.totals::text <> OLD.totals::text OR NEW.daily_check <> OLD.daily_check
        OR NEW.mismatch_days::text <> OLD.mismatch_days::text
        OR NEW.supersedes_id IS DISTINCT FROM OLD.supersedes_id
        OR (NEW.state <> OLD.state
            AND NOT (OLD.state = 'accepted' AND NEW.state IN ('superseded', 'rejected')))
        OR (OLD.signer_revoked AND NOT NEW.signer_revoked) THEN
        RAISE EXCEPTION 'a stored monthly report keeps its signed bytes: % on % is refused', TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_candidate_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.payload <> OLD.payload OR NEW.payload_sha256 <> OLD.payload_sha256 OR NEW.signature <> OLD.signature
        OR NEW.signer_id <> OLD.signer_id OR NEW.client_id <> OLD.client_id OR NEW.server_id <> OLD.server_id
        OR NEW.period <> OLD.period OR NEW.version <> OLD.version OR NEW.received_at <> OLD.received_at
        OR NEW.totals::text <> OLD.totals::text OR NEW.created_at <> OLD.created_at
        OR (NEW.state <> OLD.state AND NOT (OLD.state = 'open' AND NEW.state IN ('chosen', 'rejected'))) THEN
        RAISE EXCEPTION 'a monthly report candidate keeps its signed bytes: % on % is refused', TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION finance_candidate_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'finance monthly report candidates are kept: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER finance_candidate_fixed BEFORE UPDATE ON finance_monthlyreportcandidate
    FOR EACH ROW EXECUTE FUNCTION finance_candidate_fixed();
CREATE TRIGGER finance_candidate_no_delete BEFORE DELETE ON finance_monthlyreportcandidate
    FOR EACH ROW EXECUTE FUNCTION finance_candidate_refuse_change();
CREATE TRIGGER finance_candidate_no_truncate BEFORE TRUNCATE ON finance_monthlyreportcandidate
    FOR EACH STATEMENT EXECUTE FUNCTION finance_candidate_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back. The report
# rule goes back to 0004's (a rejected row, if any, would then be refused any further change).
BACKWARD = """
DROP TRIGGER finance_candidate_no_truncate ON finance_monthlyreportcandidate;
DROP TRIGGER finance_candidate_no_delete ON finance_monthlyreportcandidate;
DROP TRIGGER finance_candidate_fixed ON finance_monthlyreportcandidate;
DROP FUNCTION finance_candidate_refuse_change();
DROP FUNCTION finance_candidate_fixed();
CREATE OR REPLACE FUNCTION finance_report_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.payload <> OLD.payload OR NEW.payload_sha256 <> OLD.payload_sha256 OR NEW.signature <> OLD.signature
        OR NEW.signer_id <> OLD.signer_id OR NEW.client_id <> OLD.client_id OR NEW.server_id <> OLD.server_id
        OR NEW.period <> OLD.period OR NEW.version <> OLD.version OR NEW.received_at <> OLD.received_at
        OR NEW.late <> OLD.late OR NEW.totals::text <> OLD.totals::text OR NEW.daily_check <> OLD.daily_check
        OR NEW.mismatch_days::text <> OLD.mismatch_days::text
        OR NEW.supersedes_id IS DISTINCT FROM OLD.supersedes_id
        OR (NEW.state <> OLD.state AND NOT (OLD.state = 'accepted' AND NEW.state = 'superseded'))
        OR (OLD.signer_revoked AND NOT NEW.signer_revoked) THEN
        RAISE EXCEPTION 'a stored monthly report keeps its signed bytes: % on % is refused', TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0010_report_candidates")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
