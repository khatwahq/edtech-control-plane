# Onboarding the first real server

For the owner. It brings one client server that already runs the platform under the panel's watch: its record in the
panel and the outside probe; the agent's reports on Fleet status (step 5); later (step 4, skipped for now) the
`edtech-ops` user.

**Nothing here was run against a real host.** Claude Code and CI never run it. Only you run it, by hand, at the places
named in each step. The panel's SSH channel (phase 3e) has no page or job yet, so the panel connects to nothing on the server: every
server-side command below is yours, in your own root shell.

Words used below:

- **the panel**: the control plane at `https://panel.khatwahq.com` (deploy/RUNBOOK.md, appendix "panel.khatwahq.com").
- **the server**: the client's VPS that runs the platform. **`<server-ip>`**: its public IPv4 address.
- **`<panel-ip>`**: the panel VPS's public IPv4 address (the address the panel's probe and, later, its SSH come from).
- **`<domain>`**: the client's platform domain, for example `example.org` (the platform serves `<domain>`,
  `www.<domain>`, `api.<domain>` and `dashboard.<domain>`). **`<slug>`**: the client's short name in the panel.
- **`<app-dir>`**: the platform's directory on the server (where its compose file and `.env.prod` are).
- **`<backup-dir>`**: the directory the server's nightly backup cron writes to (its `BACKUP_DIR`).
- **`<tag>`**: the platform release tag installed on the server (for example `v1.2.0`).

Before you start: the panel is installed and verified (RUNBOOK steps 1 to 16), you are signed in as an Owner, and the
server answers on its domain today.

---

## 1. Check the server from the outside (your computer)

From a checkout of this repository on your computer (any recent commit):

```sh
deploy/scripts/check-target.sh <domain> <server-ip>
```

It is read-only: DNS queries, TLS handshakes to `<server-ip>` and one `GET https://api.<domain>/api/health/` without
any credential, exactly what the panel's probe will do (docs/design/observability.md §2.1).

**You should see:** for each of the four names an `OK   dns ... A <server-ip>` line and an
`OK   tls ... certificate verifies, valid until <date>` line, then `OK   health ...` and
`check-target: PASSED (<domain> at <server-ip>)`, exit 0. A `WARN tls ... expires within 14 days` line is allowed, but
renew the certificate on the server first (certbot).

