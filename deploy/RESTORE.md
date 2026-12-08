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
- A copy of the dumps on the same server is not an off-site backup. The off-site copy (RUNBOOK step 16, "Off-site
  copy", optional until the storage target is chosen) holds the same dumps, encrypted by restic, and nothing else:
  never `deploy/.env`. A restore from it needs three things kept apart: the bucket and its key, the restic password
  (its own note), and the offline `deploy/.env` (its own note, RUNBOOK step 10).
- **The image registry is NOT backed up and is NOT restored** (decision 34; docs/design/registry.md §2). `zot-data`
  holds copies of images GHCR already holds; `zot-auth` holds htpasswd and Zot's generated configuration. After a
  restore or a rebuild: start the stack (the ssh-worker writes Zot's configuration again from the restored database
  when it starts, and the `mirror` account's htpasswd line from `REGISTRY_MIRROR_HTPASSWD_HASH` in its env), then
  **re-mirror** the tags the clients need (their pins and what their servers run), in the worker container:
  `docker compose -f deploy/compose.prod.yml exec worker python manage.py mirror_needed` (`--list` first shows the
  tags; one line per release, exit 1 if any was not mirrored: read its code in deploy/RUNBOOK.md, "The GHCR mirror").
  No pull password survives a restore, and none is needed: each deploy makes its own.
  **Risk:** an image GHCR has deleted cannot be re-mirrored; keep the platform's GHCR retention longer than any pin.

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

8a. **Hold every client's features file (mandatory once the panel signs features files, decision 36).** A restored
   panel must not renew or change any client's file until it has read that server's current version
   (docs/design/phase-3.md §3.5): changes made after the dump are lost, and a renewal could re-sign an old set with a
   higher version that the server would accept. Run it before step 9 starts the workers:
   ```sh
   cd /opt/control-plane
   docker compose -f deploy/compose.prod.yml run --rm --no-deps backend python manage.py features_hold --all \
   && docker compose -f deploy/compose.prod.yml run --rm --no-deps backend python manage.py features_hold --list \
   && echo STEP-OK
   ```
   **You should see:** `<n> client(s) newly on hold. ...`, one line per held client, and `STEP-OK`. Each hold is
   recorded in the audit log once the worker runs. A held client gets no renewal and no package change; only an
   explicit suspend or un-suspend is signed for it. **Releasing a hold comes with PR 3h** (it needs the server's
   features version, read through the health answer); until then a held client simply stays held.

8b. **The signer after a restore.** The features signing key is in the restored database, encrypted with `SIGN_KEK`;
   `SIGN_KEK` is only in `deploy/.env` and your offline copies. With the `deploy/.env` that was in use when the dump was
   taken (or your offline `SIGN_KEK` put back into a new one), the `signer` signs again with no other step: nothing is
   generated, and the client servers keep trusting the same key. Check it, after step 9 starts the stack:
   ```sh
   docker compose -f deploy/compose.prod.yml run --rm signer python manage.py features_key show
   ```
   **You should see:** the same `active sha256:...` fingerprint you wrote down at RUNBOOK step 14b. If the signer refuses
   requests with `key_does_not_decrypt` (an alert), the `SIGN_KEK` is not the one of this dump: find the offline copy.
   **Never** run `features_key generate` to "fix" it: a new key is trusted by no server.

9. **Reopen for you only, redo those changes, then for everyone.** Put your own address in `PANEL_ALLOWED_IPS`
   (RUNBOOK step 20), then:
   ```sh
   cd /opt/control-plane
   deploy/scripts/check-env.sh && docker compose -f deploy/compose.prod.yml up -d && echo STEP-OK
   ```
   **You should see:** `OK`, the services starting, `STEP-OK`. Sign in, redo each change from step 7 (deactivations and
   role removals first), check the audit page. Then restore `PANEL_ALLOWED_IPS` to what it was and run
   `docker compose -f deploy/compose.prod.yml up -d edge`. Run RUNBOOK step 14 (verify) and step 15 (new anchor).

   **If the registry's images were lost too** (a new server, or the `zot-data` volume is gone), mirror again what the
   clients need, before any deploy:
   ```sh
   cd /opt/control-plane
   docker compose -f deploy/compose.prod.yml exec worker python manage.py mirror_needed --list
   docker compose -f deploy/compose.prod.yml exec worker python manage.py mirror_needed && echo STEP-OK
   ```
   **You should see:** the tags the clients are pinned to or their servers run, then one `<tag>: mirrored (...)` line
   per tag and `STEP-OK`. A `NOT mirrored (<code>)` line: RUNBOOK "The GHCR mirror" says what each code means; run the
   command again once it is fixed (tags already in the registry are left as they are).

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

## Restore from off-site

**The drill** (once after setting it up, then monthly, and after every change of the storage target or its key):
`deploy/scripts/offsite-drill.sh` does the steps below by itself. It is safe on the live server: it only reads the
restic repository (`--no-lock`), and it writes only into a throwaway database that it names itself
(`offsite_drill_<UTC time>`), refuses to reuse (an existing name, the live database's name or a reserved one is
refused before anything runs), and drops at the end, also when a step fails. Its exit codes are in its header.

```sh
cd /opt/control-plane
deploy/scripts/offsite-drill.sh; echo "exit $?"
```

**You should see:** `== 1/5` to `== 5/5`, the dump's name, `audit events: <n>`, `audit chain OK: <n> events checked`,
then `offsite-drill: OK control-plane-<time>.dump restored into offsite_drill_<time> and dropped; <n> audit event(s);
chain verified` and `exit 0`. `exit 6` (the chain) means the keys in `deploy/.env` are not those of the dump: find the
right `deploy/.env` copy now, not on the day you need it.

**The same by hand**, step by step (as root, after `cd /opt/control-plane`; a shared server adds
`-f deploy/compose.proxy.yml` as above). Step 1 reads the root-only settings file in a subshell (`.`), so nothing
stays in your shell. Only the script reads it as text without sourcing it. Prefer `offsite-drill.sh`; use these
steps only if the script cannot run. Run them in ONE shell session, in order:

1. **Restore the latest snapshot into a new temporary folder** (only reads the repository):
   ```sh
   W=$(mktemp -d /root/offsite-restore.XXXXXXXX) && echo "W=$W" \
   && ( set -a; . /etc/restic/panel.env; set +a; restic --no-lock restore latest --host control-plane --tag control-plane --target "$W" ) \
   && F=$(find "$W" -type f -name 'control-plane-*.dump' | sort | tail -1) && echo "F=$F" && echo STEP-OK
   ```
   **You should see:** `W=...`, restic's `Summary: Restored ...`, `F=.../control-plane-<time>.dump` and `STEP-OK`.

2. **List the dump**:
   ```sh
   docker compose -f deploy/compose.prod.yml exec -T postgres pg_restore --list < "$F" | grep -c 'TABLE DATA' && echo STEP-OK
   ```
   **You should see:** a number above 15 and `STEP-OK`.

3. **Load it into a throwaway database**, never the live one (`createdb` refuses a name that exists):
   ```sh
   T="offsite_drill_$(date -u +%Y%m%d%H%M%S)" && echo "T=$T" \
   && docker compose -f deploy/compose.prod.yml exec -T -e T="$T" postgres sh -c \
     '[ "$T" != "$POSTGRES_DB" ] && createdb -U "$POSTGRES_USER" "$T"' \
   && CREATED="$T" && echo "CREATED=$CREATED" \
   && docker compose -f deploy/compose.prod.yml exec -T -e T="$T" postgres sh -c \
     'pg_restore -U "$POSTGRES_USER" -d "$T" --no-owner --no-acl --exit-on-error' < "$F" \
   && echo STEP-OK
   ```
   **You should see:** `T=offsite_drill_<time>`, `CREATED=offsite_drill_<time>` and `STEP-OK`. If `CREATED=` is
   not printed, this step did not create the database: step 5 then drops nothing.

4. **Check the audit chain of the throwaway database** with the keys of `deploy/.env` (reads only):
   ```sh
   docker compose -f deploy/compose.prod.yml run --rm --no-deps -T -e POSTGRES_DB="$T" migrate \
     python manage.py verify_audit_chain && echo STEP-OK
   ```
   **You should see:** `audit chain OK: <n> events checked, last seq <n>` and `STEP-OK`.

5. **Drop the throwaway database (only if step 3 created it) and the temporary folder**, whatever happened above:
   ```sh
   [ -n "${CREATED:-}" ] && [ "$CREATED" = "$T" ] \
   && docker compose -f deploy/compose.prod.yml exec -T -e T="$CREATED" postgres sh -c '[ "$T" != "$POSTGRES_DB" ] && dropdb -U "$POSTGRES_USER" "$T"' \
   ; rm -rf "$W" && echo CLEANED
   ```
   **You should see:** `CLEANED`.

**A real restore from off-site** (the server is lost, or every local dump is bad), only with the owner's written
approval: install a server with RUNBOOK steps 1 to 11, with the offline `deploy/.env` copied back as step 10 describes in
reverse. Then restic and `/etc/restic/panel.env` as in RUNBOOK step 16, "Off-site copy", steps 1 and 2, with the same
bucket and key, and with `/etc/restic/panel.password` copied back from its own note (mode 600) instead of the
`openssl` line, which would make a new password that opens nothing. Never `--init`. Do step 1 above to get `$F`, then
"Restore" above from its step 1 with `<file>` = `$F`.
