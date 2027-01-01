# Runbook: installing the control plane on its server

For the owner, on a fresh Ubuntu 22.04 or 24.04 VPS (2 vCPU, 2-4 GB RAM) with a subdomain pointing at it. Every step
is copy-paste. Run the steps in order. Each step ends with **You should see:**. If you see something else, stop and
read "When something fails" at that step (and step 21).

Nothing here is run by Claude Code or by CI: only you run it, on the server, in your tmux root shell.

Words used below:

- **the server**: the VPS. **your computer**: your own laptop.
- **`<domain>`**: the panel's hostname, for example `cp.example.com`. Replace it everywhere you see it.
- **`<commit>`**: the full 40-character commit hash you were told to install (a merged commit on `main`).

**On a shared server (proxy mode, [RUNBOOK-shared-server.md](RUNBOOK-shared-server.md)):** every
`docker compose -f deploy/compose.prod.yml …` below needs the second file too:
`docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml …`. The proxy file also renames the compose
project, so the one-file form addresses a **different, empty project**: `exec` finds no running service, `run` can
start an empty database, and `up -d` starts a second stack whose edge tries to take ports 80 and 443 from the host's
nginx. This matters most for the steps run after the install: 14b (the features signing key) and 18b (the GHCR
mirror). For an update, use step 16 of the shared-server runbook, not step 18 here.

---

## 0. Before you start (on your computer)

1. **DNS**: at your DNS provider, create an **A record** for `<domain>`, one for `hooks.<domain>` (the agents'
   report host, `HOOKS_DOMAIN`) and one for `registry.<domain>` (the image registry, `REGISTRY_DOMAIN`), all pointing
   at the server's IPv4 address. Do **not**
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

The registry's `mirror` password is stored with its bcrypt hash, which `htpasswd` makes (Ubuntu's `apache2-utils`):

```sh
apt-get install -y apache2-utils
cd /opt/control-plane
deploy/scripts/generate-secrets.sh
```

**You should see:** `Created /opt/control-plane/deploy/.env (mode 600).`, then the list of generated names (values are
never printed) and the list you fill in next. `no bcrypt tool` means the first line did not run: run it, then the
script again.

If it says `already exists`: the secrets were made before. That is fine, do **not** delete the file; go to step 9.

## 9. Fill in the domain, email and releases

```sh
nano deploy/.env
```

Fill these lines (after the `=`, no spaces, no quotes, unless the comment above the line says otherwise):

- `PANEL_DOMAIN=` your `<domain>`, without `https://`.
- `HOOKS_DOMAIN=` the agents' report host, for example `hooks.<domain>`: give it an A record to this server as well
  (step 0). The edge gets its certificate itself; nothing listens there but the report path.
- `REGISTRY_DOMAIN=` the image registry's host, for example `registry.<domain>`, with its own A record (step 0). The
  edge gets its certificate and serves only the registry API there, with no IP allowlist (client servers pull from it).
- `EMAIL_HOST=`, `EMAIL_HOST_USER=`, `EMAIL_HOST_PASSWORD=`, `DEFAULT_FROM_EMAIL=`; and `EMAIL_PORT=` if it is not 587.
  If the SMTP password contains `$`, `#`, a space or `"`, write it in single quotes: `EMAIL_HOST_PASSWORD='...'`.
- `RELEASES_GITHUB_REPO=` the platform repository as `owner/name`. Optionally `RELEASES_GITHUB_TOKEN=` (read-only).
- `TELEGRAM_BOT_TOKEN=` and `TELEGRAM_CHAT_ID=`: the bot that posts critical alerts and the daily audit anchor, and
  the private group or channel it posts to. Create the bot with @BotFather, add it to the group, and take the group's
  numeric id (it starts with `-100` for a channel or a supergroup). The backend does not start without both. Keep the
  token in your password manager too; never paste it into a chat or a ticket.

- `GHCR_USERNAME=` and `GHCR_TOKEN=`, only if the platform's images on GHCR are private: see "The GHCR mirror" below
  (step 18b). Leave both empty for public images.
- `RELEASE_SIGNERS=` (optional, public, not a secret): the platform's release key as the one `allowed_signers` line a
  server pins, in single quotes: `RELEASE_SIGNERS='edtech-release namespaces="edtech-release-v1" ssh-ed25519 AAAA...'`
  (the developer gives it: `scripts/release_sign.py allowed-signers` in the platform repository). With it the mirror
  verifies each `release.json.sig` before storing it, and accepts a release that the platform re-published with one
  client added or rebuilt. Empty: signatures are stored unverified and a re-published `release.json` is refused.
- `FEATURES_HOLD_MINUTES=` and `FEATURES_SUSPEND_HOLD_MINUTES=` (optional; leave empty for the defaults). How long the
  signer holds a risky features file before signing it, every Owner told (design/signer.md §5): a removal or a key
  rotation `FEATURES_HOLD_MINUTES` (empty = 60; 60 to 1440), a **suspend** `FEATURES_SUSPEND_HOLD_MINUTES` (empty = 15;
  15 to 1440). During a suspend's hold any Owner may cancel it and a second Owner (never the one who asked) may approve
  it now. An un-suspend is never held. `web` and the `signer` both read them (one shows the end, the other keeps it).

Leave the generated lines (`DJANGO_SECRET_KEY`, `DATA_KEK`, `DATA_KEK_ID`, `SSH_KEK`, `SIGN_KEK`, `POSTGRES_PASSWORD`,
`POSTGRES_APP_PASSWORD`, `REGISTRY_MIRROR_PASSWORD`, `REGISTRY_MIRROR_HTPASSWD_HASH`) as they are. `SSH_KEK` encrypts
the panel's per-server SSH keys; only the `ssh-worker` container gets it. `SIGN_KEK` encrypts the panel's features
signing key (decision 36); only the `signer` container gets it, and every other service refuses to start with it. The mirror password goes to the `worker`
only, and its hash (in single quotes: it contains `$`) to the `ssh-worker` only.
Save with `Ctrl+O`, `Enter`, `Ctrl+X`. Then:

