# Architecture

Phase 0 design. Written 2026-12-02 against the platform repo `edtech-platform-fullstack` (read only; first at
`ea6f31b`; deploy.sh re-read at `44c8518`, the head of platform PR #37, which is merged into main as `12bec79`: re-test
against it in phase 2.5). Platform documents are cited as `platform:<file> §n`. Owner decisions:
[DECISIONS.md](DECISIONS.md). Anything not checked is marked **unverified**.

## 1. Shape

One Django project, API first, modular monolith. One React SPA for staff. Later, one Teacher Panel SPA on a separate API
surface. Postgres is the only source of truth. Redis is only the Celery broker, the cache and the rate-limit
counters, and nothing in it must survive a restart.

```
                  internet
                     │
        ┌────────────┴─────────────────────────────────────────┐
        │ edge: Caddy (TLS) on the control-plane VPS           │
        │  cp.<domain>        staff SPA + /api/      (could go behind VPN/allowlist later)
        │  hooks.<domain>     /hooks/github/ , /hooks/report/ , /hooks/monthly/ , /hooks/sales/ , /hooks/sales-totals/ , /hooks/learning/  (public, signed or token)
        │  registry.<domain>  Zot image registry               (public, client servers pull)
        │  portal.<domain>    Teacher Panel (later)            (public, client users)
        └────────────┬─────────────────────────────────────────┘
                     │
   web (gunicorn)   worker (Celery)   ssh-worker (Celery, queue "ssh")   beat   zot
                     │            │                  │
                  Postgres      Redis           client servers (SSH as edtech-ops)
```

The four hostnames are separate site blocks of the edge (`deploy/edge/Caddyfile`); today it has only `cp.<domain>`
(`PANEL_DOMAIN`), the others are added with the features that need them. The optional IP allowlist
(`PANEL_ALLOWED_IPS`) closes `cp.<domain>` alone (decision 10); a VPN can replace it later.

## 2. Modules (Django apps) and boundaries

