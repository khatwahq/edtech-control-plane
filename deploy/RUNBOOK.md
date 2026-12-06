# Runbook: installing the control plane on its server

For the owner, on a fresh Ubuntu 22.04 or 24.04 VPS (2 vCPU, 2-4 GB RAM) with a subdomain pointing at it. Every step
is copy-paste. Run the steps in order. Each step ends with **You should see:**. If you see something else, stop and
read "When something fails" at that step (and step 21).

Nothing here is run by Claude Code or by CI: only you run it, on the server, in your tmux root shell.

Words used below:

- **the server**: the VPS. **your computer**: your own laptop.
- **`<domain>`**: the panel's hostname, for example `cp.example.com`. Replace it everywhere you see it.
- **`<commit>`**: the full 40-character commit hash you were told to install (a merged commit on `main`).

---

## 0. Before you start (on your computer)

1. **DNS**: at your DNS provider, create an **A record** for `<domain>`, and one for `hooks.<domain>` (the agents'
   report host, `HOOKS_DOMAIN`), pointing at the server's IPv4 address. Do **not**
   create an AAAA (IPv6) record: the panel listens on IPv4 only, and the allowlist (step 20) sees real addresses only on
   IPv4. Check it:
   ```sh
   dig +short A <domain>
   dig +short AAAA <domain>
   ```
   **You should see:** the server's IPv4 address on the first line, and nothing for the second.
2. **SSH key**: you can log in to the server with your SSH key (not a password).
3. **Have ready**: your SMTP details (host, port, login, password, sender address), the platform repository name as
   `owner/name` (for the release poll), optionally a read-only GitHub token for it, and your password manager.

## 1. Log in, open tmux, become root, update

```sh
ssh <your-user>@<server-ip>
tmux new -s setup          # later, after a disconnect: tmux attach -t setup
sudo -i
apt-get update && apt-get -y upgrade
```

**You should see:** a root prompt (`root@...#`), then the upgrade ends without `E:` lines. If it asks to restart
services, accept the defaults. If it says a reboot is required: `reboot`, log in again, and repeat the first three lines.

## 2. SSH: keys only

Open a **second** terminal on your computer and keep the first one logged in until the end of this step, so a mistake
cannot lock you out.

```sh
cat > /etc/ssh/sshd_config.d/00-keys-only.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
EOF
sshd -t && systemctl reload ssh
sshd -T | grep -E '^(passwordauthentication|kbdinteractiveauthentication|permitrootlogin) '
```

**You should see:** `passwordauthentication no`, `kbdinteractiveauthentication no`, `permitrootlogin without-password`.
Then, in the second terminal, `ssh <your-user>@<server-ip>` must still log you in with your key.

**If it fails:** `sshd -t` prints the error and nothing was reloaded. If the second login fails, run
`rm /etc/ssh/sshd_config.d/00-keys-only.conf && systemctl reload ssh` in the first terminal, then ask for help.

## 3. Swap (needed with less than 4 GB RAM)

Building the images needs more memory than 2 GB. A 2 GB swap file prevents the build from being killed.

```sh
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
swapon --show
```

**You should see:** a line starting with `/swapfile` and `2G`.

## 4. Install Docker (from Docker's official repository)

```sh
for pkg in docker.io docker-doc docker-compose docker-compose-v2 podman-docker containerd runc; do
  apt-get remove -y "$pkg" 2>/dev/null
done
apt-get install -y ca-certificates curl git
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
docker version --format 'engine {{.Server.Version}}'
docker compose version
docker run --rm hello-world | grep -m1 'Hello from Docker'
```

**You should see:** `engine 28.` or higher, `Docker Compose version v2.24` or higher, and `Hello from Docker!`.

## 5. Firewall (ufw)

Allow SSH, HTTP and HTTPS; deny everything else coming in. If your SSH port is not 22, use yours in the first `allow`.

```sh
apt-get install -y ufw
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
ufw status verbose
```

