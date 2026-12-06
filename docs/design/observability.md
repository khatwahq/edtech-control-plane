# Fleet observability design: inventory, probes, the reporting agent, status pages

Status: **proposed** (Moataz asked for it on 2026-12-06; it replaces the 3b work). Nothing here is decided until the
owner answers §12. It does not change a decision by itself: §11 lists what it touches.

Sources: [design/phase-3.md](phase-3.md) (§6 alerts and the monitoring base, §7 the order of work),
[DECISIONS.md](../DECISIONS.md) (12, 17, 18, 20, 21, 22, 25, 30), [WORKFLOWS.md](../WORKFLOWS.md) §4, §9 and §11,
[DATA_MODEL.md](../DATA_MODEL.md), [SECURITY_AND_PERMISSIONS.md](../SECURITY_AND_PERMISSIONS.md),
[ARCHITECTURE.md](../ARCHITECTURE.md); the platform repository's `docs/SERVER_CONTRACT.md` §3 and §10 (cited as
`platform:SERVER_CONTRACT.md`). The page layout follows four reference screenshots the owner supplied (a "System
status" page of another product: overview, infrastructure, database, app performance and errors tabs). Their layout
and thresholds are copied, never their brand or names.

## 0. The goal in one paragraph

The panel is Khatwa's operating system: every fact about every client server lives in it and can be seen there. That
means three kinds of facts: what we **bought and installed** (the inventory, §1), whether the server **answers from
outside** (the external probe, §2.1), and what the server **sees from inside** (host, containers, database, app,
business counts, reported by an agent, §2.2). The panel never reads a server with a credential; the server pushes its
own report, and the panel can still notice a dead server because the probe does not depend on the server's goodwill.

## 1. The inventory per server and per client

Each fact has one **source**. "Entered" facts are typed by staff and audited; "reported" facts come from the agent and
are never edited by hand; where both exist the page shows both and flags a difference (**drift**).

| Fact | Where | Source | Notes |
| --- | --- | --- | --- |
| provider (Contabo, AWS, Hostinger, …) | `Server.provider` (exists) | entered | free text today; proposed: a short list plus "other" |
| VPS name at the provider, plan name | `Server.provider_ref`, `Server.plan` (new) | entered | the provider's own label, for support tickets |
| region | `Server.region` (exists) | entered | |
| CPU, RAM, disk | `Server.vcpu/ram_mb/disk_gb` (exist) | entered **and** reported | drift if the reported value differs by more than 10 % (a provider downgrade, a resized disk) |
| IP address | `Server.address` (exists) | entered **and** reported | the probe connects here (§2.1); drift is a warning |
| domain | `Client.domain` (new; planned in DATA_MODEL.md, never built) | entered | `^[a-z0-9-]+(\.[a-z0-9-]+)+$`, lower case, no scheme or path; the probe and TLS names derive from it (§2.1) |
| SSH: host-key fingerprint, user | `Server.ssh_host_key_fingerprint` (exists); the user is always `edtech-ops` (decision 25) | entered at bootstrap, pinned | **never** a private key or password here; the SSH private key is the separate `ServerCredential` of decision 25, never shown |
| renewal date | `Server.renewal_date` (exists) | entered | an alert 14 and 3 days before (§6) |
| cost | `Server.cost_amount`, `cost_currency`, `cost_period` (new: month/year) | entered | business data; who may see it is open question §12.6 |
| installed version | `Server.installed_release` (exists, set by deploys) | entered by the deploy engine **and** reported | a mismatch is `degraded` (phase-3.md §6.2), now without any token (§2.2) |
| image digests | reported | reported | compared with the release's digests (`Release`, phase 2); a foreign digest is critical |
| features file: version, expiry, enabled keys | `FeatureFile` (3d) **and** reported | both | the server's own reading of its installed file; a difference to what the panel signed is critical (phase-3.md §6.2 "features delivery") |
| uptime / downtime history | `Outage`, `UptimeDay` (new, §4) | derived from the probe | kept for the life of the client (§4) |
| OS and kernel | reported | reported | shown, no alert |

Editing entered facts needs `servers.manage` (existing; scope `all`), is versioned like every server edit, and is
audited (`server.updated` with the changed field names, not values, as today). `Client.domain` needs
`clients.manage`, audited as `client.updated`.

## 2. Two data paths

### 2.1 The external probe (from the panel, every 60 s)

Kept from phase-3.md §6.3, because it is **the only thing that notices a dead server**: a server that is off, cut from
the network or whose agent has died says nothing, and silence alone cannot tell "dead" from "agent broken".

- **Targets.** The panel connects to `Server.address` on port 443 and sends the client's domain as the TLS name (SNI)
  and the `Host` header. Three requests: `GET https://api.<domain>/api/health/`, `GET https://<domain>/`,
  `GET https://dashboard.<domain>/` (platform:SERVER_CONTRACT.md §10). The certificate must verify for that name.
  Connecting to the recorded address, not to whatever DNS says, keeps decision 18's "the address on the server's
  record" and means a hijacked DNS record cannot point the probe elsewhere.
- **Rules (decision 18, as amended 2026-12-06):** HTTPS only, certificate verified, **no redirect followed** (a 3xx is
  a failure), **no credential sent** (no token, cookie or auth header), `GET` only, 10 s timeout, the answer read up to
  4 KB and parsed only for `{"status": "ok"}` on the API probe.
- **TLS** of the four names (`<domain>`, `www.`, `api.`, `dashboard.`): read daily from the same handshake; days left
  stored.
- **The detailed health probe with `X-Health-Token` (platform:SERVER_CONTRACT.md §10) is dropped.** It sent a
  credential, which decision 18 now forbids, and the agent reports the same facts (version, database, Redis, pending
  migrations) without the panel holding a token. `HEALTH_TOKEN` is then no longer delivered to the panel (§8, P-item).
- **Down** = 3 consecutive failures of the same probe (about 3 minutes), as the contract says; one failure is recorded
  only. During a deploy (3f) failures are expected and not alerted.
- One small `probes` module, the only code allowed to open these connections; the guard and an import-linter contract
  allow it only for the targets above, built from the server's record (never a URL typed by a user or read from a
  report).

