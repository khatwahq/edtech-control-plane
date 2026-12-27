# Fleet observability design: inventory, probes, the reporting agent, status pages

Status: **decided** by Moataz on 2026-12-06 (DECISIONS.md decision 33, and decision 25 amended with one dispatcher
command). The owner's answers are in §12. Points marked **proposed** are design details inside those decisions; they
are settled in the PR that builds them, and a change to a decision goes back to the owner.

Sources: [design/phase-3.md](phase-3.md) (§6 alerts and the monitoring base, §7 the order of work),
[DECISIONS.md](../DECISIONS.md) (12, 17, 18, 20, 21, 22, 25, 30, 33), [WORKFLOWS.md](../WORKFLOWS.md) §4, §9 and §12,
[DATA_MODEL.md](../DATA_MODEL.md), [SECURITY_AND_PERMISSIONS.md](../SECURITY_AND_PERMISSIONS.md),
[ARCHITECTURE.md](../ARCHITECTURE.md); the platform repository's `docs/SERVER_CONTRACT.md` §3 and §10 (cited as
`platform:SERVER_CONTRACT.md`). The page layout follows four reference screenshots the owner supplied (a "System
status" page of another product: overview, infrastructure, database, app performance and errors tabs). Their layout
and thresholds are copied, never their brand or names.

## 0. The goal in one paragraph

The panel is Khatwa's operating system: every fact about every client server lives in it and can be seen there. That
means three kinds of facts: what we **bought and installed** (the inventory, §1), whether the server **answers from
outside** (the external probe, §2.1), and what the server **sees from inside** (host, containers, database, app,
backups, business counts, reported by an agent, §2.2). The panel never reads a server with a credential; the server
pushes its own report, and the panel can still notice a dead server because the probe does not depend on the server's
goodwill.

## 1. The inventory per server and per client

Each fact has one **source**. "Entered" facts are typed by staff and audited; "reported" facts come from the agent and
are never edited by hand; where both exist the page shows both and flags a difference (**drift**).

| Fact | Where | Source | Notes |
| --- | --- | --- | --- |
| provider (Contabo, AWS, Hostinger, …) | `Server.provider` (exists) | entered | free text today; proposed: a short list plus "other" |
| VPS name at the provider, plan name | `Server.provider_ref`, `Server.plan` (new) | entered | the provider's own label, for support tickets |
| region | `Server.region` (exists) | entered | |
| CPU, RAM, disk | `Server.vcpu/ram_mb/disk_gb` (exist) | entered **and** reported | drift if the reported value differs by more than 10 % (a provider downgrade, a resized disk) |
| IP address | `Server.address` (exists) | entered **and** reported | **must be an IP address** (IPv4 or IPv6 literal) to be probed (§2.1); changed after `planned` only as decision 20 says (`servers.set_host_key` with a fresh step-up, together with the fingerprint); a different reported address is drift (warning) |
| domain | `Client.domain` (new; planned in DATA_MODEL.md, never built) | entered | `^[a-z0-9-]+(\.[a-z0-9-]+)+$`, lower case, no scheme or path; the probe's TLS names derive from it (§2.1) |
| SSH: host-key fingerprint, user | `Server.ssh_host_key_fingerprint` (exists); the user is always `edtech-ops` (decision 25) | entered at bootstrap, pinned (decision 20) | **never** a private key or password here; the SSH private key is the separate `ServerCredential` of decision 25, never shown |
| renewal date | `Server.renewal_date` (exists) | entered | an alert 14 and 3 days before (§6) |
| cost | `Server.cost_amount`, `cost_currency`, `cost_period` (new: month/year) | entered | seen and edited only with `servers.costs` together with a server read permission (§7.3) |
| installed version | `Server.installed_release` (exists, set by deploys) | entered by the deploy engine **and** reported | a mismatch is `degraded` (phase-3.md §6.2), now without any token (§2.2) |
| image digests | reported | reported | compared with the release's digests (`Release`, phase 2); a foreign digest is critical |
| features file: version, expiry, enabled keys | `FeatureFile` (3d) **and** reported | both | the server's own reading of its installed file; a difference to what the panel signed is critical (phase-3.md §6.2 "features delivery") |
| uptime / downtime history | `Outage`, `UptimeDay` (new, §4) | derived from the probe | kept for the life of the client (§4) |
| OS and kernel | reported | reported | shown, no alert |

Editing the other entered server facts needs `servers.manage` (existing; scope `all`), is versioned like every server
edit, and is audited (`servers.updated` with the changed field names, not values, as today); the address and
fingerprint keep decision 20's stricter rule. `Client.domain` needs `clients.manage`, audited as `clients.updated`.

## 2. Two data paths

### 2.1 The external probe (from the panel, every 60 s)

Kept from phase-3.md §6.3, because it is **the only thing that notices a dead server**: a server that is off, cut from
the network or whose agent has died says nothing, and silence alone cannot tell "dead" from "agent broken".

- **Target: an IP address only.** The panel connects to `Server.address`, which must be an IPv4 or IPv6 literal (a host
  name is refused as a probe target, and such a server shows "no probe target" until the address is corrected under
  decision 20). No DNS lookup is made, so a hijacked DNS record cannot point the probe elsewhere.
- **Requests.** On port 443, with the client's domain as the TLS name (SNI) and the `Host` header:
  `GET https://api.<domain>/api/health/`, `GET https://<domain>/`, `GET https://dashboard.<domain>/`
  (platform:SERVER_CONTRACT.md §10). The certificate must verify for that name.
- **Rules (decision 18):** HTTPS only, certificate verified, **no redirect followed** (a 3xx is a failure), **no
  credential sent** (no token, cookie or auth header), `GET` only, 10 s timeout, the answer read up to 4 KB and parsed
  only for `{"status": "ok"}` on the API probe.
- **TLS, daily.** The server has one certificate for four names (`<domain>`, `www.`, `dashboard.`, `api.`;
  platform:SERVER_CONTRACT.md §3, certbot). The daily check reads it from the API handshake and requires all four names
  in its subject alternative names; days left are stored. A missing name is a warning.
- **The detailed health probe with `X-Health-Token` is retired** (decision 33). It sent a credential, which decision 18
  forbids, and the agent reports the same facts (version, database, Redis, pending migrations). `HEALTH_TOKEN` is no
  longer delivered, stored or used (§10).
- **Down** = 3 consecutive failures of the same probe (about 3 minutes), as the contract says; one failure is recorded
  only. During a deploy (3f) failures are expected and not alerted.
- One small `probes` module is the only code allowed to open these connections. The guard and an import-linter
  contract allow it only for the targets above, built from the server's record (never a URL typed by a user or read
  from a report).

### 2.2 The reporting agent (from each server, every 60 s)

A small program on each LMS server **pushes** a report to the panel's ingest API (§5). It holds one per-server token
that can do one thing: "report for this server". The panel stores only the token's hash. **The panel never needs a
credential to read a server.**

What the agent reports (all aggregates; §3):

