# Installing and verifying the monitoring agent from the panel

Status: **proposal**, 2026-12-22. Docs only. [observability.md](observability.md) (decision 33) stays the decided
design of what is collected, the ingest, alerts and pages; this file covers only what is still missing to get the agent
onto a client server with no shell step for the person onboarding.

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

This adds a command to decision 25's list: **Q2 (owner).**

### 3.1 New server

1. **Prepare** installs the scripts (including `agent-enable.sh` and the units) and generates the stats secret.
2. **First deploy.** As soon as the run succeeds, while it is `verifying`, the panel queues `agent enable` itself.
3. The agent's first report arrives within about a minute, inside the verify window; the deploy ends `verified`.
4. The wizard's **Monitoring** step shows the checks of §3.3. Its only button is **Try again**.

**Q3 (owner):** may the panel issue the token as part of an approved first deploy, without a second step-up? Today only
an Owner with a fresh `servers.secrets` step-up can issue one.

### 3.2 Existing server

The server page gets **Turn on monitoring** (same job). Preconditions, shown as a checklist: a deployed release that
ships `agent-enable.sh`, and the new dispatcher and sudoers on the server.

The second one cannot be met without root **once**: a deploy does not replace `edtech-ops-setup.sh`'s files, and a
hardened server refuses root login. So:

- **Proposal:** a technical Owner runs the new release's `edtech-ops-setup.sh` once per already-existing server. It is a
  one-time migration, not an onboarding step. After it, everything is a button.
- Where the panel's provisioning key can still be used (root login open, key added through the provider), the existing
  Prepare flow does it. Adding that key to a live server is itself manual: the provider API can set a key only at
  create or reinstall, and a live server is never reinstalled.
- **Q4 (owner):** accept the one-time root run? There is no honest "no shell" path for a server that predates the verb.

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

**Proposal for gap 1:** ingest accepts `provisioned` too (reports stored, rules run; the outside probe and the "silent"
alert stay as they are, for `ready` and `maintenance`). A verified first deploy then moves the server to `ready`
(**Q5**: or does a person keep doing that?).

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
are **copies** that a deploy does not replace. **Q6:** how do they get updated on a hardened server? Until a signed
update verb exists, changes to them must stay compatible with old copies; re-running `agent enable` refreshes only what
`edtech-ops-setup.sh` last installed.

## 8. Work, one PR each

Platform, in order:

| # | PR |
| --- | --- |
| P1 | Demo rows excluded from `business_stats` and sales events (§6) |
| P2 | `server-env.sh` generates `INTERNAL_STATS_SECRET` (also appended under `--adopt`) |
| P3 | Ship the units and the agent compose file through the signed release (gap 4) |
| P4 | `agent-enable.sh`, the dispatcher verb, sudoers pin, install by `edtech-ops-setup.sh`, container tests |
| P5 | Backup status files from `backup.sh`, pre-deploy and off-site; nightly schedule installed at Prepare (gap 5). Independent of P1-P4 |

Then a signed release (owner).

Panel:

| # | PR | Needs |
| --- | --- | --- |
| C1 | Ingest accepts `provisioned`; first verified deploy and `ready` (gap 1, Q5) | nothing; do first |
| C2 | Remote action `agent enable`: token minted in the ssh-worker, job row, audit, permission; rotation delivery over `report-token install` | P4, Q2 |
| C3 | Server page **Turn on monitoring** and the checks of §3.3 (UI: coordinate with the panel redesign) | C2 |
| C4 | Queue it from the first deploy; wizard Monitoring step | C3, Q3 |

Q2 to Q5 are the owner's. Q1 needs one read-only look at the real case.
