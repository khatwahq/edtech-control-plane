# A stored monthly report keeps the exact bytes its server signed (design/finance.md §1.4): whatever the client, the
# payload, its hash, the signature, the signer, the client, the sender, the period, the version, the receive time, the
# parsed totals and the daily check never change, and no report is deleted or truncated. Only two moves are allowed:
# ``accepted`` to ``superseded`` (a higher version arrived) and ``signer_revoked`` false to true (its key was
# revoked: marked, never deleted). Refusal rows are never changed or deleted either.
# Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from django.db import migrations

FORWARD = """
CREATE FUNCTION finance_report_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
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

CREATE FUNCTION finance_report_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'finance monthly reports are kept: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER finance_report_fixed BEFORE UPDATE ON finance_monthlyreport
    FOR EACH ROW EXECUTE FUNCTION finance_report_fixed();
CREATE TRIGGER finance_report_no_delete BEFORE DELETE ON finance_monthlyreport
    FOR EACH ROW EXECUTE FUNCTION finance_report_refuse_change();
CREATE TRIGGER finance_report_no_truncate BEFORE TRUNCATE ON finance_monthlyreport
    FOR EACH STATEMENT EXECUTE FUNCTION finance_report_refuse_change();

CREATE TRIGGER finance_refusal_no_update BEFORE UPDATE ON finance_monthlyreportrefusal
    FOR EACH ROW EXECUTE FUNCTION finance_report_refuse_change();
CREATE TRIGGER finance_refusal_no_delete BEFORE DELETE ON finance_monthlyreportrefusal
    FOR EACH ROW EXECUTE FUNCTION finance_report_refuse_change();
CREATE TRIGGER finance_refusal_no_truncate BEFORE TRUNCATE ON finance_monthlyreportrefusal
    FOR EACH STATEMENT EXECUTE FUNCTION finance_report_refuse_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER finance_refusal_no_truncate ON finance_monthlyreportrefusal;
DROP TRIGGER finance_refusal_no_delete ON finance_monthlyreportrefusal;
DROP TRIGGER finance_refusal_no_update ON finance_monthlyreportrefusal;
DROP TRIGGER finance_report_no_truncate ON finance_monthlyreport;
DROP TRIGGER finance_report_no_delete ON finance_monthlyreport;
DROP TRIGGER finance_report_fixed ON finance_monthlyreport;
DROP FUNCTION finance_report_refuse_change();
DROP FUNCTION finance_report_fixed();
"""


class Migration(migrations.Migration):
    dependencies = [("finance", "0003_monthly_reports")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