```sh
deploy/scripts/check-env.sh
```

**You should see:** `OK: /opt/control-plane/deploy/.env is complete.` Otherwise it names each problem (never a value):
fix it in `nano deploy/.env` and run the check again.

## 10. Keep an offline copy of deploy/.env (do not skip)

The key ring in this file (`DATA_KEK`, `DATA_KEK_ID`, `DATA_KEK_RETIRED`), `SSH_KEK` and `SIGN_KEK` are **not in the
database backups**. Without `SIGN_KEK` the panel cannot sign a features file with its key after a restore: every client
server would need a new key as root, then a re-sign of every client (design/signer.md §3, S3). **Keep `SIGN_KEK` in two
offline places** (two password managers, or one and a sealed paper copy), like the other keys, **before the first
signing**. Without the ring, a backup cannot decrypt any TOTP secret: nobody could sign in after a restore. Without
`SSH_KEK`, the panel's per-server SSH keys cannot be decrypted: every server's key would have to be replaced as root
(docs/BREAK_GLASS.md §5). Store the whole file in your password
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
nine services `Up` (with `ssh-worker` and `zot`), `(healthy)` on all except `beat`, and ports **only** on `edge`:
`0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp`. `docker compose up` also pulls the Zot image (`ghcr.io/project-zot/zot`,
pinned by digest) the first time.

**The image registry, first start** (decision 34). `zot` waits until the `ssh-worker` is healthy: the ssh-worker writes
Zot's configuration (`config.json`, generated from `deploy/zot/config.json` and the clients) and an empty `htpasswd`
into the `zot-auth` volume when it starts. Zot's images go in the `zot-data` volume. Neither volume is backed up
(deploy/RESTORE.md): the images are copies of GHCR's and are mirrored again; the ssh-worker rewrites `zot-auth` from
the database. Until the mirror PR there is no image and no `mirror` password, so nothing can pull yet. Check:

```sh
docker compose -f deploy/compose.prod.yml logs ssh-worker | grep 'registry:' | tail -2
curl -sS -o /dev/null -w '%{http_code}\n' https://<REGISTRY_DOMAIN>/v2/
curl -sS -o /dev/null -w '%{http_code}\n' https://<REGISTRY_DOMAIN>/
```

**You should see:** `registry: access rules written for N client(s)`, then `401` (Zot asks for a password), then `404`
(nothing but `/v2/` is served there).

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
deploy/smoke/check-cookies.sh "https://$D"
```

**You should see**, line by line:

- `308 https://<domain>/` (HTTP goes to HTTPS)
- `{"status":"ok"}`
- `strict-transport-security: max-age=300` and `content-security-policy: default-src 'self'; script-src 'self'; ...`
- `SPA check passed (static and live through the edge).`
- `audit chain OK: <n> events checked, last seq <n>`
- from the cookie check: one `OK   <path> (HTTP ...): Strict-Transport-Security max-age=300` line per path, then
  `OK   /api/auth/csrf/: cookie __Host-cp_csrftoken (Path=/; SameSite=Strict; Secure)` and
  `cookie check: PASSED (1 cookie(s), HSTS on every response)`. It sends three plain GET requests with no credential and
  fails (exit 1, a `FAIL` line each) if any cookie has a `Domain=` attribute, another path than `/`, no `Secure` or no
  `__Host-` prefix, or if a response has no HSTS.

Then send one test message on each channel, Telegram and email (to your own Owner address from step 13):

```sh
docker compose -f deploy/compose.prod.yml exec backend python manage.py send_test_messages --email <your-email>
```

**You should see:** `telegram: sent (<date> <time> UTC)` and `email: sent (<date> <time> UTC)`, the message in the
Telegram group and the email in your inbox (subject `[Control Plane] Test message`). Running it again the same day
says `already sent for label <date>; nothing sent again`: add `--label <a-new-word>` to send another (after changing
the SMTP or Telegram settings, for example). It never prints the bot token, the chat or an SMTP setting, and it is
recorded in the audit log (`notification.test_queued`). A `NOT sent (<code>)` line exits 1: see step 21.

Then **from your computer** (not the server), check that nothing else answers:

```sh
for p in 5432 6379 8000 8080; do nc -vz -w 5 <server-ip> $p; done
```

**You should see:** four failures (`timed out` or `refused`). If any port says `succeeded`, stop the stack
(`docker compose -f deploy/compose.prod.yml down`, no `-v`) and ask for help.

## 14b. The features signing key (once, after the panel is live; decision 36, S3)

> Shared server: add `-f deploy/compose.proxy.yml` after `-f deploy/compose.prod.yml` in every command of this step.

The panel signs every client's features file with its own Ed25519 key, born inside the `signer` container and stored
only encrypted with `SIGN_KEK`. It never exists on anyone's computer, and it is never shown. Generate it **on this
server, after the panel is live** (step 14 passed), and **only after** `SIGN_KEK` is in your two offline places
(step 10). This is a real key: run it on the production panel only, never on a test stack.

```sh
cd /opt/control-plane
docker compose -f deploy/compose.prod.yml run --rm signer python manage.py features_key generate
```

**You should see:** `active features signing key, fingerprint sha256:<64 hex>`, then `public key (FEATURES_PUBLIC_KEY):
<43 characters>`. Write both into your password manager (they are public; the fingerprint is how you recognise the key).
The public key is what each client server trusts (its `FEATURES_PUBLIC_KEY`, or a rotation file once the platform has
P-ROT; design/signer.md §6.4); delivery comes with PR 3h. `an active key exists` means it was done before: run
`... features_key show` instead. `SIGN_KEK is not set here` means the command ran in another container, or
`deploy/.env` has no `SIGN_KEK` (step 18, "Once, for the first update that contains the signer").

The owner's old key (the one on his computer) is never imported. Its **public** key is stored verify-only, so the panel
can read what a migrated server still runs (design/signer.md §5, §6.4): `... features_key add-external -- <its public
key>` (the `--` lets a key that starts with `-` through). Other actions: `features_key show` (states and fingerprints),
`features_key retire <fingerprint>`. A planned rotation (design/signer.md §6.2, §6.5) is `features_key generate --next`,
then `features_key rotate --all`. Each client's rotation is held 1 h, then signed with its paired file. Nothing delivers
them until PR 3h, so do not start a rotation before 3h is live.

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

