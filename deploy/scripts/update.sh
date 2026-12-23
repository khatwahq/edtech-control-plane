#!/usr/bin/env bash
# Updates the control plane on its server to one given commit (deploy/RUNBOOK.md step 18), as one chain: each step runs
# only after the one before succeeded, so a failed backup stops everything before the code or the database changes.
#
#   deploy/scripts/update.sh <commit>             backup, fetch, check out, check-env, build, migrate, up -d, wait
#   deploy/scripts/update.sh --dry-run <commit>   only the checks that change nothing: the commit, the tools, the
#                                                 working tree, the env file; then the plan. No backup, no fetch, no
#                                                 checkout, no docker command that builds, starts or migrates.
#
# <commit> is the full 40-character hash of a merged commit on main (lower case). Anything else is refused before any
# step runs: a branch or tag name, a short hash, "HEAD", an option. A commit older than the one checked out is refused
# too: going back is the manual procedure of RUNBOOK step 18 ("To go back"), never this script.
#
# What it never does: run `migrate` with a target (so never backwards), touch a volume (`down`, `-v`, `volume ...`),
# change deploy/.env, or print a value from it. The steps are those of RUNBOOK step 18:
#   1 deploy/scripts/backup.sh                       (its own exit codes are in its header)
#   2 git fetch origin; the commit must exist and be on origin/main, and not be older than the current one
#   3 git checkout --detach <commit>^{commit}; HEAD must then be exactly <commit> (a local branch or tag that happens
#     to be named like the hash is never what gets built)
#   4 deploy/scripts/check-env.sh                    (the NEW version, from the checked-out commit)
#   5 docker compose build
#   6 docker compose run --rm migrate                (forward only: no app or migration name is ever passed)
#   7 docker compose up -d
#   8 wait until every service is running, and healthy where it has a healthcheck (beat has none)
#
# Settings (environment variables, all optional):
#   UPDATE_HEALTH_TIMEOUT  seconds to wait for step 8. Default 300.
#   UPDATE_POLL_SECONDS    seconds between two looks in step 8. Default 5.
#   BACKUP_DIR, BACKUP_RETENTION_DAYS are passed on to backup.sh.
#
# Exit codes (the last line printed is always "update: <result> ...", without any secret):
#   0  updated: every service running and healthy (or, with --dry-run: every check passed)
#   2  usage or configuration: not a 40-hex commit, a missing tool or file, local changes in the checkout, a PANEL_MODE
#      line that could be misread, or another update running. Nothing was changed.
#   3  the backup failed. Nothing else ran: the code and the database are unchanged.
#   4  the fetch failed, or the commit is unknown, not on origin/main, or older than the current one. The backup exists;
#      the code and the database are unchanged.
#   5  the checkout failed, or HEAD is not exactly <commit> after it. The code may be partly changed: run `git status`
#      and ask for help. Nothing was built.
#   6  check-env failed on the new commit: fix deploy/.env (the FIX lines say what), then run this again. The new code
#      is checked out; the running services and the database are unchanged.
#   7  the build failed. The old containers still run the old code; the database is unchanged.
#   8  migrate failed. The old containers still run; read the migrate output and ask for help before trying again.
#   9  `up -d` failed: some services may run the new code. Read `docker compose ps` and the logs.
#  10  not every service was running and healthy within UPDATE_HEALTH_TIMEOUT. Read `docker compose ps` and the logs.
set -euo pipefail
umask 077

