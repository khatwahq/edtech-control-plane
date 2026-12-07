#!/usr/bin/env bash
# Copies the control plane's local database backups (backup.sh's dumps) off the server with restic: encrypted on this
# server with the restic password before anything leaves it, then kept to a retention and checked. OFF by default.
# Run as root on the server, after backup.sh succeeded (deploy/RUNBOOK.md step 16, "Off-site copy").
#
#   deploy/scripts/offsite.sh          copy, then forget/prune, then check
#   deploy/scripts/offsite.sh --init   once, before the first copy: create the (empty) restic repository
#
# Settings (environment variables, all optional):
#   OFFSITE_ENV_FILE  the off-site settings. Default /etc/restic/panel.env. While it does not exist the off-site copy is
#                     not configured: this script exits 1 and changes nothing (no restic command runs).
#   BACKUP_DIR        where backup.sh writes its dumps. Default /var/backups/control-plane (the same as backup.sh).
#
# The settings file (deploy/restic.env.example) is read as text, never sourced. It must be a regular file owned by
# root with no permission for group or others (600); so must the password file it names. Only RESTIC_REPOSITORY,
# RESTIC_PASSWORD_FILE, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and AWS_DEFAULT_REGION are read from it.
# Storage target: a placeholder until the owner chooses one (RUNBOOK Appendix A).
#
# What is copied: ONLY the files named control-plane-*.dump in BACKUP_DIR, given to restic one by one. Never
# deploy/.env, never the rest of the server. The dumps hold the vault's ciphertext (TOTP secrets, SSH keys) and the
# audit log; restic encrypts them, and without the offline deploy/.env (the KEKs, RUNBOOK step 10) they decrypt
# nothing. A restore needs both, and they are kept apart: the dumps here, the .env in your password manager.
#
# Retention in the repository, after every copy: keep the last 7 daily, 4 weekly and 12 monthly snapshots
# (restic forget --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --prune), counted over this panel's snapshots only
# (host and tag "control-plane"). Then `restic check` reads the repository's structure (not every data blob).
#
# Exit codes (for cron, and later the panel). The last line printed is always "offsite: <result> ...", without any
# secret: no key and no password. The scripts' own lines never name the repository address; restic's own
# messages (init, some errors) do, and they go to the cron log.
#   0  copied, retention done, repository checked (with --init: repository created)
#   1  not configured: OFFSITE_ENV_FILE does not exist. Nothing ran, nothing changed.
#   2  configuration problem: a missing tool, an unsafe or malformed settings or password file, no backup folder or no
#      dump in it, or a backup or another off-site copy running. Nothing ran.
#   3  restic backup (or --init) failed. Nothing was forgotten or pruned; earlier snapshots are unchanged.
#   4  the copy is made, but forget/prune failed. The check did not run.
#   5  the copy is made and the retention done, but restic check reports a problem: read the log, ask for help.
set -euo pipefail
umask 077

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="${OFFSITE_ENV_FILE:-/etc/restic/panel.env}"
backup_dir="${BACKUP_DIR:-/var/backups/control-plane}"
tag="control-plane"

finish() { echo "offsite: $2"; exit "$1"; }

init=0
case "$#:${1:-}" in
    0:) ;;
    1:--init) init=1 ;;
    *) finish 2 "FAILED: usage: $0 [--init]" ;;
esac

# shellcheck source=lib/env-file.sh
. "$script_dir/lib/env-file.sh"
# shellcheck source=lib/offsite-env.sh
. "$script_dir/lib/offsite-env.sh"
rc=0
offsite_load "$env_file" || rc=$?
[ "$rc" -ne 1 ] || finish 1 "NOT CONFIGURED: $env_file does not exist; nothing was copied (RUNBOOK step 16, \"Off-site copy\")"
[ "$rc" -eq 0 ] || finish 2 "FAILED: $OFFSITE_PROBLEM"

command -v restic >/dev/null 2>&1 || finish 2 "FAILED: restic is not installed"

if [ "$init" -eq 1 ]; then
    restic init || finish 3 "FAILED: restic init failed (does the repository exist already? is the target reachable?)"
    finish 0 "OK repository created; keep a copy of the password file off the server (RUNBOOK step 16)"
fi

command -v flock >/dev/null 2>&1 || finish 2 "FAILED: flock is not installed"
[ -d "$backup_dir" ] && [ ! -L "$backup_dir" ] || finish 2 "FAILED: $backup_dir is not a folder (run backup.sh first)"

# backup.sh's own lock: no dump is written or deleted by its retention while restic reads them.
exec 9>"$backup_dir/.lock"
flock -n 9 || finish 2 "FAILED: a backup or another off-site copy is running"

# Only backup.sh's dumps, by name, each a regular file. Nothing else in the folder (its lock, a .partial file) and
# nothing outside it is ever named to restic.
dumps=()
shopt -s nullglob
for path in "$backup_dir"/control-plane-*.dump; do
    if [ -f "$path" ] && [ ! -L "$path" ]; then
        dumps+=("$path")
    fi
done
shopt -u nullglob
[ "${#dumps[@]}" -gt 0 ] || finish 2 "FAILED: no control-plane-*.dump in $backup_dir (run backup.sh first)"

echo "== 1/3 backup (${#dumps[@]} dump(s))"
restic backup --host "$tag" --tag "$tag" -- "${dumps[@]}" \
    || finish 3 "FAILED: restic backup failed; nothing was forgotten or pruned (earlier snapshots kept)"

echo "== 2/3 forget and prune (keep 7 daily, 4 weekly, 12 monthly)"
restic forget --host "$tag" --tag "$tag" --group-by host,tags --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --prune \
    || finish 4 "FAILED: the copy is made, but forget/prune failed; the check did not run"

echo "== 3/3 check"
restic check || finish 5 "FAILED: the copy is made, but restic check reports a problem (read the lines above)"

finish 0 "OK ${#dumps[@]} dump(s) copied, retention 7 daily / 4 weekly / 12 monthly, repository checked"