On the panel's own VPS (standalone, `PANEL_MODE` empty) this is the whole backup of the panel: the database. Nothing
else on the server needs one: the code is in git, the images are rebuilt from it, the certificates are fetched again,
and `deploy/.env` is your offline copy (step 10). `deploy/scripts/update.sh` (step 18) also takes one before every
update. A provider snapshot of the VPS is optional and no substitute: it sits with the same provider, and it holds
`deploy/.env` next to the dumps.

These backups are on the same server. Until the off-site copy below is set up, copy the newest one off the server at
least weekly. On the server, as root:

```sh
F=$(ls /var/backups/control-plane/control-plane-*.dump | tail -1)
install -m 600 -o <your-user> "$F" /home/<your-user>/ && basename "$F"
```

Then on your computer: `scp <your-user>@<server-ip>:<the name printed> .`, and back on the server
`rm /home/<your-user>/control-plane-*.dump`. Keep the copies encrypted (an encrypted disk or your password manager's
file storage), and never in the same place as your offline copy of `deploy/.env`.

Restoring is `deploy/RESTORE.md`, and only with the owner's written approval. Do its "Drill" once now: **You should
see** `exit 0` and the number of audit events.

### Off-site copy (optional, off by default)

**Storage target: a placeholder until Moataz chooses one** (Appendix A). Until then, skip this part and keep the weekly
copy by hand above. Nothing runs while `/etc/restic/panel.env` does not exist: `deploy/scripts/offsite.sh` then exits
1 (`offsite: NOT CONFIGURED`) and changes nothing.

What it does: every night, after `backup.sh` succeeded, restic encrypts the dumps on this server and sends them to an
S3-compatible bucket, keeps 7 daily, 4 weekly and 12 monthly snapshots, and checks the repository. Exit codes are in
the script's header. **What leaves the server:** only `control-plane-*.dump` (vault ciphertext and the audit log,
encrypted by restic). **What never does:** `deploy/.env` (the KEKs, step 10). A restore needs both, and they are kept
apart: the dumps decrypt nothing without the offline `deploy/.env`.

You need from the provider: a bucket (at another provider than this VPS, and not at Contabo: decision 37), and an access key limited to that
bucket. Then, as root on the server:

1. **Install restic** (Ubuntu's package) and check it answers:
   ```sh
   apt-get install -y restic && restic version
   ```
   **You should see:** `restic 0.16.<n> ...` or later.

2. **The settings and the password**, root-only. The password is made on the server and never shown:
   ```sh
   install -d -m 700 /etc/restic \
   && install -m 600 /opt/control-plane/deploy/restic.env.example /etc/restic/panel.env \
   && (umask 077; openssl rand -base64 48 > /etc/restic/panel.password) \
   && ls -l /etc/restic/ && echo STEP-OK
   ```
   **You should see:** two files with `-rw-------  1 root root` and `STEP-OK`. Then `nano /etc/restic/panel.env` and
   replace the three `<...>` values (the bucket address, the key id and its secret). The scripts refuse a file that
   still holds a `<...>`, or one that group or others can read.

3. **Keep the password off the server**, exactly like step 10 (copied, never shown), as its **own** secure note in your
   password manager, with the bucket address and its key: **not** in the note that holds `deploy/.env`. Without this
   password nobody can read the off-site copies, you included.
   ```sh
   install -m 600 -o <your-user> /etc/restic/panel.password /home/<your-user>/panel-restic.password && echo COPIED
   ```
   Then `scp` it to your computer as in step 10, attach it to the note, and on the server
   `shred -u /home/<your-user>/panel-restic.password && echo REMOVED`.

4. **Create the repository, copy once, and run the drill:**
   ```sh
   /opt/control-plane/deploy/scripts/offsite.sh --init; echo "exit $?"
   /opt/control-plane/deploy/scripts/offsite.sh; echo "exit $?"
   /opt/control-plane/deploy/scripts/offsite-drill.sh; echo "exit $?"
   ```
   **You should see:** `offsite: OK repository created ...`, then `offsite: OK <n> dump(s) copied, retention ...,
   repository checked`, then `offsite-drill: OK ... restored into offsite_drill_<time> and dropped; <n> audit event(s);
   chain verified`, each followed by `exit 0`. The drill only reads the bucket and writes only to a database it creates
   and drops (deploy/RESTORE.md, "Restore from off-site").

5. **Add it to the nightly cron line**, so it runs only when the backup succeeded:
   ```sh
   cat > /etc/cron.d/control-plane-backup <<'EOF'
   # Daily database backup of the control plane, then its off-site copy only if the backup succeeded
   # (deploy/scripts/backup.sh, deploy/scripts/offsite.sh). Exit codes are in each script's header.
   30 2 * * * root /opt/control-plane/deploy/scripts/backup.sh >> /var/log/control-plane-backup.log 2>&1 && /opt/control-plane/deploy/scripts/offsite.sh >> /var/log/control-plane-backup.log 2>&1
   EOF
   chmod 644 /etc/cron.d/control-plane-backup
   cat /etc/cron.d/control-plane-backup | tail -1
   ```
   **You should see:** the `30 2 * * * root ...` line with both scripts. The next morning,
   `tail -2 /var/log/control-plane-backup.log` must end with `offsite: OK`. Run `offsite-drill.sh` again once a month,
   and note the result in the deploy log. Nothing in the panel watches the off-site copy yet (docs/PHASES.md): read the
   log.

### Sealed env backups (optional)

The panel can keep each client's env backup as an `age` file sealed to the company recovery key (decision 51). It holds
ciphertext only. **Never put the private key on this server or in the panel.**

**It is not a safe copy until the database leaves this server.** The files live in the panel's database: without the
off-site copy above (or the weekly copy by hand), losing this server loses them all. Keep another copy elsewhere until
then. Losing the recovery private key makes every copy useless: more than one person must be able to reach it.

1. In `deploy/.env` set `ENV_BACKUP_RECIPIENT="ssh-ed25519 AAAA..."` (the PUBLIC key, quoted), then
   `docker compose -f deploy/compose.prod.yml up -d`.
2. On the machine that has the env files, seal them as text: `tar -cz <files> | age -a -R recovery.pub > env.age.txt`,
   and upload `env.age.txt` for the client. The sha256 the panel shows equals `sha256sum env.age.txt`.
3. **Restore drill** (on your own computer, never here): download the copy, check its sha256, run
   `age -d -i <recovery key file> <file> | tar -tz`, see the expected files listed, and record passed or failed.
4. Without a working panel, after restoring a database dump: the files are the `armored` column of
   `envbackup_sealedcopy` (the newest `number` per `client_id` and `server_id`).

## 16b. AI Speaking Reviewer usage history (only if `AI_REVIEWER_BASE_URL` is set)

The service answers for the current cycle only: what is not read before a cycle resets is lost. The panel records each
report someone opens; this hourly line records every linked client too. It runs in `backend`, the one service that
holds the admin key (never in a worker).

> Shared server: add `-f deploy/compose.proxy.yml` after `-f deploy/compose.prod.yml` in every command of this step, the
> cron line too. Without it the command speaks to another compose project, not to your panel.

```sh
cat > /etc/cron.d/control-plane-ai-usage <<'EOF'
# Hourly usage snapshot of the AI Speaking Reviewer (manage.py aireviewer_usage_snapshot). Exit 1: a read failed.
17 * * * * root cd /opt/control-plane && docker compose -f deploy/compose.prod.yml exec -T backend python manage.py aireviewer_usage_snapshot >> /var/log/control-plane-ai-usage.log 2>&1
EOF
chmod 644 /etc/cron.d/control-plane-ai-usage
docker compose -f deploy/compose.prod.yml exec -T backend python manage.py aireviewer_usage_snapshot
```

**You should see:** `ai usage snapshot: <n> recorded, <n> unchanged, 0 failed`. Recorded usage is never deleted.
The same command then checks the AI providers' monthly budgets (an Inbox warning to Owners, nothing is stopped). A line
`ai budget check: failed (<code>)` is about that check only: the usage was recorded, and the next hour tries again.
`ai wallet check: failed (<code>)` says the same of the providers' balances (an Inbox alert to Owners when one runs low).

## 16c. Video usage history (only if `VIDEO_BILLING_ENABLED` is true)

The video service tells a library's storage for this moment only: the storage of a day nobody read is lost. This hourly
line reads every linked client's library. It runs in `backend`, the one service that holds the reading key.

1. At the video service, a person makes a **separate** key with the scope `analytics:read` only. Never use the
   account-wide key here: that one can delete libraries.
2. In `deploy/.env`, set `VSTREAM_ACCOUNT_KEY=` to it and `VIDEO_BILLING_ENABLED=true`. Then:

```sh
cd /opt/control-plane
deploy/scripts/check-env.sh
docker compose -f deploy/compose.prod.yml up -d
cat > /etc/cron.d/control-plane-video-usage <<'EOF'
# Hourly reading of the clients' video use (manage.py video_usage_read). Exit 1: a library could not be read.
37 * * * * root cd /opt/control-plane && docker compose -f deploy/compose.prod.yml exec -T backend timeout 3000 python manage.py video_usage_read >> /var/log/control-plane-video-usage.log 2>&1
EOF
chmod 644 /etc/cron.d/control-plane-video-usage
docker compose -f deploy/compose.prod.yml exec -T backend python manage.py video_usage_read
```

**You should see:** `video usage: <n> read, <n> rows stored, 0 without storage, 0 skipped, 0 finished, 0 days lowered, settings not read: 0, failed: 0`.
Run it by hand right after the switch is turned on, as above: a library linked more than 26 hours ago with no reading
opens the Inbox alert `video.reading_missing`, which closes by itself within a minute of a good reading.

- `failed: <n> (<codes>)`: `unauthorized` is a wrong key or scope; `not_found`, a library that is not at the service;
  `bad_response`, an answer the panel does not understand (nothing is stored); `network` and `too_soon`, the next hour
  tries again.
- `finished`: a library that left its client is read for seven more days, for the traffic of its last days there.
- `days lowered`: the service now says less traffic for a day than it said before. Look at the client's month before
  it is billed (`days_lowered`).
- `settings not read: <n> (unauthorized)`: this key may not read a library's DRM setting. The use is stored all the same.
- `is not set here, nothing read` or `is off here, nothing read`: step 2 is not done.

## 16d. How the video service gives one library's key (once, by an Owner)

It proves whether the panel can get a key of one library by itself. Run it in the ssh-worker, on the **test** library:

```sh
docker compose -f deploy/compose.prod.yml exec ssh-worker python manage.py vstream_key_probe \
  --library <uuid of the test library> --other <uuid of any other library> --site https://<a site of the test library>
```

This makes nothing: it shows the fields of the signing credentials, by name and length. Then the same line with
`--make-one-key` at its end. **You should see:** `this library: reached`, `the other library: not reached, right` and
`the library's settings: unchanged`. No secret is printed, so the whole output can be sent on. The last line gives the
last 4 characters of the key it made: **delete that key in the service's dashboard**, because the service has no call for it.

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

**Receipts above 1 MB:** nothing to do on this kind of server: the edge's own configuration allows them, on the receipt
upload only, once updated. Behind a host nginx, see `deploy/RUNBOOK-shared-server.md`, "Receipts above 1 MB".

**Once, for the first update that contains phase 3 PR 3e (the SSH channel).** That version adds `SSH_KEK` to
`deploy/.env` (`generate-secrets.sh` makes it on a new install). On an existing install, add it before the update;
the value is never shown:

```sh
cd /opt/control-plane
if grep -q '^SSH_KEK=.' deploy/.env; then echo "SSH_KEK is already set"; else
  sed -i '/^SSH_KEK=$/d' deploy/.env
  printf 'SSH_KEK=%s\n' "$(head -c 32 /dev/urandom | base64 | tr -d '\n' | tr '+/' '-_')" >> deploy/.env
  echo "SSH_KEK added"
fi
```

**You should see:** `SSH_KEK added` (or `already set`). Then make a new offline copy of `deploy/.env` (step 10)
**before** the update: without `SSH_KEK` the panel's SSH keys cannot be read after a restore. If you skip this, the
update stops at check-env (exit 6) with `FIX: SSH_KEK is missing from the file`, and nothing is built.

**Once, for the first update that contains the features signer (decision 36).** That version adds `SIGN_KEK` to
`deploy/.env` (a new install gets it from step 8) and a `signer` service. On an existing install, add it before the
update; the value is never shown, and an existing `SIGN_KEK` is never replaced:

```sh
cd /opt/control-plane
deploy/scripts/add-sign-secret.sh
```

**You should see:** `Added (value not shown): SIGN_KEK` (or `already set`). Then copy it to your two offline places
and make a new offline copy of `deploy/.env` (step 10) **before** the update. If you skip this, the update stops at
check-env with `FIX: SIGN_KEK is missing from the file`, and nothing is built. Generating the key itself is step 14b.

**Once, for the first update that contains the GHCR mirror (decision 34).** That version adds the registry's
`mirror` password and its hash to `deploy/.env` (a new install gets them from step 8). On an existing install, add them
before the update; the values are never shown:

```sh
cd /opt/control-plane
apt-get install -y apache2-utils
deploy/scripts/add-mirror-secret.sh
```

**You should see:** `Added (values not shown): REGISTRY_MIRROR_PASSWORD REGISTRY_MIRROR_HTPASSWD_HASH` (or `already
set`). Then make a new offline copy of `deploy/.env` (step 10). If you skip this, the update stops at check-env with
`FIX: REGISTRY_MIRROR_PASSWORD is missing from the file`, and nothing is built.

You are given a new `<commit>` (merged, CI green). First the dry run, which changes nothing (no backup, no fetch, no
checkout, no build): it checks the hash, the tools, that the checkout has no local changes, and `deploy/.env`.

```sh
cd /opt/control-plane
deploy/scripts/update.sh --dry-run <commit>; echo "exit $?"
```

**You should see:** `OK: ... is complete.`, `update: plan: backup, fetch, checkout <old> -> <commit>, ...`, then
`update: DRY RUN OK: nothing was changed` and `exit 0`. Then the update itself (5 to 15 minutes):

```sh
deploy/scripts/update.sh <commit>; echo "exit $?"
```

It runs the chain below, each step only after the one before succeeded, so a failed backup stops everything before
the code or the database changes: backup (`backup.sh`), `git fetch`, a check that `<commit>` is on `origin/main` and not
older than the current commit, `git checkout --detach <commit>^{commit}` (then a check that the checked-out commit is
exactly `<commit>`: a branch or tag named like the hash is refused), `check-env.sh` (the new version), `build`,
`run --rm migrate` (forward only), `up -d`, then a wait of up to 5 minutes until every service is running and healthy.
It refuses anything that is not a full 40-character hash, never runs `migrate` backwards and never touches a volume.

**You should see:** `== 1/8 backup` ... `backup: OK ...`, the new hash and title after `== 3/8 checkout`, `OK` from
check-env, the build, the migrations, the services table, then
`update: DONE: <commit> is running; every service is up and healthy` and `exit 0`. Run step 14 again.

If it ends with `update: STOPPED ...` or `update: FAILED ...`, the last line says where, and nothing after that point
ran. The exit code says the same (the full list is in the header of `deploy/scripts/update.sh`):

| exit | where | what to do |
| --- | --- | --- |
| 2 | before anything (bad hash, local changes, a tool, another update running) | nothing changed: fix what the line names |
| 3 | the backup | nothing else ran; the code and the database are unchanged. Fix the backup (step 21), then run it again |
| 4 | the fetch, or the commit is unknown, not merged, or older | the backup exists; the code and the database are unchanged. Check the hash you were given |
| 5 | the checkout | `git status`, then ask for help |
| 6 | check-env on the new commit | fix the `FIX:` lines (below), then run the same command again |
| 7, 8 | the build, or migrate | the old services still run; ask for help before trying again |
| 9, 10 | `up -d`, or not healthy within 5 minutes | `docker compose -f deploy/compose.prod.yml ps` and the logs (step 19); ask for help |

If check-env reports a new empty variable, the commit added one to `deploy/env.example`: copy that line from
`deploy/env.example` into `deploy/.env` and fill it.

If it stopped at **check-env** (`FIX: ...` lines), the new code is already checked out, including the new
`deploy/scripts/backup.sh`, which refuses a `PANEL_MODE` line it could misread (exit 2). Fix each named line
(`nano deploy/.env`) and run `deploy/scripts/check-env.sh` until it says `OK` **before the next nightly backup runs**
(step 16's cron), then run the update again. After the first update past PR #24, run `deploy/scripts/check-env.sh`
once even if the update finished: a hand-edited line it used to accept may now be reported.

**Fallback (only if `deploy/scripts/update.sh` is missing or itself broken):** the same chain by hand, one command:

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
all services `Up` and healthy as in step 11. `UPDATE STOPPED` means the same as above: nothing after that point ran.

**To go back** to the previous commit (`update.sh` refuses an older commit on purpose):
`git checkout --detach <previous commit>`, then the build and `up -d` lines of the fallback. Do not run `migrate`
backwards without asking: a migration that changed data may need the backup (RESTORE.md).

## 18a. Panel self-update (off; decision 53)

Leave it off until the owner says otherwise. To switch it on, in this order: `deploy/host/install-cp-update.sh` (once,
after the server's owner agrees), then `PANEL_SELF_UPDATE=true` in `deploy/.env`, then `update.sh`. A hand-run
`docker compose ... up -d` must then add `-f deploy/compose.selfupdate.yml` last, or the worker loses the folders and
checks end `spool_failed`. To switch off: empty the line and run `up -d` without that file. design/panel-self-update.md.

The panel's requests are refused unless the commit is signed (design/panel-release-signing.md). Root running
`update.sh` by hand skips that check: this is the deliberate break-glass path.

## 18b. The GHCR mirror (copying a release's images into the panel's registry)

> Shared server: add `-f deploy/compose.proxy.yml` after `-f deploy/compose.prod.yml` in every command of this step.

The panel's registry (`REGISTRY_DOMAIN`) holds copies of the platform's images; client servers pull from it at deploy
time. The `worker` copies a release's images from GHCR into it **by digest** (docs/SECURITY_AND_PERMISSIONS.md §4.3).
Nothing here touches a client server.

**The GHCR token** (only if the platform's GHCR packages are private; docs/OPEN_QUESTIONS.md Q4). On GitHub, as an
account that can read the platform's packages, make a token that can only **read packages**: a fine-grained token, if
GitHub lets it read the packages; otherwise a classic token with only the `read:packages` scope, expiring in 90 days.
Put it in `deploy/.env` with the account's name (`nano deploy/.env`), keep it in your password manager, never in a
chat or a ticket:

```
GHCR_USERNAME=<the GitHub account>
GHCR_TOKEN=<the token>
```

Then `deploy/scripts/check-env.sh` (`OK`) and `docker compose -f deploy/compose.prod.yml up -d worker`. Write the expiry
date in your calendar: rotate it every 90 days the same way (a new token, the line replaced, `up -d worker`, the old
token deleted on GitHub).

**Mirroring is automatic** (owner request R2). With `RELEASE_SIGNERS` set, the panel checks GitHub every hour and
mirrors, with nobody asking:

- every **new stable release** (`vX.Y.Z`, not a pre-release, not withdrawn, newer than anything mirrored before) whose
  `release.json.sig` verifies with the release key. An unsigned release, or one whose signature does not verify, is
  never mirrored automatically: a warning alert "vX was not mirrored: signature not verified" opens instead, once
  (`signature_not_verified` when there is no signature, `release_signature_mismatch` when it does not verify);
- the **newest verified release again when clients appear** that it lists but the panel lacked at its last mirror (a
  client created in the panel after the mirror, or brought back from the archive). This used to be the second
  `mirror_release` after creating clients; it now happens at the next hourly check (or at once with "Check now" on
  the Releases page).

A failed automatic run is not retried by itself: its alert (on Today and Alerts, linked to the release) says why; fix
the cause, then **Mirror now** on the release (Releases, the release; `releases.manage`). The page shows the run live:
queued, running with images done of the total, mirrored, or failed with the reason. With `RELEASE_SIGNERS` set, a run
from "Mirror now" refuses a release that is not signed with the key, exactly as the automatic run does (it checks what
GitHub serves at that moment, so a release signed since is taken). A release that was already mirrored stays mirrored,
and deployable, when a later run fails for any reason but a mirror rule's refusal: its images are still in the
registry. A run queued but never started (the worker was down) is answered as `failed: no_result` within about 40
minutes. Without `RELEASE_SIGNERS`
nothing is mirrored automatically: each new stable release opens a warning alert ("not auto-mirrored: signature not
verified"), and "Mirror now" still works.

**By hand, from the host** (a first install before the panel's first check, or when the panel's page is not reachable).
Poll first, so the panel knows the tag, then mirror it:

```sh
cd /opt/control-plane
docker compose -f deploy/compose.prod.yml exec worker python manage.py poll_releases
docker compose -f deploy/compose.prod.yml exec worker python manage.py mirror_release <tag>; echo "exit $?"
```

**You should see:** `mirrored <tag>: images=<n> copied=<n> present=0 skipped_clients=<n>` and `exit 0`. `images` is the
backend plus two per client of the panel that the release was built for; `skipped_clients` counts clients of the
release the panel does not have (nothing of theirs is copied). Run it again: `copied=0 present=<n>` (a tag is never
copied twice). Staff with `releases.manage` can ask for the same from the panel's API; every run is in the audit log
(`release.mirrored`, `release.mirror_refused`).

If it ends with `CommandError`:

| Line | Meaning | What to do |
| --- | --- | --- |
| `failed: not_configured` | `REGISTRY_MIRROR_PASSWORD`, `RELEASES_GITHUB_REPO` or the GHCR pair is missing or malformed in the worker | `deploy/scripts/check-env.sh`, fix, `up -d worker` |
| `failed: network`, `unauthorized`, `not_found` | GitHub's API did not answer, refused the token, or has no such release | check `RELEASES_GITHUB_REPO`/`RELEASES_GITHUB_TOKEN`; run it again later |
| `failed: no_release_json`, `redirect` | the release has no single `release.json`, or GitHub sent the download to a host the panel does not allow | tell the developer (the allowed host is decision 34's) |
| `failed: release_json_too_large`, `signature_too_large`, `bad_signature_asset` | the release's `release.json` is over 1 MiB or its `release.json.sig` over 16 KiB (deploy.sh refuses larger ones), or the release has two `.sig` assets or an empty one | tell the developer |
| `failed: release_signature_mismatch` | `RELEASE_SIGNERS` is set and the release's signature does not verify with it (or is gone from a release that had one), twice in the run. Usually the platform was uploading a new `release.json` and its signature at that moment | run it again in a few minutes; if it stays, check that `RELEASE_SIGNERS` is the platform's current key, and tell the developer. On the 3rd failing run in a row a **critical** alert (`release_signature_persistently_invalid`) opens: do not deploy that release |
| `mirrored ...` with a warning "Client <slug>'s images were rebuilt: accept, then deploy vX to its servers again" | the platform rebuilt one client's images under the same version (signed with the release key). The new images are in the registry under `<version>-r<N>` (the version tag is never overwritten); that client's servers keep the old images | an Owner reviews the old and new digests on the release's page (Releases, the release, "Client rebuilds") and accepts the rebuild (a code from the authenticator), then deploys vX to its servers again: a server already on vX is let through the `same_version` pre-check once, its dry-run must say "images will change", and a run ending `updated_images` delivers them. If the dry-run fails `deploy_script_too_old`, or the run ends `rebuild_not_delivered`, this server's deploy.sh is too old to pick up rebuilt images: re-run the v1.3.0 setup. `same_version_check` (exit 11): the signed backend is not the running one, nothing changed; tell the developer. After a `rolled_back` the old images run again; nothing retries it. A newer rebuild replaces a pending one |
| `refused: rebuild_pending_blocks` (a warning alert) | the platform re-published the release again with one more client changed while another client's rebuild is pending. The release stays mirrored with the images it had; deploys go on | an Owner reviews and accepts the pending rebuild (Releases, the release, "Client rebuilds"); the next mirror run then takes the newer file. Nothing to fix in the registry |
| `failed: registry_unreadable`, `copy_failed` | skopeo could not read or write: GHCR refused the token (private packages need the GHCR pair), or zot refused the `mirror` login | `docker compose -f deploy/compose.prod.yml logs --tail 50 zot ssh-worker`; if the mirror's login fails, check that the two `REGISTRY_MIRROR_*` lines were made together (`add-mirror-secret.sh`) and `up -d ssh-worker worker` |
| `refused: signature_not_verified` (the Releases page; a warning alert) | `RELEASE_SIGNERS` is set and the release has no `release.json.sig`: an automatic run or "Mirror now" never mirrors it. (The host command `mirror_release` still does, recording it `unsigned`.) | tell the developer to sign the release; then "Mirror now" |
| `refused: withdrawn`, `tag_moved` | the release is withdrawn, or its tag moved on GitHub | a release like this is not mirrored; look at it in the panel first |
| `REFUSED by a mirror rule (critical alert opened): <code>` | `foreign_ref`, `digest_disagrees`, `tag_exists`, `digest_mismatch`, `release_json_changed`, `release_signature_changed`, `rebuild_base_missing`, `rebuild_base_unrecorded`, `rebuild_tag_invalid`, `not_this_release`, `invalid_release_json`: GitHub's `release.json` names an image outside the platform's namespace, the registry already holds that tag with another image, or the file (or, without `RELEASE_SIGNERS`, its signature) changed since the last mirror in a way the panel does not accept | **do not deploy this release.** Nothing was overwritten. Tell the developer; the alert and the audit event name the repository |

**After a lost registry** (a new server, the `zot-data` volume gone): deploy/RESTORE.md, step 9, `mirror_needed`.

## 18c. Contabo, read only (optional; decision 49)

The panel can show what Contabo reports of your servers: state, plan, vCPU, RAM and disk. It cannot change anything at
Contabo. Contabo has no live use figures; those come from the panel's own agent.

1. In my.contabo.com, make a tag (for example `panel`) and put it on each server the panel may read.
2. Make a **separate API user** for the panel (User Management), with a **custom role** that has READ only, only on
   instances and tags, limited to that tag. No create, update, cancel, secrets or user rights. Never use the main
   account's login. (The exact names of the role's permissions were not verified against a real account: give the
   least that works, and if the tag limit blocks reading the tag itself, keep READ only and tell us.)
3. Set that user's API password, and copy the Client ID and Client Secret from the API page.
4. In `deploy/.env` on the server, type `CONTABO_CLIENT_ID`, `CONTABO_CLIENT_SECRET`, `CONTABO_API_USER`,
   `CONTABO_API_PASSWORD` and `CONTABO_TAG`. Never send them in a chat or put them anywhere else (except your offline
   password manager, step 10).
5. Recreate the worker: `docker compose -f deploy/compose.prod.yml up -d worker` (on a shared server add the
   `-f deploy/compose.proxy.yml` you normally use). The first read happens within a minute.

To check: `GET /api/provider/instances/` (signed in, with `servers.provider` and `servers.view`) shows `state.outcome`
`ok`; otherwise `unauthorized`, `tag_not_found`, `rate_limited`, `network` or `bad_response`. To turn it off, empty the
five values and recreate the worker. If a credential may have leaked, delete the API user at Contabo.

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
| step 14 | cookie check `FAIL` lines | do not change cookie settings by hand: send the printed lines to the developer. `no answer` (exit 2): the stack or the certificate, as for the lines above |
| step 14 | `telegram: NOT sent (unauthorized)` / `(bad_request)` | the bot token is wrong or revoked / the chat id is wrong or the bot is not in the group: fix `TELEGRAM_*` in `deploy/.env`, `docker compose -f deploy/compose.prod.yml up -d`, run it again with a new `--label` |
| step 14 | `telegram: NOT sent (network)` / `email: NOT sent (smtp)` | the server cannot reach Telegram, or the SMTP login, host or port is wrong: check `EMAIL_*`, then `up -d` and a new `--label`; the worker keeps retrying the old one, and after three failures a "messages are failing" alert opens in the panel |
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

---

## Appendix A. panel.khatwahq.com (the panel on its own VPS)

The values for this install, filled in. The procedure is steps 0 to 17 above, in that order; nothing else changes. The
panel's VPS runs nothing else: the edge (Caddy) in `deploy/compose.prod.yml` owns ports 80 and 443 and gets the
certificates itself. There is no shared proxy: `PANEL_MODE` stays empty, `deploy/compose.proxy.yml` and
RUNBOOK-shared-server.md are not used. `<server-ip>` is the VPS's public IPv4 address.

**DNS** (step 0), at the DNS provider of `khatwahq.com`, before anything else:

| Name | Type | Value | Why |
| --- | --- | --- | --- |
| `panel.khatwahq.com` | A | `<server-ip>` | the panel (`PANEL_DOMAIN`) |
| `hooks.panel.khatwahq.com` | A | `<server-ip>` | the agents' reports (`HOOKS_DOMAIN`), never behind the IP allowlist |
| `registry.panel.khatwahq.com` | A | `<server-ip>` | the image registry (`REGISTRY_DOMAIN`, decision 34), never behind the IP allowlist |

No AAAA record for any of them. If the zone has a CAA record, it must allow `letsencrypt.org`. Wait until both answer
before step 11 (the certificates need them):

```sh
for n in panel.khatwahq.com hooks.panel.khatwahq.com registry.panel.khatwahq.com; do echo "$n A=$(dig +short A $n) AAAA=$(dig +short AAAA $n)"; done
```

**You should see:** `A=<server-ip> AAAA=` on every line.

**Ports.** In: 22 (SSH), 80 (the certificate challenge and the redirect to HTTPS) and 443, TCP, in ufw (step 5) **and**
in the provider's own firewall if it has one. Nothing else: postgres, redis and gunicorn publish nothing. Out: 443 (the
certificates, Telegram, the GitHub release poll), the SMTP port (`EMAIL_PORT`, 587 by default) and, from phase 3 PR 3e,
22 (the `ssh-worker` to the client servers).

**deploy/.env** (step 9), after `generate-secrets.sh`:

| Line | Value |
| --- | --- |
| `PANEL_DOMAIN=` | `panel.khatwahq.com` |
| `HOOKS_DOMAIN=` | `hooks.panel.khatwahq.com` |
| `REGISTRY_DOMAIN=` | `registry.panel.khatwahq.com` |
| `PANEL_MODE=` | empty (standalone) |
| `PANEL_ALLOWED_IPS=` | empty at first; step 20 when you want it |
| `DJANGO_HSTS_SECONDS=` | empty (300) until step 17 |
| `EMAIL_HOST=`, `EMAIL_PORT=`, `EMAIL_HOST_USER=`, `EMAIL_HOST_PASSWORD=`, `DEFAULT_FROM_EMAIL=` | your SMTP provider's values; `EMAIL_USE_TLS=` empty (on) |
| `TELEGRAM_BOT_TOKEN=`, `TELEGRAM_CHAT_ID=` | the alert bot and its private group (step 9) |
| `RELEASES_GITHUB_REPO=` | the platform repository as `<github-owner>/<repository>`; `RELEASES_GITHUB_TOKEN=` read-only, if it is private |

The generated lines stay as they are. `deploy/scripts/check-env.sh` must say `OK` before step 11.

**Order on the day:** DNS (both records answer) → steps 1 to 10 → 11 (build, migrate, up; the edge gets one certificate
per name within a minute: check `certificate obtained successfully` three times in its logs, one for each name) → 12 → 13
(the first Owner) → 14 (with the cookie check and the test messages) → 15 → 16 (backup and its cron) → after a week,
17.

**Choose the off-site target** (Moataz; open until then, the storage target is a placeholder): an S3-compatible bucket
at another provider than this VPS and **not at Contabo**, where the client servers are (decision 37), with an access key limited to it. Once chosen, do step 16 "Off-site copy"
(restic, `/etc/restic/panel.env`, the password in its own note, `offsite.sh`, `offsite-drill.sh`, the cron line).
Until then, the weekly copy by hand of step 16.

Then the reports host:

```sh
curl -sS -o /dev/null -w '%{http_code}\n' https://hooks.panel.khatwahq.com/
curl -sS -o /dev/null -w '%{http_code}\n' -X POST https://hooks.panel.khatwahq.com/hooks/report/
```

**You should see:** `404` (nothing but the report path is served there), then `401` (no token). The first real server
is then onboarded with deploy/ONBOARDING-FIRST-SERVER.md.

## Appendix B. Testing the cookie check locally (a developer machine, never the server)

How `deploy/smoke/check-cookies.sh` was run against a throwaway copy of the production stack. Everything stays on the
machine: the names are `localhost` and `hooks.localhost`, which Caddy serves with certificates from its own internal CA
(no ACME, no outside call).

1. Pick free loopback ports (`lsof -nP -iTCP:<port> -sTCP:LISTEN` prints nothing), here 18443 and 18080.
2. A throwaway env file outside the repository: `deploy/scripts/generate-secrets.sh /tmp/<dir>/.env`, then fill
   `PANEL_DOMAIN=localhost`, `HOOKS_DOMAIN=hooks.localhost`, dummy SMTP values (`EMAIL_HOST=smtp.invalid`) and a dummy
   Telegram token of the right shape (`<9 digits>:<40 random characters>`) and chat (`-100123`), made on the spot.
   `deploy/scripts/check-env.sh /tmp/<dir>/.env` says `OK`.
3. An override file outside the repository that publishes the edge on loopback only and cuts every outbound path:
   ```yaml
   services:
     edge:
       ports: !override ["127.0.0.1:18443:443", "127.0.0.1:18080:80"]
       extra_hosts: ["acme-v02.api.letsencrypt.org:127.0.0.1", "acme.zerossl.com:127.0.0.1"]
     backend:
       extra_hosts: ["api.telegram.org:127.0.0.1", "api.github.com:127.0.0.1"]
     worker:
       networks: !override [data]
       extra_hosts: ["api.telegram.org:127.0.0.1", "api.github.com:127.0.0.1"]
   ```
4. With a project name of its own (never `control-plane`), and
   `dc() { docker compose -p <name> --env-file /tmp/<dir>/.env -f deploy/compose.prod.yml -f <override> "$@"; }`:
   `dc build`, `dc run --rm migrate`, `dc up -d --wait`.
5. The internal CA's root certificate (public) from the edge, then the check:
   ```sh
   dc cp edge:/data/caddy/pki/authorities/local/root.crt /tmp/<dir>/root.crt
   deploy/smoke/check-cookies.sh https://localhost:18443 --cacert /tmp/<dir>/root.crt
   ```
   **You should see** the same lines as in step 14 and `cookie check: PASSED`.
6. Remove it: `dc --profile tools down -v --rmi local` (that project only) and `rm -rf /tmp/<dir>`.

Run on 2026-12-07 (project `cp-prd`, ports 18443/18080): the stack came up with every service healthy, the cookie check
printed the step 14 lines and `PASSED`, `http://localhost:18080/` answered `308 https://localhost/`,
`update.sh --dry-run` ended `DRY RUN OK`, `https://hooks.localhost/` answered `404` and `POST .../hooks/report/` `401`,
and `send_test_messages` (run in the worker, which had no outbound path) reported both channels `NOT sent` with
`network` and `smtp` and exited 1, as it must when nothing can be reached.