# The whole script is one function, called on the last line: bash has read all of it before step 3 replaces this file
# on disk with the checked-out commit's version.
main() {
    local script_dir deploy_dir repo compose_file dry_run=0 commit="" rc
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    deploy_dir="$(dirname "$script_dir")"
    repo="$(dirname "$deploy_dir")"
    compose_file="$deploy_dir/compose.prod.yml"

    finish() { echo "update: $2"; exit "$1"; }

    case "$#:${1:-}" in
        1:*) commit="$1" ;;
        2:--dry-run) dry_run=1; commit="$2" ;;
        *) finish 2 "FAILED: usage: $0 [--dry-run] <40-character commit hash>" ;;
    esac
    [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || finish 2 "FAILED: the commit must be a full 40-character lower-case hash; nothing was changed"

    local timeout="${UPDATE_HEALTH_TIMEOUT:-300}" poll="${UPDATE_POLL_SECONDS:-5}"
    [[ "$timeout" =~ ^[1-9][0-9]{0,4}$ ]] || finish 2 "FAILED: UPDATE_HEALTH_TIMEOUT must be a whole number of seconds"
    [[ "$poll" =~ ^[0-9]{1,3}$ ]] || finish 2 "FAILED: UPDATE_POLL_SECONDS must be a whole number of seconds"

    local tool
    for tool in git docker flock; do
        command -v "$tool" >/dev/null 2>&1 || finish 2 "FAILED: $tool is not installed"
    done
    [ -f "$compose_file" ] || finish 2 "FAILED: $compose_file not found"
    [ -f "$deploy_dir/.env" ] || finish 2 "FAILED: $deploy_dir/.env not found"
    [ -x "$script_dir/backup.sh" ] && [ -x "$script_dir/check-env.sh" ] || finish 2 "FAILED: backup.sh or check-env.sh missing next to this script"
    git -C "$repo" rev-parse --git-dir >/dev/null 2>&1 || finish 2 "FAILED: $repo is not a git checkout"

    # The same compose files backup.sh uses: a shared server (PANEL_MODE=proxy) adds compose.proxy.yml.
    local compose_files=(-f "$compose_file")
    # shellcheck source=lib/env-file.sh
    . "$script_dir/lib/env-file.sh"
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
    # Panel self-update (decision 53): only "true" adds the worker's request folders.
    rc=0
    env_read "$deploy_dir/.env" PANEL_SELF_UPDATE || rc=$?
    [ "$rc" -ne 2 ] || finish 2 "FAILED: PANEL_SELF_UPDATE in $deploy_dir/.env $ENV_PROBLEM"
    case "$ENV_VALUE" in
        "" | false) ;;
        true)
            [ -f "$deploy_dir/compose.selfupdate.yml" ] || finish 2 "FAILED: $deploy_dir/compose.selfupdate.yml not found"
            compose_files+=(-f "$deploy_dir/compose.selfupdate.yml")
            ;;
        *) finish 2 "FAILED: PANEL_SELF_UPDATE in $deploy_dir/.env must be empty, false or true" ;;
    esac
    compose() { docker compose "${compose_files[@]}" "$@"; }

    # Tracked files only: deploy/.env and the lock file are ignored by git.
    if [ -n "$(git -C "$repo" status --porcelain --untracked-files=no)" ]; then
        finish 2 "FAILED: the checkout at $repo has local changes (git status); nothing was changed"
    fi

    # One update at a time.
    exec 8>"$deploy_dir/.update.lock"
    flock -n 8 || finish 2 "FAILED: another update is running"

    local current
    current="$(git -C "$repo" rev-parse HEAD)"

    if [ "$dry_run" -eq 1 ]; then
        "$script_dir/check-env.sh" || finish 2 "FAILED: check-env.sh reports problems in deploy/.env (see the FIX lines)"
        compose config --quiet || finish 2 "FAILED: docker compose cannot read the compose files with deploy/.env"
        echo "update: plan: backup, fetch, checkout $current -> $commit, check-env, build, migrate, up -d, wait ${timeout}s"
        finish 0 "DRY RUN OK: nothing was changed"
    fi

    echo "== 1/8 backup"
    "$script_dir/backup.sh" || finish 3 "STOPPED at the backup: nothing else ran; the code and the database are unchanged"

    echo "== 2/8 fetch $commit"
    git -C "$repo" fetch origin || finish 4 "STOPPED: git fetch failed; the code and the database are unchanged"
    git -C "$repo" cat-file -e "$commit^{commit}" 2>/dev/null \
        || finish 4 "STOPPED: commit $commit not found after the fetch; the code and the database are unchanged"
    # The full name: a local branch or tag called "origin/main" would otherwise win over the remote-tracking branch.
    git -C "$repo" merge-base --is-ancestor "$commit" refs/remotes/origin/main \
        || finish 4 "STOPPED: commit $commit is not on origin/main (not merged); the code and the database are unchanged"
    if [ "$commit" != "$current" ] && git -C "$repo" merge-base --is-ancestor "$commit" "$current"; then
        finish 4 "STOPPED: commit $commit is older than the current $current; going back is RUNBOOK step 18, 'To go back'"
    fi

    echo "== 3/8 checkout"
    # "$commit^{commit}" names the commit object itself: `git checkout <name>` would prefer a local branch called <name>.
    # umask 022 for the checkout only: under the script's 077 the files came out 0600 and the image's `COPY . .` could
    # not read them (rehearsal BUG-2: PermissionError on config/settings/base.py, exit 9).
    (umask 022 && git -C "$repo" checkout --quiet --detach "$commit^{commit}") \
        || finish 5 "STOPPED at the checkout: run git status and ask for help"
    [ "$(git -C "$repo" rev-parse HEAD)" = "$commit" ] \
        || finish 5 "STOPPED at the checkout: HEAD is not $commit; nothing was built; run git status and ask for help"
    # Every tracked file readable and every tracked folder enterable by the image build, whatever umask wrote them: an
    # older update.sh (077) may already have left them 0600/0700, and a checkout that changes nothing never rewrites
    # them (rehearsal BUG-2). Untracked files (deploy/.env, backups) are not touched.
    (cd "$repo" && git ls-files | sed 's|^|./|' | tr '\n' '\0' | xargs -0 -r chmod go+r \
        && git ls-files | awk -F/ '{p="."; for (i = 1; i < NF; i++) { p = p "/" $i; print p }}' | sort -u \
            | tr '\n' '\0' | xargs -0 -r chmod go+rx) \
        || finish 5 "STOPPED at the checkout: could not make the checked-out files readable; ask for help"
    git -C "$repo" log -1 --format='%H %s'

    echo "== 4/8 check-env"
    "$script_dir/check-env.sh" \
        || finish 6 "STOPPED at check-env: fix the FIX lines in deploy/.env, then run this again; services and database unchanged"

    echo "== 5/8 build"
    # --profile tools: the one-shot `migrate` service has its own image; without the profile it stayed the old one and
    # step 6 found "No migrations to apply" (rehearsal BUG-3).
    compose --profile tools build || finish 7 "STOPPED at the build: the old services still run; the database is unchanged"

    echo "== 6/8 migrate"
    compose run --rm migrate || finish 8 "STOPPED at migrate: the old services still run; ask for help before trying again"

    echo "== 7/8 up -d"
    compose up -d || finish 9 "STOPPED at up -d: read docker compose ps and the logs"

    echo "== 8/8 wait until healthy (up to ${timeout}s)"
    local expected waited=0 status
    expected="$(compose config --services | sort)"
    while :; do
        status="$(compose ps --format '{{.Service}} {{.State}} {{.Health}}' 2>/dev/null || true)"
        if all_healthy "$expected" "$status"; then
            compose ps --format 'table {{.Service}}\t{{.Status}}' || true
            finish 0 "DONE: $commit is running; every service is up and healthy"
        fi
        [ "$waited" -lt "$timeout" ] || break
        sleep "$poll"
        waited=$((waited + (poll > 0 ? poll : 1)))
    done
    echo "$status"
    finish 10 "STOPPED: not every service was running and healthy after ${timeout}s; read docker compose ps and the logs"
}

# all_healthy EXPECTED STATUS: every expected service has a line "<service> running <health>" with health "healthy",
# or empty when the service has no healthcheck.
all_healthy() {
    local service line
    [ -n "$1" ] || return 1
    while read -r service; do
        [ -n "$service" ] || continue
        line="$(grep -E "^$service " <<<"$2" | sed 's/[[:space:]]*$//' || true)"
        [ -n "$line" ] || return 1
        case "$line" in
            "$service running healthy" | "$service running") ;;
            *) return 1 ;;
        esac
    done <<<"$1"
    return 0
}

main "$@"
exit