Rule: an app may import another app's `services.py` and read its models. Writes go through the owner's services.
Signals are used only for the audit log and the activity timeline. What CI really enforces (docs/DEVELOPMENT.md, "Guard
tests"): `import-linter` contracts keep `core` and `vault` free of business apps, keep apps away from the project package
and forbid process/SSH modules; the services/models rule itself is checked only by a custom AST scanner. Both are
**heuristics with known gaps** (renamed variables, dynamic imports, string concatenation, `getattr`, related managers),
so code review stays mandatory.

| App | Owns | Does not |
| --- | --- | --- |
| `core` | base model (UUID pk, timestamps), `ScopedQuerySet` (every manager requires a user), base serializer that forbids `__all__`/`exclude`, request id, the question "may new money use this currency" (`core.currencies`, answered by `catalogs`) | business rules |
| `accounts` | `StaffUser`, `ClientUser` (separate tables and auth backends), `UserSession`, TOTP, recovery codes, login throttling, step-up | roles |
| `rbac` | permission catalog (code), `Role`, `RolePermission`, `UserRole`, grant and separation-of-duty rules | — |
| `audit` | `AuditEvent` (append-only, hash-chained), `audit.record()`, the off-host shipper | nothing else writes the table |
| `crm` | `Client`, `Contact`, `PipelineStage`, `Note`, `Todo`, `Activity`, `Reminder` | servers, money (but for a lead's own estimate, a guess nothing else reads) |
| `finance` (replaces the planned `commercial`; design/finance.md) | `Contract`, `ContractVersion` and `CommissionTerms` (append-only, PR F1); later the monthly report, invoices, payments (manual), server cost history and the revenue dashboard (PRs F2 to F8). Writes only its own tables and, through `fleet.services`, the client's mirrored contract dates. `SupportPeriod` stays with `fleet` (`support_until`, `support_policy`) | gateways (decision 5); any outbound call (decision 18); suspending a client (it only proposes one: it never imports `features`, `remote` or `deployments`, import-linter) |
| `expenses` | `Vendor`, `ExpenseCategory`, `Expense` and `ExpenseAllocation`; and, never part of a report, `Partner`, `PartnerShare` and `PartnerEntry` (design/partners.md). Its profit and loss report reads the money received through `finance.services` (design/profit-and-loss.md) | revenue and payments (`finance`, which never imports it); any network or server |
| `catalogs` | `Provider`, `Region`, `Plan` and `OSImage`: the choices a form offers for a server, with a count of the servers whose text matches; `Currency`: the currencies any form offers and new money must use | changing a server or money already recorded; being imported by `fleet`, `finance`, `expenses` or `crm`: they ask `core.currencies` |
| `fleet` | `Server`, `ServerCredential`, `HealthSample`, `BackupSignal`, `ServerFileSet` | SSH itself |
| `releases` | `Release`, `ReleaseImage`, `ReleaseMigration`, webhook + poll, `release.json` validation, the mirror job | deploys |
| `registry` | Zot configuration: per-client pull accounts (htpasswd hashes + `accessControl`), the mirror account | holding a signing key (there is none) |
| `deployments` | `DeployJob`, `Deployment`, `DeploymentStep`, `DeployEvent` (built in phase 3 PR 3f): pre-checks, the deploy state machine, exit-code map, verify and reconcile. Its ssh-side tasks are `remote.deploy_jobs` (the ssh-worker), which call it; it never imports `remote` (import-linter) | opening SSH; seeing the registry password |
| `remote` | **the only code that opens SSH** (built in phase 3 PR 3e). Exactly five functions: `deploy`, `dry_run`, `bootstrap`, `install_features` (decision 25, PR 3h) and `rotate_features` (GAP 7). Runs only in `ssh-worker`, on its own Celery queue `ssh`. Also `video_jobs` and `vstream`: a client's library at the hosted-video service, over HTTPS, because only this worker has that account's credential | anything else |
| `features` (phase 3) | `Package`, `FeatureFile`, `RotationFile` (P-ROT), holds, renewal; signing runs only in the `signer` container (design/phase-3.md §3) | opening SSH; holding `SSH_KEK` or `DATA_KEK` in `signer` |
| `envbackup` | `SealedCopy`, `RestoreDrill` (append-only): age ciphertext of client env files, sealed to the company recovery key (decision 51) | decrypting; holding a private key; any network or SSH |
| `video` (off by default) | `VideoLibrary`, `VideoRate`, `VideoPrice`, `VideoPlan`, `VideoLibraryJob`, `VideoUsageReading`, `VideoExtraUsage`: which library of the hosted-video service is whose, what the service costs us, our selling prices and what each client pays (SECURITY_AND_PERMISSIONS.md §6.2zn) | any call to the service (the ssh-worker's `remote.video_jobs` makes them, through `remote.vstream`), but the hourly read-only one of `video.usage_client`; costs and charges of a month (not built yet); a price in code or settings |
| `jobs` | `Job`, `JobLogLine`, idempotency, locks | business rules |
| `notifications` | `Alert`, `Notification`, channels (in-app, email, Telegram), dedupe, the inbox per person | deciding severity (callers do) |
| `vault` | encryption of secret fields (one KEK per purpose, `key_version` stored) | plaintext in any API response |
| `portal` (later) | Teacher Panel API under `/portal/api/`, client users only | staff endpoints |

`accounts.notify` (phase 1 PR 2) sends email through Django's email backend (SMTP from the environment; the console in
development). Since phase 3 PR 3a its `telegram()` queues the message in the `notifications` outbox (sent by the
worker, retried, a failure reported); `owners()` still only logs its in-app notice. Its three functions keep their
signatures.

## 3. Job model and Celery

Every slow or remote action is a `Job` run by Celery. The HTTP request creates the job and returns its id. The SPA
polls `GET /api/jobs/<id>/log?after=<seq>` every 1 s while the job runs.

| Field | Meaning |
| --- | --- |
| `kind` | fixed enum: `release.sync`, `release.mirror`, `deploy.dry_run`, `deploy.run`, `health.poll`, `backup.check`, `server.bootstrap`, `audit.ship`, `notify.send`, … |
| `idempotency_key` | unique, for example `deploy.run:<deployment_id>`. Creating it twice returns the first job. A redelivered task sees `state != queued` and does nothing |
| `dry_run`, `state` (`queued → running → succeeded / succeeded_with_warning / failed / unknown / cancelled`), `exit_code`, `result` (JSON), `lock_key` (`server:<id>`, a Postgres advisory lock held for the run), `requested_by`, `started_at`, `finished_at`, `heartbeat_at` | — |
| log | `JobLogLine(job, seq, at, stream, data)`; for a deploy one row per JSON step line |

Rules:

- **Celery uses JSON only**: `task_serializer = result_serializer = "json"`, `accept_content = ["json"]` (no pickle).
  Task arguments are UUIDs only, never a command, version string or credential.
- **Remote jobs are never retried automatically.** A lost connection gives `unknown` and the reconcile flow
  (WORKFLOWS.md §2.4). Internal jobs (`release.sync`, `notify.send`, `audit.ship`) are idempotent and retry with backoff.
- `running` with `heartbeat_at` older than 2 min → `unknown` (a worker died).
- Deploy time limit: 25 min (deploy.sh: backup + pull + `HEALTH_TIMEOUT` 300 s for verify + 300 s for rollback verify).

**ssh-worker re-validation.** Before it opens any connection, the ssh-worker loads the records by id in one
transaction (`select_for_update`) and checks everything again, without trusting what `web` decided:

| Check | Deploy / dry-run | Reconcile re-run (`kind = reconcile`) | Bootstrap |
| --- | --- | --- | --- |
| state | `Deployment.state = queued` (run) or `dry_running`; no other active deployment on the server | the deployment it reconciles (`reconciles`) is `unknown`, `reconciling` or `needs_human`, and this is its only active reconcile; no other active deployment on the server. A real run only if this reconcile's own dry-run reported `recover` or `unchanged` (WORKFLOWS.md §2.4) | `Server.state ∈ {bootstrapping, bootstrap_failed}` for `run`/`harden`; any state for `close`; the bootstrap private key not yet destroyed, and for `run`/`harden` not past its deadline; `close` runs **before** the key is destroyed (WORKFLOWS.md §4, "Close order") |
| person | requester still active, TOTP enrolled, permission still effective (not in a grant delay, not suspended) | same for `deploy.<stage>`, with step-up | same for `servers.bootstrap`; `close` at the deadline is a system action |
| approval | `approval_rule` evaluated again (SECURITY_AND_PERMISSIONS.md §6.1 rule 11): for `second_person` the approver still eligible, not expired, bound to this version and dry-run digest; `single_holder`/`single_mode` still allowed and the requester not under the approver-removal bar; `owner_bypass` still allowed; `single_mode` only when `live_approval = single` is effective (not pending); `not_required` only for uat, internal, or first deploys of a client that is not live (a replacement server of a live client is a live deploy) | **not checked**: `approval_rule = not_required`; the target was approved for the original deployment | n/a |
| target | release `available`, not withdrawn, ≤ pin, > current, client deployable (no staging gate, decision 39) | exactly the original deployment's target; no pin or "> current" check (that version may already run) | bundle sha256 list matches the stored list for the platform tag |
| command | built from the `RemoteAction` enum + version regex `^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$` ≤ 32 chars | the same `dry_run` function first, then `deploy` only after `recover`/`unchanged`; never after exit 20 or a finished rollback | mode enum `run`/`harden`/`close`, slug and domain regexes |
| host | host key pinned and matching | same | pinned after the owner confirms it |

**Plain statement.** The ssh-worker trusts the database. Anyone who can write the database (code execution in
`web`, a stolen DB password) can forge a requester, an approval and a `queued` deployment, and the ssh-worker will
run it. So with DB write alone (T5, SECURITY_AND_PERMISSIONS.md §1)
an attacker can deploy any **genuine** mirrored release to any server; the mirror rules (§4.3 there) keep foreign images out
of the mirror. With the worker (T6) an attacker can push an **arbitrary** image and deploy it to every server, because deploy.sh
checks labels only, until the image-integrity gate (§4.4 there) ships. Neither reads or copies the SSH keys unless it also
gets into the ssh-worker. Re-validation stops bugs, races and malformed tasks. It does not stop an attacker who can write
the database.

### 3.1 The deploy engine's tasks (PR 3f)

A deployment is not a `Job` row: its own state machine is the record (DATA_MODEL.md §2.3). Three tasks carry it:

- `remote.deploy_jobs.dry_run(deployment_id)` and `remote.deploy_jobs.run(deployment_id)`, on the `ssh` queue
  (`CELERY_INCLUDE`; web sends them by name). Ids only, no result. Each first calls `deployments.services.claim_*`,
  which re-validates under the client's row lock (the person: active, enrolled, the permission still effective; the
  approval rule; every pre-check; one running deployment per client), then `remote.services`. The run's pull password
  is made, used and revoked inside `run` (`registry.set_password` → `services.deploy` → `registry.revoke` in
  `finally`); the result is recorded with `pull_access_revoked`.
- `deployments.tasks.tick` (beat, every minute, the default worker): chains the ssh-worker's `DeployEvent` rows into
  the audit log and alerts (the ssh-worker has no `DATA_KEK`), expires unconfirmed deployments (30 minutes after the
  dry-run), marks a run with no result after 30 minutes `unknown`, verifies finished runs against the agent's
  reported version (10 minutes), and settles `unknown` ones only from 3 agreeing reports (else `needs_human` after
  15 minutes, critical).
- `remote.video_setup_jobs.run(job_id)`, on the `ssh` queue: the jobs that set a client's video library up, servers
  included (SECURITY_AND_PERMISSIONS.md §6.2zn, "Setup"). `remote.video_setup_jobs.write_lock()` writes the public half
  that web seals a pasted key to: asked for by `library_tick` when it is missing or a day old.
- `remote.video_jobs.run(job_id)`, on the `ssh` queue: `video.library_jobs.claim` checks everything again, `remote.vstream`
  calls the service, `video.library_jobs.record` keeps the result. `video.tasks.library_tick` (beat, every minute, the
  default worker) ends a job past its deadline (`unknown` when a create or a change was running) and records every ended
  one in the audit log. It then opens and closes `video.reading_missing`, for a library nobody read for 26 hours. The
  reading itself is no task: the command `video_usage_read`, hourly from cron in `web`, which alone has its credential.

Serialization: one active job per client and one active deployment per server (partial unique indexes; the pre-checks
refuse first with `client_busy`/`server_busy`), and the ssh-worker runs one deployment per client at a time.

## 4. How the control plane talks to a server

Normal path: **only** `ssh edtech-ops@<server> deploy vX.Y.Z [--dry-run]`, with the registry password on stdin
(platform:DEPLOY_SCRIPT.md, EDTECH_OPS.md). The server refuses everything else (dispatcher, exit 126). The control
plane has its own whitelist too, so a bug on one side alone is not enough.

- `remote` builds the argv from an enum and a validated version. No parameter takes a command string.
- **What the control plane reads from a server**: only the JSON lines and the exit code of `deploy`. It never reads a file on
  the server (`deploy-log.jsonl`, `current_version`, `in_progress`): edtech-ops cannot run anything that would. After a lost
  session it runs `deploy <same target> --dry-run` and, only if that reports `recover` or `unchanged`, `deploy <same target>`
  (reconcile, WORKFLOWS.md §2.4), and reads each run's output. Reading the files by
  hand is a human task ([BREAK_GLASS.md](BREAK_GLASS.md) §3). A reconcile uses only `dry_run` and `deploy`, so the surface below stays
  `{deploy, dry_run, bootstrap}`. Decision 25 adds one function, `install_features` (`features install`, the signed
  file on stdin, design/phase-3.md §3.6), built in PR 3h: the literal command with no argument, the file's bytes
  (at most 65 536) from the database on stdin, and only the one result line read back. The tests below cover it.
  GAP 7 adds `rotate_features` (`features rotate`, design/signer.md §6.6): the literal command with no argument, and
  on stdin a Mac-signed rotation file followed by its paired features file, verbatim (the platform's framing
  contract), each at most 65 536 bytes; only the one result line read back.
- SSH library: `asyncssh` 2.24.2, pinned with hashes (PR 3e), imported only by `remote/transport.py` (an
  import-linter contract and the network guard). Host key pinned per server, Ed25519 only; the address and pin are
  re-read from the database at connect time. No pin, a running 1-hour hold (SECURITY_AND_PERMISSIONS.md §4.1) or a
  key that differs → fail closed, before authentication; an unknown or changed key also writes
  `server.host_key_mismatch` and opens the critical alert of the same name. No agent forwarding, no pty, no port
  forwarding, no environment, no `~/.ssh/config`, public-key authentication only, **one connection per call**
  (platform:SERVER_CONTRACT.md §3: `ufw limit` + fail2ban). The version must match the dispatcher's own pattern
  (`remote/actions.py` holds a copy, compared with the platform's file by a test).
- Health is polled over HTTPS, never over SSH (platform:SERVER_CONTRACT.md §10).

**`remote.bootstrap` is a run-command path, and is treated as one.** It connects as root with a one-time key,
uploads a bundle and runs `bootstrap.sh` (WORKFLOWS.md §4). That is root code execution. Its limits: the bundle files
must match a sha256 list (platform files from the tag, our `bootstrap.sh` from this repo); the only command is
`bash /root/edtech-bootstrap/bootstrap.sh <mode> <slug> <domain>` with mode from the enum; it runs only in the server
states above; it needs `servers.bootstrap` + step-up; **every use notifies all Owners (in-app + email) and writes an
audit event**, whatever the result.

**Tests that prove there is no generic "run command" path** (phase 1 and 5, in CI):

1. *Surface*: the public names of `remote` are exactly `{deploy, dry_run, bootstrap}`, and their parameters are
   model ids and enums (checked with `inspect.signature`), never free `str` except the validated version.
2. *Imports*: `import-linter` forbids importing `asyncssh`, `paramiko`, `subprocess`, `pty` everywhere except `remote`;
   an AST guard fails on `shell=True` and on calls to `os.system`, `os.popen`, `os.exec*` and `os.spawn*` (import-linter
   sees modules, not attribute calls).
3. *Argv corpus*: a table of hostile inputs (`v1.0.0; id`, `$(id)`, newlines, two spaces, `--force`, long strings,
   unicode digits) for each function. The built argv matches the dispatcher regex exactly, or the call raises before
   connecting. Bootstrap: the argv matches its one fixed form.
4. *Tasks and API*: no Celery task has a parameter other than UUIDs. No OpenAPI field is named `command`, `cmd`,
   `script` or `args`.
5. *Bootstrap*: a tampered bundle file (one byte changed) is refused before upload. A call in state `ready` is refused.
   Each call (success or failure) produces exactly one audit event and one Owner notification.
6. *End to end*: against the platform's throwaway server container (`scripts/server/tests/`, used read-only as a
   fixture), a deploy works, and a deliberately patched `remote` that sends `id` gets exit 126 (the second layer).

## 5. GitHub integration

| Item | Design |
| --- | --- |
| Identity | a GitHub App on the platform repo only: `contents: read`, `metadata: read`; webhook event `release`. GHCR read for the mirror: see OPEN_QUESTIONS.md Q4 |
| Webhook | `POST https://hooks.<domain>/hooks/github/`; verify `X-Hub-Signature-256` with `hmac.compare_digest` on the raw body **before** parsing; reject → 401 + audit; drop repeated `X-GitHub-Delivery`; body ≤ 1 MB; only enqueues `release.sync(tag)`, returns 202 |
| Agent report (as built, O2) | `POST https://<HOOKS_DOMAIN>/hooks/report/` (the edge serves only this path on that host, bodies ≤ 64 KB, no IP allowlist); a per-server report token checked before the body, from the server's registered IP only; one live report per server per 50 s, and 600 a minute in total for requests without a valid token, in Django; a strict schema; `204` with no body (design/observability.md §5, SECURITY_AND_PERMISSIONS.md §6.2g). O3: each live report is evaluated against the alert rules (design/observability.md §6.3) inside the same transaction. O5: the business values of a report from the client's business source server go to `BusinessDay` only (read with `clients.business_metrics`), never to the sample or `ServerHealth` |
| Monthly report (as built, F2) | `POST https://<HOOKS_DOMAIN>/hooks/monthly/` (the edge serves it next to `/hooks/report/`, bodies ≤ 32 KB); the agent's report token and source rule, then 10 requests per server an hour; an Ed25519 signature by the server's trusted report key over `edtech-monthly/1\n` + the payload, kept as signed; a strict schema of integer minor units; `204` with no body. Inbound only: no new outbound destination (design/finance.md §2, SECURITY_AND_PERMISSIONS.md §6.2q) |
| Sales events (as built, off by default) | `POST https://<HOOKS_DOMAIN>/hooks/sales/`; the agent's report token and source rule, then an Ed25519 signature by the server's trusted report key over `edtech-sales/1\n` + the payload; idempotent, gapless and append-only per client, written only by the client's business source server. Inbound only (SECURITY_AND_PERMISSIONS.md §6.2zf) |
| Sales totals (as built, off by default) | `POST https://<HOOKS_DOMAIN>/hooks/sales-totals/`; as the sales events, with its own signing prefix `edtech-sales-totals/1\n`; a monthly snapshot compared with the stored events (SECURITY_AND_PERMISSIONS.md §6.2zg). Inbound only |
| Learning documents (as built, off by default) | `POST https://<HOOKS_DOMAIN>/hooks/learning/`; as the sales totals, with its own signing prefix `edtech-learning/1\n`, its own switch and one more for each client; one document for each closed Cairo day, counts only, gzip allowed, ≤ 256 KB as sent and 512 KB of payload; append-only (SECURITY_AND_PERMISSIONS.md §6.2zm). Inbound only |
| Poll | daily 06:00 Africa/Cairo + "sync now" (`releases.sync`) |

**AI Speaking Reviewer (decision 52).** `aireviewer` calls that service's admin API from `web` (the one synchronous
outbound call of a request: a new client key must not pass through a task). Only `aireviewer.client` has network code;
the panel stores only the client-to-tenant link and the usage history it has read (append-only, `AiUsageMonth`).
The service's own runtime settings and their history (`/api/ai-reviewer/service-settings/`) are read and changed there and kept by the service alone. Off unless `AI_REVIEWER_BASE_URL` and `AI_REVIEWER_ADMIN_KEY` are set.