**You should see:** `Status: active`, `Default: deny (incoming), allow (outgoing)`, and three `ALLOW IN` lines for
`22/tcp`, `80/tcp`, `443/tcp`. Your SSH session stays connected.

Good to know: Docker opens the ports it publishes itself, past ufw. That is why the stack publishes only 80 and 443
(the edge), and the database, Redis and the API server publish nothing.

## 6. fail2ban for SSH

Bans an address for one hour after 5 failed SSH logins in 10 minutes. No address is exempt: do not add an `ignoreip`
line (not even yours; you log in with a key, so you never fail).

```sh
apt-get install -y fail2ban python3-systemd
cat > /etc/fail2ban/jail.d/sshd.local <<'EOF'
[sshd]
enabled = true
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
EOF
systemctl enable fail2ban && systemctl restart fail2ban
sleep 3; fail2ban-client status sshd
```

**You should see:** `Status for the jail: sshd` with `Currently failed:` and `Currently banned:` counters.

## 7. Get the code

The repository is private. The server gets its own **read-only deploy key** (it can read this one repository, nothing
else, and cannot push).

```sh
test -f /root/.ssh/control_plane_deploy || ssh-keygen -t ed25519 -N "" -C "control-plane server (read-only)" -f /root/.ssh/control_plane_deploy
cat /root/.ssh/control_plane_deploy.pub
```

On GitHub: the repository → **Settings → Deploy keys → Add deploy key**. Title: the server's name. Key: paste the line
printed above. Leave **Allow write access unchecked**. Save.

```sh
grep -q 'Host github-control-plane' /root/.ssh/config 2>/dev/null || cat >> /root/.ssh/config <<'EOF'
Host github-control-plane
  HostName github.com
  User git
  IdentityFile /root/.ssh/control_plane_deploy
  IdentitiesOnly yes
EOF
chmod 600 /root/.ssh/config
ssh-keyscan -t ed25519 github.com 2>/dev/null > /tmp/gh && ssh-keygen -lf /tmp/gh
```

**You should see:** `256 SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU github.com (ED25519)`. That is GitHub's
published key. **If the fingerprint differs, stop.** If it matches:

```sh
cat /tmp/gh >> /root/.ssh/known_hosts && rm /tmp/gh
test -d /opt/control-plane || git clone github-control-plane:<github-owner>/edtech-control-plane.git /opt/control-plane
cd /opt/control-plane
git fetch origin && git checkout --detach <commit>
git log -1 --format='%H %s'
```

**You should see:** the full `<commit>` hash you were given, then its title.

## 8. Generate the secrets

```sh
cd /opt/control-plane
deploy/scripts/generate-secrets.sh
```

**You should see:** `Created /opt/control-plane/deploy/.env (mode 600).`, then the list of generated names (values are
never printed) and the list you fill in next.

If it says `already exists`: the secrets were made before. That is fine, do **not** delete the file; go to step 9.

## 9. Fill in the domain, email and releases

```sh
nano deploy/.env
```

Fill these lines (after the `=`, no spaces, no quotes, unless the comment above the line says otherwise):

- `PANEL_DOMAIN=` your `<domain>`, without `https://`.
- `HOOKS_DOMAIN=` the agents' report host, for example `hooks.<domain>`: give it an A record to this server as well
  (step 0). The edge gets its certificate itself; nothing listens there but the report path.
- `EMAIL_HOST=`, `EMAIL_HOST_USER=`, `EMAIL_HOST_PASSWORD=`, `DEFAULT_FROM_EMAIL=`; and `EMAIL_PORT=` if it is not 587.
  If the SMTP password contains `$`, `#`, a space or `"`, write it in single quotes: `EMAIL_HOST_PASSWORD='...'`.
