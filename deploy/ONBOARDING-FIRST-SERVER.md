# Onboarding the first real server

For the owner. It brings one client server that already runs the platform under the panel's watch: its record in the
panel and the outside probe; later (steps 4 and 5, skipped for now) the `edtech-ops` user and the agent's reports on
Fleet status.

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
interim key is made on the panel VPS. Nothing else in this document needs this step; go on with step 6 (step 5 is
skipped too).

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
bash edtech-ops-setup.sh --pubkey /root/control-plane-<slug>.pub --app-dir <app-dir> --backup-dir <backup-dir> --from <panel-ip>
bash edtech-ops-setup.sh --pubkey /root/control-plane-<slug>.pub --app-dir <app-dir> --backup-dir <backup-dir> --from <panel-ip>
```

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

## 5. The agent and its report token (SKIPPED until the platform's agent, A3 and A4, is released)

**Decision (Supervisor for Moataz, 2026-12-07): no report token is issued before the platform's agent (A3 and A4) is
released.** Skip this step today; the server shows on Fleet status from the outside probe alone.

The reporting agent (platform A3) and its token install command `report-token install` (A4) are not on the platform's
`main` yet (docs/design/observability.md §8.1). The panel side is ready: the ingest endpoint on
`https://hooks.panel.khatwahq.com/hooks/report/` and the token. **Do not issue a token before the agent can be installed
in the same sitting**: a live token with no report opens "agent silent" (a warning after 15 minutes, critical after 60).

When A3 and A4 are merged and released, the step will be:

a) Panel → **Servers** → the server → **Report token** → **Issue token** (an Owner holding `servers.secrets`, with a fresh
authenticator code). The token (`<key id>.<secret>`) is shown **once**. Do not paste it into chat, a ticket or a file
on your computer.

b) On the server, as root: install the agent from the same platform release and give it the token on standard input with
the platform's documented install command (A4), which writes the agent's env file (root, mode 0600) and starts the agent.
Then click **I have installed it** in the panel, which drops the token from the page.

The agent's reports are accepted only from `<server-ip>` (the server's recorded address) and only while the server is
`ready` or in maintenance. A report from any other address is refused and opens a critical alert.

## 6. Verify on Fleet status (browser)

Panel → **Fleet status**.

**You should see** (after step 3): the server's row with **Reachability** answering and no down alert. **After step 5**
(once the agent exists): within two minutes a **Last report** under a minute old, CPU, memory and disk filled in, its system values on the server's status page
(**Servers** → the server → **Open the system status**), and no "agent silent" alert. The first backup row appears after
the server's next nightly backup.

If the row says the agent is silent: the token was not installed, or the agent cannot reach `hooks.panel.khatwahq.com`
(the server's outbound HTTPS). If reports are refused for the wrong source: the server's outbound address is not
`<server-ip>`; correct the server's record with **Change address or host key**.