## 6. Notifications

`notifications.notify(event, severity, target)` is the only entry point.

| Severity | Examples | Channels |
| --- | --- | --- |
| `info` | release available, deploy succeeded, todo due | in-app + email (design/phase-3.md §6.1: email for every alert) |
| `warning` | succeeded with warning, version mismatch, TLS < 14 days, support ends soon | in-app + email |
| `security` | `remote.bootstrap` used, TOTP reset, recovery code used, dangerous grant requested or effective after its delay, a `live_approval` change requested, cancelled or effective | in-app + email to all Owners |
| `critical` | deploy exit 21 or `unknown`, server down, backup stale or failed, audit chain or shipping broken, mirror refusal (foreign ref, changed digest), bootstrap key past its deadline or `bootstrap.sh close` failed; and the **always-Telegram** events: an Owner bypass, a live deploy as `single_holder` or `single_mode`, an approver action (removing, deactivating or re-granting a `deploy.approve` holder), a dangerous grant made immediate (decision 15 with amendments (a) and (b); SECURITY_AND_PERMISSIONS.md §6.1 rules 6 and 11) | in-app + email + **Telegram** (decision 12) |

Alerts are deduplicated by `(kind, target)` while open; one message on open, one on resolve. Repeat escalation is in
the Later list (PHASES.md). Telegram messages carry no secrets and no personal data.

