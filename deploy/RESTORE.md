# Restoring the control plane's database

A procedure, never automated. **A restore replaces every row of the panel's database** (staff, roles, audit chain,
clients, servers, releases). Do it only with the owner's explicit, written approval (a message you keep), and write
down when and why in the deploy log.

## What a backup holds, and what it does not

- `deploy/scripts/backup.sh` writes `control-plane-<UTC time>.dump`: a compressed `pg_dump` (custom format) of the
  database, mode 0600, in `/var/backups/control-plane`. Each one was read back with `pg_restore --list` before it was
  kept.
- **The key ring is NOT in the backup.** `DATA_KEK`, `DATA_KEK_ID` and `DATA_KEK_RETIRED` live only in `deploy/.env`
  and in your offline copy (RUNBOOK step 10). The database stores TOTP secrets encrypted with that key, and every
  password-reset, enrolment and recovery digest and the audit chain's hashes are keyed with it.
  **A database backup without the matching keys cannot decrypt any TOTP secret**: nobody can sign in with their
  authenticator, and `verify_audit_chain` reports every event as broken. Keep the keys offline, never next to the dumps,
  and restore with the `deploy/.env` that was in use when the dump was taken (or a later one whose `DATA_KEK_RETIRED`
  still holds the old key).
- A copy of the dumps on the same server is not an off-site backup. Copy them off the server regularly (Phase 3 adds
  this; until then, by hand: `scp root@<server>:/var/backups/control-plane/<file> .` from your own computer).

## Before you start

1. Owner approval in writing. Note the dump you will restore and why.
2. Make sure `deploy/.env` holds the keys that were in use when that dump was taken (compare `DATA_KEK_ID`).
3. Take a fresh backup of the current state first, even if it is broken, so the restore can be undone:
   ```sh
   cd /opt/control-plane && deploy/scripts/backup.sh; echo "exit $?"
   ```
   You should see: `backup: OK ...` and `exit 0`. If postgres is down, note that and continue.

## Restore

Run as root in your tmux session, from `/opt/control-plane`. Replace `<file>` with the dump's full path.

1. Check the file reads:
   ```sh
   F=/var/backups/control-plane/<file>
   docker compose -f deploy/compose.prod.yml exec -T postgres pg_restore --list < "$F" | grep -c 'TABLE DATA'
   ```
   You should see: a number above 15. Stop if you see an error.
2. Stop everything that writes, keep postgres running:
   ```sh
   docker compose -f deploy/compose.prod.yml stop edge backend worker beat
   ```
   You should see: four lines ending in `Stopped`.
3. Drop and recreate the database (this is the point of no return):
   ```sh
   docker compose -f deploy/compose.prod.yml exec -T postgres sh -c \
     'dropdb -U "$POSTGRES_USER" --if-exists "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
   ```
   You should see: no output.
4. Restore:
   ```sh
   docker compose -f deploy/compose.prod.yml exec -T postgres sh -c \
     'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < "$F"; echo "exit $?"
   ```
   You should see: `exit 0`.
5. Apply any migration newer than the dump, then check the keys match the data:
   ```sh
   docker compose -f deploy/compose.prod.yml run --rm backend python manage.py migrate --noinput
   docker compose -f deploy/compose.prod.yml run --rm backend python manage.py verify_audit_chain
   ```
   You should see: `audit chain OK: <n> events checked`. If it reports breaks on every event, the keys in `deploy/.env`
   are not the ones of this dump: stop here and find the right keys before starting the panel.
6. Start everything:
   ```sh
   docker compose -f deploy/compose.prod.yml up -d
   docker compose -f deploy/compose.prod.yml ps
   ```
   You should see: every service `Up`, and `(healthy)` on all but beat within two minutes.
7. Sign in and check the audit page. Compare `audit_anchor` with the last line you stored off the server:
   events after the dump's time are gone (that is expected after a restore), and nothing before it changed.

## Drill (Phase 1 acceptance: "one control-plane restore drill")

Restore the latest dump into a throwaway container, never into the live database:

```sh
F=$(ls /var/backups/control-plane/control-plane-*.dump | tail -1)
docker run -d --name restore-drill --network none -e POSTGRES_PASSWORD=drill-only -e POSTGRES_DB=drill \
  postgres:17-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73
sleep 10
docker exec -i restore-drill pg_restore -U postgres -d drill --no-owner --exit-on-error < "$F"; echo "exit $?"
docker exec restore-drill psql -U postgres -d drill -tAc 'select count(*) from audit_auditevent'
docker rm -f restore-drill
```

You should see: `exit 0`, then the number of audit events at the time of the dump.
