# Runbook: installing the control plane on a SHARED server (behind the host's nginx)

For Moataz, on a server that **already runs other systems** behind its own nginx: Ubuntu 24.04, nginx (systemd) owns
ports 80 and 443 and serves other sites from `/etc/nginx/sites-enabled/`, certbot (`--nginx`) manages their
certificates, ufw allows 22/80/443 only, and Docker with Compose v2 is installed.

The panel runs in **proxy mode** (`deploy/compose.proxy.yml`): its own containers, networks and volumes, published on
the server's loopback only (`127.0.0.1:8090` by default, `PANEL_LOCAL_PORT`). The host's nginx gets **one new site
file** for the panel's domain and proxies to it; certbot gets **one new certificate** for that domain. Nothing else
on the server changes:

- no Docker install, no ufw or fail2ban change, no SSH change, no package upgrade;
- no existing nginx file is edited, moved or removed; every nginx change is tested with `nginx -t` before the reload;
- no other container, network, volume or certificate is touched: every command below names the panel's own.

Every step is copy-paste, in order, in a tmux root shell. Each ends with **You should see:**. If you see something else,
stop, undo what that step says, and read "When something fails" (step 19). For a server that runs **only** the panel,
use `deploy/RUNBOOK.md` instead.

Words used below:

- **`<domain>`**: the panel's hostname, for example `panel.<ip-dashed>.sslip.io`, where `<ip-dashed>` is the
  server's IPv4 address with dashes instead of dots (sslip.io answers with the address written in the name). It is set
  once in `deploy/.env` (step 5); the commands read it from there as `$D`.
- **`<commit>`**: the full 40-character commit hash you were told to install (merged on `main`, CI green).
- **`<your-user>`**, **`<server-ip>`**: your login on the server and its IPv4 address.

How a request reaches the panel (docs/SECURITY_AND_PERMISSIONS.md §2, "Shared server"):

```
browser --HTTPS 443--> host nginx (certbot's certificate) --HTTP--> 127.0.0.1:8090 --> panel edge (Caddy) --> API / SPA
```