- `RELEASES_GITHUB_REPO=` the platform repository as `owner/name`. Optionally `RELEASES_GITHUB_TOKEN=` (read-only).
- `TELEGRAM_BOT_TOKEN=` and `TELEGRAM_CHAT_ID=`: the bot that posts critical alerts and the daily audit anchor, and
  the private group or channel it posts to. Create the bot with @BotFather, add it to the group, and take the group's
  numeric id (it starts with `-100` for a channel or a supergroup). The backend does not start without both. Keep the
  token in your password manager too; never paste it into a chat or a ticket.

Leave the generated lines (`DJANGO_SECRET_KEY`, `DATA_KEK`, `DATA_KEK_ID`, `POSTGRES_PASSWORD`,
`POSTGRES_APP_PASSWORD`) as they are.
Save with `Ctrl+O`, `Enter`, `Ctrl+X`. Then:

```sh
deploy/scripts/check-env.sh
```

**You should see:** `OK: /opt/control-plane/deploy/.env is complete.` Otherwise it names each problem (never a value):
fix it in `nano deploy/.env` and run the check again.

## 10. Keep an offline copy of deploy/.env (do not skip)

The key ring in this file (`DATA_KEK`, `DATA_KEK_ID`, `DATA_KEK_RETIRED`) is **not in the database backups**. Without it,
a backup cannot decrypt any TOTP secret: nobody could sign in after a restore. Store the whole file in your password
manager, now, and again every time you change it. The file is copied, never shown on the screen (a terminal keeps what
it showed). On the server, as root:

```sh
N="control-plane-$(hostname)-$(date -u +%Y%m%dT%H%M%SZ).env" \
&& install -m 600 -o <your-user> /opt/control-plane/deploy/.env "/home/<your-user>/$N" && echo "COPIED $N"
```

**You should see:** `COPIED control-plane-<server>-<time>.env`. Then on **your computer**, in a new empty folder (so
nothing else can be overwritten), with the name that was printed:

```sh
mkdir -m 700 cp-env-copy && cd cp-env-copy && scp <your-user>@<server-ip>:<the printed name> .
```

Attach that file to a new secure note in your password manager (most have "attach file"). Then delete both copies: on
your computer delete the folder and empty the trash; on the server:

```sh
shred -u /home/<your-user>/control-plane-*.env && echo REMOVED
```

**You should see:** `REMOVED`. Never paste this file into chat, email, a ticket or a file on another server.

## 11. Build and start

The first build takes 5 to 15 minutes.

```sh
cd /opt/control-plane
docker compose -f deploy/compose.prod.yml build
docker compose -f deploy/compose.prod.yml run --rm migrate
docker compose -f deploy/compose.prod.yml up -d
sleep 60; docker compose -f deploy/compose.prod.yml ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
```

`migrate` is a one-shot service: it is the only one that connects as the database owner. The services that keep running
connect as a role that can read and write rows but cannot change tables or the audit log's protections.

**You should see:** the build ends with `Built` lines; migrate ends with `OK` lines (or `No migrations to apply.`); then
seven services `Up`, `(healthy)` on all except `beat`, and ports **only** on `edge`:
`0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp`.

The edge gets its certificate from Let's Encrypt within a minute of starting. Check:

```sh
docker compose -f deploy/compose.prod.yml logs edge | grep -E 'certificate obtained successfully|error' | tail -5
```

**You should see:** `certificate obtained successfully` for `<domain>`. If you see `error` lines about the challenge,
the DNS A record (step 0) or the firewall (step 5) is wrong; fix it, then
`docker compose -f deploy/compose.prod.yml restart edge`.

There is no `collectstatic` step: the panel serves no Django static files (no admin site, the API answers JSON only, and
the SPA image carries its own files).

## 12. Production checks

```sh
docker compose -f deploy/compose.prod.yml exec backend python manage.py check --deploy --fail-level WARNING
docker compose -f deploy/compose.prod.yml exec backend python manage.py showmigrations --plan | grep -c '\[ \]'
```

**You should see:** `System check identified no issues (2 silenced).` (the two are the deliberate HSTS first step), then
`0` (no unapplied migration).

## 13. Create the first Owner

```sh
docker compose -f deploy/compose.prod.yml exec backend python manage.py create_owner --email <your-email> --name "<Your Name>"
```

