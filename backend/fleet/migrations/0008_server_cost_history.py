# A server's cost history (design/finance.md §1.6, PR F3).
#
# 1. The backfill: one change per server that exists now (archived ones included), from its cost now (or no cost),
#    in force from the day the server was created (Cairo), recorded by nobody (``changed_by`` null). An empty
#    database gets no row; a server that already has a history is left alone. Unapplying removes exactly these rows (the triggers are dropped first, see below).
# 2. The history is append-only in the database too, as the audit log and finance's contract versions are: whatever the
#    client, UPDATE, DELETE and TRUNCATE raise. An insert must be the server's next sequence (1 first) and may not be
#    in force before the server's newest change, so the history only moves forward.
#    Only DDL by the table owner (DROP/DISABLE TRIGGER: host-level access) gets past these.

from zoneinfo import ZoneInfo

from django.db import migrations
from django.utils import timezone

CAIRO = ZoneInfo("Africa/Cairo")


def backfill(apps, schema_editor):
    Server = apps.get_model("fleet", "Server")
    ServerCostChange = apps.get_model("fleet", "ServerCostChange")
    rows = [
        ServerCostChange(
            server_id=server.pk,
            sequence=1,
            effective_on=timezone.localdate(server.created_at, CAIRO),
            amount=server.cost_amount,
            currency=server.cost_currency,
            period=server.cost_period,
            provider=server.provider,
            plan=server.plan,
            changed_by=None,
        )
        # a server that already has a history (this migration unapplied and applied again) keeps it
        for server in Server.objects.exclude(pk__in=ServerCostChange.objects.values("server_id")).order_by("pk")
    ]
    ServerCostChange.objects.bulk_create(rows, batch_size=500)


def unbackfill(apps, schema_editor):
    ServerCostChange = apps.get_model("fleet", "ServerCostChange")
    ServerCostChange.objects.filter(sequence=1, changed_by__isnull=True).delete()


FORWARD = """
CREATE FUNCTION fleet_cost_history_refuse() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'a server''s cost history is append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE FUNCTION fleet_cost_history_in_order() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    newest_sequence integer;
    newest_day date;
BEGIN
    SELECT sequence, effective_on INTO newest_sequence, newest_day
        FROM fleet_servercostchange WHERE server_id = NEW.server_id ORDER BY sequence DESC LIMIT 1;
    IF newest_sequence IS NULL THEN
        IF NEW.sequence <> 1 THEN
            RAISE EXCEPTION 'the first cost change of a server is number 1' USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.sequence <> newest_sequence + 1 OR NEW.effective_on < newest_day THEN
        RAISE EXCEPTION 'a cost change follows the server''s newest one and is not in force before it'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER fleet_cost_history_order BEFORE INSERT ON fleet_servercostchange
    FOR EACH ROW EXECUTE FUNCTION fleet_cost_history_in_order();
CREATE TRIGGER fleet_cost_history_no_update BEFORE UPDATE ON fleet_servercostchange
    FOR EACH ROW EXECUTE FUNCTION fleet_cost_history_refuse();
CREATE TRIGGER fleet_cost_history_no_delete BEFORE DELETE ON fleet_servercostchange
    FOR EACH ROW EXECUTE FUNCTION fleet_cost_history_refuse();
CREATE TRIGGER fleet_cost_history_no_truncate BEFORE TRUNCATE ON fleet_servercostchange
    FOR EACH STATEMENT EXECUTE FUNCTION fleet_cost_history_refuse();
"""

# Unapplying drops the protection first, so the backfill's rows can go before the table does; it exists only so a
# development database can go back.
BACKWARD = """
DROP TRIGGER fleet_cost_history_no_truncate ON fleet_servercostchange;
DROP TRIGGER fleet_cost_history_no_delete ON fleet_servercostchange;
DROP TRIGGER fleet_cost_history_no_update ON fleet_servercostchange;
DROP TRIGGER fleet_cost_history_order ON fleet_servercostchange;
DROP FUNCTION fleet_cost_history_in_order();
DROP FUNCTION fleet_cost_history_refuse();
"""


class Migration(migrations.Migration):
    dependencies = [("fleet", "0007_server_cost_changes")]

    operations = [
        migrations.RunPython(backfill, unbackfill),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