Every other process on this server can open `127.0.0.1:8090` too, and arrives from the same address as nginx. So nginx
adds a **hop secret** to every request it forwards (`X-Panel-Proxy-Secret`, the value of `PANEL_PROXY_SECRET` in
`deploy/.env`, written into the panel's nginx site files, which only root can read). The panel's edge refuses every
request without it (`421 Misdirected Request`) before it looks at anything else, and removes it before the API sees the
request. Only then does it believe the client address and scheme nginx forwarded.

---

## 0. Before you start (on your computer)

```sh
dig +short A panel.<ip-dashed>.sslip.io
dig +short AAAA panel.<ip-dashed>.sslip.io
```

**You should see:** `<server-ip>` on the first line, nothing for the second. (sslip.io answers with the address
written in the name; there is no DNS record to create.)

Have ready: your SMTP details (host, port, login, password, sender address), the platform repository as `owner/name`
(for the release poll), optionally a read-only GitHub token for it, and your password manager.

## 1. Log in, open tmux, become root

```sh
ssh <your-user>@<server-ip>
tmux new -s panel || tmux attach -t panel
sudo -i
```

**You should see:** a root prompt (`root@...#`). Do **not** run `apt upgrade` as part of this install: it would restart
services the other systems use.

## 2. Pre-flight checks (they change nothing)

```sh
docker version --format 'docker {{.Server.Version}}'
v=$(docker compose version --short); printf '%s\n' 2.24.4 "${v#v}" | sort -V -C && echo "compose $v OK" || echo "STOP: compose $v is older than 2.24.4"
nginx -t 2>&1 | tail -1
if t=$(nginx -T 2>/dev/null); then printf '%s\n' "$t" | grep -vE '^[[:space:]]*#' | grep -E 'real_ip|set_real_ip_from' && echo "STOP: real_ip directives found" || echo "no real_ip directives"; else echo "STOP: nginx -T failed"; fi
systemctl is-active nginx
certbot --version
ss -ltn | grep -E '[:.]8090\b' || echo "port 8090 free"
docker network ls --format '{{.Name}}' | xargs -r docker network inspect --format '{{.Name}} {{range .IPAM.Config}}{{.Subnet}} {{end}}' | grep -F '172.30.247.' || echo "subnet 172.30.247.0/24 free"
ip route | grep -F '172.30.247.' || echo "no route to 172.30.247.0/24"
docker compose ls -a | grep -F control-plane || echo "no control-plane project yet"
ls /etc/nginx/sites-available/control-plane-panel.conf /etc/nginx/sites-enabled/control-plane-panel.conf /etc/cron.d/control-plane-backup /opt/control-plane 2>&1 | grep -c 'No such file'
command -v envsubst || echo "envsubst missing"
free -h | head -2; df -h / | tail -1
```

**You should see**, line by line:

- `docker 29...`, then `compose <version> OK`. **If it says `STOP: compose ... is older than 2.24.4`, stop**: the
  proxy file needs Compose 2.24.4 or later (`ports: !override`, `sysctls: !reset`); an older one would merge in the
  standalone ports 80/443. Do not upgrade Docker on this shared server yourself; tell its owner.
- `nginx: configuration file /etc/nginx/nginx.conf test is successful`. **If the test already fails, stop**: the
  server's nginx is broken before you started; do not change it, tell its owner.
- `no real_ip directives`. **If it prints any line and `STOP: real_ip directives found`, stop**: with `real_ip_header`
  / `set_real_ip_from` in the server's nginx, `$remote_addr` can be the address a client claims, and the panel's login
  lockout could be bypassed. Do not change the other sites' configuration; tell the developer. Commented-out lines
  (`# ...`) are ignored. **If it prints `STOP: nginx -T failed`, stop** as well: the configuration could not be read,
  so this check proves nothing; tell the server's owner.
- `active`, then `certbot 2.9...` or later.
- `port 8090 free`, `subnet 172.30.247.0/24 free`, `no route to 172.30.247.0/24`, `no control-plane project yet`.
- `4` (none of the panel's files exists yet).
- a path like `/usr/bin/envsubst`. If it says `envsubst missing`: `apt-get install -y gettext-base` (one small package,
  nothing restarts), then check again.
- at least 1.5 GB `available` memory and 10 GB free disk.

If port 8090 is taken, choose a free one (for example 8091, check it the same way) and write it in step 5 as
`PANEL_LOCAL_PORT=`. If the subnet is used, choose another free `/24` (check it the same way) and write
`PANEL_WEB_SUBNET=172.30.<n>.0/24` and `PANEL_WEB_GATEWAY=172.30.<n>.1` in step 5.

Then record how the **other** sites answer now, so you can prove later that the panel changed nothing for them:

```sh
cat > /root/panel-sites-check.sh <<'EOF'
#!/usr/bin/env bash
# Prints "<name> <HTTP status>" for every server_name of the enabled nginx sites, except the panel's own file.
# Read-only: it only sends a GET / to this server's own nginx.
for f in /etc/nginx/sites-enabled/*; do
  [ "$(basename "$f")" = control-plane-panel.conf ] && continue
  grep -hE '^\s*server_name\s' "$f" | sed -E 's/^\s*server_name\s+//; s/;.*//' | tr ' ' '\n'
done | grep -vE '^$|^_$|[*~]' | sort -u | while read -r n; do
  printf '%s %s\n' "$n" "$(curl -sk -o /dev/null -m 10 -w '%{http_code}' --resolve "$n:443:127.0.0.1" "https://$n/")"
done
EOF
chmod 700 /root/panel-sites-check.sh
/root/panel-sites-check.sh | tee /root/panel-sites-before.txt
```

**You should see:** one line per other site, `<name> <code>` (200, 301, 302 or 401 are all normal). Keep the file: you
compare against it in steps 9, 10 and 18.

## 3. Get the code

The repository is private; the server gets its own **read-only deploy key** for this repository only.

```sh
test -f /root/.ssh/control_plane_deploy || ssh-keygen -t ed25519 -N "" -C "control-plane server (read-only)" -f /root/.ssh/control_plane_deploy
cat /root/.ssh/control_plane_deploy.pub
```

On GitHub: the repository → **Settings → Deploy keys → Add deploy key**. Title: the server's name. Key: the line printed
above. Leave **Allow write access unchecked**. Save. Then:

```sh
grep -q 'Host github-control-plane' /root/.ssh/config 2>/dev/null || cat >> /root/.ssh/config <<'EOF'

Host github-control-plane
  HostName github.com
  User git
  IdentityFile /root/.ssh/control_plane_deploy
  IdentitiesOnly yes
EOF
chmod 600 /root/.ssh/config
ssh-keygen -F github.com >/dev/null && echo "github.com already known" || { ssh-keyscan -t ed25519 github.com 2>/dev/null > /tmp/gh && ssh-keygen -lf /tmp/gh; }
```

**You should see:** either `github.com already known`, or
`256 SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU github.com (ED25519)`. **If that fingerprint differs, stop.**
If it matches, add it: `cat /tmp/gh >> /root/.ssh/known_hosts && rm /tmp/gh`. (The `Host github-control-plane` block is
a new alias: it changes nothing for other SSH connections.) Then:

```sh
test -d /opt/control-plane || git clone github-control-plane:<github-owner>/edtech-control-plane.git /opt/control-plane
cd /opt/control-plane
git fetch origin && git checkout --detach <commit>
git log -1 --format='%H %s'
```

**You should see:** the full `<commit>` hash, then its title.

## 4. Generate the secrets

`apache2-utils` gives `htpasswd`, which makes the registry mirror's password hash (deploy/RUNBOOK.md step 8):

```sh
apt-get install -y apache2-utils
cd /opt/control-plane
deploy/scripts/generate-secrets.sh
```

**You should see:** `Created /opt/control-plane/deploy/.env (mode 600).`, the generated names (never a value) and the
list you fill next. `already exists` means it was done before: keep the file, go on.

## 5. Fill in the mode, the domain, email and releases

```sh
nano deploy/.env
```

Fill these lines (after the `=`, no spaces, no quotes unless the comment above the line says otherwise):

- `PANEL_MODE=proxy` (this is what makes the backup script and the checks use proxy mode).
- `PANEL_DOMAIN=panel.<ip-dashed>.sslip.io`
- `HOOKS_DOMAIN=hooks.panel.<ip-dashed>.sslip.io` (the agents' report host; its host nginx site is added before the
  first agent is installed: "The agents' report host" below. Until then nothing reaches it and it costs nothing.)
- `REGISTRY_DOMAIN=registry.panel.<ip-dashed>.sslip.io` (the image registry, decision 34; its host nginx site is
  added before the first deploy through the panel: "The image registry" below.)
- `EMAIL_HOST=`, `EMAIL_HOST_USER=`, `EMAIL_HOST_PASSWORD=`, `DEFAULT_FROM_EMAIL=`, and `EMAIL_PORT=` if not 587. A
  password with `$`, `#`, a space or `"` goes in single quotes: `EMAIL_HOST_PASSWORD='...'`.
- `RELEASES_GITHUB_REPO=` as `owner/name`; optionally `RELEASES_GITHUB_TOKEN=` (read-only).
- `TELEGRAM_BOT_TOKEN=` and `TELEGRAM_CHAT_ID=`: the alert bot and its private group or channel (RUNBOOK.md step 9
  says how to get them). The backend does not start without both.
- Only if step 2 told you to: `PANEL_LOCAL_PORT=`, `PANEL_WEB_SUBNET=`, `PANEL_WEB_GATEWAY=`.
- Leave `PANEL_PROXY_SECRET=` empty: the next command fills it.

Leave the generated lines as they are. Save (`Ctrl+O`, `Enter`, `Ctrl+X`), then make the hop secret (64 random hex
characters, the same as `openssl rand -hex 32`; it is written into the file and never shown) and check the file:

```sh
deploy/scripts/add-proxy-secret.sh
deploy/scripts/check-env.sh
grep -c '^PANEL_MODE=proxy$' deploy/.env
```

**You should see:** `Added (value not shown): PANEL_PROXY_SECRET`, then
`OK: /opt/control-plane/deploy/.env is complete.`, then `1`. Otherwise fix each named line and run the check again.
(`FIX: PANEL_PROXY_SECRET ...`: delete that line with `nano`, then run `add-proxy-secret.sh` again.)

## 6. Keep an offline copy of deploy/.env (do not skip)

Do `deploy/RUNBOOK.md` step 10 exactly as written there (copy the file to your password manager without showing it on
screen, then delete both temporary copies). **You should see** what that step says: `COPIED ...`, then `REMOVED`.

## 7. Build and start (proxy mode)

Every compose command on this server names **both** files; the second one makes it the panel's own project
(`control-plane-panel`). The first build takes 5 to 15 minutes.

```sh
cd /opt/control-plane
if PORT=$(deploy/scripts/env-value.sh PANEL_LOCAL_PORT 8090) && D=$(deploy/scripts/env-value.sh PANEL_DOMAIN) \
   && . deploy/scripts/lib/env-file.sh && env_read deploy/.env PANEL_PROXY_SECRET && SECRET="$ENV_VALUE" && [ -n "$SECRET" ]; then
  echo "panel port $PORT"
  docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml build
  docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml run --rm migrate
  docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml up -d
  sleep 60; docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
  ss -ltn | grep -E "[:.]$PORT\b"
  curl -sS -o /dev/null -w 'without the hop secret: %{http_code}\n' -H "Host: $D" "http://127.0.0.1:$PORT/api/health/"
  # the secret goes to curl on stdin (printf is a shell builtin): never on a command line other users could list
  printf 'header = "X-Panel-Proxy-Secret: %s"\n' "$SECRET" \
    | curl -sS -K - -H "Host: $D" -H "X-Forwarded-Proto: https" "http://127.0.0.1:$PORT/api/health/"; echo
fi
unset SECRET ENV_VALUE
```

The first line reads the two values from `deploy/.env`; if either is malformed it prints `STOP: ...` and nothing else
in the block runs (fix the line, then run the block again).

**You should see:** `panel port 8090` (or the port you set); `Built` lines; migrate's `OK` lines (or
`No migrations to apply.`); seven services `Up`, healthy except `beat`, and ports **only** on `edge`:
`127.0.0.1:<PORT>->8090/tcp` (never `0.0.0.0`, never 80 or 443); one `ss` line listening on `127.0.0.1:<PORT>`; then
`without the hop secret: 421` (anything on the server that is not nginx is refused); then `{"status":"ok"}`. (`<PORT>` is the number printed on the first line; inside the container the edge always uses 8090.)

If `up` fails with `port is already allocated` or `Pool overlaps`: nothing else was changed. Run
`docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml down` (no `-v`), pick another port or subnet as
in step 2, set it in step 5, and repeat this step.

## 8. Production checks

```sh
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml exec backend python manage.py check --deploy --fail-level WARNING
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml exec backend python manage.py showmigrations --plan | grep -c '\[ \]'
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml exec backend python -c "from django.conf import settings; print('proxies', settings.REST_FRAMEWORK['NUM_PROXIES'])"
```

**You should see:** `System check identified no issues (2 silenced).`, then `0`, then `proxies 2`.

## 9. Install the panel's nginx site (one new file, one symlink)

Render the template into a **new** file (the `test ! -e` refuses to overwrite anything), enable it, and **test before
reloading**:

The file holds the hop secret, so it is created readable by root only (`umask 077`, then `chmod 600`; nginx reads its
configuration as root). The secret travels from `deploy/.env` to `envsubst` in the environment, never on a command line.

```sh
cd /opt/control-plane
D=$(deploy/scripts/env-value.sh PANEL_DOMAIN) \
&& PORT=$(deploy/scripts/env-value.sh PANEL_LOCAL_PORT 8090) \
&& . deploy/scripts/lib/env-file.sh && env_read deploy/.env PANEL_PROXY_SECRET && SECRET="$ENV_VALUE" && [ -n "$SECRET" ] \
&& test ! -e /etc/nginx/sites-available/control-plane-panel.conf \
&& (umask 077; PANEL_DOMAIN="$D" PANEL_LOCAL_PORT="$PORT" PANEL_PROXY_SECRET="$SECRET" \
     envsubst '${PANEL_DOMAIN} ${PANEL_LOCAL_PORT} ${PANEL_PROXY_SECRET}' \
     < deploy/nginx/panel.conf.template > /etc/nginx/sites-available/control-plane-panel.conf) \
&& chmod 600 /etc/nginx/sites-available/control-plane-panel.conf \
&& grep -E '^\s*(server_name|proxy_pass)' /etc/nginx/sites-available/control-plane-panel.conf \
&& grep -c 'X-Panel-Proxy-Secret "[0-9a-f]\{64\}";' /etc/nginx/sites-available/control-plane-panel.conf \
&& ln -s /etc/nginx/sites-available/control-plane-panel.conf /etc/nginx/sites-enabled/control-plane-panel.conf \
&& nginx -t
```

**You should see:** `server_name panel.<ip-dashed>.sslip.io;`, `proxy_pass http://127.0.0.1:<PORT>;` twice (8090 unless
you set `PANEL_LOCAL_PORT`), `2` (the hop secret lines; their value is not printed), then
`nginx: the configuration file /etc/nginx/nginx.conf syntax is ok` and `... test is successful`.

- **Only if the test is successful**, reload (a reload keeps every open connection of the other sites). First check
  with the server's owner that nobody has pending nginx edits in another site's file: a reload applies them too. The
  reload runs only after the same test passes again, in one command:
  ```sh
  nginx -t && systemctl reload nginx && systemctl is-active nginx
  curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' "http://$D/api/health/"
  /root/panel-sites-check.sh | diff /root/panel-sites-before.txt - && echo "OTHER SITES UNCHANGED"
  ```
  **You should see:** `test is successful`, then `active`; `301 https://panel.<ip-dashed>.sslip.io/api/health/` (the panel itself sends plain
  HTTP to HTTPS; there is no certificate yet, that is step 10); `OTHER SITES UNCHANGED`.
- **If the test failed**, **undo** without reloading anything (nothing was reloaded, so the running nginx never loaded
  the panel's file):
  ```sh
  rm -f /etc/nginx/sites-enabled/control-plane-panel.conf
  nginx -t 2>&1 | tail -1
  ```
  **You should see:** `test is successful`; the server is back to how it was. Send the earlier `nginx -t` error lines
  to the developer. Do **not** reload nginx here: nothing of the panel was loaded, and a reload would also apply any
  pending edit someone else made to the other sites.
- **Only if the test passed and you already reloaded**, but a line after the reload is not what you should see: the
  running nginx now serves the panel's block, so taking it out needs the same tested reload (again, check with the
  server's owner first that nobody has pending nginx edits in another site's file: a reload applies them too):
  `rm -f /etc/nginx/sites-enabled/control-plane-panel.conf && nginx -t && systemctl reload nginx`, then
  `/root/panel-sites-check.sh | diff /root/panel-sites-before.txt - && echo "OTHER SITES UNCHANGED"`. **You should
  see:** `test is successful`, then `OTHER SITES UNCHANGED`.
- In both cases `/etc/nginx/sites-available/control-plane-panel.conf` stays, unused; remove it with `rm` before trying
  this step again.

## 10. The certificate: certbot, for this domain only

certbot reloads nginx itself, which also applies any pending edit in another site's file: before running this block,
confirm with the server's owner, as before step 9's reload, that nobody has one.

```sh
D=$(/opt/control-plane/deploy/scripts/env-value.sh PANEL_DOMAIN) || D=
certbot certificates 2>/dev/null | grep 'Certificate Name' | tee /root/panel-certs-before.txt
if [ -z "$D" ]; then
  echo "STOP: PANEL_DOMAIN could not be read (the line above says why). certbot was NOT run."
elif [ "$(readlink /etc/nginx/sites-enabled/control-plane-panel.conf)" != /etc/nginx/sites-available/control-plane-panel.conf ] \
  || [ ! -e /etc/nginx/sites-available/control-plane-panel.conf ]; then
  echo "STOP: the panel's nginx site is not enabled (or its link points elsewhere, or its file is missing); finish step 9 first. certbot was NOT run."
else
  certbot --nginx -d "$D" --redirect
fi
```

certbot runs only while the panel's own site is enabled, by a link that points exactly to the panel's own file in
`sites-available`, and that file exists: without it, certbot could choose another site's server block for this name and edit that file. If
you see `STOP: ...`, do step 9 again (with its checks) before this step.

certbot may ask for an email or the terms only if this server never used it before (answer them); it must not ask
which names to include (`-d` names exactly one). Do **not** add `--hsts`: the panel sends HSTS itself, once.

**You should see:** `Successfully deployed certificate for panel.<ip-dashed>.sslip.io to
/etc/nginx/sites-enabled/control-plane-panel.conf` and `Congratulations!`. certbot edits **only** that file (it adds the
443 listener, the certificate lines and the HTTP-to-HTTPS redirect), tests nginx and reloads it itself. Then:

```sh
nginx -t 2>&1 | tail -1
certbot certificates 2>/dev/null | grep 'Certificate Name' | diff /root/panel-certs-before.txt -
/root/panel-sites-check.sh | diff /root/panel-sites-before.txt - && echo "OTHER SITES UNCHANGED"
systemctl list-timers certbot.timer --no-pager | grep -c certbot
```

**You should see:** `test is successful`; exactly one added line, `> Certificate Name: panel.<ip-dashed>.sslip.io`;
`OTHER SITES UNCHANGED`; `1` (the existing renewal timer renews this certificate too; nothing to add).

If certbot fails (for example a rate limit), it changes nothing: the site stays on HTTP only until you run it again.
The panel refuses to work over plain HTTP, so nobody can sign in meanwhile.

### The image registry (before the first deploy through the panel)

The registry (`zot`) starts with the stack and needs nothing here until a client server pulls from it. Then add one
more nginx site, exactly like step 9, from `deploy/nginx/registry.conf.template` (its own file, its own certificate,
no IP allowlist, only `/v2/`, at most 1 MB per request, and a per-address rate limit of 10 requests a second with a
burst of 40):

The file holds the hop secret too: root only.

```sh
cd /opt/control-plane
if REGISTRY_DOMAIN=$(deploy/scripts/env-value.sh REGISTRY_DOMAIN) \
   && PORT=$(deploy/scripts/env-value.sh PANEL_LOCAL_PORT 8090) \
   && . deploy/scripts/lib/env-file.sh && env_read deploy/.env PANEL_PROXY_SECRET && SECRET="$ENV_VALUE" && [ -n "$SECRET" ] \
   && (umask 077; REGISTRY_DOMAIN="$REGISTRY_DOMAIN" PANEL_LOCAL_PORT="$PORT" PANEL_PROXY_SECRET="$SECRET" \
       envsubst '${REGISTRY_DOMAIN} ${PANEL_LOCAL_PORT} ${PANEL_PROXY_SECRET}' < deploy/nginx/registry.conf.template \
       > /etc/nginx/sites-available/control-plane-registry.conf) \
   && chmod 600 /etc/nginx/sites-available/control-plane-registry.conf \
   && ln -s /etc/nginx/sites-available/control-plane-registry.conf /etc/nginx/sites-enabled/control-plane-registry.conf \
   && nginx -t; then
  systemctl reload nginx
  certbot --nginx -d "$REGISTRY_DOMAIN"
  curl -sS -o /dev/null -w '%{http_code}\n' "https://$REGISTRY_DOMAIN/v2/"
else
  echo "STOP: REGISTRY_DOMAIN or PANEL_PROXY_SECRET in deploy/.env is missing or malformed, or nginx -t failed; nginx was not reloaded"
fi
unset SECRET ENV_VALUE
```

**You should see:** `test is successful`, certbot's `Successfully deployed certificate`, then `401` (Zot asks for a
password). Neither registry volume is backed up (deploy/RESTORE.md). To undo: remove the symlink and the file,
`nginx -t && systemctl reload nginx`, and `certbot delete --cert-name "$REGISTRY_DOMAIN"`.