It asks for a password twice (12+ characters; it is not shown while you type).

**You should see:** `Open this single-use link and enter your email and password to enrol TOTP:` and a link starting
with `https://<domain>/enrol#`. Open it on your computer within 30 minutes, sign in, scan the QR code with your
authenticator app and save the recovery codes in your password manager. Then `clear && tmux clear-history`.

If it says an active Owner exists: the Owner was created before; sign in normally.

## 14. Verify

Run on the server (replace nothing: the domain is read from the env file):

```sh
cd /opt/control-plane
D=$(grep '^PANEL_DOMAIN=' deploy/.env | cut -d= -f2)
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' "http://$D/"
curl -sS "https://$D/api/health/"; echo
curl -sSI "https://$D/" | grep -iE '^(strict-transport-security|content-security-policy):' | cut -c1-80
docker build -q --target build -t control-plane-spa-build frontend >/dev/null && \
  docker run --rm control-plane-spa-build node scripts/verify-spa.mjs --url "https://$D/" --edge | cut -c1-70
docker compose -f deploy/compose.prod.yml exec backend python manage.py verify_audit_chain
```

**You should see**, line by line:

- `308 https://<domain>/` (HTTP goes to HTTPS)
- `{"status":"ok"}`
- `strict-transport-security: max-age=300` and `content-security-policy: default-src 'self'; script-src 'self'; ...`
- `SPA check passed (static and live through the edge).`
- `audit chain OK: <n> events checked, last seq <n>`

Then **from your computer** (not the server), check that nothing else answers:

```sh
for p in 5432 6379 8000 8080; do nc -vz -w 5 <server-ip> $p; done
```

**You should see:** four failures (`timed out` or `refused`). If any port says `succeeded`, stop the stack
(`docker compose -f deploy/compose.prod.yml down`, no `-v`) and ask for help.

## 15. Store the audit anchor off the server

The audit chain's head, written down somewhere the server cannot reach, lets you prove later that nobody rewrote the
history up to that point (SECURITY_AND_PERMISSIONS.md §7). Do it now, then **weekly** and after every important change.

```sh
docker compose -f deploy/compose.prod.yml exec backend python manage.py audit_anchor
```

**You should see:** one line, `seq=<n> at=<UTC time> head=<64 hex characters>`. Copy that line into your password
manager (a note called "control plane audit anchors"; add each new line, never replace old ones). It is not a secret,
but it must not live only on this server.

## 16. Daily backup

Run it once by hand:

```sh
/opt/control-plane/deploy/scripts/backup.sh; echo "exit $?"
ls -l /var/backups/control-plane/
```

**You should see:** `backup: OK /var/backups/control-plane/control-plane-<time>.dump (..., verified; ...)`, `exit 0`, and
the file listed with `-rw-------`.

Then schedule it every night at 02:30 server time:

```sh
cat > /etc/cron.d/control-plane-backup <<'EOF'
# Daily database backup of the control plane (deploy/scripts/backup.sh). Exit codes are in the script's header.
30 2 * * * root /opt/control-plane/deploy/scripts/backup.sh >> /var/log/control-plane-backup.log 2>&1
EOF
chmod 644 /etc/cron.d/control-plane-backup
cat /etc/cron.d/control-plane-backup | tail -1
```

**You should see:** the `30 2 * * * root ...` line. The next morning, `tail -1 /var/log/control-plane-backup.log`
must show `backup: OK`. Backups older than 14 days are deleted after each successful backup (set
`BACKUP_RETENTION_DAYS=<n>` before the command in the cron line to change it).

These backups are on the same server. Copy the newest one off the server at least weekly. On the server, as root:

```sh
F=$(ls /var/backups/control-plane/control-plane-*.dump | tail -1)
install -m 600 -o <your-user> "$F" /home/<your-user>/ && basename "$F"
```