### 2.2 The reporting agent (from each server, every 60 s)

A small program on each LMS server **pushes** a report to the panel's ingest API (§5). It holds one per-server token
that can do one thing: "report for this server". The panel stores only the token's hash. **The panel never needs a
credential to read a server.**

What the agent reports (all aggregates; §3):

| Group | Values |
| --- | --- |
| host | CPU %, cores, load 1/5/15, memory used/total, swap, disk used/total per mount, inodes used/total, disk busy % and read/write bytes/s (top disk), network rx/tx bytes/s, errors and drops (active interfaces), uptime, OS and kernel, reboot required |
| containers | per container of the platform's compose project: name, image (repository, tag, digest), state, health, started at, restarts (total and last 24 h), CPU %, memory used/limit; Docker disk use (images, volumes, build cache) |
| database | connected, response time of a fixed `SELECT 1`, connections used/max, active/idle/idle-in-transaction counts, long-running queries (> 30 s) count, cache hit ratio, deadlocks (24 h), database size, oldest open transaction age, locks waiting, unapplied migrations count |
| app | requests per minute, p50/p95/p99 and mean latency, 4xx and 5xx counts, unexpected exceptions, timeouts and client-cancelled requests, active sessions count; per **route template** (top 50 by p95, last hour): requests, p95, mean, max, 4xx, 5xx |
| jobs and services | Celery queue lengths, tasks failed in the last hour, beat last run, Redis connected and memory, nginx up, certbot timer enabled |
| security | SSH auth failures (last hour), fail2ban banned count, pending security updates, reboot required, ufw active, listening public ports vs the contract's list (22, 80, 443), app failed sign-ins and locked accounts (last hour) |
| backups | the last nightly and off-site run: stamp, ok, size, dump entries (WORKFLOWS.md §9; see §12.3) |
| release | installed version, image digests, features file (version, expiry, enabled keys, state) |
| business | students total, active users (day / 7 days / 30 days), daily actions (sign-ins, lessons viewed, exam attempts), orders (count and amount per currency, per day) |

### 2.3 Push or pull: why push

| | Pull (panel reads each server) | **Push (server reports to the panel)** |
| --- | --- | --- |
| credentials | the panel holds a read credential per server (a token, or an SSH user); a stolen panel can read every server | the panel holds only token **hashes**; a stolen panel can read nothing and cannot pose as a server |
| decision 18 | needs a credential sent to each server (forbidden) | nothing new sent; the probe stays credential-free |
| server surface | a new reachable endpoint or SSH polling on each server (SSH polling is forbidden by platform:SERVER_CONTRACT.md §3, fail2ban and ufw `limit`) | no inbound port; the server only makes one outbound HTTPS call |
| a dead server | noticed (the read fails) | not noticed by the agent alone; **the external probe covers it** (§2.1) |
| gaps | lost if the panel is down | the agent spools up to 60 reports and sends them late (§5.5) |
| fleet of 50 | 50 connections a minute from the panel, scheduling and timeouts in the worker | 50 small POSTs a minute into one endpoint |