### The agents' report host (before the first agent)

The agents post their reports to `HOOKS_DOMAIN` (step 5). The panel's edge already serves it; nothing here is needed
until the first server's agent is installed (deploy/ONBOARDING-FIRST-SERVER.md step 5), and that step needs this one
first. Add one more nginx site, exactly like step 9, from `deploy/nginx/hooks.conf.template`: its own file, its own
certificate, no IP allowlist (agents report from their servers' addresses; the panel checks each report's source
against the server's recorded address), only `/hooks/report/` and `/hooks/monthly/` (everything else 404), at most
64 KB per request (the edge allows 64 KB for a report, 32 KB for a monthly report), and a per-address rate limit of 2
requests a second with a burst of 20.

The file holds the hop secret too: it is created readable by root only, and the secret travels in the environment,
never on a command line.

```sh
cd /opt/control-plane
D=$(deploy/scripts/env-value.sh HOOKS_DOMAIN) \
&& PORT=$(deploy/scripts/env-value.sh PANEL_LOCAL_PORT 8090) \
&& . deploy/scripts/lib/env-file.sh && env_read deploy/.env PANEL_PROXY_SECRET && SECRET="$ENV_VALUE" && [ -n "$SECRET" ] \
&& test ! -e /etc/nginx/sites-available/control-plane-hooks.conf \
&& (umask 077; HOOKS_DOMAIN="$D" PANEL_LOCAL_PORT="$PORT" PANEL_PROXY_SECRET="$SECRET" \
     envsubst '${HOOKS_DOMAIN} ${PANEL_LOCAL_PORT} ${PANEL_PROXY_SECRET}' \
     < deploy/nginx/hooks.conf.template > /etc/nginx/sites-available/control-plane-hooks.conf) \
&& chmod 600 /etc/nginx/sites-available/control-plane-hooks.conf \
&& grep -E '^\s*(server_name|proxy_pass|location)' /etc/nginx/sites-available/control-plane-hooks.conf \
&& grep -c 'X-Panel-Proxy-Secret "[0-9a-f]\{64\}";' /etc/nginx/sites-available/control-plane-hooks.conf \
&& ln -s /etc/nginx/sites-available/control-plane-hooks.conf /etc/nginx/sites-enabled/control-plane-hooks.conf \
&& nginx -t
```

**You should see:** `server_name hooks.panel.<ip-dashed>.sslip.io;`, the three `location` lines (`= /hooks/report/`,
`= /hooks/monthly/`, `/`) with `proxy_pass http://127.0.0.1:<PORT>/hooks/report/;` and `.../hooks/monthly/;` under
the first two, `2` (the hop secret lines; the value is not printed), then `test is successful`. **If the test failed**, undo without reloading anything:
`rm -f /etc/nginx/sites-enabled/control-plane-hooks.conf /etc/nginx/sites-available/control-plane-hooks.conf`, then
send the error lines to the developer.

**Only if the test is successful**: first check with the server's owner that nobody has pending nginx edits in another
site's file (the reload and certbot both apply them too), then reload, add the certificate (this name only) and check:

```sh
D=$(/opt/control-plane/deploy/scripts/env-value.sh HOOKS_DOMAIN) || D=
if [ -z "$D" ]; then
  echo "STOP: HOOKS_DOMAIN could not be read (the line above says why). Nothing was reloaded."
elif [ "$(readlink /etc/nginx/sites-enabled/control-plane-hooks.conf)" != /etc/nginx/sites-available/control-plane-hooks.conf ] \
  || [ ! -e /etc/nginx/sites-available/control-plane-hooks.conf ]; then
  echo "STOP: the hooks site is not enabled (or its link points elsewhere); do the block above first. Nothing was reloaded."
else
  nginx -t && systemctl reload nginx && systemctl is-active nginx \
  && certbot --nginx -d "$D" --redirect
fi
nginx -t 2>&1 | tail -1
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "https://$D/hooks/report/"
curl -sS -o /dev/null -w '%{http_code}\n' "https://$D/"
/root/panel-sites-check.sh | diff /root/panel-sites-before.txt - && echo "OTHER SITES UNCHANGED"
```

certbot runs only while the hooks site is enabled by a link to its own file, so it cannot edit another site's block
for this name. If you see `STOP: ...`, do the block above again (with its checks).

**You should see:** `test is successful` and `active`; certbot's `Successfully deployed certificate for
hooks.panel.<ip-dashed>.sslip.io to /etc/nginx/sites-enabled/control-plane-hooks.conf`; `test is successful`; `401`
(no token: the panel refuses the report; a `421` instead means the hop secret in the site file does not match
`deploy/.env`); `404`; `OTHER SITES UNCHANGED`.

**To undo** (the same tested reload; again, ask the server's owner first). Every agent's reports then fail, and their
servers show as silent, until the site is back:

```sh
rm -f /etc/nginx/sites-enabled/control-plane-hooks.conf
nginx -t && systemctl reload nginx && rm -f /etc/nginx/sites-available/control-plane-hooks.conf
certbot delete --cert-name "$(/opt/control-plane/deploy/scripts/env-value.sh HOOKS_DOMAIN)"
```

**You should see:** `test is successful`, then `Deleted all files relating to certificate
hooks.panel.<ip-dashed>.sslip.io.`

## 11. Create the first Owner

```sh
cd /opt/control-plane
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml exec backend python manage.py create_owner --email <your-email> --name "<Your Name>"
```

It asks for a password twice (12+ characters; not shown while you type).

**You should see:** `Open this single-use link and enter your email and password to enrol TOTP:` and a link starting
with `https://panel.<ip-dashed>.sslip.io/enrol#`. Open it on your computer within 30 minutes, sign in, scan the QR
code, save the recovery codes in your password manager. Then `clear && tmux clear-history`.

## 12. Verify

On the server:

```sh
cd /opt/control-plane
if D=$(deploy/scripts/env-value.sh PANEL_DOMAIN); then
  curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' "http://$D/"
  curl -sS "https://$D/api/health/"; echo
  for u in / /api/health/; do curl -sSI "https://$D$u" | grep -ciE '^strict-transport-security:'; done
  curl -sSI "https://$D/" | grep -iE '^(strict-transport-security|content-security-policy):' | cut -c1-80
  docker build -q --target build -t control-plane-spa-build frontend >/dev/null && \
    docker run --rm control-plane-spa-build node scripts/verify-spa.mjs --url "https://$D/" --edge | cut -c1-70
  docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml exec backend python manage.py verify_audit_chain
fi
```

**You should see**, line by line:

- `301 https://panel.<ip-dashed>.sslip.io/` (certbot's redirect from HTTP)
- `{"status":"ok"}`
- `1` and `1` (HSTS exactly once on the page and on the API)
- `strict-transport-security: max-age=300` and `content-security-policy: default-src 'self'; script-src 'self'; ...`
- `SPA check passed (static and live through the edge).`
- `audit chain OK: <n> events checked, last seq <n>`

**The real client address.** On your computer, `curl -4 https://ifconfig.me; echo` prints your public address. Sign in
to the panel once from that computer, then on the server:

```sh
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml exec backend python manage.py shell -c "from audit.models import AuditEvent; [print(e.action, e.ip) for e in AuditEvent.objects.order_by('-seq')[:3]]"
```

**You should see:** your sign-in with **your public address** (the one ifconfig.me printed). If it shows `127.0.0.1`,
`172.30.247.1` or any other `172.` / `10.` address, **stop and tell the developer**: the login lockout would then treat
every visitor as one address.

Then **from your computer** (not the server), check that nothing of the panel answers from outside:

```sh
PORT=8090   # or the PANEL_LOCAL_PORT you set in step 5
for p in $PORT 5432 6379 8000 8080; do nc -vz -w 5 <server-ip> $p; done
```

**You should see:** five failures (`timed out` or `refused`). If any says `succeeded`, stop the panel
(`docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml down`, no `-v`) and ask for help.

## 13. Store the audit anchor off the server

Now, then **weekly** and after every important change:

```sh
cd /opt/control-plane
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml exec backend python manage.py audit_anchor
```

**You should see:** one line, `seq=<n> at=<UTC time> head=<64 hex characters>`. Add it to the note "control plane audit
anchors" in your password manager (add each new line, never replace old ones). It must not live only on this server.

## 14. Daily backup

`deploy/scripts/backup.sh` reads `PANEL_MODE=proxy` from `deploy/.env` and backs up the panel's own database only. Its
files go to `/var/backups/control-plane`, which no other system uses. Once by hand:

```sh
/opt/control-plane/deploy/scripts/backup.sh; echo "exit $?"
ls -l /var/backups/control-plane/
```

**You should see:** `backup: OK /var/backups/control-plane/control-plane-<time>.dump (..., verified; ...)`, `exit 0`,
and the file with `-rw-------`. Then every night at 02:30, as a new cron file of its own:

```sh
test ! -e /etc/cron.d/control-plane-backup && cat > /etc/cron.d/control-plane-backup <<'EOF'
# Daily database backup of the control plane (deploy/scripts/backup.sh). Exit codes are in the script's header.
30 2 * * * root /opt/control-plane/deploy/scripts/backup.sh >> /var/log/control-plane-backup.log 2>&1
EOF
chmod 644 /etc/cron.d/control-plane-backup && tail -1 /etc/cron.d/control-plane-backup
```

**You should see:** the `30 2 * * * root ...` line. The next morning `tail -1 /var/log/control-plane-backup.log` must
show `backup: OK`. Copying backups off the server, and the restore drill: as in `deploy/RUNBOOK.md` step 16 and
`deploy/RESTORE.md` (which says how to add the proxy file to its commands).

## 15. After one week of working HTTPS: raise HSTS

```sh
cd /opt/control-plane
if D=$(deploy/scripts/env-value.sh PANEL_DOMAIN); then
  sed -i 's/^DJANGO_HSTS_SECONDS=.*/DJANGO_HSTS_SECONDS=31536000/' deploy/.env
  docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml up -d
  for u in / /api/health/; do curl -sSI "https://$D$u" | grep -i '^strict-transport-security'; done
fi
```

**You should see:** `strict-transport-security: max-age=31536000` twice. Update your offline copy (step 6). HSTS covers
only the panel's own hostname (never `includeSubDomains`, never `preload`), so the other sites are not affected.

## 16. Updating to a new commit

You are given a new `<commit>` (merged, CI green). Each part runs only if the one before succeeded:

```sh
cd /opt/control-plane && deploy/scripts/backup.sh \
&& git fetch origin && git checkout --detach <commit> && git log -1 --format='%H %s' \
&& deploy/scripts/check-env.sh \
&& docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml build \
&& docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml run --rm migrate \
&& docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml up -d \
&& echo "UPDATE DONE" || echo "UPDATE STOPPED: read the last lines above"
sleep 60; docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
```

**You should see:** `backup: OK ...`, the new hash, `OK` from check-env, the build, migrations, `UPDATE DONE`, then
the services as in step 7 (ports only `127.0.0.1:<PORT>->8090/tcp`). Run step 12 again. The nginx site and the
certificate need nothing: they do not change with the panel's code. If the developer says a commit changed
`deploy/nginx/panel.conf.template`, they will give you the exact steps. The first such change is "Receipts above 1 MB"
below.

**A panel installed before the hop secret existed** (its nginx site has no `X-Panel-Proxy-Secret` line): run the update
block above once. It stops at check-env (`FIX: PANEL_PROXY_SECRET is required with PANEL_MODE=proxy`, then `UPDATE
STOPPED`): the new code, with `deploy/scripts/add-proxy-secret.sh`, is now checked out, and the running services and the
database are unchanged. Then do "The hop secret on an installed panel" below, which ends by running the same update
again.

### The hop secret on an installed panel

Once, on a panel that already runs in proxy mode, in this order: the secret into `deploy/.env`, then into nginx (the old
edge simply passes the extra header on, so nothing breaks meanwhile), then the update that makes the edge require it.
`add-proxy-secret.sh` comes with the update's commit, so a panel installed before it first runs the update block once
and lets it stop at check-env (`UPDATE STOPPED`, nothing running changed; the paragraph above); steps 1 and 2 then use
the checked-out script. certbot already edited the panel's site file, so the line is **added** to it (after the
`X-Forwarded-Proto` line, in each `location` that proxies to the panel), not rendered again.

1. The secret (as in step 5; it is never shown):
   ```sh
   cd /opt/control-plane
   deploy/scripts/add-proxy-secret.sh && deploy/scripts/check-env.sh
   ```
   **You should see:** `Added (value not shown): PANEL_PROXY_SECRET`, then `OK: ...`. Make a new offline copy of
   `deploy/.env` (step 6).
2. Into the panel's nginx site (and the registry's, if you installed it), each file kept root-only, with a backup copy
   kept outside `sites-enabled`:
   ```sh
   cd /opt/control-plane
   for f in /etc/nginx/sites-available/control-plane-panel.conf /etc/nginx/sites-available/control-plane-registry.conf; do
     [ -e "$f" ] || continue
     if grep -q 'X-Panel-Proxy-Secret' "$f"; then echo "ALREADY THERE: $f"; continue; fi
     cp -p "$f" "/root/$(basename "$f").before-hop-secret" && chmod 600 "$f" "/root/$(basename "$f").before-hop-secret" \
     && . deploy/scripts/lib/env-file.sh && env_read deploy/.env PANEL_PROXY_SECRET && SECRET="$ENV_VALUE" && [ -n "$SECRET" ] \
     && SECRET="$SECRET" awk '{ print } /^[[:space:]]*proxy_set_header X-Forwarded-Proto \$scheme;/ {
          match($0, /^[[:space:]]*/); printf "%sproxy_set_header X-Panel-Proxy-Secret \"%s\";\n", substr($0, 1, RLENGTH), ENVIRON["SECRET"] }' \
          "/root/$(basename "$f").before-hop-secret" > "$f" \
     && echo "$f: $(grep -c 'X-Panel-Proxy-Secret "[0-9a-f]\{64\}";' "$f") line(s), mode $(stat -c %a "$f")"
   done
   nginx -t
   ```
   **You should see:** for the panel's file `1 line(s), mode 600` (the registry's too, if installed), then `test is
   successful`. Only then, after checking with the server's owner as in step 9 that nobody has pending nginx edits in
   another site's file:
   ```sh
   nginx -t && systemctl reload nginx && systemctl is-active nginx
   ```
   **You should see:** `test is successful`, then `active`. If `nginx -t` failed, put each file back without reloading:
   `cp -p /root/control-plane-panel.conf.before-hop-secret /etc/nginx/sites-available/control-plane-panel.conf` (and
   the same for the registry's), then `nginx -t`, and send the error lines to the developer.
3. The update to the commit you were given (the block above; the same commit again if it stopped at check-env), then the checks of step 7's last three lines and step 12.
   The loopback port must now say `without the hop secret: 421`, and `https://<domain>/` must work as before. Then
   `rm /root/control-plane-*.conf.before-hop-secret`.

To **rotate** the secret later (the panel's file holds it twice once "Receipts above 1 MB" below is done): delete the `PANEL_PROXY_SECRET=` line from `deploy/.env`, run
`deploy/scripts/add-proxy-secret.sh`, replace the value in each site file as in 2 (remove the old line first), reload
nginx, then `docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml up -d edge`. Requests fail with 421
between the nginx reload and the edge's restart (seconds).

### Receipts above 1 MB on an installed panel

Once, after the update that contains the receipts of expenses and of payments (again, if you ran it when only expenses
had them: it then widens that one line). The edge comes with the update. The panel's live nginx site file
does not: it was rendered at install and certbot edited it since. Until this is done, nginx refuses a receipt above
1 MB with 413; smaller ones work. The command adds one `location`, for the receipt upload only: a copy of the file's own
`location /` with a 6 MB limit. Every other route keeps 1 MB. The file holds the hop secret: it stays root-only and
nothing of it is printed.

```sh
F=/etc/nginx/sites-available/control-plane-panel.conf; B=/root/control-plane-panel.conf.before-receipts
if grep -q '(expenses|payments)' "$F"; then echo "ALREADY THERE"; elif grep -q '/receipts/' "$F"; then
  cp -p "$F" "$B" && chmod 600 "$F" "$B" \
  && sed 's#\^/api/finance/expenses/\[#^/api/finance/(expenses|payments)/[#' "$B" > "$F" \
  && if grep -q '(expenses|payments)' "$F"; then echo "WIDENED"; else echo "NOT CHANGED: the line was edited by hand"; fi
else
  cp -p "$F" "$B" && chmod 600 "$F" "$B" \
  && awk '
    $1 == "location" && $2 == "/" && $3 == "{" { inside = 1; own = $0 "\n"
      print "    location ~ \"^/api/finance/(expenses|payments)/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/receipts/$\" {"
      print "        client_max_body_size 6m;"; next }
    inside { own = own $0 "\n"; print; if ($1 == "}") { inside = 0; printf "\n%s", own }; next }
    { print }' "$B" > "$F" \
  && echo "$(grep -c '/receipts/' "$F") upload location, $(grep -c 'client_max_body_size 6m;' "$F") limit of 6m, mode $(stat -c %a "$F")"
fi
nginx -t
```

**You should see:** `1 upload location, 1 limit of 6m, mode 600` (or `WIDENED`; at `NOT CHANGED`, stop and
send that line to the developer), then `test is successful`. If not, put the file back
without reloading: `cp -p /root/control-plane-panel.conf.before-receipts
/etc/nginx/sites-available/control-plane-panel.conf`, then `nginx -t`, and send the error lines to the developer. Only
if it is, after checking with the server's owner as in step 9 that nobody has pending nginx edits in another site's file:

```sh
nginx -t && systemctl reload nginx && systemctl is-active nginx
```

Then check it (nothing is signed in, so nothing is stored):

```sh
D=$(/opt/control-plane/deploy/scripts/env-value.sh PANEL_DOMAIN)
head -c 5000000 /dev/zero > /tmp/5mb; head -c 2000000 /dev/zero > /tmp/2mb
send() { curl -sS -o /dev/null -w "$1 %{http_code}\n" -X POST -H 'Content-Type: application/octet-stream' --data-binary "@$2" "https://$D$3"; }
send "receipt upload, 5 MB:" /tmp/5mb /api/finance/expenses/00000000-0000-4000-8000-000000000042/receipts/
send "another route, 2 MB:" /tmp/2mb /api/finance/expenses/
rm -f /tmp/5mb /tmp/2mb
```

**You should see:** `receipt upload, 5 MB: 403` (it got through to the panel, which refuses a request with no session)
and `another route, 2 MB: 413`. A `413` on the first line means the new `location` is not loaded, or the edge was not
updated. Then `rm /root/control-plane-panel.conf.before-receipts`.

`UPDATE STOPPED` and going back: as in `deploy/RUNBOOK.md` step 18, with both `-f` files in every compose command.

If it stopped at **check-env** (`FIX: ...` lines), the new code is already checked out, including the new
`deploy/scripts/backup.sh`, which refuses a `PANEL_MODE` line it could misread (exit 2). Fix each named line
(`nano deploy/.env`) and run `deploy/scripts/check-env.sh` until it says `OK` **before the next nightly backup runs**
(step 14's cron), then run the update block again. After the first update past PR #24, run `deploy/scripts/check-env.sh`
once even if the update finished: a hand-edited line it used to accept may now be reported.

## 17. Reading logs

```sh
cd /opt/control-plane
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml ps
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml logs --tail 100 backend
docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml logs --since 1h
grep -F 'panel.<ip-dashed>.sslip.io' /var/log/nginx/access.log | tail -20
```

## 18. Removing the panel completely (the other systems stay as they are)

Only with the owner's written approval. **This deletes the panel's database**: take a backup and copy it off the server
first (step 14), and keep your offline `deploy/.env`. Each block names only the panel's own things.

1. The nginx site, tested before the reload. First check with the server's owner that nobody has pending nginx edits
   in another site's file: a reload applies them too.
   ```sh
   rm -f /etc/nginx/sites-enabled/control-plane-panel.conf
   nginx -t && systemctl reload nginx && rm -f /etc/nginx/sites-available/control-plane-panel.conf
   ```
   **You should see:** `test is successful`. (If it is not, put the symlink back with
   `ln -s /etc/nginx/sites-available/control-plane-panel.conf /etc/nginx/sites-enabled/` and ask for help.)
2. The certificate, this domain only (after the site is gone, so nginx never points at a missing file):
   ```sh
   certbot delete --cert-name panel.<ip-dashed>.sslip.io
   ```
   **You should see:** `Deleted all files relating to certificate panel.<ip-dashed>.sslip.io.`
3. The containers, the panel's networks and volumes, and the images it built:
   ```sh
   cd /opt/control-plane
   docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml down -v --rmi local
   docker rmi control-plane-spa-build 2>/dev/null; true
   docker compose ls -a | grep -F control-plane-panel || echo "panel project gone"
   ```
   **You should see:** the panel's containers, networks (`control-plane-panel-*`) and volumes (`control-plane-panel_*`)
   `Removed`, then `panel project gone`. Never run `docker system prune` or `docker volume prune` here: they would
   touch the other systems.
4. The schedule, the backups (after you copied them off), the code and the helper files:
   ```sh
   rm -f /etc/cron.d/control-plane-backup /var/log/control-plane-backup.log
   rm -rf /var/backups/control-plane /opt/control-plane
   rm -f /root/panel-sites-check.sh /root/panel-sites-before.txt /root/panel-certs-before.txt
   ```
5. The deploy key: delete `/root/.ssh/control_plane_deploy` and `.pub`, remove the `Host github-control-plane` block from
   `/root/.ssh/config` with `nano` (only those five lines), and delete the key on GitHub (Settings → Deploy keys).
6. Check the other systems:
   ```sh
   nginx -t 2>&1 | tail -1; systemctl is-active nginx
   ```
   **You should see:** `test is successful` and `active`, and every other site answering as before.

## 19. When something fails

| Where | What you see | What to do |
| --- | --- | --- |
| step 2 | `nginx -t` fails before you changed anything | stop; the server's nginx was already broken; tell its owner |
| step 2 | `STOP: compose ... older than 2.24.4` | stop; do not upgrade Docker on a shared server yourself; tell its owner |
| step 2 | `STOP: real_ip directives found` | stop; the client address could be forged through nginx; tell the developer |
| step 2 | `STOP: nginx -T failed` | stop; the real_ip check could not run; tell the server's owner |
| step 2 | the port (8090 by default) or the subnet in use | pick a free port / `/24` as step 2 says, set it in step 5 |
| step 3 | `Permission denied (publickey)` on clone | the deploy key is not on GitHub or was pasted wrong |
| step 5 | `FIX: ...` lines | fix each named variable in `nano deploy/.env`, run the check again |
| steps 7, 9, 10, 12, 15 | `STOP: PANEL_DOMAIN in ...` or `STOP: PANEL_LOCAL_PORT in ...` | nothing else in that block ran. The message names the problem (written twice, leading spaces or `export`, quotes, Windows line endings, a comment after the value, a port that is not 1000 to 65535): one plain line (`sed -i 's/\r$//' deploy/.env` removes Windows line endings), run `deploy/scripts/check-env.sh`, then the block again |
| step 7 | build `Killed` or exit 137 | not enough free memory: ask before adding swap on a shared server |
| step 7 | `port is already allocated` / `Pool overlaps` | `down` (no `-v`), another port or subnet (step 2), repeat step 7 |
| step 7 | a service `Restarting` or `unhealthy` | `docker compose -f deploy/compose.prod.yml -f deploy/compose.proxy.yml logs --tail 50 <service>` |
| step 8 | `proxies 1` | `PANEL_MODE`/the second `-f` file is missing: you started compose.prod.yml alone; `down` it (no `-v`) and redo step 7 |
| step 9 | `nginx -t` fails | the undo block in step 9; nothing was reloaded |
| step 9 | `502 Bad Gateway` | the panel is not running on `127.0.0.1:$PORT` (`PANEL_LOCAL_PORT`, default 8090): step 7's `ps` and `ss` |
| step 7, 9, 12 | `421` / `Misdirected Request` through nginx | nginx does not send the hop secret, or a different one: the site file's `X-Panel-Proxy-Secret` line must hold `PANEL_PROXY_SECRET` of `deploy/.env` (step 9; "The hop secret on an installed panel") |
| step 7 | `without the hop secret: 200` | stop: the edge does not check the secret; tell the developer |
| step 10 | `STOP: the panel's nginx site is not enabled` | certbot did not run; redo step 9, then step 10 |
| step 10 | certbot error | it changed nothing; read its message (DNS, rate limit); try again later |
| step 12 | your sign-in shows `127.0.0.1` or a `172.` address | stop; tell the developer (the lockout would key on the proxy) |
| step 12 | `SPA check failed` or HSTS count not `1` | send the printed lines to the developer; never add headers in nginx |
| step 14 | `backup:` exit 2/3/4/5 | as in `deploy/RUNBOOK.md` step 21, with both `-f` files |
| any | disk full | `df -h`, `docker system df`; ask before deleting anything: the cache and images are shared with the other systems |
