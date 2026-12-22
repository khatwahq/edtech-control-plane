# Installing and verifying the monitoring agent from the panel

Status: **proposal**, 2026-12-22. Docs only. [observability.md](observability.md) (decision 33) stays the decided
design of what is collected, the ingest, alerts and pages; this file covers only what is still missing to get the agent
onto a client server with no shell step for the person onboarding.

**Owner's answers (2026-12-22, relayed by the Supervisor)**, worked into the sections below:

| | Question | Answer |
| --- | --- | --- |
| Q2 | add `agent enable` to decision 25's commands | **yes** |
| Q3 | turn monitoring on as part of the approved first deploy, no second step-up | **yes**; after that fully automatic |
| Q4 | one root run on each server that already exists | **yes**, once per server, then everything from the panel (§3.2, §9) |
| Q5 | a verified first deploy moves the server to `ready` | **yes** |
| Q6 | how root-installed files are updated (Supervisor's decision) | a signed "update ops files" verb, later; until then old copies stay compatible (§7) |

Q1 (§2) is still open: it needs the real case.

**Fact** = read in code (panel `main` at `cac0725`; platform `main` at `86d0bc4` and tag `v1.3.1`, cited as
`platform:`). **Proposal** and **Question (Qn)** are marked. No real server was looked at.

## 1. What exists

| Piece | State (fact) |
| --- | --- |
| Ingest, tokens, rules, status and business pages | built: `backend/monitoring/` (`ingest.py`, `tokens.py`, `limits.py`, `status.py`, `business.py`) |
| Token by hand | built: an Owner issues or rotates it in the panel, shown once (`monitoring/tokens.py`) |
| Token over SSH (O2b) | server side built (`platform:scripts/server/report-token-install.sh`, dispatcher verb `report-token install`); **the panel has no action for it** (`backend/remote/actions.py`) |
| Agent | built: `platform:backend/reporting_agent/`, `platform:docker-compose.agent.yml`; runs from the backend image |
| Root checker (containers, security, backups) | built: `platform:scripts/server/edtech-checker.sh` and `systemd/edtech-checker.{service,timer}` |
| Switch | `platform:scripts/server/observability-setup.sh on\|off\|status`, **run by a human as root**; the dispatcher does not know it |
| Report URL on the server | built: the panel's `panel-endpoints set` writes it to `/etc/edtech/agent.env` |
| Manual procedure | `deploy/ONBOARDING-FIRST-SERVER.md` §5 (root shell, several pasted commands) |
| Panel "Prepare" | runs only `server-baseline.sh` and `edtech-ops-setup.sh`. `server-app/env/sites/harden.sh` exist on the platform, not yet run by the panel |

### Gaps that block it today (facts)

1. **A newly prepared server's reports are refused.** Prepare leaves a server `provisioned`. Ingest accepts only
   `ready` or `maintenance` (`monitoring/ingest.py`, `ACCEPTED`), while a token can be issued at `provisioned`
   (`tokens.py`, `IN_SERVICE`). Only a person moves `provisioned` to `ready`.
2. `server-env.sh` does not generate `INTERNAL_STATS_SECRET`, so `GET /internal/stats/` answers 404 on a prepared server.
3. Nothing writes `agent.env`'s `EDTECH_SERVER_ID`, `INTERNAL_STATS_SECRET` or `EDTECH_STATS_HOST`.
4. `release.json` cannot deliver everything: `server_scripts` lists only files **directly** in `scripts/server/`
   (`platform:scripts/release.py`), so the checker's systemd units are left out, and `server_files` has no
   `docker-compose.agent.yml`.
5. **No backup is visible even with the agent.** The checker reads `/var/lib/edtech/backup-status/*.status`; neither
   `deploy/backup.sh` nor `deploy.sh` writes them, and no server script schedules the nightly backup.

## 2. Why a deployment sits at "Verifying"

The only "Verifying" in the panel is a **deployment** state (server states have no such value).

- After `deploy.sh` succeeds the deployment is `verifying` until a live report newer than the run shows the expected
  version and the probe is not down (`deployments/services.py`, `_verify`).
- After 10 minutes (`VERIFY_WINDOW`) the minute tick ends it `degraded`, with an alert. `installed_release` is recorded
  **only** on success.
- Without an agent, every successful deploy therefore ends `degraded`. With gap 1, so does a deploy to a `provisioned`
  server **with** an agent.
- **Q1:** a screen still saying "Verifying" well after 10 minutes is not explained by this code. It means the
  `deployments-tick` task is failing or not running, or the page is stale. It needs the deployment row and worker log
  of the real case.

## 3. Proposal: one fixed verb, `agent enable`

One root script, `agent-enable.sh`, installed by `edtech-ops-setup.sh` like the other installers (root-owned, pinned by
sha256 in sudoers) and reachable as the dispatcher verb `agent enable`. No arguments; one JSON line on stdin:
`{"server_id":"<uuid>","hooks_base_url":"https://<host>","token":"<key id>.<secret>"}`.

It does what `ONBOARDING-FIRST-SERVER.md` §5 does by hand, idempotently and under the deploy lock:

1. Refuse unless a version is deployed and no deploy is unfinished.
2. Write `agent.env` (root 0600): URL, server id, stats secret copied **on the server** from `backend/.env.prod`,
   stats host from `ALLOWED_HOSTS`, token.
3. Install the checker, its units and the agent compose file; run the checker once.
4. Set `REPORTING_AGENT=on` **last**, then start the agent. A failure leaves the switch off, so later deploys are not
   blocked (`deploy.sh` exits 4 when the switch is on and `agent.env` or the token is missing).
5. End with one JSON result line (`status`, `reason` code, `agent`, `checker`). No value is ever echoed.

It needs a running version, so it runs **after the first deploy**, not inside Prepare. Prepare only puts the pieces on
the server.

This adds a command to decision 25's list: **decided yes (Q2)**, recorded in decision 25. It is not built yet (P4, C2).

### 3.1 New server

1. **Prepare** installs the scripts (including `agent-enable.sh` and the units) and generates the stats secret.
2. **First deploy.** As soon as the run succeeds, while it is `verifying`, the panel queues `agent enable` itself. The
   approval of that deploy covers it: no second step-up (Q3). The confirmation dialog says that monitoring is turned on.
3. The agent's first report arrives within about a minute, inside the verify window; the deploy ends `verified`.
4. The wizard's **Monitoring** step shows the checks of §3.3. Its only button is **Try again**.

**Decided (Q3): yes.** From the approval on, nothing is manual. Today only an Owner with a fresh `servers.secrets`
step-up can issue a token; C2 and C4 add one narrow system path: the ssh-worker mints it for the server of an approved
first deployment, delivers it on stdin, and no person ever sees it. Whoever may approve that deploy therefore also
causes a token to be issued, without holding `servers.secrets`; they cannot read it.

### 3.2 Existing server

The server page gets **Turn on monitoring** (same job). Preconditions, shown as a checklist: a deployed release that
ships `agent-enable.sh`, and the new dispatcher and sudoers on the server.

The second one cannot be met without root **once**: a deploy does not replace `edtech-ops-setup.sh`'s files, and a
hardened server refuses root login. So:

- **Decided (Q4): yes.** A technical Owner runs the new release's `edtech-ops-setup.sh` once per already-existing
  server (the script and the runbook: §9). It is a one-time migration, not an onboarding step. After it, everything is
  a button.
- Where the panel's provisioning key can still be used (root login open, key added through the provider), the existing
  Prepare flow does it. Adding that key to a live server is itself manual: the provider API can set a key only at
  create or reinstall, and a live server is never reinstalled.
- There is no honest "no shell" path for a server that predates the verb.

An existing server may also lack the stats secret. `agent enable` then generates it in `backend/.env.prod` and
recreates the backend container (a short interruption); the confirmation dialog must say so.

### 3.3 Verification (all read from stored reports; the panel never reads the server)

| Check | Passes when | If not |
| --- | --- | --- |
| Token delivered | result line `ok`; token `first_used_at` set | show the script's `reason` code |
| Reporting | a live report in the last 3 minutes | `wrong_source`: the server's address differs from the record. 401: server state. Nothing: outbound HTTPS or hooks host |
| App and database | `database.connected` is not null | stats secret or host is wrong |
| Containers and security | container list not empty, `security` values present | checker not running |
| Version | reported equals deployed | existing verify path |
| Backups | an ok `nightly` run within 26 h | shown as "waiting for the first night", not a failure, for 26 h |

A report can arrive with whole sections null, so "a report arrived" alone is never shown as success.

**Gap 1 (C1):** ingest accepts `provisioned` too (reports stored, rules run; the outside probe and the "silent" alert
stay as they are, for `ready` and `maintenance`). A verified first deploy then moves the server to `ready` by itself
(Q5, decided yes).

## 4. What the report contains

`edtech-report/2`, every 60 s, at most 64 KB, built field by field from the schema
(`platform:backend/reporting_agent/agent.py`; panel `monitoring/report_schema.py`):

- **envelope:** server id, stream, sequence, send time, age, late flag;
- **host:** CPU, load, memory, swap, disks, disk and network rates, uptime, OS, kernel, reboot required;
- **containers, docker:** state, health, restarts, CPU, memory, image and digest; Docker disk use;
- **database, app, jobs:** connections, sizes, long queries; request rate, latency, error counts, route templates; queue
  and task counts;
- **security:** counts only (SSH failures, bans, ufw, public ports, pending updates);
- **backups:** kind, time, ok, size, dump entries;
- **release:** version and image digests (`features` is always null today);
- **business:** day, total and active students, registrations, paid orders (count, amount, currency), watch hours, exam
  attempts, interactive answers, daily actions.

No name, phone, email, user or order id, path, query string or log line. Sales events (per paid order, signed) are a
separate optional channel, off unless `EDTECH_SALES_URL` is set; the panel has no `/hooks/sales/` receiver on `main`.

## 5. Keys and secrets

| Secret | Made | Lives | Rules |
| --- | --- | --- | --- |
| Report token | **proposal:** in the ssh-worker, which also stores the hash | server `agent.env` (root 0600); panel keeps SHA-256 only | stdin only; never in argv, a task message, a log, the audit or a page. Rotation and revoke as built; rotation then uses `report-token install` |
| Stats secret | on the server (`server-env.sh`) | `backend/.env.prod` and `agent.env` | never leaves the server |
| Report-signing key | on the server (`edtech-ops-setup.sh`, built) | root and the agent's group | the panel holds only the fingerprint |

No new outbound destination (the agent pushes in; SSH already exists), so no decision 18 change.

## 6. Demo data and money

Facts:

- The revenue dashboard uses **issued invoices only** (`finance/revenue.py`); agent data is not added to it.
- But `business` feeds the client's business page, the monthly-report cross-check (`finance/monthly.py`), and
  **commission invoices**, which take `students_total` or `active_30d` (`finance/invoices.py`, `student_count`).
- `platform:backend/observability/stats.py` counts **every** student and paid order, demo ones included. Back-dated demo
  orders do not enter "today's orders", but demo students and their activity do enter the counts.
- `seed_demo` records no sales events. Demo rows are registered in `core.DemoRecord`.
- A client-specific purge command for one seeded demo is on platform `main`, not in `v1.3.1`.

Proposal: `business_stats` and the sales events **exclude users registered in `DemoRecord` and their orders and
activity**, for every client. Ship it in the same release as `agent-enable.sh`, so no panel-installed agent can report
demo numbers. Purging demo data before Live stays a separate task.

A server where the agent is turned on by hand with an older release must have its demo data purged first: stored
`BusinessDay` rows are not corrected by a later purge (only the current day is replaced).

## 7. Failure and upgrade paths

| Case | What happens |
| --- | --- |
| `agent enable` fails | switch stays off; deploy result unchanged apart from verify; **Try again** is safe |
| Older dispatcher (exit 126) | the job says which release the server needs |
| Token missing or malformed | the agent logs `not_configured` and sleeps until recreated (`agent.py`, `main`) |
| Panel unreachable | 60 reports spooled; older than 1 hour dropped (built) |
| Agent stops | "silent" after 5 minutes, warning 15, critical 60 (built, `ready` and `maintenance`) |
| Lost or stolen token | rotate or revoke; `wrong_source` alerts (built) |
| Roll back | `deploy.sh` rolls the agent back with the stack (built) |
| New report fields | the panel ships the new schema version **first**, then the platform release |

Upgrades: the agent upgrades with every deploy. The checker, its units, the agent compose file and the root installers
are **copies** that a deploy does not replace.

**Decided (Q6, Supervisor):** a signed **"update ops files"** verb is built later (P6), so that no manual step ever
repeats. It will need its own entry in decision 25. Until it exists, every change to a root-installed file stays
compatible with the old copies; re-running `agent enable` refreshes only what `edtech-ops-setup.sh` last installed.

**Order matters.** The new verb is itself installed by `edtech-ops-setup.sh`. A server that had its one root run (§9)
with a release **without** P6 would need a second one to receive it. So either P6 ships in the same release as P3 and
P4, before the root runs (recommended), or one more root run per server is accepted.

## 8. Work, one PR each

Platform, in order:

| # | PR |
| --- | --- |
| P1 | Demo rows excluded from `business_stats` and sales events (§6) |
| P2 | `server-env.sh` generates `INTERNAL_STATS_SECRET` (also appended under `--adopt`) |
| P3 | Ship the units and the agent compose file through the signed release (gap 4) |
| P4 | `agent-enable.sh`, the dispatcher verb, sudoers pin, install by `edtech-ops-setup.sh`, container tests |
| P5 | Backup status files from `backup.sh`, pre-deploy and off-site; nightly schedule installed at Prepare (gap 5). Independent of P1-P4 |
| P6 | Signed "update ops files" verb (Q6; dispatcher and root script, panel side C5). Later, but see §7: preferably in the release used for the root runs |

Then a signed release (owner).

Panel:

| # | PR | Needs |
| --- | --- | --- |
| C1 | Ingest accepts `provisioned`; first verified deploy and `ready` (gap 1, Q5) | nothing; do first |
| C2 | Remote action `agent enable`: token minted in the ssh-worker, job row, audit, permission; rotation delivery over `report-token install` | P4 |
| C3 | Server page **Turn on monitoring** and the checks of §3.3 (UI: coordinate with the panel redesign) | C2 |
| C4 | Queue it from the first deploy (no second step-up, Q3); wizard Monitoring step | C3 |
| C5 | Later: remote action for the signed `update ops files` verb (Q6), with its decision 25 entry, job and audit, run by the panel without a manual step | P6 |

Q1 needs one read-only look at the real case.

## 9. Runbook: the one root run on an existing server (Q4)

Once per server that existed before the panel could prepare it. **Do not run it yet**: it needs a platform release with
the parts marked below. One server at a time; keep your own second SSH session open until step 6 passes.

| Mark | Meaning | Built today? |
| --- | --- | --- |
| [P3] | the checker's systemd units and `docker-compose.agent.yml` come in the signed release and `edtech-ops-setup.sh` installs them | no |
| [P4] | `agent-enable.sh`, the `agent enable` verb, its sudoers pin, and `edtech-ops-setup.sh` installing them | no |
| [P6] | the "update ops files" verb (§7: wait for it, or accept a second run later) | no |
| [C2], [C3] | the panel's action and its button | no |

Everything not marked exists today. Words: `<tag>` the release with [P3] and [P4]; `<app-dir>` the directory with the
server's compose file; `<backup-dir>` the directory its nightly backup really writes to; `<panel-ip>` the panel's public
address.

1. **Panel.** The server's record has its address, client and SSH host-key fingerprint, the fingerprint read on the
   server itself (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`). Status `provisioned` or later (C1 for reports
   from `provisioned`).
2. **Panel host.** Make the server's key; it prints the public line only:
   `docker compose -f deploy/compose.prod.yml exec ssh-worker python manage.py ssh_key generate --server <label>`.
3. **Your computer**, in a checkout of the platform repository, in a new empty directory `<dir>`: the release's files
   and its signed manifest, plus the public line of step 2 saved as `<dir>/control-plane.pub`.
   ```sh
   git archive <tag> scripts/server docker-compose.agent.yml | tar -x -C <dir>   # compose file: pinned by [P3]
   gh release download <tag> -p release.json -p release.json.sig -D <dir>
   printf 'edtech-release namespaces="edtech-release-v1" %s\n' "$(cut -d' ' -f1,2 <dir>/scripts/server/release-signing.pub)" > <dir>/release_signers
   ssh-keygen -lf <dir>/scripts/server/release-signing.pub
   ```
   The last line's fingerprint must equal the release key's fingerprint you keep in your password manager. If it
   differs, stop. Copy `<dir>` to the server.
4. **Server, as root**, in tmux. Save this as `<dir>/existing-server-setup.sh`:
   ```bash
   #!/usr/bin/env bash
   # existing-server-setup.sh <tag> <app-dir> <backup-dir> <panel-ip>   (run from the copied folder, as root)
   set -euo pipefail
   [ $# -eq 4 ] && [ "$(id -u)" -eq 0 ] || { echo "usage (as root): $0 <tag> <app-dir> <backup-dir> <panel-ip>"; exit 2; }
   cd "$(dirname "$0")"
   signers=/etc/edtech/release_signers          # the key already pinned on the server wins
   [ -f "$signers" ] || signers=$PWD/release_signers
   ssh-keygen -Y verify -f "$signers" -I edtech-release -n edtech-release-v1 -s release.json.sig < release.json
   TAG=$1 python3 -I - <<'PY'
   import hashlib, json, os, pathlib, sys
   manifest = json.load(open("release.json"))
   if manifest.get("version") != os.environ["TAG"]:
       sys.exit("release.json is for another version")
   bad = [path for path, want in manifest["server_scripts"].items()
          if not pathlib.Path(path).is_file() or hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest() != want]
   sys.exit("files differ from the signed release: " + ", ".join(bad) if bad else 0)
   PY
   # server_scripts covers scripts/server/* (agent-enable.sh included once [P4] adds it). The systemd units and the
   # agent compose file are NOT pinned by it today: [P3] must pin them and this check must cover them.
   # Today this installs the dispatcher, deploy.sh and the installers. agent-enable.sh and the agent verb: [P4];
   # units and compose file: [P3].
   bash scripts/server/edtech-ops-setup.sh --pubkey control-plane.pub --app-dir "$2" --backup-dir "$3" --from "$4"
   ```
   Then `bash <dir>/existing-server-setup.sh <tag> <app-dir> <backup-dir> <panel-ip>`, and run the same line again.
5. **You should see:** `Good "edtech-release-v1" signature for edtech-release ...`, then a last line
   `{"step":"result","tool":"edtech-ops-setup","status":"ok",...}`; on the second run `"changed":0`. Note that it pins
   the release key: from then on `deploy.sh` requires a signed release.
6. **Check** that your own login still works from a second terminal. Then everything is in the panel:
   deploy `<tag>` (a dry-run first, which also proves the new login), then **Turn on monitoring** [C2], [C3], [P4].

**If step 4 fails** the last line has `"status":"failed"` and a `reason`; the script reverts its own sshd change. A
`missing <tool>` or sshd `Include` refusal means the server lacks the baseline: stop and send the reason; do not edit
files by hand. To undo, remove the user `edtech-ops`, `/etc/sudoers.d/60-edtech-ops` and
`/etc/ssh/sshd_config.d/60-edtech-ops.conf`, then `sshd -t && systemctl reload ssh`, and destroy the key in the panel
(`ssh_key destroy --server <label>`). A release key pinned by the run stays.
