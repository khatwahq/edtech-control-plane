#!/usr/bin/env bash
# The off-site restore drill (deploy/RESTORE.md, "Restore from off-site"), automated. Safe to run on the live server:
# it only READS the restic repository, and it writes only into a throwaway database that it creates itself and drops
# at the end. The live database is never written: its name is refused, so is any name that already exists, and the
# drill drops only a database it created in this run.
#
#   deploy/scripts/offsite-drill.sh                 throwaway database offsite_drill_<UTC time>
#   deploy/scripts/offsite-drill.sh --db <name>     a name of your own (lower case, digits and _; must not exist)
#
# Steps:
#   1 restic restore latest (this panel's snapshots: host and tag "control-plane") into a new temporary folder
#     (mode 700), with --no-lock: nothing is written to the repository
#   2 the newest control-plane-*.dump in it is listed with pg_restore --list, and must hold the audit table
#   3 the throwaway database is created with createdb (which refuses an existing name), and the dump loaded into it
#     with pg_restore --exit-on-error; the audit events are counted
#   4 the audit chain of the throwaway database is verified with `manage.py verify_audit_chain`, in a one-shot
#     `migrate` container (the database owner and the key ring of deploy/.env; it reads only)
#   5 the throwaway database is dropped and the temporary folder removed, also when a step fails or the drill is
#     interrupted
#
# Settings (environment variables, all optional):
#   OFFSITE_ENV_FILE    the off-site settings, as for offsite.sh. Default /etc/restic/panel.env.
#   DRILL_VERIFY_CHAIN  1 (default) runs step 4. 0 skips it and says so: only for a drill on throwaway data that has
#                       no real chain (the step needs the panel's backend image and the keys the dump was made with).
#   TMPDIR              where the temporary folder is made. Default /tmp.
#
# Exit codes (the last line printed is always "offsite-drill: <result> ...", without any secret):
#   0  the drill passed; the throwaway database is dropped and the temporary folder removed
#   1  not configured: OFFSITE_ENV_FILE does not exist. Nothing ran.
#   2  usage or configuration: a missing tool or file, an unsafe settings file, a database name that is malformed, the
#      live one, a reserved one or one that exists already. Nothing was created.
#   3  restic restore failed, or the snapshot holds no control-plane-*.dump
#   4  the dump could not be listed with pg_restore --list, or holds no audit table
#   5  the throwaway database could not be created, or the dump could not be loaded into it (also: interrupted, or
#      an unexpected error after the checks)
#   6  the audit chain check failed (wrong keys in deploy/.env for this dump, or a broken chain)
#   7  the drill passed, but the throwaway database could not be dropped: drop it by hand (its name is printed)
set -euo pipefail
umask 077

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
deploy_dir="$(dirname "$script_dir")"
compose_file="$deploy_dir/compose.prod.yml"
env_file="${OFFSITE_ENV_FILE:-/etc/restic/panel.env}"
verify_chain="${DRILL_VERIFY_CHAIN:-1}"
tag="control-plane"

db=""
created=0
work=""

say() { echo "offsite-drill: $1"; }

cleanup() {
    local result=0
    if [ "$created" -eq 1 ]; then
        if compose exec -T -e DRILL_DB="$db" postgres sh -c 'dropdb -U "$POSTGRES_USER" "$DRILL_DB"'; then
            created=0
        else
            result=1
        fi
    fi
    if [ -n "$work" ] && [ -d "$work" ]; then
        rm -rf "$work" || result=1
        work=""
    fi
    return "$result"
}

finish() {
    local code="$1" message="$2"
    trap - EXIT INT TERM
    if ! cleanup; then
        if [ "$code" -eq 0 ]; then
            code=7
            message="FAILED to clean up: the drill passed, but the throwaway database $db or the temporary folder could not be removed: drop/remove it by hand"
        else
            message="$message; ALSO the throwaway database $db or the temporary folder could not be removed: drop/remove it by hand"
        fi
    fi
    say "$message"
    exit "$code"
}

case "$#:${1:-}" in
    0:) db="offsite_drill_$(date -u +%Y%m%d%H%M%S)" ;;
    2:--db) db="$2" ;;
    *) finish 2 "FAILED: usage: $0 [--db <new database name>]" ;;
esac
case "$verify_chain" in
    0 | 1) ;;
    *) finish 2 "FAILED: DRILL_VERIFY_CHAIN must be 0 or 1" ;;
esac