**Choice: push, plus the external probe.** Pull would make the panel the keeper of 50 read credentials and open a
new door on every server; push keeps both sides closed and the probe answers the one question push cannot.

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
- Business counts are the client's commercial data: shown only with a permission (§12.6), never in alert texts, never
  exported (decision 22).

## 4. Storage and retention

New app `monitoring` (proposed name). Wide rows, one per server per minute, so 50 servers stay small.

| Table | What | Kept |
| --- | --- | --- |
| `ServerHealth` | one row per server: overall state (`ok`, `degraded`, `down`, `unknown`, `silent`), since, last probe result per kind, last report at, last values the pages show | always (current state) |
| `ProbeSample` | per server per minute: the three probe results (ok, status, ms, error code) | **raw 30 days** |
| `ReportSample` | per server per accepted report: received at, sent at, sequence, the host/db/app/jobs/security numbers as typed columns; containers as a small capped JSON list validated by the schema | **raw 48 h** (the 24 h charts) |
| `RouteStatHour` | per server per hour per route template (top 50) | 30 days |
| `MetricHour` | per server per hour: min/mean/max of each numeric column, sums of counters | **13 months** (7 d and 30 d charts, a year back) |
| `MetricDay` | per server per day: the same at day level | for the life of the client |
| `Outage` | per server: start, end, which probe, cause (`down`, `silent`, `deploy`) | for the life of the client |
| `UptimeDay` | per server per day: uptime % from the probe | for the life of the client |
| `BusinessDay` | per client per day: the business counts | for the life of the client |
| `ReportToken` | per server: key id, SHA-256 of the secret, created, last used, revoked at; at most two live (rotation) | revoked rows 1 year |

Charts read: 24 h from `ReportSample` (1,440 points), 7 d and 30 d from `MetricHour` (168 and 720 points). Rollups
run in the worker every hour and nightly; deletes run nightly in batches (or by daily partitions if needed later).

**Size for 50 servers** (row sizes estimated with indexes):

| Table | Rows | Size |
| --- | --- | --- |
| `ReportSample`, 48 h | 50 × 1,440 × 2 = 144,000 × ~1.5 KB | ~220 MB |
| `ProbeSample`, 30 d | 50 × 1,440 × 30 = 2.16 M × ~120 B | ~260 MB |
| `RouteStatHour`, 30 d | 50 × 24 × 50 × 30 = 1.8 M × ~150 B | ~270 MB |
| `MetricHour`, 13 months | 50 × 24 × 395 = 474,000 × ~1 KB | ~470 MB |
| `MetricDay`, `UptimeDay`, `BusinessDay`, `Outage` | ~20,000 rows a year each | ~30 MB a year |

About **1.3 GB steady state** for 50 servers, growing ~30 MB a year; well inside one Postgres. Writes: ~50 inserts a
minute plus 150 probe rows, which Postgres handles easily. Backups of the panel grow accordingly (WORKFLOWS.md §11).

## 5. The ingest API

`POST https://hooks.<cp-domain>/hooks/report/` on the public `hooks` host (ARCHITECTURE.md: the hooks host already
takes signed, public calls). Not on `cp.<domain>`, which may be IP-restricted (decision 10).

### 5.1 Authentication

- `Authorization: Bearer <key_id>.<secret>`; `key_id` is 12 random characters, `secret` 32 random bytes in base64url.
- The panel looks the row up by `key_id`, compares `SHA-256(secret)` with `hmac.compare_digest`, and checks the row
  is live and belongs to a server in `ready` (or `maintenance`). The token says nothing about which server it is beyond
  its row; the report's `server` field must match the row's server, or the report is refused.
- **Scope:** the token can only `POST` reports for its own server. It opens no session, reads nothing (the answer is
  `204` with no body, or an error code), and no other endpoint accepts it.
- The header is checked **before** the body is read. Failures answer `401` with no detail and count per source IP;
  20 failures in 10 minutes from one IP block it for 1 hour at the edge, and 100 failures an hour in total open a
  warning alert (someone is guessing).
