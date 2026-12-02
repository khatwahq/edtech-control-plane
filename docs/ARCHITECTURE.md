# Architecture

Phase 0 design. Written 2026-12-02 against the platform repo `edtech-platform-fullstack` `main` `ea6f31b`
(read only). Platform documents are cited as `platform:<file> §n`. Anything not checked is marked
**unverified**.

## 1. Shape

One Django project, API first, modular monolith. One React SPA for staff. Later, one Teacher Panel SPA that uses a
separate API surface. Postgres is the only source of truth. Redis is only the Celery broker, the cache and
rate-limit counters, and nothing in it must survive a restart.

```
                  internet
                     │
        ┌────────────┴─────────────────────────────────────────┐
        │ nginx (TLS) on the control-plane VPS                 │
        │  cp.<domain>        staff SPA + /api/      (could go behind VPN/allowlist later)
        │  hooks.<domain>     /hooks/github/ , /hooks/backup/  (public, signed)
        │  registry.<domain>  image registry + /token          (public, client servers pull)
        │  portal.<domain>    Teacher Panel (later)            (public, client users)
        └────────────┬─────────────────────────────────────────┘
                     │
   web (gunicorn, Django)   worker (Celery)   ssh-worker (Celery, queue "ssh")   beat
                     │            │                  │
                  Postgres      Redis           client servers (SSH as edtech-ops, port 22)
```

The four hostnames are separate nginx server blocks from day one. Then a VPN or an IP allowlist can later close
`cp.<domain>` alone, while GitHub, client servers and teachers keep reaching only what they need (decision 10).

## 2. Modules (Django apps) and boundaries

Rule: an app may import another app's `services.py` (its public functions) and its models for reading only.
Writes go through the owner's services. Cross-app reactions use Django signals only for the audit log and the
activity timeline. A CI check (`import-linter` contracts) enforces the import rules.