# The name: a plain identifier (it is used in SQL and shell without quoting problems), never a reserved database.
[[ "$db" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || finish 2 "FAILED: the database name must be lower-case letters, digits and _ (at most 63)"
case "$db" in
    postgres | template0 | template1) finish 2 "FAILED: $db is a reserved database; choose another name" ;;
esac

# shellcheck source=lib/env-file.sh
. "$script_dir/lib/env-file.sh"
# shellcheck source=lib/offsite-env.sh
. "$script_dir/lib/offsite-env.sh"
rc=0
offsite_load "$env_file" || rc=$?
[ "$rc" -ne 1 ] || finish 1 "NOT CONFIGURED: $env_file does not exist; nothing ran"
[ "$rc" -eq 0 ] || finish 2 "FAILED: $OFFSITE_PROBLEM"

for tool in restic docker; do
    command -v "$tool" >/dev/null 2>&1 || finish 2 "FAILED: $tool is not installed"
done
[ -f "$compose_file" ] || finish 2 "FAILED: $compose_file not found"
[ -f "$deploy_dir/.env" ] || finish 2 "FAILED: $deploy_dir/.env not found"

# The live database's name, as compose gives it to postgres (default control_plane). Refused here, and again inside
# the container against its own POSTGRES_DB.
rc=0
env_read "$deploy_dir/.env" POSTGRES_DB || rc=$?
[ "$rc" -ne 2 ] || finish 2 "FAILED: POSTGRES_DB in $deploy_dir/.env $ENV_PROBLEM"
live_db="${ENV_VALUE:-control_plane}"
[ "$db" != "$live_db" ] || finish 2 "FAILED: $db is the live database; the drill never writes to it"

# The same compose files backup.sh uses: a shared server (PANEL_MODE=proxy) adds compose.proxy.yml.
compose_files=(-f "$compose_file")
rc=0
env_read "$deploy_dir/.env" PANEL_MODE || rc=$?
[ "$rc" -ne 2 ] || finish 2 "FAILED: PANEL_MODE in $deploy_dir/.env $ENV_PROBLEM"
case "$ENV_VALUE" in
    "" | standalone) ;;
    proxy)
        [ -f "$deploy_dir/compose.proxy.yml" ] || finish 2 "FAILED: $deploy_dir/compose.proxy.yml not found"
        compose_files+=(-f "$deploy_dir/compose.proxy.yml")
        ;;
    *) finish 2 "FAILED: PANEL_MODE in $deploy_dir/.env must be empty, standalone or proxy" ;;
esac
compose() { docker compose "${compose_files[@]}" "$@"; }

# Before anything is restored: the name is not the container's live database and does not exist. createdb below
# refuses an existing name too, so a database created in between is never touched either.
# shellcheck disable=SC2016 # expanded inside the container
found="$(compose exec -T -e DRILL_DB="$db" postgres sh -c '
    if [ "$DRILL_DB" = "$POSTGRES_DB" ]; then echo live; exit 0; fi
    psql -tA -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "select 1 from pg_database where datname = '\''$DRILL_DB'\''"')" \
    || finish 2 "FAILED: cannot ask postgres which databases exist (is the postgres container running?)"
case "$found" in
    "") ;;
    live) finish 2 "FAILED: $db is the live database; the drill never writes to it" ;;
    1) finish 2 "FAILED: a database named $db exists already; the drill never reuses one (choose another name)" ;;
    *) finish 2 "FAILED: unexpected answer from postgres about $db; nothing was created" ;;
esac

trap 'finish 5 "INTERRUPTED"' INT TERM
trap 'finish 5 "STOPPED by an unexpected error"' EXIT

work="$(mktemp -d "${TMPDIR:-/tmp}/offsite-drill.XXXXXXXX")" || finish 2 "FAILED: cannot create a temporary folder"
chmod 700 "$work"

echo "== 1/5 restore the latest snapshot into $work"
restic --no-lock restore latest --host "$tag" --tag "$tag" --target "$work" \
    || finish 3 "FAILED: restic restore failed; nothing was created"
dump="$(find "$work" -type f -name 'control-plane-*.dump' | LC_ALL=C sort | tail -n 1)"
[ -n "$dump" ] || finish 3 "FAILED: the latest snapshot holds no control-plane-*.dump"
echo "dump: $(basename "$dump")"

echo "== 2/5 pg_restore --list"
if ! listing="$(compose exec -T postgres pg_restore --list <"$dump")" \
    || ! grep -q 'TABLE DATA public audit_auditevent' <<<"$listing"; then
    finish 4 "FAILED: the dump could not be listed, or holds no audit table; nothing was created"
fi
echo "tables with data: $(grep -c 'TABLE DATA' <<<"$listing" || true)"

echo "== 3/5 load into the throwaway database $db"
# shellcheck disable=SC2016 # expanded inside the container
compose exec -T -e DRILL_DB="$db" postgres sh -c '[ "$DRILL_DB" != "$POSTGRES_DB" ] && createdb -U "$POSTGRES_USER" "$DRILL_DB"' \
    || finish 5 "FAILED: could not create $db (it exists, or postgres refused); nothing was loaded"
created=1
# shellcheck disable=SC2016 # expanded inside the container
compose exec -T -e DRILL_DB="$db" postgres sh -c \
    'pg_restore -U "$POSTGRES_USER" -d "$DRILL_DB" --no-owner --no-acl --exit-on-error' <"$dump" \
    || finish 5 "FAILED: the dump could not be loaded into $db"
# shellcheck disable=SC2016 # expanded inside the container
events="$(compose exec -T -e DRILL_DB="$db" postgres sh -c \
    'psql -tA -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$DRILL_DB" -c "select count(*) from audit_auditevent"')" \
    || finish 5 "FAILED: the audit events of $db could not be counted"
echo "audit events: $events"

echo "== 4/5 audit chain"
if [ "$verify_chain" -eq 1 ]; then
    compose run --rm --no-deps -T -e POSTGRES_DB="$db" migrate python manage.py verify_audit_chain \
        || finish 6 "FAILED: the audit chain of the restored dump does not verify (the keys in deploy/.env, or the chain)"
    chain="verified"
else
    echo "skipped (DRILL_VERIFY_CHAIN=0)"
    chain="NOT verified (DRILL_VERIFY_CHAIN=0)"
fi

echo "== 5/5 drop $db, remove the temporary folder"
finish 0 "OK $(basename "$dump") restored into $db and dropped; $events audit event(s); chain $chain"
