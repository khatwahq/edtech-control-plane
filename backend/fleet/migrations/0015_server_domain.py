# A server's own domain (docs/DATA_MODEL.md, "A server's own domain"). Existing servers get "", which means "the
# client's domain", so nothing changes for them.
#
# A domain has one owner across TWO tables, which a unique index cannot say. A trigger on each table says it: under one
# transaction-long advisory lock (so of two concurrent writers the second sees the first), a server's own domain is
# refused when it is a client's domain, or the parent of a client's or another server's domain (the zone of
# ``example.com`` decides what ``school.example.com`` answers). A test server under its client's domain
# (``test.example.com``) is fine. Two clients' domains are not compared with each other: only their unique index holds.

import fleet.validators
from django.db import migrations, models

FORWARD = """
CREATE FUNCTION fleet_domain_covers(parent text, name text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
    SELECT name = parent OR right(name, length(parent) + 1) = '.' || parent
$$;

CREATE FUNCTION fleet_domain_one_owner() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    taken boolean;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.domain IS NOT DISTINCT FROM OLD.domain THEN
        RETURN NEW;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('fleet_domain_one_owner'));
    IF TG_TABLE_NAME = 'fleet_client' THEN
        SELECT EXISTS (
            SELECT 1 FROM fleet_server s WHERE s.domain <> '' AND fleet_domain_covers(s.domain, NEW.domain)
        ) INTO taken;
    ELSE
        SELECT EXISTS (
            SELECT 1 FROM fleet_client c WHERE c.domain <> '' AND fleet_domain_covers(NEW.domain, c.domain)
        ) OR EXISTS (
            SELECT 1 FROM fleet_server s WHERE s.domain <> '' AND s.id <> NEW.id
                AND (fleet_domain_covers(NEW.domain, s.domain) OR fleet_domain_covers(s.domain, NEW.domain))
        ) INTO taken;
    END IF;
    IF taken THEN
        RAISE EXCEPTION 'this domain belongs to another client or server'
            USING ERRCODE = 'unique_violation', CONSTRAINT = 'fleet_domain_one_owner';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER fleet_client_domain_one_owner BEFORE INSERT OR UPDATE OF domain ON fleet_client
    FOR EACH ROW WHEN (NEW.domain <> '') EXECUTE FUNCTION fleet_domain_one_owner();
CREATE TRIGGER fleet_server_domain_one_owner BEFORE INSERT OR UPDATE OF domain ON fleet_server
    FOR EACH ROW WHEN (NEW.domain <> '') EXECUTE FUNCTION fleet_domain_one_owner();
"""

BACKWARD = """
DROP TRIGGER fleet_server_domain_one_owner ON fleet_server;
DROP TRIGGER fleet_client_domain_one_owner ON fleet_client;
DROP FUNCTION fleet_domain_one_owner();
DROP FUNCTION fleet_domain_covers(text, text);
"""


class Migration(migrations.Migration):
    dependencies = [
        ("fleet", "0014_server_access_keys"),
        ("releases", "0005_release_rebuild"),
    ]

    operations = [
        migrations.AddField(
            model_name="server",
            name="domain",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=253,
                validators=[fleet.validators.validate_server_domain],
            ),
        ),
        migrations.AddField(
            model_name="server",
            name="host_prior_domain",
            field=models.CharField(blank=True, db_default="", default="", max_length=253),
        ),
        migrations.AddConstraint(
            model_name="server",
            constraint=models.UniqueConstraint(
                condition=models.Q(("domain", ""), _negated=True), fields=("domain",), name="fleet_server_domain_unique"
            ),
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