| App | Owns | Does not |
| --- | --- | --- |
| `core` | base model (UUID pk, created/updated), `ScopedQuerySet` (every manager requires a user), base serializer that forbids `__all__`, the API base classes, request id | no business rules |
| `accounts` | `StaffUser`, `ClientUser` (separate tables, separate auth backends), `UserSession`, TOTP, recovery codes, login throttling, step-up | roles |
| `rbac` | permission catalog (code), `Role`, `RolePermission`, `UserRole`, the grant rules (decision 8), `has_perm(user, perm, obj)` | — |
| `audit` | `AuditEvent` (append-only, hash-chained), the `audit.record()` service | nothing else writes the table |
| `crm` | `Client`, `Contact`, `PipelineStage`, `PipelineTransition`, `Note`, `Todo`, `Activity` (timeline), `Reminder` | servers, money |
| `commercial` | `Contract`, `SupportPeriod`, `SupportPolicy`, `Subscription`, `Payment` (manual) | gateways (decision 5) |
| `fleet` | `Server`, `ServerCredential` (encrypted references), `HealthProbe`, `HealthSample`, `ServerFileSet` (which deploy.sh / compose / deploy/*.sh hashes a server runs) | SSH itself |
| `releases` | `Release`, `ReleaseImage`, `ReleaseMigration`, GitHub webhook + poll, `release.json` validation, the mirror job | deploys |
| `registry` | the registry token server (`/token`), per-deploy pull credentials | storing images (the registry container does) |
| `deployments` | `Deployment`, `DeploymentStep`, `Approval`, pre-checks, the deploy state machine, exit-code mapping | opening SSH |
| `remote` | **the only code that opens SSH**. Exposes exactly two functions: `deploy(server, version, token)` and `dry_run(server, version)`. Runs only in `ssh-worker` | anything else |
| `jobs` | `Job`, `JobLogLine`, idempotency, locks, the runner contract | business rules |
| `notifications` | `Alert`, `Notification`, channels (in-app, email, Telegram), dedupe, escalation | deciding what is critical (callers do) |
| `vault` | envelope encryption, key versions, the `Secret` table | plaintext in any API response |
| `portal` (later) | the Teacher Panel API under `/portal/api/`, client-user only | staff endpoints |

## 3. Job model

Every slow or remote action is a `Job` (table in `jobs`), run by Celery. The HTTP request only creates the job and
returns its id. The SPA follows the job over a polling endpoint (`GET /api/jobs/<id>/log?after=<seq>`, every 1 s while
it runs). WebSockets are not needed for 5 to 10 users.

| Field | Meaning |
| --- | --- |
| `kind` | fixed enum: `release.sync`, `release.mirror`, `deploy.dry_run`, `deploy.run`, `health.poll`, `backup.check`, `server.bootstrap`, `notify.send`, … (no free-form kind) |
| `idempotency_key` | unique. For example `deploy.run:<deployment_id>`. Creating the same job twice returns the first one. A Celery redelivery sees `state != queued` and does nothing |
| `dry_run` | bool, part of the key |
| `state` | `queued → running → succeeded / succeeded_with_warning / failed / unknown / cancelled` |
| `exit_code` | the remote or internal exit code, nullable |
| `result` | JSON (for a deploy: the `result` line of deploy.sh) |
| `log` | `JobLogLine(job, seq, at, stream, text)`. For a deploy, one row per JSON step line, stored as parsed JSON |
| `lock_key` | for example `server:<id>`. A Postgres advisory lock is held for the job's run: one remote job per server at a time |
| `requested_by`, `attempt`, `started_at`, `finished_at`, `heartbeat_at` | — |

Rules:

- **Remote jobs are never retried automatically.** A lost connection gives `unknown`, an alert, and a human
  decides (WORKFLOWS.md §2). Internal jobs (`release.sync`, `notify.send`) retry with backoff, because they are
  idempotent.
- A job whose `heartbeat_at` is older than 2 min while `running` becomes `unknown` (a worker died).
- Celery: `acks_late=True`, `worker_prefetch_multiplier=1`, a task time limit per kind (deploy: 25 min. deploy.sh
  needs `HEALTH_TIMEOUT` 300 s for verify, plus 300 s for rollback verify, plus backup and pull time).

## 4. How the control plane talks to a server

**Only** `ssh edtech-ops@<server> deploy vX.Y.Z [--dry-run]`, with the registry token on stdin
(platform:DEPLOY_SCRIPT.md, platform:EDTECH_OPS.md). The server side already refuses everything else (dispatcher,
exit 126). The control plane adds its own whitelist, so that a bug on either side alone is not enough:

- `remote` builds the argv from an enum (`RemoteAction.DEPLOY`, `RemoteAction.DRY_RUN`) and a version that must
  match `^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$` and be ≤ 32 characters (the same rule as the server). There is no
  parameter that takes a command string.
- SSH library: `asyncssh` (**unverified** choice, to confirm in phase 1), run from the `ssh-worker` only.
  Host key **pinned** per server (`Server.host_key_fingerprint`, recorded at bootstrap). An unknown or changed host key
  fails closed with an alert. No agent forwarding, no pty, no port forwarding, one connection per deploy
  (platform:SERVER_CONTRACT.md §3: `ufw limit` + fail2ban).
- The per-server private key is decrypted in memory in the `ssh-worker` only (SECURITY_AND_PERMISSIONS.md §3).
- Health is polled over HTTPS, never over SSH (platform:SERVER_CONTRACT.md §10).
- Bootstrap is the one exception that uses root over SSH, with a one-time key and a fixed, hash-pinned script
  (WORKFLOWS.md §4). It is a separate code path (`remote.bootstrap`), behind the `servers.bootstrap` permission, and it can only
  run while the server is in state `bootstrapping`.

**Test that proves there is no generic "run command" path** (phase 1, in CI):

1. *API surface test*: the public names of `remote` are exactly `{deploy, dry_run, bootstrap}` (`dir()` minus
   underscore names), and none of their parameters is annotated `str` other than `version` (checked with
   `inspect.signature`).
2. *Import test*: `import-linter` forbids `asyncssh`, `paramiko`, `subprocess`, `os.system` and `pty` in every app
   except `remote`. A grep test in CI fails on `shell=True` anywhere.
3. *Argv test*: property-based (`hypothesis`). For any input, the command `remote` would send either matches the
   dispatcher regex `^deploy v\d+\.\d+\.\d+( --dry-run)?$` or raises before any connection.
4. *Task test*: no registered Celery task has a parameter named or typed like a command (introspect
   `app.tasks`). No API endpoint accepts a field named `command`, `cmd`, `script` or `args` (schema test on the
   OpenAPI document).
5. *End-to-end test*: against the platform's throwaway server container (`scripts/server/tests/`, used read-only as
   a fixture image). The control plane's deploy works, and a deliberately patched `remote` that sends `id` gets
   exit 126. That proves the second layer independently.

## 5. GitHub integration

| Item | Design |
| --- | --- |
| Identity | a **GitHub App** installed on the platform repo only, with `contents: read` (releases, release assets, tags) and `metadata: read`. Webhook events: `release` (`published`). Installation tokens are short-lived. Pulling from GHCR for the mirror uses a separate credential (OPEN_QUESTIONS.md Q7: whether an App token can read GHCR packages is **unverified**) |
| Webhook | `POST https://hooks.<domain>/hooks/github/`. Verify `X-Hub-Signature-256` (HMAC-SHA256 of the raw body with the webhook secret from env) with `hmac.compare_digest` **before** parsing JSON. Reject on mismatch (401, audit + rate-limited log, no body echo). Store `X-GitHub-Delivery` (unique) to drop replays. Max body 1 MB. The handler only enqueues `release.sync(tag)` and returns 202 |
| Poll | Celery beat daily at 06:00 Africa/Cairo, plus a manual "sync now" (`releases.sync`): list releases, enqueue `release.sync` for any tag not yet known or still `pending` |
| `release.sync(tag)` | idempotent per tag; see WORKFLOWS.md §1 |

## 6. Notifications

`notifications.notify(event, severity, target, recipients)` is the only entry point. Channels by severity:

| Severity | Examples | Channels |
| --- | --- | --- |
| `info` | release available, deploy succeeded, todo due | in-app |
| `warning` | deploy succeeded with warning, version mismatch (degraded), TLS < 14 days, support ends in 30/14/7 days | in-app + email |
| `critical` | deploy failed after the switch (exit 21), lost connection during a deploy, server down (3 failed probes), backup stale or failed, audit chain broken | in-app + email + **Telegram** (decision 12) |

Alerts are deduplicated by `(kind, target)` while open. They re-notify every 6 h while unacknowledged, and send a
resolve message when they clear. Telegram: one bot, one private group chat. The bot token comes from env. Messages
hold no secrets and no personal data: client slug, server name, event, link only.

## 7. Background jobs (Celery beat)

| Schedule | Job |
| --- | --- |
| 60 s | `health.poll` public probes (batch, async HTTP, 10 s timeout) |
| 5 min | detailed health with `X-Health-Token` |
| daily 06:00 | `release.sync` poll, TLS expiry, support expiry and renewal reminders, backup freshness (WORKFLOWS.md §9) |
| 1 min | reminders due, job heartbeat reaper |
| daily 02:00 | audit chain anchor (WORKFLOWS.md §13), control-plane backup (§9) |

## 8. Frontend

React + TypeScript + Tailwind with shadcn-style components (copied into the repo, owned by us).

- **Data layer: RTK Query** (one `createApi`, one `baseQuery`). It gives one place for cache invalidation by tags,
  which suits a CRUD-heavy admin. React Query would also work; one of them only.
- **Base query**: `credentials: 'include'`. It sends `X-CSRFToken` from the `csrftoken` cookie on unsafe methods and maps errors
  to one shape `{status, code, message, fields}`. On `401 session_expired` it clears the cache and goes to login with
  a **relative** `next` path (validated, no open redirect). On `403 step_up_required` it opens the TOTP dialog and
  retries once. There is no token refresh: sessions are server-side cookies (decision 9), so "refresh" means the
  sliding idle timeout on the server. This is the one change from pattern 14.
- **Toasts: `sonner`. Dialogs: Radix Dialog / AlertDialog** (the shadcn primitives). One `ConfirmDestructive`
  component types the target's name to confirm (for example the client slug for a live deploy).
- Generic `DataTable`: filters, sort and page in the URL query string, row click opens a side panel
  (`?panel=<id>`). Stat cards. `RequirePermission` route guard and `<Can perm=…>` from `/api/me` (UI only; the
  server always checks).
- No `localStorage` for anything sensitive. Only UI preferences.

## 9. Deployment of the control plane itself

- One VPS, Docker Compose: `nginx`, `web`, `worker`, `ssh-worker`, `beat`, `postgres`, `redis`, `registry`.
  Ubuntu 24.04, the same baseline as a client server (platform:SERVER_CONTRACT.md §1 and §3: ufw, fail2ban,
  unattended upgrades, NTP, root SSH off).
- Images built by this repo's CI (GitHub Actions), pinned by digest, dependencies pinned with hashes
  (`pip-compile --generate-hashes`, `npm ci` with a lockfile). Dependabot or Renovate for security patches,
  merged by a human (no unpinned updates, pattern 15).
- Deployed by a human: `ssh deploy@cp` → tmux root shell → a `cp-deploy.sh vX.Y.Z` modelled on the platform's
  deploy.sh (backup, pull by digest, migrate, switch, verify, roll back). The control plane never deploys itself.
- Secrets: an env file `/opt/cp/.env` (root 0600) for the web/worker containers. **`SSH_KEK` is only in
  `ssh-worker`'s env file** (`/opt/cp/ssh-worker.env`), so a code-execution bug in `web` cannot decrypt SSH keys.
- Fixed egress IP. It is written into every server's `authorized_keys` `from=` and fail2ban `ignoreip`.

**Own backups.** Every 6 h: `pg_dump -Fc` → encrypted with `age` to a public key whose private key is offline (the owner's
password manager plus a printed copy in a safe) → restic to off-site object storage in a different provider or region.
Retention 7 daily, 4 weekly, 12 monthly. The registry storage is **not** backed up: it is re-mirrored from GHCR.
The KEKs are **not** in the backup. They are stored offline separately (two places). Monthly restore drill into a
throwaway VM. DR: OPEN_QUESTIONS.md Q5.

**VPS sizing** (for 15 clients, 10 staff):

| Item | Need |
| --- | --- |
| CPU / RAM | 4 vCPU / 8 GB (web 3 workers, 2 Celery workers, Postgres, Redis, registry). 2 vCPU / 4 GB works for phases 1–2 |
| Disk | 160 GB SSD. Registry: v1.0.0 measured from its `release.json`: backend 263 MB, each client frontend ≈ 35 MB and dashboard ≈ 29 MB (sizes as reported in `release.json`, compressed or not is **unverified**). 15 clients ≈ 263 + 15 × 64 ≈ 1.2 GB per release, less with shared layers; 10 releases kept ≤ 12 GB. Postgres < 5 GB in year one (estimate). Local backups ×7 |
| Network | fixed IPv4. Egress per deploy ≈ 0.3 GB if all three images change |