Then on your computer: `scp <your-user>@<server-ip>:<the name printed> .`, and back on the server
`rm /home/<your-user>/control-plane-*.dump`. Keep the copies encrypted (an encrypted disk or your password manager's
file storage), and never in the same place as your offline copy of `deploy/.env`.

Restoring is `deploy/RESTORE.md`, and only with the owner's written approval. Do its "Drill" once now: **You should
see** `exit 0` and the number of audit events.

## 17. After one week of working HTTPS: raise HSTS

HSTS tells browsers to use HTTPS only for this domain. It starts at 300 seconds (5 minutes) so a TLS mistake in the first
days cannot lock browsers out for long. After a week without certificate problems:

```sh
cd /opt/control-plane
sed -i 's/^DJANGO_HSTS_SECONDS=.*/DJANGO_HSTS_SECONDS=31536000/' deploy/.env
docker compose -f deploy/compose.prod.yml up -d
D=$(grep '^PANEL_DOMAIN=' deploy/.env | cut -d= -f2)
for u in / /api/health/; do curl -sSI "https://$D$u" | grep -i '^strict-transport-security'; done
```

**You should see:** `strict-transport-security: max-age=31536000` twice. Update your offline copy (step 10).
`includeSubDomains` and `preload` are never turned on (SECURITY_AND_PERMISSIONS.md §2, "Edge").

## 18. Updating to a new commit

You are given a new `<commit>` (merged, CI green). One command: each part runs only if the one before succeeded, so a
failed backup stops everything before the code or the database changes.

```sh
cd /opt/control-plane && deploy/scripts/backup.sh \
&& git fetch origin && git checkout --detach <commit> && git log -1 --format='%H %s' \
&& deploy/scripts/check-env.sh \
&& docker compose -f deploy/compose.prod.yml build \
&& docker compose -f deploy/compose.prod.yml run --rm migrate \
&& docker compose -f deploy/compose.prod.yml up -d \
&& echo "UPDATE DONE" || echo "UPDATE STOPPED: read the last lines above"
sleep 60; docker compose -f deploy/compose.prod.yml ps --format 'table {{.Service}}\t{{.Status}}'
```

**You should see:** `backup: OK ...`, the new hash, `OK` from check-env, the build, migrations, then `UPDATE DONE`, and
all services `Up` and healthy as in step 11. Run step 14 again.

If you see `UPDATE STOPPED`: the line above it says where. Nothing after that point ran. If it stopped at the backup,
the code and the database are unchanged (fix the backup, step 21). If it stopped later, the backup exists: ask for
help before trying again.

If check-env reports a new empty variable, the commit added one to `deploy/env.example`: copy that line from
`deploy/env.example` into `deploy/.env` and fill it.

