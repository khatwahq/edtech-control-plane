#!/usr/bin/env bash
# Backs up the control plane's PostgreSQL database: a compressed pg_dump (custom format) checked with pg_restore --list
# before it is kept, mode 0600, then deletes backups older than the retention. Run as root on the server, by hand or
# from cron (deploy/RUNBOOK.md step 16). Restoring is a manual procedure: deploy/RESTORE.md.
#
#   deploy/scripts/backup.sh
#
# Settings (environment variables, all optional):
#   BACKUP_DIR             where dumps go. Default /var/backups/control-plane (created mode 0700).
#   BACKUP_RETENTION_DAYS  dumps older than this many days are deleted after a successful backup. Default 14.
#
# NOT in this backup: the key ring (DATA_KEK, DATA_KEK_RETIRED) and the rest of deploy/.env. A dump without those keys
# cannot decrypt any TOTP secret. Keep a copy of deploy/.env offline (RUNBOOK step 10), never next to the dumps.
#
# Exit codes (for cron, and later the panel):
#   0  backup written and verified (retention done)
#   2  configuration problem (missing tool, compose file, env file, bad setting, another backup running, or a dump
#      with the same name already exists: it is never replaced)
#   3  pg_dump failed (is the postgres container running?)
#   4  the dump could not be verified with pg_restore --list (the bad file is deleted, older backups are kept)
#   5  the backup is fine, but deleting old backups failed
# The last line printed is always "backup: <result> ..." without any secret.
set -euo pipefail
umask 077

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
deploy_dir="$(dirname "$script_dir")"
compose_file="$deploy_dir/compose.prod.yml"
backup_dir="${BACKUP_DIR:-/var/backups/control-plane}"
retention_days="${BACKUP_RETENTION_DAYS:-14}"

finish() { echo "backup: $2"; exit "$1"; }

command -v docker >/dev/null 2>&1 || finish 2 "FAILED: docker is not installed"
command -v flock >/dev/null 2>&1 || finish 2 "FAILED: flock is not installed"
[ -f "$compose_file" ] || finish 2 "FAILED: $compose_file not found"
[ -f "$deploy_dir/.env" ] || finish 2 "FAILED: $deploy_dir/.env not found"
[[ "$retention_days" =~ ^[1-9][0-9]{0,3}$ ]] || finish 2 "FAILED: BACKUP_RETENTION_DAYS must be a whole number of days, 1 or more"

# A shared server (PANEL_MODE=proxy in deploy/.env, deploy/RUNBOOK-shared-server.md) runs the panel as its own compose
# project: the proxy file names it, so it is added here. The env file is read as text, never sourced.
compose_files=(-f "$compose_file")
# shellcheck source=lib/env-file.sh
. "$script_dir/lib/env-file.sh"
rc=0
env_read "$deploy_dir/.env" PANEL_MODE || rc=$?
[ "$rc" -ne 2 ] || finish 2 "FAILED: PANEL_MODE in $deploy_dir/.env $ENV_PROBLEM"
panel_mode="$ENV_VALUE"
case "$panel_mode" in
    "" | standalone) ;;
    proxy)
        [ -f "$deploy_dir/compose.proxy.yml" ] || finish 2 "FAILED: $deploy_dir/compose.proxy.yml not found"
        compose_files+=(-f "$deploy_dir/compose.proxy.yml")
        ;;
    *) finish 2 "FAILED: PANEL_MODE in $deploy_dir/.env must be empty, standalone or proxy" ;;
esac
compose() { docker compose "${compose_files[@]}" "$@"; }

mkdir -p "$backup_dir"
chmod 0700 "$backup_dir"

# One backup at a time.
exec 9>"$backup_dir/.lock"
flock -n 9 || finish 2 "FAILED: another backup is running"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
final="$backup_dir/control-plane-$stamp.dump"
# A fresh, unique temporary name for every run: a run killed after publishing can never leave a name that a later run
# reopens (and truncates).
partial="$(mktemp "$backup_dir/.partial.XXXXXXXX")" || finish 2 "FAILED: cannot create a file in $backup_dir"
trap 'rm -f "$partial"' EXIT

# pg_dump runs inside the postgres container over its local socket, as the database owner: no password is passed or
# printed. -Fc is compressed, and restorable with pg_restore (RESTORE.md).
if ! compose exec -T postgres sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -Z 6 --no-owner' >"$partial"; then
    finish 3 "FAILED: pg_dump failed; no backup written (older backups kept)"
fi

# Verify: the file is a complete archive that pg_restore can read, and it contains the audit table.
if ! listing="$(compose exec -T postgres pg_restore --list <"$partial")" \
    || ! grep -q 'TABLE DATA public audit_auditevent' <<<"$listing"; then
    rm -f "$partial"
    finish 4 "FAILED: the dump could not be verified; it was deleted (older backups kept)"
fi

chmod 0600 "$partial"
# ln (not mv) never replaces an existing file: an earlier dump with the same name (same second, or a clock moved
# back) is kept, and this run fails instead.
if ! ln "$partial" "$final" 2>/dev/null; then
    finish 2 "FAILED: $final already exists; it was kept and this dump discarded. Run again in a second"
fi
rm -f "$partial"
trap - EXIT
size="$(du -h "$final" | cut -f1)"

# The panel warns when this time is more than a day old (backend/envbackup/panel_backup.py). The backup is good without
# the mark, so a panel that is stopped, too old to know the command, or does not answer only costs a line in the log.
# Never without a time limit, and without the lock (9>&-): a mark that hangs must not hold up this backup or the next.
timeout -k 5 "${BACKUP_MARK_TIMEOUT:-60}" docker compose "${compose_files[@]}" exec -T backend \
    python manage.py panel_backup_done >/dev/null 2>&1 </dev/null 9>&- \
    || echo "note: the panel could not be told about this backup; it will warn if none is marked for 26 hours" >&2

# Retention only after a verified backup, only our own files, never the one just written.
if ! find "$backup_dir" -maxdepth 1 -type f -name 'control-plane-*.dump' ! -name "control-plane-$stamp.dump" \
    -mtime +"$((retention_days - 1))" -delete; then
    finish 5 "WARNING: $final written ($size), but deleting backups older than $retention_days days failed"
fi

kept="$(find "$backup_dir" -maxdepth 1 -type f -name 'control-plane-*.dump' | wc -l | tr -d ' ')"
finish 0 "OK $final ($size, verified; $kept backup(s) kept, retention $retention_days days)"