- **Issue and rotation.** The panel makes the token in memory, sends it to the server over the SSH channel on stdin
  (decision 25; a new fixed dispatcher command, see §11 and §12.2), stores only the hash, and forgets the secret. At
  bootstrap it goes with the other per-server values (WORKFLOWS.md §4). Rotation issues a second token, delivers it,
  and revokes the old one when the first report with the new one arrives (or after 24 h). Issue, rotate and revoke
  are audited (`report_token.issued`, `.rotated`, `.revoked`: server and key id only). Decommissioning revokes it
  (WORKFLOWS.md §11 step 5).
- **Never** shown in the UI, returned by an API, logged, audited or put in an alert; the agent's env file on the
  server is root-readable only.

### 5.2 Limits

- One report per server per 50 s (a second one inside 50 s gets `429`, except spooled late reports, §5.5, which are
  capped at 10 a minute).
- Body ≤ 64 KB, `Content-Type: application/json`, no compression accepted (no decompression bombs).
- The edge (Caddy) limits the path to 600 requests a minute in total and the body to 64 KB before Django sees it.

### 5.3 Schema validation

- A versioned schema (`edtech-report/1`), strict: unknown keys refused, every number typed and bounded (percentages
  0–100, counts ≥ 0 and capped), every string an enum or a strict pattern (route templates
  `^(GET|POST|PUT|PATCH|DELETE) /[a-z0-9/_<>:-]{0,120}$`, image refs, version `^v\d+\.\d+\.\d+$`, exception class
  names `^[A-Za-z_][A-Za-z0-9_.]{0,80}$`), lists capped (containers 30, routes 50, mounts 10, interfaces 8).
- The schema lives in **both** repositories with one shared test vector (as the features file does).
- A refused report answers `422` with one error code (never an echo of the input) and is counted; 10 refused in a row
  from one server opens a warning "agent reports are refused" (usually a version skew between agent and panel).

### 5.4 Replay and clock skew

- Every report carries `seq` (an integer the agent increases by one per report, kept across restarts) and `sent_at`.
- The panel keeps the last `seq` per server; a report with `seq` ≤ the last one is answered `204` and ignored
  (an agent retry is harmless, a replayed capture changes nothing).
- `sent_at` must be within ±10 minutes of the panel's clock for a live report. The panel stores **its own receive
  time** as the sample time, so a wrong server clock cannot move data in the charts.
- Skew over 2 minutes opens a warning "clock skew" (NTP broken: TLS, TOTP on the platform and backups depend on time).

### 5.5 When a server stops reporting

- The agent spools up to 60 reports when the panel is unreachable and sends them oldest first when it comes back,
  marked `late: true`; a late report up to 1 hour old is stored at its `sent_at` minute (checked against the gap and the
  sequence), older ones are dropped and counted.
- **No report for 5 minutes** → `ServerHealth` `silent`; **15 minutes** → warning alert "agent silent"; **60
  minutes** → critical (the reference page uses 15 and 60 minutes).
- If the external probe also fails, the probe's **down** alert is the one that fires (the server is dead, not just the
  agent); "agent silent" is not opened on top of it.
- Silent while in `maintenance` or during a deploy: not alerted (§6.2).

## 6. Alerts on this data

### 6.1 Thresholds

Defaults below (from the reference screenshots and phase-3.md §6.2). Each rule has a warning and a critical value, a
"sustained for" time and a clear-below time (hysteresis), so one spike does not page anyone. They are data
(`AlertRule` with defaults; a per-server override), edited on the "Alert limits" tab (§7).

| Signal | Warning | Critical | Sustained |
| --- | --- | --- | --- |
| probe down (§2.1) | — | 3 failures | 3 min |
| TLS days left | < 14 | < 3 | daily |
| agent silent | 15 min | 60 min | — |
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
| pending security updates | 1 for 7 days | 1 for 30 days | — |
| reboot required | 7 days | 30 days | — |
| unexpected public port | — | any | 1 report |
| version differs from the last deploy | warning (`degraded`) | — | 1 report |
| image digest not the release's | — | critical | 1 report |
| features file differs from the signed one, or invalid | — | critical (never muted, decision 30) | 1 report |
| days to provider renewal | 14 | 3 | daily |
| clock skew | 2 min | 10 min | 3 reports |

4xx is shown, never alerted (users make mistakes). Backups follow WORKFLOWS.md §9 and 3c's rules, whichever path
carries the signal (§12.3).

### 6.2 Muting and lifecycle