| Group | Values |
| --- | --- |
| host | CPU %, cores, load 1/5/15, memory used/total, swap, disk used/total per mount, inodes used/total, disk busy % and read/write bytes/s (top disk), network rx/tx bytes/s, errors and drops (active interfaces), uptime, OS and kernel, reboot required |
| containers | per container of the platform's compose project: name, image (repository, tag, digest), state, health, started at, restarts (total and last 24 h), CPU %, memory used/limit; Docker disk use (images, volumes, build cache) |
| database | connected, response time of a fixed `SELECT 1`, connections used/max, active/idle/idle-in-transaction counts, long-running queries (> 30 s) count, cache hit ratio, deadlocks (24 h), database size, oldest open transaction age, locks waiting, unapplied migrations count (backup sessions excluded from three of them: see below); from `edtech-report/2`, the backup session: role dedicated, oldest backup session age, past its ceiling |
| app | requests per minute, p50/p95/p99 and mean latency, 4xx and 5xx counts, unexpected exceptions, timeouts and client-cancelled requests, active sessions count; per **route template** (top 50 by p95, last hour): requests, p95, mean, max, 4xx, 5xx |
| jobs and services | Celery queue lengths, tasks failed in the last hour, beat last run, Redis connected and memory, nginx up, certbot timer enabled |
| security | SSH auth failures (last hour), fail2ban banned count, pending security updates, reboot required, ufw active, listening public ports vs the contract's list (22, 80, 443), app failed sign-ins and locked accounts (last hour) |
| backups | the last nightly, pre-deploy and off-site runs: stamp, ok, size, dump entries (WORKFLOWS.md §9). **This replaces the separate signed backup heartbeat** (decision 33): the backup scripts write a status file, the checker reads it (§8.1 A2), and a failed backup reaches the panel within about 5 minutes |
| release | installed version, image digests, features file (version, expiry, enabled keys, state) |
| business (decision 33) | total students; active students (7 days, 30 days); new registrations (per day); orders (count and amount per currency, per day); watch hours (per day); exam attempts (per day); interactive answers (per day); daily actions (per day) |

**Backup sessions are not load.** The nightly `pg_dump` holds one transaction, and runs long `COPY` reads, for its
whole run. So `oldest_tx_s`, `long_queries` and `idle_in_tx` **exclude every session of the dedicated backup database
role**, matched on `pg_stat_activity.usename`. `application_name = 'pg_dump'` may narrow the match further but is never
used alone: any connection can set it and would hide itself. Without this, a backup longer than 10 minutes would open
a false `db_oldest_tx` warning every night. The platform agent implements and tests it (PHASES.md); the panel only
receives the numbers and cannot filter them.

### 2.3 Push or pull: why push (decided)

| | Pull (panel reads each server) | **Push (server reports to the panel)** |
| --- | --- | --- |
| credentials | the panel holds a read credential per server (a token, or an SSH user); a stolen panel can read every server | the panel holds only token **hashes**; a stolen panel can read nothing and cannot pose as a server |
| decision 18 | needs a credential sent to each server (forbidden) | nothing new sent; the probe stays credential-free |
| server surface | a new reachable endpoint or SSH polling on each server (SSH polling is forbidden by platform:SERVER_CONTRACT.md §3, fail2ban and ufw `limit`) | no inbound port; the server only makes one outbound HTTPS call |
| a dead server | noticed (the read fails) | not noticed by the agent alone; **the external probe covers it** (§2.1) |
| gaps | lost if the panel is down | the agent spools up to 60 reports and sends them late (§5.5) |
| fleet of 50 | 50 connections a minute from the panel, scheduling and timeouts in the worker | 50 small POSTs a minute into one endpoint |

**Push, plus the external probe** (decision 33). Pull would make the panel the keeper of 50 read credentials and open
a new door on every server; push keeps both sides closed and the probe answers the one question push cannot.

## 3. Privacy: aggregates only

- **Never** a name, phone, email, address, IP of a user, per-student row, user id, order id, message text, file name or
  any free text from a user. Business values are **counts and sums** only, per day.
- Routes are **route templates** from the router (`/api/courses/<id>/lessons/`), never the requested path (paths can
  carry ids, emails or tokens) and never a query string.
- Errors are reported as route template, status code and exception **class name** only, never the message or a
  traceback (both can contain data).
- The ingest schema enforces this (§5.3): every string field has a strict pattern or is an enum, lists are capped, and
  unknown keys are rejected. A report that breaks it is refused whole and nothing of it is stored.
- Security counts are counts: no banned IPs, no usernames from SSH or sign-in failures.
- Business counts are the client's commercial data: shown only with `clients.business_metrics` (§7.3), never in alert
  texts, never exported (decision 22).

## 4. Storage and retention (decided)

New app `monitoring` (proposed name). Wide rows, one per server per minute, so 50 servers stay small.

| Table | What | Kept |
| --- | --- | --- |
| `ServerHealth` | one row per server: overall state, since, last probe result per kind, last live report at, the current values the pages show | always (current state) |
| `ProbeSample` | per server per minute: the three probe results (ok, status, ms, error code) | all (no deletion) |
| `ReportSample` | per server per accepted report: sample time (§5.4), received at, stream and sequence, the host/db/app/jobs/security numbers as typed columns; containers as a small capped JSON list validated by the schema | all (the 24 h charts read the last day) |
| `RouteStatHour` | per server per hour per route template (top 50) | all |
| `MetricHour` | per server per hour: min/mean/max of each numeric column, sums of counters | all (7 d and 30 d charts) |
| `MetricDay` | per server per day: the same at day level | for the life of the client |
| `Outage` | per server: start, end, which probe, cause (`down`, `silent`, `deploy`) | for the life of the client |
| `UptimeDay` | per server per day: uptime % from the probe | for the life of the client |
| `BusinessDay` | per **client** per day: the business counts of §2.2, from the client's business source server only (§7.3) | for the life of the client |
| `BackupRun` | per server per backup run reported: kind, stamp, ok, size, dump entries (replaces the `BackupSignal` heartbeat source) | all |
| `ReportToken` | per server: key id, SHA-256 of the secret, created, first used, last used, revoked at; at most two live (rotation) | all (the hash of a revoked token is blanked after 1 year) |
| `MaintenanceWindow` | per server: start, planned end, actual end, reason, by whom | for the life of the client |

**ServerHealth states, one list used everywhere** (the pages' badges are the same list): `unknown` (no probe or
report yet), `ok`, `degraded`, `down`, `silent` (probe ok, agent silent), `maintenance`.

**Owner's rule, 24 Dec:** measured and reported data is kept. No nightly job deletes a row: a year after a report token is
revoked, only its secret hash is blanked. A retention for any table needs the Supervisor's OK. The sizes below are what the first design assumed with
deletion; without it the samples grow by roughly 20 to 25 GB a year for each 25 servers (estimate from these row
sizes), so the panel database's disk and backup size need watching.