**As built in phase 3 PR 3a** (`notifications`; DATA_MODEL.md, "Alerts as built"): `open_alert(kind, severity,
subject, text)` and `resolve_alert(dedupe)` are the entry points (the `notify` name above was the design's). Severity
is one of `info`, `warning`, `critical`; a condition seen at a higher severity escalates the open alert and sends the
new severity's messages. Every message is an outbox row written in the transaction of the change and delivered by the
worker: the task queued after the commit, and a sweep every minute for a lost task and for retries (1, 2, 4 … minutes,
at most 30, up to 24 attempts). A message that runs out of attempts is `failed`, logged at ERROR and audited; a
channel that fails three times in a row for one message opens a critical `notifications.channel_failing` alert, which
shows in-app and goes out on the other channel, and closes when that channel delivers again. In `maintenance` the
probe's down, TLS and renewal alerts are muted (O3); during a deployment's window (`Deployment.mute_until`: the run's
start until 5 minutes after its result, PR 3f) the probe's down alert alone is muted. Resolving is never muted.

**The inbox** (`notifications.inbox`, `/api/inbox/`; DATA_MODEL.md, "The inbox as built") is the in-app list per person:
the alerts they may see now, each with its category and their own unread, read or done. `notifications` imports no app
above it: an app that can name an alert's objects has an `alert_details` module with `RESOLVERS`, discovered at startup
like `permission_catalog` (`fleet`: client, server; `finance`: invoice, client, month; `expenses`: vendor). A resolver
gets all the alerts of a page at once and answers with what the reader may see. **A new alert kind** needs its line in
`notifications/categories.py`. Items from something other than alerts would join with their own `source`; none exists.

## 7. Background jobs (beat)

| Schedule | Job |
| --- | --- |
| 60 s | public health probes (async HTTP, 10 s timeout) |
| 5 min | detailed health (`X-Health-Token`); `audit.ship` |
| 1 min (as built, 3a) | the notifications outbox sweep (`notifications.tasks.deliver_due`) |
| 1 min (as built, O1, O2) | the outside probe cycle (`monitoring.tasks.probe_cycle`: three HTTPS probes per watched server, TLS once a day, the down, TLS and renewal rules; O2: the "agent silent" rule, the token sweeps, and the end of the wrong-source and guessing alerts); the end of expired maintenance windows (`fleet.tasks.end_expired_maintenance`) |
| hourly at :05 (as built, O2, O3) | the hourly and daily summaries of the agent's reports (`monitoring.tasks.rollup`: `MetricHour` for the last 3 hours, or back to the last hour written after an outage (at most 48 h), and `MetricDay` for every day touched) |
| daily 04:30 (as built, O1, O2) | `monitoring.tasks.prune`: blanks the secret hash of report tokens revoked a year ago; deletes no row (owner's rule, 24 Dec) |
| daily 05:00 (as built, 3a) | the audit anchor to Telegram (`notifications.tasks.send_audit_anchor`, once per day) |
| 1 min | reminders due; job heartbeat reaper; bootstrap deadlines |
| daily 06:00 | release poll, TLS expiry, support expiry, backup freshness |
| daily 02:00 | audit chain verify, control-plane backup |

## 8. Frontend

React + TypeScript + Tailwind, shadcn-style components owned in the repo.

- **Data layer: RTK Query** (one `createApi`, one `baseQuery`).
- **Base query**: `credentials: 'include'`, `X-CSRFToken` on unsafe methods, one error shape
  `{status, code, message, fields}`. A nested field's key is its path (`first_version.plan`, `items.2.version`), beside
  its parent's, which holds all the messages inside it. `401 session_expired` → clear the cache, go to login with a validated
  **relative** `next`. `403 step_up_required` → TOTP dialog, retry once. As built in phase 1 PR 2: not signed in is
  `401` (`not_authenticated`, or `session_expired` when a presented session ended), never `403`; a
  `step_up_required` body adds `purpose`, the one purpose the proof must be for. Every `/api/` response is
  `Cache-Control: no-store`. There is no token refresh, because sessions are
  server-side cookies (decision 9). That is the one change from pattern 14.
- **Toasts: `sonner`. Dialogs: Radix Dialog / AlertDialog** (shadcn). `ConfirmDestructive` asks the user to type the target name.
- `DataTable` with filters/sort/page in the URL and a side panel (`?panel=<id>`); stat cards; `RequirePermission`
  route guard from `/api/me` (UI only; the server always checks). No `localStorage` for anything sensitive.
- **As built (UI overhaul part 1):** the primitives in `src/components/ui/` are shadcn-style wrappers over Radix
  (Select, Tabs, Switch, Checkbox, Popover, DropdownMenu, Tooltip, Dialog/AlertDialog; Sheet is the dialog's side
  variant) and `DataTable` over TanStack Table (headless): sorting of the page on screen, column visibility, row
  selection, the server's pagination (`Pager`), an empty state, and `SelectionBar` for bulk actions. List pages use
  `StatusTabs` (counts from the list endpoint with `page_size=1`), `SearchBox` (applies after 300 ms) and
  `FilterPopover`; filters and tabs live in the URL, view preferences (columns shown, sidebar collapsed) in memory
  only, never browser storage. Bulk actions call the existing per-record endpoint once per record with the version
  shown, and never export (decision 29). `StatCard` and `BarChart` (SVG) build the Overview dashboard from existing
  list endpoints, each section only for a holder of its read permission.

## 9. Deployment of the control plane itself

- One VPS, Docker Compose: `edge` (Caddy), `spa`, `backend` (gunicorn; `web` above), `worker`, `beat`, `postgres`,
  `redis`, `ssh-worker` (PR 3e), `signer` (PR 3d-2) and `zot`, the image registry (decision 34, the registry PR; design/registry.md). Ubuntu 22.04 or 24.04 with the same baseline as a client server
  (platform:SERVER_CONTRACT.md §1, §3).
- **Until Phase 3** (first deployment, `deploy/RUNBOOK.md`): the owner checks out a merged commit on the server and
  builds the images there from digest-pinned bases (`deploy/compose.prod.yml`); backups are `deploy/scripts/backup.sh`
  from cron. The CI-built images and `cp-deploy.sh` below replace this in Phase 3.
- **Two modes** (DEVELOPMENT.md, "Two deploy modes"): **standalone**, the edge owns ports 80/443 and the certificate;
  **proxy**, on a shared server whose own nginx owns 80/443 (`deploy/compose.proxy.yml`,
  `deploy/RUNBOOK-shared-server.md`): the edge listens on the host's loopback only and Django counts two proxies.
- Images built by this repo's CI, pinned by digest; Python deps with hashes, `npm ci` with a lockfile; security
  updates through Renovate/Dependabot PRs merged by a human.
- Deployed by a human: `ssh deploy@cp` → tmux root shell → `cp-deploy.sh vX.Y.Z` (backup, pull by digest, migrate,
  switch, verify, roll back). The control plane never deploys itself.
- **Secrets per container** (env files, root 0600):

| Secret | `web` | `worker` | `ssh-worker` | `signer` (phase 3, PR 3d) |
| --- | --- | --- | --- | --- |
| `DATA_KEK` (TOTP seeds, the audit chain) | yes | yes | **no** | **no** |
| `SSH_KEK` (per-server SSH keys) | **no** | **no** | yes | **no** |
| `SIGN_KEK` (the features signing key, decision 26) | **no** | **no** | **no** | yes |
| `VSTREAM_ADMIN_KEY` (the hosted-video service's whole account; it can delete every client's library) | **no** | **no** | yes (optional) | **no** |
| `VSTREAM_ACCOUNT_KEY` (the same service, scope `analytics:read` only; the hourly `video_usage_read`) | yes (optional) | **no** | **no** | **no** |
| Zot **mirror** account (push) + GHCR read credential | **no** | yes (mirror job only) | the mirror's bcrypt **hash** only (keeps its htpasswd line) | no |
| write access to Zot's htpasswd file and its generated config (per-deploy pull passwords, access rules; the `zot-auth` volume) | no | no | yes | no |
| GitHub App key (release fetch, mirror re-fetch) | **no** | yes | no | no |
| webhook secret, SMTP, Telegram token, DB password | as needed | as needed | DB only | DB only |

  The ssh-worker holds `SSH_KEK`, the video service's account credential when it is set, and the database only (PR 3e; production settings refuse it `DATA_KEK`, the Django
  secret key, SMTP, Telegram and GitHub credentials, and compose gives it its own short environment). So it writes no
  audit event, opens no alert and sends no notice: what it did or refused is a `fleet.SshEvent` row, written in the
  same transaction, and the default `worker` records it in the audit chain, opens the critical host-key alert and
  tells the Owners (`fleet.tasks.chain_ssh_events`: beat every minute, and a task sent at commit). A connection is
  refused at once either way; a row that fails to chain stays pending for the next run.

  **The registry, as built** (decision 34; the registry PR). `zot` holds the images (`zot-data`, not backed up) and
  reads `zot-auth` read-only: htpasswd and its `config.json`. It holds no credential of its own and has one network,
  `registry` (internal: no route out); the edge serves it at `REGISTRY_DOMAIN` and the ssh-worker reaches it as
  `http://zot:5000`. The **ssh-worker** is the one writer of `zot-auth` (`remote.registry`, under a file lock): it
  makes and revokes the per-deploy pull passwords (held in its memory only, never in Celery, a log, an `SshEvent` or
  the database), and generates Zot's `config.json` from `deploy/zot/config.json` (git) and the clients, at start, when
  a client is added, archived or restored, and every 10 minutes. Zot reads one htpasswd file only (check V7), so the
  `mirror` account's hash sits in the file the ssh-worker writes, and the ssh-worker also writes Zot's whole config: a
  compromised ssh-worker can give itself push rights (T6). Option B (P10) is what limits that.

  **The GHCR mirror, as built** (decision 34; the mirror PR; SECURITY_AND_PERMISSIONS.md §4.3). The `worker` (and no
  other service: `PANEL_SERVICE=worker` in compose, and production settings refuse the credentials anywhere else) holds
  `REGISTRY_MIRROR_PASSWORD` (the `mirror` account: `read`+`create` on `edtech/**`, no `update` or `delete`) and the
  optional `GHCR_USERNAME`/`GHCR_TOKEN` (read-only packages). It joins the `registry` network and pushes to
  `http://zot:5000`, never through the edge. `release.mirror` (`releases.tasks.mirror_release`, the release id only)
  re-fetches `release.json` from GitHub, checks every ref against the platform's namespace and the expected
  repositories, copies each image **by digest** with `skopeo` (Debian's package in the backend image, an argv list,
  the credentials in a 0600 auth file on the tmpfs, deleted after), reads the digest back and never overwrites a tag.
  The ssh-worker gets only the mirror's bcrypt hash (`REGISTRY_MIRROR_HTPASSWD_HASH`) and keeps Zot's `mirror` line
  equal to it at start and on every sync, so a rebuilt `zot-auth` accepts the mirror again; a hash gives it no push
  right it did not already have. **The worker's egress now includes** `ghcr.io`, `pkg-containers.githubusercontent.com`
  (GHCR's layers, reached by skopeo) and `release-assets.githubusercontent.com` (the `release.json` download), besides
  `api.github.com`, SMTP and Telegram (decision 34, D6; the hosts are from GitHub's documentation, to confirm on the
  staging server).
  **The signer, as built** (decision 36; PR 3d-2; design/signer.md). `signer` runs the backend image as a Celery
  worker on the `sign` queue only, concurrency 1, on the `data` network (no route out), with its own short environment:
  the database, Redis, `PANEL_SERVICE=signer` and `SIGN_KEK`. Production settings refuse `SIGN_KEK` in any other
  service and refuse the signer `DATA_KEK`, SMTP, Telegram, GitHub, GHCR, `SSH_KEK` and the mirror values. `web`
  writes a `SigningRequest` and queues `features.sign(<id>)`; the signer locks the client, re-checks everything
  (design/phase-3.md §3.5), holds a risky change from its own clock (`FEATURES_HOLD_MINUTES`; a suspend
  `FEATURES_SUSPEND_HOLD_MINUTES`, which a second Owner's re-checked approval may end early; an un-suspend is not held;
  beat re-queues `features.sign_due`), signs with the active key and writes the `FeatureFile` and a `SignEvent` row in one
  transaction. Renewal (`features.renew_due`, hourly) also runs there. The default `worker` turns `SignEvent` rows into
  audit events, the critical hold alert and the Owners' notices (`features.chain_sign_events`), as for `SshEvent`.
  Nothing is delivered to a server yet (3h).
  **Contabo, read only** (decision 49). The default `worker` alone holds the limited API user's credentials and calls
  `auth.contabo.com` and `api.contabo.com` (`monitoring.contabo`), writing a snapshot; `web` reads the snapshot and
  never calls Contabo.
  `web` holds no registry credential, no GitHub credential and no signing key. The webhook only enqueues `release.sync`;
  the worker fetches.
- **Fixed egress IP.** It goes into the `from="<cp IP>"` option of each server's edtech-ops (and bootstrap) key line.
  That pin means a copied key does not work from any other address. It does **not** protect against an attacker
  who is on the control-plane host or controls its IP. It is not a firewall: port 22 stays open to the world under
  `ufw limit`, and it does nothing for the `deploy` user's password login. The control plane IP is **not** put in
  fail2ban `ignoreip`. The control plane needs only one connection per deploy, and a compromised control plane must
  not be able to brute-force `deploy`'s password without being banned.

**Own backups.** Every 6 h: `pg_dump -Fc` → encrypted with `age` to an offline public key → restic to off-site storage at
another provider (never Contabo, where the servers are: decision 37). Retention 7 daily, 4 weekly, 12 monthly. Zot storage is not backed up; it is re-mirrored from
GHCR. KEKs are not in the backup; they are kept offline in two places. Monthly restore drill. DR: OPEN_QUESTIONS.md Q2.
*As built (2026-12-07):* nightly, after `backup.sh`, with restic's own encryption only (no `age` layer yet), off by
default until the storage target is chosen: `deploy/scripts/offsite.sh` and `offsite-drill.sh`, RUNBOOK step 16,
PHASES.md "From: The panel's off-site backups".

**VPS sizing** (15 clients, 10 staff): 4 vCPU / 8 GB, 160 GB SSD, fixed IPv4 (2 vCPU / 4 GB is enough for phases 1–2).
Registry: the v1.0.0 `release.json` reports backend 263 MB, client frontend ≈ 35 MB and dashboard ≈ 29 MB (whether
these are compressed sizes is **unverified**). 15 clients ≈ 1.2 GB per release before layer sharing; 10 releases ≤ 12 GB.