If it stopped at **check-env** (`FIX: ...` lines), the new code is already checked out, including the new
`deploy/scripts/backup.sh`, which refuses a `PANEL_MODE` line it could misread (exit 2). Fix each named line
(`nano deploy/.env`) and run `deploy/scripts/check-env.sh` until it says `OK` **before the next nightly backup runs**
(step 16's cron), then run the update block again. After the first update past PR #24, run `deploy/scripts/check-env.sh`
once even if the update finished: a hand-edited line it used to accept may now be reported.

**To go back** to the previous commit: `git checkout --detach <previous commit>`, then the build and `up -d` lines. Do not
run `migrate` backwards without asking: a migration that changed data may need the backup (RESTORE.md).

## 19. Reading logs

```sh
cd /opt/control-plane
docker compose -f deploy/compose.prod.yml ps                       # what runs, what is healthy
docker compose -f deploy/compose.prod.yml logs --tail 100 backend  # last 100 lines of one service
docker compose -f deploy/compose.prod.yml logs -f --tail 20 worker # follow live (Ctrl+C to stop)
docker compose -f deploy/compose.prod.yml logs --since 1h          # every service, the last hour
```

Services: `edge` (TLS, certificates), `backend` (the API), `worker` (emails, release poll), `beat` (the schedule),
`postgres`, `redis`, `spa` (the web page). Each container keeps at most 5 files of 10 MB of logs; older lines are
dropped. The audit log in the panel is the record of who did what; container logs are for troubleshooting only.

## 20. Turning on the IP allowlist (optional)

Only addresses on the list reach the panel; everyone else gets `403 Forbidden`. Find your public address (on your
computer: `curl -4 https://ifconfig.me`). Make sure you can still reach the server by SSH from anywhere you need (SSH
is not affected), then:

```sh
cd /opt/control-plane
nano deploy/.env      # PANEL_ALLOWED_IPS="203.0.113.7 198.51.100.0/24"  (your addresses, space-separated, in quotes)
deploy/scripts/check-env.sh
docker compose -f deploy/compose.prod.yml up -d edge
```

**You should see:** `OK`, then `edge` recreated. From an allowed address the panel opens; from your phone on mobile
data (not allowed) it shows `Forbidden`. To turn it off: `PANEL_ALLOWED_IPS=` (empty) and the same `up -d edge`.
If your home address changes, you are locked out of the panel (not of SSH): log in by SSH and update the list.

## 21. When something fails

| Where | What you see | What to do |
| --- | --- | --- |
| step 4 | `docker: command not found` or an old version | repeat step 4 from the top; check `cat /etc/apt/sources.list.d/docker.list` names your Ubuntu codename |
| step 7 | `Permission denied (publickey)` on clone | the deploy key is not added on GitHub, or was pasted wrong; redo the GitHub part |
| step 8 | `already exists` | not an error: secrets exist. Never delete `deploy/.env` (see "Starting over") |
| step 9 | `FIX: ...` lines | fix each named variable in `nano deploy/.env`, run the check again |
| step 11 | build `Killed` or exit 137 | not enough memory: do step 3, then build again |
| step 11 | a service `Restarting` or `unhealthy` | `docker compose -f deploy/compose.prod.yml logs --tail 50 <service>`; an `ImproperlyConfigured` line names the bad variable |
| step 11 | no certificate, `challenge` errors in edge logs | DNS A record not pointing here yet (wait, `dig +short A <domain>`), or ports 80/443 blocked at the provider's firewall too |
| step 13 | `already exists` / refused | an Owner exists; sign in. Lost access: `recover_owner` (docs/SECURITY_AND_PERMISSIONS.md, "Last-Owner recovery") |
| step 13 | no email arrives later (invitations, resets) | check `EMAIL_*` in `deploy/.env`, then `docker compose -f deploy/compose.prod.yml up -d`; look for `SMTP` in the backend and worker logs |
| step 14 | not `308` / not `{"status":"ok"}` | `docker compose -f deploy/compose.prod.yml ps`, then the logs of `edge` and `backend` |
| step 14 | `SPA check failed` | send the printed lines to the developer; do not change the headers by hand |
| step 14 | `verify_audit_chain` reports a break | do not change anything; take a backup; compare with your stored anchors (step 15); tell the developer (docs/SECURITY_AND_PERMISSIONS.md §7) |
| step 16 | `exit 2` | a setting or another backup running: read the `backup:` line |
| step 16 | `exit 3` | postgres is not running: `docker compose -f deploy/compose.prod.yml ps postgres`, then its logs |
| step 16 | `exit 4` | the dump could not be read back; older backups are kept. Run it again; if it repeats, tell the developer |
| step 16 | `exit 5` | the backup is fine, but old ones could not be deleted: check `df -h` and the folder's permissions |
| any | disk full (`no space left`) | `df -h`; `docker system df`; `docker builder prune -f` frees build cache safely |

## 22. Starting over (destroys everything)

Only for a broken first install with nothing in it worth keeping, and only with the owner's written approval. This
deletes the database, the certificates and the secrets:

```sh
cd /opt/control-plane
docker compose -f deploy/compose.prod.yml down -v
rm deploy/.env
```

Then continue at step 8. Never do this on a panel that is in use: restore a backup instead (RESTORE.md).