**If it fails:** each `FAIL` line names the name and the check. `dns` = fix the A record at the DNS provider (the probe
connects to `<server-ip>` only, but the platform's users need the records). `tls` = the server's certificate does not
cover that name. `health` = the platform's API is not answering. Fix the server before going on; the panel would only
show the same failures.

## 2. Add the client in the panel (browser)

Panel → **Clients** → **Create client**:

- **Name**, **Slug** (`<slug>`; it cannot change later), **Kind** `customer`.
- **Domain**: `<domain>`, lower case, without `https://`. This is the probe's target name: it checks `<domain>`,
  `api.<domain>` and `dashboard.<domain>` (and the certificate's four names once a day).
- Support and contract dates if you have them. **Notes**: never a password or a key.

**You should see:** the client in the list with status `Active`.

## 3. Add the server in the panel (browser)

Panel → **Servers** → **Create server**:

- **Label** (lower case, for example `<slug>-1`), provider, region, plan, size, renewal date.
- **Address**: `<server-ip>` (under "Address and SSH host key"). An IP address only: the probe never looks a name up, so a changed DNS record cannot send it
  elsewhere (a host name is refused).
- **Client**: the client of step 2. **Status**: leave `planned`.
- **SSH host-key fingerprint (public)**: the server's ED25519 fingerprint, `SHA256:...`. Read it on the server
  (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`, in your root shell or the provider's console), never only from a
  network scan. You can add it later with **Edit** while the server is still `planned`.
- Save.

Then move the status forward with **Edit**: `planned` → `provisioned` → `ready`. From `ready` on, the probe runs every
minute.

**You should see:** within about two minutes, **Fleet status** shows the server's row with its **Reachability**
answering (no down alert in **Worst alert**). **Last report** stays empty until step 5. Within a day, the daily TLS
check has read the certificate's days left. If the server shows as down: its
`<server-ip>` or the client's domain is wrong (step 1 must pass), or the server's firewall drops the panel's address.

From `provisioned` on, the address and host key change only with `servers.set_host_key` and a fresh authenticator code
(**Change address or host key**).

## 4. Create the `edtech-ops` user on the server (SKIPPED until the panel's bootstrap flow ships)

The panel will later reach the server as `edtech-ops`, a user whose key can only run `deploy.sh`
(platform docs/EDTECH_OPS.md). The platform's `edtech-ops-setup.sh` creates it; it is idempotent (a second run reports
`changed: 0`). It must come from the same release as the server's `deploy.sh`.

**Decision (Supervisor for Moataz, 2026-12-07): skip this step until the panel's bootstrap flow ships.** The panel's
SSH channel (3e) is merged and generates the panel's own key for each server (`manage.py ssh_key generate`, in the
ssh-worker), but it has no page and no bootstrap flow yet, so nothing in the panel uses the `edtech-ops` user. No
interim key is made on the panel VPS. Nothing else in this document needs this step; go on with step 5.

The procedure below is kept for reference only. **Do not run it now**: it will be rewritten for the panel's own key
when the bootstrap flow ships.

a) On the **panel VPS**, as root (the private key never leaves it; the public key is not a secret):

```sh
install -d -m 700 /root/.ssh
test -f /root/.ssh/edtech-ops-<slug> || ssh-keygen -t ed25519 -N "" -C "control plane -> <slug> (edtech-ops)" -f /root/.ssh/edtech-ops-<slug>
cat /root/.ssh/edtech-ops-<slug>.pub
```

**You should see:** one line starting with `ssh-ed25519 `. Copy that line (only the `.pub` one).

b) On the **server**, as root, in tmux, with the three files from the platform repository at `<tag>`
(`scripts/server/edtech-ops-setup.sh`, `scripts/server/deploy.sh`, `scripts/server/edtech-ops-dispatch`, copied side by
side into a new empty directory, for example with `git show <tag>:scripts/server/<file>` on your computer and `scp`):

```sh
cd /root/edtech-ops-<tag>            # the directory with the three files
sha256sum edtech-ops-setup.sh deploy.sh edtech-ops-dispatch   # compare with the same command on your computer
printf '%s\n' '<the ssh-ed25519 line from a)>' > /root/control-plane-<slug>.pub
bash edtech-ops-setup.sh --pubkey /root/control-plane-<slug>.pub --app-dir <app-dir> --backup-dir <backup-dir> --from <panel-ip> --stage uat
bash edtech-ops-setup.sh --pubkey /root/control-plane-<slug>.pub --app-dir <app-dir> --backup-dir <backup-dir> --from <panel-ip> --stage uat
```

`--stage uat` marks a server of a client that is not live yet: go-live needs it to remove the demo data. For a live
client's server write `--stage live` instead. A release whose setup does not know the flag stops with `unknown
argument`: take a newer release.

**You should see:** the first run lists what it created and reloads sshd after its own `sshd -t` and `sshd -T` checks;
the second run reports `changed: 0`. Your own login (`deploy`) works exactly as before: check it now from a **second**
terminal (`ssh deploy@<server-ip>`, then `sudo -i` with its password) before you close the first one.

**If it fails:** it prints `edtech-ops-setup: <reason>` and exits 1; when its sshd check fails it reverts its sshd
drop-in itself. Do not edit its files by hand; send the printed line to the developer.

c) Back on the **panel VPS**, as root, check the forced command (two connections, ten seconds apart, as WORKFLOWS.md §4
step 7 does):

```sh
ssh -i /root/.ssh/edtech-ops-<slug> -o IdentitiesOnly=yes edtech-ops@<server-ip> id; echo "exit $?"
sleep 10
ssh -i /root/.ssh/edtech-ops-<slug> -o IdentitiesOnly=yes edtech-ops@<server-ip> "deploy v0.0.0 --dry-run"; echo "exit $?"
```

On the first connection, check the host-key fingerprint ssh asks you to accept against the one you recorded in step 3.

**You should see:** `exit 126` for `id` (refused by the dispatcher), and an exit code **other than 126** for the
`deploy ... --dry-run` line (the dispatcher passed it to `deploy.sh`, which refuses the unknown version itself).

## 5. The agent and its report token

The platform's reporting agent (A3), its token installer `report-token-install.sh` (A4) and its switch
`observability-setup.sh` (A5) are on the platform's `main` (platform docs/SERVER_CONTRACT.md §5.6 and
docs/EDTECH_OPS.md, `report-token install`), but **not in a release yet**: the platform's latest tag is `v1.2.0`, which
has no `reporting_agent`. This step needs the first platform release with `reporting_agent` (SERVER_CONTRACT.md §5.6
plans it as `v1.3.0`), deployed on the server. Until that release exists and the server runs it, skip this step; the
server shows on Fleet status from the outside probe alone. The panel does not deliver the token over SSH yet (that is O2b's token
delivery, and step 4 is skipped), so you carry it by hand, once, in this step.

**Do not issue a token unless you install the agent in the same sitting**: a live token with no report opens "agent
silent" (a warning after 15 minutes, critical after 60). Do every check under a) first; issue the token only at c).

Words used here: **`<HOOKS_DOMAIN>`** is the panel's `HOOKS_DOMAIN` (its `deploy/.env`), the agents' report host.
**`<server-id>`** is the server's id in the panel: **Servers** → the server → **Open the system status**; it is the
long id in the browser's address bar, `/fleet/servers/<server-id>/status` (a UUID such as
`0b6f1c2e-...`).

a) Checks, before any token exists:

- The panel's report host answers. On a panel on a **shared** server, its host nginx site comes first:
  deploy/RUNBOOK-shared-server.md, "The agents' report host (before the first agent)". Then, **on your Mac**:
  ```sh
  curl -sS -o /dev/null -w '%{http_code}\n' -X POST https://<HOOKS_DOMAIN>/hooks/report/
  ```
  **You should see:** `401` (no token). Anything else: stop here; the agent could not report either.
- **On the server (Linux), as root:** the server runs the first platform release with `reporting_agent` or a later
  one (see above), its `deploy.conf` names the app directory, and its backend has a stats secret the agent accepts:
  ```sh
  cat <app-dir>/.deploy/current_version
  grep -E '^APP_DIR=' /etc/edtech/deploy.conf
  grep -E '^INTERNAL_STATS_SECRET=' <app-dir>/backend/.env.prod | tail -n 1 | cut -d= -f2- | grep -cE '^[^[:space:]]{32,256}$'
  grep -E '^ALLOWED_HOSTS=' <app-dir>/backend/.env.prod
  ```
  **You should see:** that release's version or a later one; `APP_DIR=<app-dir>`; `1`; `ALLOWED_HOSTS=api.<domain>`.
  The count applies the agent's own rule (`^\S{32,256}$` in platform backend/reporting_agent/agent.py): 32 to 256
  characters with no space and no quote marks around them. If it prints `0`, the secret is missing, too short, too
  long, quoted or has a space in it; the agent would copy it as it is, refuse it and never start. Stop here and issue
  no token. **CHECK:** adding the secret to `backend/.env.prod` needs the platform's backend to be
  restarted; that procedure is not in the platform's docs yet.
- The release's files on the server. **On your Mac**, from a checkout of the platform repository:
  ```sh
  git archive --format=tar.gz -o edtech-agent-<tag>.tar.gz <tag> docker-compose.agent.yml scripts/server
  shasum -a 256 edtech-agent-<tag>.tar.gz
  scp edtech-agent-<tag>.tar.gz <you>@<server-ip>:
  ```
  `<tag>` is exactly the release the server runs (the version printed above); `<you>` is your own login on the server.
  **On the server (Linux), as root:**
  ```sh
  install -d -m 700 /root/edtech-agent-<tag>
  sha256sum ~<you>/edtech-agent-<tag>.tar.gz     # the same hash as shasum printed on your Mac
  tar -xzf ~<you>/edtech-agent-<tag>.tar.gz -C /root/edtech-agent-<tag>
  ```

b) **On the server (Linux), as root:** the agent's env file `/etc/edtech/agent.env`, root 0600, without the token. The
stats secret is copied from `backend/.env.prod` inside the shell (no command line, no screen); `<HOOKS_DOMAIN>`,
`<server-id>` and `<domain>` you type in:

```sh
test ! -e /etc/edtech/agent.env \
&& S=$(grep -E '^INTERNAL_STATS_SECRET=' <app-dir>/backend/.env.prod | tail -n 1 | cut -d= -f2-) \
&& (umask 077; printf '%s\n' \
     'EDTECH_REPORT_URL=https://<HOOKS_DOMAIN>/hooks/report/' \
     'EDTECH_SERVER_ID=<server-id>' \
     "INTERNAL_STATS_SECRET=$S" \
     'EDTECH_STATS_HOST=api.<domain>' > /etc/edtech/agent.env); unset S
stat -c '%U %a' /etc/edtech/agent.env
grep -oE '^[A-Z_]+=' /etc/edtech/agent.env
```

**You should see:** `root 600`, then the four names `EDTECH_REPORT_URL=`, `EDTECH_SERVER_ID=`,
`INTERNAL_STATS_SECRET=`, `EDTECH_STATS_HOST=` (the values are not printed). The URL is the whole report URL, `https`
only, with the trailing `/`; `EDTECH_STATS_HOST` is the platform's `ALLOWED_HOSTS` entry printed in a).
(`test ! -e` refuses to overwrite an existing file: if one is there, read it with `nano` and ask the developer.)

c) **In the panel (browser):** Panel → **Servers** → the server → **Report token** → **Issue token** (an Owner holding
`servers.secrets`, with a fresh authenticator code). The token (`<key id>.<secret>`) is shown **once**. Keep the dialog
open. Do not paste it into chat, a ticket, an email or a file on your computer.

d) **On the server (Linux), as root**, straight away. The token goes on the installer's standard input, never as an
argument: `read -rs` takes it without showing it and without writing it into the shell history. Paste it after the first
line and press Enter:

```sh
cd /root/edtech-agent-<tag>
read -rs T && printf '%s\n' "$T" | bash scripts/server/report-token-install.sh; unset T
bash scripts/server/observability-setup.sh on
bash scripts/server/observability-setup.sh status
```

**You should see:** `{"step":"report-token","status":"installed","agent":"not_enabled","exit_code":0}`; then
`checker installed; timer enabled`, `REPORTING_AGENT=on` and `OK: on (agent running at <tag>; ...)`; then
`switch:  REPORTING_AGENT=on`, `timer:   active / enabled`, `agent:   running` and `OK: status`.

If the installer prints `"status":"refused"` (exit 2), the pasted line was not exactly the token: run the `read` line
again. Any other `FAILED: ...` or `"status"` line: stop, send that line (it never holds the token) to the developer,
and revoke the token in the panel (**Revoke**) so it does not stay live and silent. `observability-setup.sh off`
undoes `on` (SERVER_CONTRACT.md §5.6).

e) **In the panel (browser):** click **I have installed it**, which drops the token from the page.

The agent's reports are accepted only from `<server-ip>` (the server's recorded address) and only while the server is
`ready` or in maintenance. A report from any other address is refused and opens a critical alert. Before you deploy a
release older than the first one with `reporting_agent` to this server, turn the agent off first (`observability-setup.sh off`, §5.6). When a new
release changes `docker-compose.agent.yml`, run `observability-setup.sh on` again from that release's files after
deploying it.

## 6. Verify on Fleet status (browser)

Panel → **Fleet status**.

**You should see** (after step 3): the server's row with **Reachability** answering and no down alert. **After step 5**
(once the agent exists): within two minutes a **Last report** under a minute old, CPU, memory and disk filled in, its system values on the server's status page
(**Servers** → the server → **Open the system status**), and no "agent silent" alert. The first backup row appears after
the server's next nightly backup.

If the row says the agent is silent: the token was not installed, or the agent cannot reach `hooks.panel.khatwahq.com`
(the server's outbound HTTPS). If reports are refused for the wrong source: the server's outbound address is not
`<server-ip>`; correct the server's record with **Change address or host key**.
