#!/usr/bin/env bash
# Runs ONCE, when the postgres container initialises an empty data volume (docker-entrypoint-initdb.d).
#
# Two database roles (docs/SECURITY_AND_PERMISSIONS.md §2, "Edge", "Database roles"):
#   POSTGRES_USER      the owner: the image's bootstrap superuser. Owns every table. Used only by the one-shot
#                      `migrate` service and by backup.sh/RESTORE.md inside this container, never by a running service.
#   POSTGRES_APP_USER  what backend, worker and beat connect as: SELECT, INSERT, UPDATE, DELETE on tables and USAGE on
#                      sequences, nothing else. No TRUNCATE, no DDL, owns nothing: it cannot disable or drop the audit
#                      triggers, which only the table owner can.
# The password reaches psql on stdin, never on a command line.
set -euo pipefail

app_user="${POSTGRES_APP_USER:?POSTGRES_APP_USER is required}"
app_password="${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD is required}"
[[ "$app_user" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || { echo "POSTGRES_APP_USER must be a lowercase identifier" >&2; exit 1; }
[[ "$app_password" =~ ^[A-Za-z0-9_-]{32,}$ ]] || { echo "POSTGRES_APP_PASSWORD must be 32+ characters [A-Za-z0-9_-]" >&2; exit 1; }
[ "$app_user" != "$POSTGRES_USER" ] || { echo "POSTGRES_APP_USER must differ from POSTGRES_USER" >&2; exit 1; }

# Refuse an existing role name (a built-in such as pg_monitor, or the owner) before any statement carries the password.
exists="$(psql -tA -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v name="$app_user" \
    <<<"select 1 from pg_roles where rolname = :'name';")"
[ -z "$exists" ] || { echo "the role $app_user already exists; choose another POSTGRES_APP_USER" >&2; exit 1; }

# The session that carries the password never logs a failing statement or any statement.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
SET log_min_error_statement = panic;
SET log_statement = 'none';
CREATE ROLE "$app_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS
    PASSWORD '$app_password';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE "$POSTGRES_DB" TO "$app_user";
GRANT USAGE ON SCHEMA public TO "$app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE "$POSTGRES_USER" IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "$app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE "$POSTGRES_USER" IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO "$app_user";
SQL
echo "10-app-role.sh: created the runtime role (DML only)"
