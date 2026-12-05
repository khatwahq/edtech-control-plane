# Restoring the control plane's database

A procedure, never automated. A restore puts the panel back to the moment of the dump: staff, roles, audit chain,
clients, servers and releases. Do it only with the owner's explicit, written approval (a message you keep), and write
down when and why in the deploy log.

Nothing below deletes the current database: it is renamed and kept until you remove it yourself, weeks later.

**Shared server** (the panel behind the host's nginx, `PANEL_MODE=proxy`, deploy/RUNBOOK-shared-server.md): wherever
a command below says `docker compose -f deploy/compose.prod.yml`, write
`docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml` instead. Without the second file the command
looks for a different compose project and finds no running container.

## What a backup holds, and what it does not

- `deploy/scripts/backup.sh` writes `control-plane-<UTC time>.dump`: a compressed `pg_dump` (custom format) of the
  database, mode 0600, in `/var/backups/control-plane`. Each one was read back with `pg_restore --list` before it was
  kept. That proves the file is complete enough to list, not that every row loads: step 4 below loads it fully into a
  separate database before anything is switched.
- **The key ring is NOT in the backup.** `DATA_KEK`, `DATA_KEK_ID` and `DATA_KEK_RETIRED` live only in `deploy/.env`
  and in your offline copy (RUNBOOK step 10). The database stores TOTP secrets encrypted with that key, and every
  password-reset, enrolment and recovery digest and the audit chain's hashes are keyed with it.
  **A database backup without the matching keys cannot decrypt any TOTP secret**: nobody can sign in with their
  authenticator, and `verify_audit_chain` fails. Keep the keys offline, never next to the dumps, and restore with the
  `deploy/.env` that was in use when the dump was taken (or a later one whose `DATA_KEK_RETIRED` still holds the old
  key).
- A copy of the dumps on the same server is not an off-site backup (RUNBOOK step 16).

## Restore

Run as root in your tmux session. Every block starts with `cd /opt/control-plane`. Replace `<file>` with the dump's
full path. Each block ends with `&& echo STEP-OK`: if you do not see `STEP-OK`, stop and ask for help; nothing after
that point has run.

1. **Stage the chosen dump outside the backup folder**, so no backup's retention can delete it, and check it lists:
   ```sh
   cd /opt/control-plane
   R=/root/restore-$(date -u +%Y%m%dT%H%M%SZ) && mkdir -m 700 "$R" && echo "R=$R" \
   && install -m 600 "<file>" "$R/chosen.dump" \
   && docker compose -f deploy/compose.prod.yml exec -T postgres pg_restore --list < "$R/chosen.dump" | grep -c 'TABLE DATA' \
   && echo STEP-OK
   ```
   **You should see:** `R=/root/restore-<time>` (write it down: the next steps need it; after a disconnect, type
   `R=/root/restore-<time>` again), a number above 15, and `STEP-OK`.

2. **Stop everything that writes**, keep postgres running:
   ```sh
   cd /opt/control-plane
   docker compose -f deploy/compose.prod.yml stop edge backend worker beat && echo STEP-OK
   ```
   **You should see:** four `Stopped` lines and `STEP-OK`. From now on the panel is offline.

3. **Undo backup of the current state**, taken after the writers stopped (nothing can be written after it), into the
   restore folder (outside retention):
   ```sh
   cd /opt/control-plane
   BACKUP_DIR="$R/undo" deploy/scripts/backup.sh && echo STEP-OK
   ```
   **You should see:** `backup: OK $R/undo/control-plane-<time>.dump ...` and `STEP-OK`. If postgres itself is broken,
   this fails: note it in the deploy log and continue only with the owner's approval.

4. **Load the chosen dump fully into a new database** (the live one is untouched):
   ```sh
   cd /opt/control-plane
   NEW="restored_$(date -u +%Y%m%d%H%M%S)" && echo "NEW=$NEW" \
   && docker compose -f deploy/compose.prod.yml exec -T -e NEW="$NEW" postgres sh -c \
     'createdb -U "$POSTGRES_USER" "$NEW"' \
   && docker compose -f deploy/compose.prod.yml exec -T -e NEW="$NEW" postgres sh -c \
     'pg_restore -U "$POSTGRES_USER" -d "$NEW" --no-owner --exit-on-error' < "$R/chosen.dump" \
   && docker compose -f deploy/compose.prod.yml exec -T -e NEW="$NEW" postgres sh -c \
     'psql -U "$POSTGRES_USER" -d "$NEW" -tAc "select count(*) from audit_auditevent"' \
   && echo STEP-OK
   ```
   **You should see:** `NEW=restored_<time>` (write it down), the number of audit events in the dump, then `STEP-OK`.
   Any error: stop. `createdb` refuses a name that exists, so nothing existing is touched; the new database is only a
   copy, and the live one has not changed.

5. **Swap**: the live database is renamed (kept), the checked copy takes its name:
   ```sh
   cd /opt/control-plane
   OLD="before_restore_$(date -u +%Y%m%d%H%M%S)" && echo "OLD=$OLD" \
   && docker compose -f deploy/compose.prod.yml exec -T -e OLD="$OLD" -e NEW="$NEW" postgres sh -c \
     'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "ALTER DATABASE \"$POSTGRES_DB\" RENAME TO \"$OLD\"" -c "ALTER DATABASE \"$NEW\" RENAME TO \"$POSTGRES_DB\""' \
   && echo STEP-OK
   ```
   **You should see:** `OLD=before_restore_<time>` (write it down), two `ALTER DATABASE` lines and `STEP-OK`.
   To undo this step: rename back the same way (the restored one to `$NEW`, `$OLD` to the original name).

6. **Migrations, then the keys**:
   ```sh
   cd /opt/control-plane
   docker compose -f deploy/compose.prod.yml run --rm migrate \
   && docker compose -f deploy/compose.prod.yml run --rm --no-deps backend python manage.py verify_audit_chain \
   && echo STEP-OK
   ```
   **You should see:** migrate's `OK` lines (or `No migrations to apply.`), `audit chain OK: <n> events checked`, and
   `STEP-OK`. If the chain check fails on every event, the keys in `deploy/.env` are not the ones of this dump: stop,
   find the right keys, and do not start the panel.

7. **Find what happened after the dump** (deactivated staff, removed roles, revoked access), before step 8 adds its own
   events. Those changes are not in the restored data; they are in the renamed old database:
   ```sh
   cd /opt/control-plane
   docker compose -f deploy/compose.prod.yml exec -T -e OLD="$OLD" postgres sh -c '
     N=$(psql -tA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select coalesce(max(seq), 0) from audit_auditevent")
     psql -U "$POSTGRES_USER" -d "$OLD" -c "select seq, created_at, actor_label, action, outcome, target_type, target_id
       from audit_auditevent where seq > $N order by seq"'
   ```
   **You should see:** the list of events recorded after the dump (it can be empty). Write down every `users.*`,
   `roles.*`, `auth.*` and `servers.*` action: each one must be done again in the panel. Once phase 3 PR 3d ships
   (suspension events from PR 3i), also every `client.suspended`, `client.unsuspended` and `features.*` action.
   **A lost suspension is redone first** (an explicit suspend in the panel, after step 9 reopens it for you), and
   **a lost un-suspension is redone with an explicit un-suspend**, each **before that client's features hold is
   released**: a hold release is refused while the server and the client disagree about the suspension
   (docs/design/phase-3.md §3.5, §4.1).

8. **End every session** restored from the dump. A browser cookie that was signed out or revoked after the dump was
   taken would otherwise be valid again:
   ```sh
   cd /opt/control-plane
   docker compose -f deploy/compose.prod.yml run --rm --no-deps backend python manage.py shell -c \
     "from accounts import services; from accounts.models import StaffUser; print('sessions ended:', sum(services.revoke_all(u, 'restore') for u in StaffUser.objects.order_by('pk')))" \
   && echo STEP-OK
   ```
   **You should see:** `sessions ended: <n>` and `STEP-OK`. Each one is recorded in the audit log.

8a. **Hold every client's features file (mandatory once the panel signs features files, phase 3 PR 3d).** A restored
   panel must not renew or change any client's file until it has read that server's current version
   (docs/design/phase-3.md §3.5). PR 3d adds the command and the exact block here (signing starts in 3d, so this
   step exists from then; releasing a hold comes with PR 3h, and until then a held client simply stays held). It is
   run before step 9 starts the workers:
   `docker compose -f deploy/compose.prod.yml run --rm --no-deps backend python manage.py features_hold --all`.
   Before PR 3d the command does not exist and this step is skipped. Each hold is recorded in the audit log, and
   each is released per client by an Owner (design §3.5).

9. **Reopen for you only, redo those changes, then for everyone.** Put your own address in `PANEL_ALLOWED_IPS`
   (RUNBOOK step 20), then:
   ```sh
   cd /opt/control-plane
   deploy/scripts/check-env.sh && docker compose -f deploy/compose.prod.yml up -d && echo STEP-OK
   ```
   **You should see:** `OK`, the services starting, `STEP-OK`. Sign in, redo each change from step 7 (deactivations and
   role removals first), check the audit page. Then restore `PANEL_ALLOWED_IPS` to what it was and run
   `docker compose -f deploy/compose.prod.yml up -d edge`. Run RUNBOOK step 14 (verify) and step 15 (new anchor).

10. **Later** (after at least two weeks without problems, with the owner's approval), remove the kept copies:
    `docker compose -f deploy/compose.prod.yml exec -T -e OLD="$OLD" postgres sh -c 'dropdb -U "$POSTGRES_USER" "$OLD"'`
    and `rm -r "$R"`.

## Drill (Phase 1 acceptance: "one control-plane restore drill")

Restore the latest dump into a throwaway container with no network, never into the live database:

```sh
F=$(ls /var/backups/control-plane/control-plane-*.dump | tail -1)
docker run -d --name restore-drill --network none -e POSTGRES_PASSWORD=drill-only -e POSTGRES_DB=drill \
  postgres:17-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73
sleep 10
docker exec -i restore-drill pg_restore -U postgres -d drill --no-owner --no-acl --exit-on-error < "$F"; echo "exit $?"
docker exec restore-drill psql -U postgres -d drill -tAc 'select count(*) from audit_auditevent'
docker rm -f restore-drill
```

**You should see:** `exit 0`, then the number of audit events at the time of the dump.