- Every rule goes through `notifications.services.open_alert` / `resolve_alert` (3a): one open alert per rule and
  server, escalation from warning to critical, a resolve message when it clears, in-app and email always, Telegram
  for critical.
- **Muted in `maintenance`** (a new server state, `ready ⇄ maintenance`, already in DATA_MODEL.md's state diagram, set
  with `servers.manage`, audited both ways, with a required end time of at most 24 h, after which it ends by itself and
  any condition still true alerts) **and during a deploy window** (3f). **Features and image-digest alerts are never
  muted** (decision 30). Muted conditions are still recorded and shown on the page with a "muted" mark.
- Changing a threshold or override needs a permission (§12.5), is versioned and audited (`alert_rule.updated`: rule,
  server, old and new values). A critical value can be raised but not removed, and the probe-down and features rules
  cannot be changed at all.

## 7. The pages

### 7.1 Fleet overview (`/fleet/status`)

One table, one row per server: client, server, state badge (`ok`, `degraded`, `down`, `silent`, `maintenance`),
version, CPU / memory / disk %, p95, 5xx %, uptime 30 days, last report, open alerts (count by severity), features
days left, renewal date, and (with the permission, §12.6) monthly cost. Filters by state, client, provider; a summary row
of stat cards (servers by state, open critical alerts, servers renewing in 14 days). Sorting by the worst first.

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
  period" when empty).
- **Overview tab:** the inventory of §1 with drift marks, the probe results, uptime for 24 h / 7 d / 30 d / 1 year,
  the outage list, open alerts, and (with the permission) the business counts with 30-day charts.
- **Deploy tab:** installed version, image digests vs the release, last deploys (3f), features file and days left.
- **Alert limits tab:** the rules of §6.1 for this server, defaults and overrides, editable with the permission.

Nothing on these pages downloads, copies or exports data (decision 22); there is no CSV, no "copy JSON".
Pages need `servers.view` (scope `all` or `own`, as servers today); the business section and cost need §12.6's
permission. The UI follows the panel's design system (decision 24), in the panel's language.

## 8. The work, split by repository

### 8.1 Platform repository (its own PRs, in order)