Charts read: 24 h from `ReportSample` (1,440 points), 7 d and 30 d from `MetricHour` (168 and 720 points). Rollups
run in the worker every hour and nightly; the token-hash blanking runs nightly in batches.
Rollups and the nightly job never touch `ServerHealth`; a late report never changes it either (§5.5).

**Size for 50 servers** (row sizes estimated with indexes):

| Table | Rows | Size |
| --- | --- | --- |
| `ReportSample`, 48 h | 50 × 1,440 × 2 = 144,000 × ~1.5 KB | ~220 MB |
| `ProbeSample`, 30 d | 50 × 1,440 × 30 = 2.16 M × ~120 B | ~260 MB |
| `RouteStatHour`, 30 d | 50 × 24 × 50 × 30 = 1.8 M × ~150 B | ~270 MB |
| `MetricHour`, 13 months | 50 × 24 × 395 = 474,000 × ~1 KB | ~470 MB |
| `MetricDay`, `UptimeDay`, `BusinessDay`, `Outage`, `BackupRun` | ~20,000 rows a year each | ~40 MB a year |

About **1.3 GB steady state** for 50 servers, growing ~40 MB a year; well inside one Postgres. Writes: ~50 inserts a
minute plus 150 probe rows, which Postgres handles easily. Backups of the panel grow accordingly.

## 5. The ingest API

`POST https://hooks.<cp-domain>/hooks/report/` on the public `hooks` host (ARCHITECTURE.md). Not on `cp.<domain>`,
which may be IP-restricted (decision 10). It is added to the unauthenticated-endpoint list and the endpoint guard's
allowlist (SECURITY_AND_PERMISSIONS.md §2) with its reason, in O2.

### 5.1 Authentication

- `Authorization: Bearer <key_id>.<secret>`; `key_id` is 12 random characters, `secret` 32 random bytes in base64url.
- The panel looks the row up by `key_id`, compares `SHA-256(secret)` with `hmac.compare_digest`, and checks the row
  is live and belongs to a server in `provisioned`, `ready` or `maintenance` (`provisioned` since decision 54; the
  monthly report still needs `ready` or `maintenance`). The report's `server` field must match the row's
  server, or the report is refused.
- **Scope:** the token can only `POST` reports for its own server. It opens no session, reads nothing (the answer is
  `204` with no body, or an error code), and no other endpoint accepts it.
- The header is checked **before** the body is read.
- **Failures.** A failure answers `401` with no detail. The source address is the client address Django already uses
  for its throttles, under the forwarded-header rules of SECURITY_AND_PERMISSIONS.md §2 (the edge replaces any
  `X-Forwarded-For` a client sends, so a caller cannot choose its own address). Failures are counted per source
  address for this path only, and **only for requests without a valid token**: 20 in 10 minutes block that address on
  `/hooks/report/` for 1 hour (`429`). A report with a valid token is never blocked by this rule, so a guesser sharing
  a server's address cannot cut that server off (decided 2026-12-06, PR #29 note 4). The block does not touch
  `/hooks/github/` or any other path. 100 failures an hour in total open a warning alert (someone is guessing); it
  clears once an hour passes under that count.
- **Source address (decided 2026-12-06, PR #29 note 5).** A report is accepted only from its server's registered IP
  (`Server.address`), read under the same forwarded-header rules. From any other address it is refused
  (`403 wrong_source`, not stored) and a **critical** alert opens: the token is being used somewhere else (or the
  server's address changed without its record). The alert names the server, never an address, and clears after an
  hour without another such report. A server whose egress address changes needs its record changed
  (`servers.set_host_key`) before its reports are accepted again.
- **Issue and rotation.** The panel makes the token in memory, sends it to the server over the SSH channel on stdin with
  the fixed dispatcher command `report-token install` (decision 25 as amended), stores only the hash, and forgets the
  secret. At bootstrap the first token goes with the other per-server values (WORKFLOWS.md §4). **Until that delivery
  exists (O2b)**, a new token is shown **once** to an **Owner** holding `servers.secrets`, after a fresh step-up
  (purpose `servers.secrets`), in an answer marked `Cache-Control: no-store`; the Owner installs it by hand. Issue
  and rotate are refused to anyone else (`token_owner_required`). Rotation issues a
  second token and delivers it; **the old one is revoked only after the first report signed with the new one
  arrives**. If none arrives within 24 h, both stay live and a warning alert "token rotation not confirmed" opens
  (delivery failed; the server keeps reporting with the old token). **After 7 days without one, the new token is
  revoked** (reason `unconfirmed`, audited, by the system) and a warning says so; the old token keeps working
  (decided 2026-12-06, PR #29 note 3). An explicit **revoke** (suspected compromise)
  revokes at once, whatever the rotation state; the server is then silent until a new token is delivered. Issue,
  rotate and revoke need `servers.secrets` (dangerous, with the rules of `servers.set_host_key`: a grant waits 24 h,
  losing it ends the holder's sessions, each use needs a fresh step-up) and are audited (`report_token.issued`,
  `.rotated`, `.revoked`: the server and the tokens' public key ids only, as `public_id(s)`). A server leaving service
  (archived, decommissioned, or back before `provisioned`) has its tokens revoked by the next cycle (reason
  `retired`). Offboarding and decommissioning revoke it (WORKFLOWS.md §12).
- **Never** logged, audited, put in an alert or returned twice: apart from the one answer above while O2b is not
  built, no page or API shows it. The agent's env file on the server is root-readable only (0600).

### 5.2 Limits

- One live report per server per 50 s (a second one inside 50 s gets `429`); spooled late reports (§5.5) are capped at
  10 a minute.
- Body ≤ 64 KB, `Content-Type: application/json`, no compression accepted (no decompression bombs).
- **Where each limit lives** (decided 2026-12-06): the edge (Caddy, `deploy/edge/Caddyfile`, the `HOOKS_DOMAIN`
  site) refuses bodies over 64 KB with `413` and routes only `/hooks/report/` on that host. Caddy has no rate limiter
  without a plugin, so the limits are Django's (`monitoring/ingest.py`, in the cache), checked before the body is
  read. **A request with a valid token is checked first and limited only per server** (one live report per 50 s);
  the **600 requests a minute in total** and the per-address block apply only to requests without a valid token, so
  a flood cannot keep a real server's reports out (decided 2026-12-06, PR #31 note 1). Django checks the 64 KB again from
  `Content-Length` (`411` without one).

### 5.3 Schema validation

- A versioned schema (`edtech-report/4`; `/1` to `/3` still accepted), strict: unknown keys refused, every number typed and bounded (percentages
  0–100, counts ≥ 0 and capped), every string an enum or a strict pattern (route templates
  `^(GET|POST|PUT|PATCH|DELETE) /[a-z0-9/_<>:-]{0,120}$`, image refs, version `^v\d+\.\d+\.\d+$`, exception class
  names `^[A-Za-z_][A-Za-z0-9_.]{0,80}$`), lists capped (containers 30, routes 50, mounts 10, interfaces 8).
- The schema lives in **both** repositories with one shared test vector (as the features file does).
- **Versions.** `edtech-report/2` is `/1` plus three nullable `database` values, `backup_role_dedicated`
  (flag), `backup_session_s` (count, seconds; `null` = no backup session open, or not measured) and `backup_overdue`
  (flag), and `security.public_ports` may be `null` (unknown: never clears or raises the port alert; the status page
  shows "unknown"). A `/1` report has the three values absent, read as `null`. Each version is strict on its own keys (`/1` with a `/2` key, or `/2` without one, is refused). The
  shared vectors are `backend/monitoring/schema/report-v1.json` and `report-v2.json`; the two differ only in the
  version and the three keys. The new values are kept in the sample's `detail` (no new column, not charted).
- `edtech-report/4` (current, 2026-12-25) is `/3` plus the detailed counts inside `business`: active today, paying
  students, published courses, enrolments (in all, today, and by course: the 20 largest), lectures watched and
  completed, exams submitted, today's orders by gateway and status, and Speaking (distinct students, recordings,
  minutes, refusals, the average score; `null` when the module is off). Counts and sums only, as before, and one text:
  a course's public title (one plain line of at most 120 characters, or `null`). Older reports leave the new values
  unknown. Shared vector: `report-v4.json`, which differs from `report-v3.json` only in the version and these keys.
- `edtech-report/3` is `/2` plus one key, `release.ui`: `{"student_v2": bool, "staff_v2": bool}`, the values
  the running backend really uses for its flags `ui_v2` and `staff_ui_v2` (after defaults and validation), or `null`
  when the agent could not read them; never a guess or a default. It is kept in the sample's `detail.release`; a `/1` or
  `/2` report is stored as before and reads as `ui: null`. Shared vector: `report-v3.json`, which differs from
  `report-v2.json` only in the version and this key.
- **What `release.ui` is for.** `features.models.NEEDS_SCREENS` is one small table: a feature and the screens it needs
  (`ai_speaking`: both). Turning such a feature on for a client is refused (`screens_not_on`) unless the newest live
  report of **every** server of the client in service (`fleet` `IN_SERVICE`: ready or in maintenance) says each screen
  is on; no server in service, no report, `ui: null`, a `/1` or `/2` report, or a report 5 minutes old or more (the
  state rule of a silent agent, §5.5) counts as not on. A client that already has the feature is never
  refused: the newest file a server of it may hold has it (`features.models.held_file`; a file that failed on every
  server, or expired undelivered, does not count). A suspend or un-suspend is never refused: it leaves out such a
  feature only when no server may hold it and the client's newest confirmed file does not have it. (A renewal, a key
  rotation or an un-suspend can therefore bring it to a replacement server whose screens are off: the alert below.) When a screen goes off later, the next report opens the warning
  `features.screens_off` on the server (never muted). It is decided by what **that** server may have on
  (`features.models.features_on`: the newest file it confirmed, and any newer one it may have taken), so a server that
  refused a newer file is judged by the older one it still runs. It closes when every screen needed is on again, the
  server took a file without the feature, or the server leaves service. A `null` or missing value alone neither opens nor closes it, and a late
  or replayed report (a spooled `/2` one after an update) changes neither the flags nor the alert (§5.4, §5.5).
- **Order.** The panel refuses a whole report of a version it does not know, so a server that sends `/3` too early
  goes blind: the panel that accepts a version is merged **and deployed** before any agent sends it. The platform keeps
  a copy of `report_schema.py` and of the vectors and takes both whole when its agent moves to a new version.
- A refused report answers `422` with one error code (never an echo of the input) and is counted; 10 refused in a row
  from one server opens a warning "agent reports are refused" (usually a version skew between agent and panel).

### 5.4 Ordering, replay and clock skew

- Every report carries `stream` (a random id the agent makes when its state is created), `seq` (one more per report
  within the stream), `sent_at` (the agent's clock, for the skew check only) and `age_s` (how many seconds before
  sending it was captured, measured on the agent's own clock; 0 for a live report).
- **Sample time** = the panel's receive time minus `age_s`. A difference of two readings of the same clock is not
  moved by a wrong server clock, so a skewed server cannot shift data in the charts.
- **Order.** The agent always sends its spool first, oldest first, and only then live reports; so within a stream
  `seq` arrives in order. The panel accepts a report only if its `seq` is greater than the last one accepted for that
  stream. A report with a smaller or equal `seq` is answered `204` and ignored (an agent retry is harmless; a replayed
  capture changes nothing), and counted.
- **A new stream** (the agent lost its state: a recreated container or volume, a rebuilt server) is accepted from its
  first report, once per stream id; a stream id already seen for that token is refused. A new stream opens an info
  alert "agent state reset" and resets the expected `seq`. Issuing a new token also starts the expected sequence
  afresh. 5 ignored reports in a row from one server open a warning "agent reports ignored" (a cause is then visible,
  never a silent gap).
- `sent_at` must be within ±10 minutes of the panel's clock for a live report. Skew over 2 minutes opens a warning
  "clock skew" (NTP broken: TLS, TOTP on the platform and backups depend on time); over 10 minutes it is critical and
  live reports are refused with the code `clock_skew` until the clock is fixed.

### 5.5 Late reports and a server that stops reporting

- The agent spools up to 60 reports when the panel is unreachable and sends them (§5.4 order) when it comes back,
  marked `late: true`. A late report whose sample time is up to 1 hour old is stored in `ReportSample` and the
  rollups; older ones are dropped and counted.
- **A late report never updates `ServerHealth`** or the current values on the pages, and never opens or resolves an
  alert; only live reports do. An old report cannot overwrite a newer state.
- **No live report for 5 minutes** → `ServerHealth` `silent`; **15 minutes** → warning alert "agent silent"; **60
  minutes** → critical (the reference page uses 15 and 60 minutes).
- If the external probe also fails, the probe's **down** alert is the one that fires (the server is dead, not just the
  agent); "agent silent" is not opened on top of it.
- Silent while in `maintenance` or during a deploy: not alerted (§6.2).

## 6. Alerts on this data

### 6.1 Thresholds

Defaults below (from the reference screenshots and phase-3.md §6.2). Each rule has a warning and a critical value, a
"sustained for" time and a clear-below time (hysteresis), so one spike does not page anyone. They are data
(`AlertRule` with defaults; a per-server override), edited on the "Alert limits" tab (§7) with `monitoring.limits`
(§7.3).

| Signal | Warning | Critical | Sustained |
| --- | --- | --- | --- |
| probe down (§2.1) | — | 3 failures | 3 min |
| TLS days left | < 14 | < 3 | daily |
| TLS name missing from the certificate | any | — | daily |
| agent silent | 15 min | 60 min | — |
| a screen off that the client's features file needs (`features.screens_off`) | any | — | 1 report |
| CPU % | 80 | 95 | 5 min |
| memory % | 85 | 95 | 5 min |
| disk % (any mount) | 80 | 90 | 1 report |
| inodes % | 80 | 90 | 1 report |
| disk busy % | 80 | 95 | 10 min |
| load per core | 1.5 | 3 | 10 min |
| container not running (platform's set) | — | any | 2 min |
| container restarts, 24 h | 1 | 5 | — |
| container memory % of its limit | 85 | 95 | 5 min |
| database not connected | — | yes | 2 min |
| database response | 200 ms | 1,000 ms | 5 min |
| database connections % of max | 70 | 90 | 5 min |
| long-running queries | 1 | 3 | 5 min |
| cache hit ratio | < 95 % | < 90 % | 30 min |
| deadlocks, 24 h | 1 | 10 | — |
| locks waiting | 1 | 5 | 5 min |
| oldest open transaction | 10 min | 60 min | — |
| unapplied migrations | — | > 0 | after a deploy's verify window |
| p95 latency (last hour) | 1,000 ms | 3,000 ms | 10 min |
| 5xx share (last hour) | 1 % | 5 % | 5 min |
| unexpected exceptions (last hour) | 1 | 10 | — |
| timeouts and cancelled (last hour) | 5 | 50 | — |
| Celery tasks failed (last hour) | 1 | 10 | — |
| backup: a run with `ok: false` | — | at once | 1 report |
| backup: newest ok nightly older than | — | 26 h | after the first 26 h of `ready` |
| backup: off-site not ok for | — | 48 h | — |
| pending security updates | 1 for 7 days | 1 for 30 days | — |
| reboot required | 7 days | 30 days | — |
| unexpected public port | — | any | 1 report |
| version differs from the last deploy | warning (`degraded`) | — | 1 report |
| image digest not the release's | — | critical | 1 report |
| features file differs from the signed one, or invalid | — | critical (never muted, decision 30) | 1 report |
| days to provider renewal | 14 | 3 | daily |
| clock skew | 2 min | 10 min | 3 reports |
| report token rotation not confirmed | 24 h | — | — |
| maintenance: more than 48 h in any 7 days | at once (to Owners) | — | — |

4xx is shown, never alerted (users make mistakes). The backup rules are WORKFLOWS.md §9's, now on the agent's data
(decision 33).

### 6.2 Muting, limits and lifecycle

- Every rule goes through `notifications.services.open_alert` / `resolve_alert` (3a): one open alert per rule and
  server, escalation from warning to critical, a resolve message when it clears, in-app and email always, Telegram
  for critical.
- **`maintenance`** is a new server state (`ready ⇄ maintenance`, already in DATA_MODEL.md's state diagram), set with
  `servers.manage`, audited both ways (`servers.maintenance_started`, `servers.maintenance_ended`, as built in O1), with a written reason and a
  planned end of at most 24 h; at the planned end it ends by itself and any condition still true alerts. **Re-entry
  is limited**: a new window within 1 hour of the last one's end needs an Owner, and more than 48 h of maintenance in
  any 7 days opens a warning to all Owners. Every window is listed on the server's page (`MaintenanceWindow`).
- **Muted in `maintenance` and during a deploy window** (3f). **Features, image-digest and backup `ok: false` alerts
  are never muted** (decision 30 for features; a foreign image and a failed backup are never "expected"). Muted
  conditions are still recorded and shown on the page with a "muted" mark.
- **Limits.** Changing a threshold or override needs `monitoring.limits` (§7.3), is versioned (a stale write is
  refused with 409) and audited (`alert_rule.updated`: rule, server, old and new values). Hard bounds keep a limit
  from silencing a rule: a critical value can be moved only inside a fixed range per rule (for example disk critical
  between 85 and 98 %, p95 critical at most 10,000 ms), never removed; the probe-down, agent-silent, backup, features
  and image-digest rules cannot be changed at all.

### 6.3 As built in O3 (the rules on report data, limits and their bounds)

`backend/monitoring/rules.py` holds every rule that report data allows today; `backend/monitoring/limits.py` evaluates
them on each live report (never on a late one), under the `ServerHealth` lock of the ingest (DEVELOPMENT.md 2e). The
table below is generated from `rules.RULES` and is the one set of hard bounds: a value outside it is refused with
`400 out_of_bounds`, a warning that is not strictly before the critical (equal, or past it; for `db_cache_hit`,
where lower is worse, not strictly above it) with `400 warning_after_critical`, a rule marked fixed with
`409 rule_fixed`. A save carries all three values and is judged on that final pair, so one save may move the warning
past the old critical. A limit can be moved, never removed (a `null` critical is out of bounds). Every bound edge has
a strictly ordered partner (so a critical minimum is one step above an equal warning minimum); the guard test
`tests/guards/test_alert_bounds.py` loops over every rule and fails CI on a bound that could not be saved.

| Rule (`key`) | Unit | Warning | Critical | Sustained | Warning bounds | Critical bounds | Sustained bounds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CPU (`cpu`) | % | 80 | 95 | 5 min | 50–95 | 70–100 | 1 min–60 min |
| Memory (`memory`) | % | 85 | 95 | 5 min | 50–95 | 70–100 | 1 min–60 min |
| Disk (fullest mount) (`disk`) | % | 80 | 90 | — | 50–95 | 85–98 | fixed |
| Inodes (fullest mount) (`inodes`) | % | 80 | 90 | — | 50–95 | 85–98 | fixed |
| Disk busy (`disk_busy`) | % | 80 | 95 | 10 min | 50–99 | 70–100 | 1 min–60 min |
| Load per core (`load`) | ratio | 1.5 | 3 | 10 min | 0.5–5 | 1–10 | 1 min–60 min |
| Containers not running (`containers_down`) | count | — | 1 | 2 min | fixed | fixed | 1 min–15 min |
| Container restarts (24 h) (`container_restarts`) | count | 1 | 5 | — | 1–20 | 2–50 | fixed |
| Container memory of its limit (`container_memory`) | % | 85 | 95 | 5 min | 50–95 | 70–100 | 1 min–60 min |
| Database not connected (`db_down`) | flag | — | 1 | 2 min | fixed | fixed | 1 min–15 min |
| Database response (`db_ms`) | ms | 200 | 1000 | 5 min | 50–2000 | 200–10000 | 1 min–60 min |
| Database connections of max (`db_connections`) | % | 70 | 90 | 5 min | 50–95 | 70–100 | 1 min–60 min |
| Long-running queries (`db_long_queries`) | count | 1 | 3 | 5 min | 1–20 | 2–50 | 1 min–60 min |
| Database cache hit ratio (`db_cache_hit`) (lower is worse) | % | 95 | 90 | 30 min | 80–99.9 | 70–99 | 5 min–120 min |
| Deadlocks (24 h) (`db_deadlocks`) | count | 1 | 10 | — | 1–50 | 2–200 | fixed |
| Locks waiting (`db_locks`) | count | 1 | 5 | 5 min | 1–50 | 2–200 | 1 min–60 min |
| Oldest open transaction (`db_oldest_tx`) | s | 600 | 3600 | — | 60–7200 | 300–86400 | fixed |
| p95 latency (last hour) (`app_p95`) | ms | 1000 | 3000 | 10 min | 200–5000 | 500–10000 | 1 min–60 min |
| 5xx share (last hour) (`app_5xx`) | % | 1 | 5 | 5 min | 0.1–10 | 0.5–50 | 1 min–60 min |
| Unexpected exceptions (last hour) (`app_exceptions`) | count | 1 | 10 | — | 1–100 | 2–1000 | fixed |
| Timeouts and cancelled (last hour) (`app_timeouts`) | count | 5 | 50 | — | 1–500 | 2–5000 | fixed |
| Celery tasks failed (last hour) (`jobs_failed`) | count | 1 | 10 | — | 1–100 | 2–1000 | fixed |
| Pending security updates (`security_updates`) | days | 7 | 30 | — | 1–30 | 7–90 | fixed |
| Reboot required (`reboot`) | days | 7 | 30 | — | 1–30 | 7–90 | fixed |
| Unexpected public port (`public_port`) | count | — | 1 | — | fixed | fixed | fixed |
| Backup role not dedicated (`backup_role`) | flag | 1 | — | 5 min | fixed | fixed | 1 min–60 min |
| Backup session running (`backup_session`) | s | 21600 (6 h) | — | 5 min | 3600–43200 | fixed | 1 min–60 min |
| Backup session past its ceiling (`backup_overdue`) | flag | 1 | — | 5 min | fixed | fixed | 1 min–60 min |

- **Sustained and clear.** A level opens its alert only when it has held for the sustained time (0: the first
  report). Escalation to critical needs critical held for the same time. An open alert clears when the value has been
  below the warning for `min(sustained, 5 min)` (0: the first good report), so a value hovering at the line does not
  flap. A report with no value for a rule changes nothing.
- **Duration rules** (`security_updates`, `reboot`): the limits are days the condition has held (updates pending > 0,
  reboot required), counted from the first report that saw it.
- **5xx share** = `app_5xx / (app_rpm × 60)` × 100: the hour's 5xx count over the hour's requests, with `rpm` the
  hour's average per minute. The agent (O2b) reports both over the same last hour; a missing or zero `rpm` gives no
  value.
- **Public ports.** The expected set is a code constant, `{22, 80, 443}`; any other port the agent reports as open
  to the world is critical at once. A `null` list (`/2`: the agent could not read them) is no value: it never clears
  or raises the alert; an empty list is "none open" and does clear it. **Containers.** Until the platform names its expected set (PHASES.md, platform
  A-rows), `containers_down` counts every reported container whose state is not `running`; an empty list is no value (it never clears the alert).
- **Backups.** The newest stored run of a kind with `ok: false` opens `backup.failed` (critical, **never muted**) and clears
  when the newest run of that kind is ok. No ok `nightly` run for 26 h opens `backup.stale`, no ok `offsite` run for
  48 h opens `backup.offsite` (critical, muted in maintenance); both wait 26 h / 48 h after the server's first report.
- **Backup sessions.** `db_oldest_tx`, `db_long_queries` and the idle-in-transaction count are measured without
  the dedicated backup role's sessions (§2.2), so a nightly `pg_dump` longer than the warning never alerts.
  From `edtech-report/2` three warning-only rules watch that exclusion: `backup_role` (`backup_role_dedicated` is
  `false`: the backup runs as the app's user and nothing is excluded), `backup_session` (the oldest backup session
  has run 6 h or more; the warning is editable, 1 h to 12 h) and `backup_overdue` (the platform's own flag that the
  session passed its ceiling). Each opens after 5 minutes and clears after 5 good minutes, like the others; a `null`
  value changes nothing (a `/1` report has none). A `null` `backup_session_s` while `backup_role_dedicated` is `true`
  is read as 0 (the platform measures sessions only then, and `null` means none is open), so the alert clears when the
  backup ends.
- **Drift.** The entered vCPU, RAM and root-disk size are compared with the reported cores, memory and `/` mount; a
  difference above 10 % is marked on the server's page (`ServerHealth.drift`), never alerted.
- **Muting.** In a maintenance window every rule here except `backup.failed` is muted: the level is still recorded
  in `ServerHealth.rules` with `muted: true` and shown on the page.
- **Limits** (`AlertRule`): a fleet row per rule (`server` null) and a per-server override; effective = override,
  else fleet, else the default above. API: `GET /api/monitoring/limits/`, `POST /api/monitoring/limits/<key>/`,
  `GET /api/servers/<id>/limits/`, `POST /api/servers/<id>/limits/<key>/` and `…/<key>/clear/`, each change on the
  row's `version` (0 when there is none; `409 version_required` / `stale_version`; a removed override keeps its row, inactive, so its version never repeats and the server table answers it as `override_version`), audited `alert_rule.updated` /
  `alert_rule.cleared` with the values before and after. The editor is the "Alert limits" section of the server
  sheet; O4 moves it into the status page.
- **Deferred** (PHASES.md): version differs from the last deploy, image digest, unapplied migrations, the features
  file (3d/3h), and muting during a deploy window (3f). The probe-down, agent-silent, TLS and renewal rules are O1's
  and O2's and stay fixed in code.

## 7. The pages

### 7.1 Fleet overview (`/fleet/status`)

One table, one row per server: client, server, state badge (the six states of §4), version, CPU / memory / disk %,
p95, 5xx %, uptime 30 days, last live report, open alerts (count by severity), features days left, renewal date, and
(with `servers.costs`) monthly cost. Filters by state, client, provider; a summary row of stat cards (servers by state,
open critical alerts, servers renewing in 14 days). Sorted by the worst first. Needs `servers.view`.
Each row of the answer also has the address and the specs (`address`, `vcpu`, `ram_mb`, `disk_gb`, as `/api/servers/`
shows them to the same readers) and `certificate_days_left`: whole days to the expiry of the last certificate the probe
read, null when none is known, negative when it has expired. The list is not paged, so the page searches it by name,
client or address itself.

**Polished after O5 (owner's review of the demo, 2026-12-07).** The state measures whether the server answers the
probe and its agent reports, not whether every value is fine, so a server could read "Healthy" with a critical alert
open. The six states stay as they are (one list, here and on the server page), the column is named **Reachability**
and `ok` reads **"Up"**; a **Worst alert** column next to it shows the worst open alert as a severity badge with the
counts. The server page's header shows the same two facts as two badges. While a server is `down` or `silent` (or its
last report is stale) its last CPU, memory, disk and p95 are dimmed with "as of 12 min ago"; on the server page an
agent value is dimmed the same way, and any value whose source is stale. Every time is relative with the exact
Africa/Cairo time ("7 Dec 2026, 14:55") on hover and focus. The monthly cost shows its currency, says "billed yearly:
…" for a yearly cost (divided by 12 by the server), and the table ends with one subtotal per currency; there is no
converted total, since an exchange rate would need a new outbound destination (decision 18).

### 7.2 System status per server (`/fleet/servers/<id>/status`)

The layout of the reference screenshots:

- **Header:** "System status: <state>" with a badge, last check ("2 min ago"), the client's stage (`uat`/`live`), an
  auto-refresh selector (off, 30 s, 1 min, 5 min) and a refresh button. Auto-refresh reads the panel's own API only.
- **Tabs:** Overview · Infrastructure · Database · App performance · Errors · Security · Backups · Deploy · Jobs and
  services · Runtime · Alert limits. A dot on a tab marks a warning or critical inside it.
- **Each value is a row:** name; a detail line (for example "44.28 GB free of 47.05 GB", "12 cores"); a source line
  "Source: server agent · last check 2 min ago · data fresh · limits: warning 80, critical 95"; on the right the value
  and a badge (`healthy`, `warning`, `critical`, `stale` when the source is older than 3 reports, `muted`). The source
  is one of: external probe, server agent, panel records.
- **History:** a "24 hours / 7 days / 30 days" switch above the charts of the tab: infrastructure (CPU, memory, disk
  %; load; disk read/write; network rx/tx), database (transactions per minute, open connections, cache hit, size), app
  (requests per minute; p50/p95/p99), errors (5xx, 4xx, timeouts/cancelled).
- **Tables:** containers (name, state and health, CPU, memory used/limit, restarts, up since, image); disks and
  network interfaces; **slowest routes** (route template, requests, p95, mean, max, 4xx, 5xx; sortable; 10 a page,
  last hour or last day); latest server errors (route, status, exception class, time; "no server errors in this
  period" when empty); backup runs; maintenance windows.
- **Overview tab:** the inventory of §1 with drift marks (cost only with `servers.costs`), the probe results, uptime for
  24 h / 7 d / 30 d / 1 year, the outage list, open alerts. **No business numbers here** (§7.3).
- **Deploy tab:** installed version, image digests vs the release, last deploys (3f), features file and days left.
- **Alert limits tab:** the rules of §6.1 for this server, defaults and overrides; read with `servers.view`, edited with
  `monitoring.limits`.

Nothing on these pages downloads, copies or exports data (decision 22); there is no CSV, no "copy JSON". Pages need
`servers.view` (scope `all` or `own`, as servers today). The UI follows the panel's design system (decision 24), in the
panel's language.

### 7.3 Business numbers and the permissions (decision 33)

- **Business page per client** (`/clients/<id>/business`): the business counts of §2.2 with 30-day and 12-month charts.
  It is a **client** page, not a server page: it needs `clients.business_metrics` only, so a business role sees
  business numbers without any server access, and a technical role with `servers.view` does not see them (decision 21).
- **Which server counts.** `BusinessDay` takes a client's numbers from one server only, the client's **business source**
  (`Client.business_source`, → Server): set automatically when the client has exactly one server in service, changed
  with `servers.manage` (audited `client.business_source_changed`), and switched by the deploy engine when a
  replacement server takes over (decision 17). Reports from any other server of the same client keep their business
  values out of `BusinessDay`, so nothing is counted twice.
- **New permissions** (catalog, SECURITY_AND_PERMISSIONS.md §6.2):

| Permission | Scopes | Dangerous | What |
| --- | --- | --- | --- |
| `monitoring.limits` | all | no | edit alert thresholds and per-server overrides inside the hard bounds of §6.2 |
| `servers.costs` | all | no | see and edit server cost fields; the server itself is found through a server read permission (`servers.view` or another reader), so `servers.costs` alone reads nothing (decided 2026-12-06, PR #30 note 5) |
| `clients.business_metrics` | all (own deferred until a client has an account manager, PHASES.md) | no | see a client's business page |

**As built in O5.** The page is `/clients/<id>/business` (reached from the Business nav group's "Business" list and
from the client's sheet); the API is `GET /api/clients/<id>/business/` (the latest day, 30 days, 12 months: per-day
counters and orders summed per month, the totals from the month's last day) and `GET /api/business/clients/`. A
`BusinessDay` row's day is the **Africa/Cairo** date (the panel's `TIME_ZONE`) of the report's sample time; the
platform resets its per-day counters at Cairo midnight. The row is a rollup: a report replaces it, totals and per-day
counters alike, only if its sample time is not older than the stored one, so a late report (at most 1 hour old, §5.5)
fills a day without a row but never overwrites a newer one. A value a report did not measure (`null`) leaves the one
measured earlier that day. The source is changed by hand on the client's version
(SECURITY_AND_PERMISSIONS.md §6.2i). The deploy engine's switch (decision 17) comes with 3f.

**Client hub.** `GET /api/clients/<id>/students/` gives the hub the students count alone: `students_total` of the last
day that measured one, with `day`, `sampled_at`, `fresh`, `source_set` and `source_missing`. `fresh` is computed by
the server: that number's report was sampled within three report intervals (3 minutes); no number is not fresh. Same permission as the business
page (`clients.business_metrics`). The count comes from the server reports; the finance reports carry none.

**The source rule (owner's decision, 2026-12-07).** The candidates are the client's servers in service: `ready` or
`maintenance` (a server in maintenance still reports), not archived. A client that is not archived, has no source and
has exactly one candidate gets that server as its source, audited `client.business_source_changed` with actor
`system`. The rule runs in every write that changes a server's client, status or archive, the maintenance actions and
the expiry sweep included, and in a beat sweep every 5 minutes (which is also the backfill of older rows). A source
that leaves its client, is decommissioned or is archived stops being the source, and the rule runs again; a source in
maintenance stays. With two or more candidates and no source the panel does not guess: the client's sheet (client
readers) and its business page (`clients.business_metrics`) show a "no business source" warning, a flag with no
number. With no candidate there is no warning, because there is nothing to choose yet. An archived client is left
alone (no change and no warning), as the manual change refuses it.

## 8. The work, split by repository

### 8.1 Platform repository (its own PRs, in order)

| # | PR | What |
| --- | --- | --- |
| A1 | **Internal stats endpoint** | `GET /internal/stats/` in Django, never routed by nginx, reachable only on a **dedicated internal network** that only the backend and the agent containers join, and requiring a **shared random secret** in a header (generated on the server at install, root 0600, compared in constant time). Returns the database, app, jobs and business values of §2.2 as aggregates. Includes the request-metrics middleware (route templates, latency histograms kept in Redis per minute), the exception-class counter and the business counters of decision 33 (counts and sums only). |
| A2 | **The checker** | a root-run systemd timer every 5 minutes, fixed script from the release, that writes one JSON snapshot readable by the agent: containers (through the Docker socket, which only it touches), Docker disk use, the backup scripts' status file (backups write it on success and failure; a failed write never fails the backup), fail2ban and SSH counts, ufw and ports, updates and reboot required. |
| A3 | **The agent** | a small non-root container (no Docker socket, read-only `/proc` and `/sys`, read-only snapshot file) that every 60 s reads host metrics, the snapshot and A1, builds an `edtech-report/1` report, and POSTs it with its token; the stream, sequence and spool of §5.4–5.5; the shared schema test vector. Its only outbound destination is the panel's hooks host. |
| A4 | **Token install** | the fixed dispatcher command `report-token install` (decision 25 as amended; token on stdin) that writes the agent's env file (root 0600) and restarts the agent; and the bootstrap step that does the same with the first token. |
| A5 | **Contract update** | SERVER_CONTRACT.md: §3 the agent's outbound call; §10 the detailed-health probe dropped; `HEALTH_TOKEN` removed from the server's env files and the bootstrap; the signed backup heartbeat (P2) replaced by the status file of A2; the checker and agent in the server baseline. |

A1 and A2 can run in parallel; A3 needs both; A4 before the first server reports.

### 8.2 Panel repository (replaces row 3b; each one PR)

| # | PR | Needs | Server access? |
| --- | --- | --- | --- |
| O1 | **Inventory and probe**: `Client.domain`, the new `Server` fields (provider ref, plan, cost with `servers.costs`), IP-only probe targets, the `probes` module (§2.1) and its guard, `ServerHealth`, `ProbeSample`, `Outage`, `UptimeDay`, down, TLS and renewal alerts, the `maintenance` state with its limits and muting | 3a | no |
| O2 | **Ingest**: `ReportToken` (hash, rotation, revoke, audit), the ingest endpoint with §5's auth, limits, schema, ordering, replay and skew rules, its entry in the endpoint guard, `ReportSample`, `BackupRun`, rollups and retention, "agent silent" | O1 | no (tokens are delivered by O2b) |
| O2b | **Token delivery** over the SSH channel (the A4 command) and at bootstrap | O2, 3e, A4 | yes |
| O3 | **Rules on report data**: `AlertRule` with defaults, overrides and hard bounds, `monitoring.limits`, every §6.1 rule on report data (backup rules included: this is 3c's work, decision 33), drift marks, muting in deploys (with 3f) | O2 | no |
| O4 | **Status pages**: fleet overview and the per-server page with its tabs, charts and tables | O2 (pages fill as data arrives) | no |
| O5 | **Business page**: `BusinessDay`, `Client.business_source`, `clients.business_metrics`, the client business page | O2, A1 | no |

Rows 3d and later of phase-3.md §7 keep their order. **3c becomes part of O3** (the backup rules on the agent's data;
there is no `/hooks/backup/` endpoint). 3f needs O1 (the deploy window mutes O1's alerts), and its version and
"backup fresh" checks read the agent's reported values (O2, O3).

## 9. Threats and what holds

| If this is stolen | They get | What holds |
| --- | --- | --- |
| the panel database | token hashes, the inventory, samples | no token can be rebuilt from a hash; no server can be read; the SSH keys stay in the vault under `SSH_KEK` (decision 25); no `HEALTH_TOKEN` or heartbeat key exists any more |
| one server's token | can post fake reports for that one server, **but only from that server's registered address** | used from anywhere else it is refused and a critical alert opens; it cannot read anything; reports are bounded by the schema and the rate limit; revoke is one action. **What it can still do from the server itself** (a compromised server, or someone on it): post false values, so it **can hide backup, feature-file and image-digest failures** and other inside-only numbers until the rules of O3 cross-check them; the external probe still sees the real server, so a forged "all healthy" **cannot hide a dead server** |
| the ingest endpoint | a public URL | auth before the body, size and rate limits at the edge and in Django, a strict schema, no answer body |
| a compromised platform server | its own token and agent | the same as one token; it cannot reach another server's data or the panel's API (SECURITY_AND_PERMISSIONS.md T7) |
| another container on a platform server | the internal network | A1 needs its own network and the shared secret; its answer holds aggregates only |

## 10. Effect on existing documents

Updated in the same PR as this design (they described the retired token and heartbeat):

- phase-3.md §1, §5.3, §6.2, §6.3 and §7: monitoring, backup freshness and the 3b and 3c rows point here.
- SECURITY_AND_PERMISSIONS.md: assets, T5 and T7 (the report token replaces the heartbeat key; no `HEALTH_TOKEN`), the
  unauthenticated-endpoint list (`/hooks/report/` replaces `/hooks/backup/`), the vault's `DATA_KEK` contents, and
  `servers.secrets`.
- ARCHITECTURE.md: the hooks host's paths and the `DATA_KEK` row.
- DATA_MODEL.md: `ServerCredential` kinds (`health_token` and `backup_heartbeat` removed), `BackupSignal`'s source.
- WORKFLOWS.md §4 (bootstrap delivers the report token, no `HEALTH_TOKEN` or heartbeat key), §9 (backups through the
  agent), §12 (offboarding revokes the report token), §14 (P2 reworded).
- BREAK_GLASS.md: the backup and rotation lines.

Updated by the PRs that build them: DATA_MODEL.md gains the tables of §4 (O1, O2, O5); the catalog gains the three
permissions (O1, O3, O5).

**Stored `HEALTH_TOKEN` values.** The panel stores none today: `ServerCredential` is not built yet (3e), and with the
`health_token` kind removed it never will. Any value on a server (`backend/.env.prod`) is deleted by the platform's
A5 and by the next bootstrap or deploy; any copy an operator kept by hand is destroyed.

## 11. Decision 18 and other decisions

- **Decision 18 does not change.** It lists the panel's **outbound** destinations; the agent pushes **into** the
  panel, so it adds no destination. The probe stays as decision 18 describes it (the address on the record, an IP,
  HTTPS only, no redirects, no credentials); the one probe that would have sent a credential is retired. The panel's
  **inbound** public surface changes by one endpoint on the hooks host (`/hooks/report/` instead of `/hooks/backup/`).
- **Decision 25 is amended** (Moataz, 2026-12-06): the dispatcher's fixed commands are `deploy vX.Y.Z [--dry-run]`,
  `features install` and `report-token install`.
- **Decision 33** records the owner's answers of §12 (push, backups through the agent, the business numbers, the three
  permissions, retention, retiring the detailed probe and its token).
- **Decisions 17 and 20 (no credentials stored):** a token hash is not a usable credential; nothing new is stored in a
  form that opens anything. The secret exists in the panel only in memory while it is delivered.
- **Decision 21 (no technical access for business roles):** server pages need `servers.view`; business numbers have
  their own client page and permission (§7.3).
- **Decision 22 (no export):** no download or copy anywhere on these pages.
- **Decision 30:** features alerts are never muted, here too.

## 12. The owner's answers (Moataz, 2026-12-06)

1. **Push agent plus outside check:** yes.
2. **A new SSH command `report-token install`:** yes; decision 25 amended.
3. **Backups through the agent:** yes; the separate signed backup heartbeat is dropped.
4. **Business numbers** (counts and sums only): total students; active students 7 d / 30 d; new registrations per day;
   orders per day (count and amount); watch hours; exam attempts; interactive answers; daily actions.
5. **Alert limits:** a new `monitoring.limits` permission, not Owner-only.
6. **Money and business numbers:** their own permissions (`servers.costs`, `clients.business_metrics`), keeping
   decision 21's split.
7. **Retention:** replaced by the owner's rule of 24 Dec: nothing measured or reported is deleted (§4).
8. **The detailed health check:** retired with its token; stored `HEALTH_TOKEN` values are deleted (§10).