| # | PR | What |
| --- | --- | --- |
| A1 | **Internal stats endpoint** | `GET /internal/stats/` in Django, reachable only on the compose network (not routed by nginx; refused unless the request comes from the agent's container network), returning the database, app, jobs and business values of §2.2 as aggregates. Includes the request-metrics middleware (route templates, latency histograms kept in Redis per minute), the exception-class counter and the business counters (counts and sums only). |
| A2 | **The checker** | a root-run systemd timer every 5 minutes, fixed script from the release, that writes one JSON snapshot readable by the agent: containers (through the Docker socket, which only it touches), Docker disk use, backups status, fail2ban and SSH counts, ufw and ports, updates and reboot required. |
| A3 | **The agent** | a small non-root container (no Docker socket, read-only `/proc` and `/sys`, read-only snapshot file) that every 60 s reads host metrics, the snapshot and A1, builds an `edtech-report/1` report, and POSTs it with its token; the spool of §5.5; the shared schema test vector. Its only outbound destination is the panel's hooks host. |
| A4 | **Token install** | a fixed dispatcher command (`report-token install`, token on stdin) that writes the agent's env file (root 0600) and restarts the agent; and the bootstrap step that does the same with the first token. Needs decision 25's list amended (§12.2). |
| A5 | **Contract update** | SERVER_CONTRACT.md: §3 the agent's outbound call; §10 the detailed-health probe dropped and `HEALTH_TOKEN` retired; the checker and agent in the server baseline. |

A1 and A2 can run in parallel; A3 needs both; A4 before the first server reports.

### 8.2 Panel repository (replaces row 3b; each one PR)

| # | PR | Needs | Server access? |
| --- | --- | --- | --- |
| O1 | **Inventory and probe**: `Client.domain`, the new `Server` fields (provider ref, plan, cost), the `probes` module (§2.1) and its guard, `ServerHealth`, `ProbeSample`, `Outage`, `UptimeDay`, down and TLS alerts, renewal alerts, `maintenance` state and muting | 3a | no |
| O2 | **Ingest**: `ReportToken` (hash, rotation, revoke, audit), the ingest endpoint with §5's auth, limits, schema, replay and skew rules, `ReportSample`, rollups and retention, "agent silent" | O1 | no (tokens are delivered later by O2b) |
| O2b | **Token delivery** over the SSH channel (the A4 command) and at bootstrap | O2, 3e, A4 | yes |
| O3 | **Rules on report data**: `AlertRule` with defaults and overrides, every §6.1 rule on report data, drift marks, muting in deploys (with 3f) | O2 | no |
| O4 | **Status pages**: fleet overview and the per-server page with its tabs, charts and tables | O2 (pages fill as data arrives) | no |
| O5 | **Business section**: `BusinessDay`, the business part of the overview tab, its permission | O4, A1 | no |

Rows 3c and later of phase-3.md §7 keep their order. 3c (backup freshness) either stays as designed or reads the
backup values from the agent's report (§12.3). 3f's "needs 3b" becomes "needs O1" (the deploy window mutes O1's
alerts) and its version check reads the agent's reported version.

## 9. Threats and what holds

| If this is stolen | They get | What holds |
| --- | --- | --- |
| the panel database | token hashes, the inventory, samples | no token can be rebuilt from a hash; no server can be read; the SSH keys stay in the vault under `SSH_KEK` (decision 25) |
| one server's token | can post fake reports for that one server | it cannot read anything; reports are bounded by the schema and the rate limit; the external probe still sees the real server, and a forged "all healthy" cannot hide a dead server; rotation is one command |
| the ingest endpoint | a public URL | auth before the body, size and rate limits at the edge and in Django, a strict schema, no answer body |
| a compromised platform server | its own token and agent | the same as one token; it cannot reach another server's data or the panel's API |

## 10. Effect on existing designs

- phase-3.md §6.3 is replaced by §2 and §4 here; §6.2's health rows are §6.1 here; §7 row 3b becomes O1–O5.
- WORKFLOWS.md §4 (bootstrap) delivers the report token instead of `HEALTH_TOKEN`; §11 (decommission) revokes it.
- DATA_MODEL.md gains the tables of §4 when O1 and O2 are built (the docs are updated by those PRs).

## 11. Decision 18 and other decisions

- **Decision 18 does not change.** It lists the panel's **outbound** destinations; the agent pushes **into** the
  panel, so it adds no destination. The probe stays as decision 18 describes it (the address on the record, HTTPS
  only, no redirects, no credentials); this design also drops the one probe that would have sent a credential. The
  panel's **inbound** public surface grows by one endpoint on the hooks host (§5); decisions do not list inbound
  endpoints today, and ARCHITECTURE.md will.
- **Decision 25 changes (owner decision needed, §12.2):** its list of fixed dispatcher commands (`deploy`,
  `features install`) gains `report-token install`, so the panel can deliver and rotate tokens over SSH.
- **Decisions 17 and 20 (no credentials stored):** a token hash is not a usable credential; nothing new is stored in a
  form that opens anything. The secret exists in the panel only in memory while it is delivered.
- **Decision 21 (no technical access for business roles):** the status pages are technical (`servers.view`); the
  business counts are a separate permission (§12.6), so a business role can see business numbers without server access.
- **Decision 22 (no export):** no download or copy anywhere on these pages.
- **Decision 30:** features alerts are never muted, here too.

## 12. Open questions for Moataz

1. **Push agent plus outside probe:** do you agree with push (the server reports in, the panel never logs in to read)
   rather than pull? Recommended: push.
2. **A new SSH command:** may the panel's SSH key run one more fixed command, `report-token install`, to deliver and
   rotate each server's report token? (This changes decision 25's list.) Without it, tokens are installed by hand at
   bootstrap and on rotation.
3. **Backups through the agent:** should backup results come in the agent's report (one token, one endpoint), instead
   of the separate signed backup heartbeat planned in 3c and WORKFLOWS.md §9? Recommended: yes, through the agent;
   the backup script writes a status file the agent reports within 5 minutes.
4. **Business numbers:** which ones matter most to you (students total, active users, lessons viewed, exam attempts,
   orders count and amount)? Anything else, as long as it is a count or a sum?
5. **Alert limits:** who may change thresholds: Owners only, or a new `monitoring.limits` permission?
6. **Who sees money and business numbers:** server cost and the client's business counts, with `servers.view`, or with
   a separate permission (recommended, so a technical role sees servers without the money)?
7. **How long to keep history:** raw minutes 48 h, hourly 13 months, daily for the client's life (§4). Enough?
8. **Retiring the detailed health probe:** agree to drop the `X-Health-Token` probe and `HEALTH_TOKEN`, since the
   agent reports the same facts? Recommended: yes.
