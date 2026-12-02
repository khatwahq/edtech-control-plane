# Data model

Postgres. Every table has `id` (UUIDv7), `created_at`, `updated_at`, unless stated. "→" = foreign key. Soft
delete (`archived_at`) for business rows. Hard delete only for sessions and expired tokens. Secrets are never
columns of business tables: they are `vault.Secret` rows referenced by id (SECURITY_AND_PERMISSIONS.md §3).

## 1. Entities

### People and access

| Entity | Key fields | Notes |
| --- | --- | --- |
| `StaffUser` | email (unique, citext), name, password (argon2id), is_active, totp_secret → Secret, totp_confirmed_at, last_totp_step, failed_logins, locked_until | staff only |
| `ClientUser` | email, name, → Client, password, totp…, is_active | Teacher Panel users. Separate table, separate auth backend, separate cookie; never has staff roles |
| `RecoveryCode` | → user (generic: staff or client), code_hash, used_at | 10 per user |
| `UserSession` | → user (generic), session_key_hash, created_at, last_seen_at, ip, user_agent, mfa_at, step_up_at, revoked_at, revoked_reason | server-side, revocable |
| `Permission` | *code, not a table*: `PERMISSIONS` catalog in `rbac/catalog.py` (name, label, scopes allowed, dangerous) | fixed in code (decision 8) |
| `Role` | name (unique), description, is_system, is_owner | the Owner role: `is_owner=True`, cannot be deleted or edited |
| `RolePermission` | → Role, permission (string, validated against the catalog), scope (`all`/`own`) | unique (role, permission) |
| `UserRole` | → StaffUser, → Role, granted_by → StaffUser, granted_at | many roles per user. Effective scope per permission = the widest |

### Business

| Entity | Key fields | Notes |
| --- | --- | --- |
| `PipelineStage` | key (unique slug), name, order, phase (`sales`/`delivery`/`operations`), is_terminal, sla_days, is_active | **data, not code** (decision 13). Seeded: lead, proposal, contract, intake, brand_build, server, deploy, uat, live, support, lost, offboarded |
| `PipelineTransition` | from → PipelineStage, to → PipelineStage, required_permission, checks (list of fixed check codes) | allowed moves; checks are code (for example `has_signed_contract`, `server_ready`) |
| `Client` | slug (unique, `^[a-z0-9]+(-[a-z0-9]+)*$`, equals the platform's `clients/<slug>`), name, legal_name, → pipeline_stage, **stage** (`uat`/`live`, null before a server exists), account_manager → StaffUser, assignees (M2M StaffUser), domain, archived_at | `stage` = decision 3, used by deploy approval. `pipeline_stage` = decision 13. They are separate fields (OPEN_QUESTIONS.md Q3) |
| `Contact` | → Client, name, role, phone, email, is_primary, notes | personal data: scoped like the client |
| `Contract` | → Client, number, signed_at, starts_on, ends_on, amount, currency, document → stored file, status (`draft`/`signed`/`ended`/`cancelled`) | |
| `SupportPeriod` | → Contract, starts_on, ends_on, after_end (`stop_updates`/`keep_updating`), pinned_version (nullable `vX.Y.Z`) | decision 7. The active period = today in [starts_on, ends_on]; after the end the last period's `after_end` applies |
| `Subscription` | → Client, plan, amount, currency, period (`monthly`/`yearly`), starts_on, renews_on, status (`active`/`past_due`/`cancelled`) | |
| `Payment` | → Client, → Subscription (nullable), → Contract (nullable), amount, currency, paid_on, method (`instapay`/`wallet`/`bank`/`cash`/`other`), reference, recorded_by, receipt → file | manual only (decision 5). Immutable after 24 h; corrections are new rows of kind `refund`/`adjustment` |
| `Note` | → Client, author, body, pinned | also creates an `Activity` |
| `Todo` | → Client (nullable), title, due_at, assignee → StaffUser, done_at, created_by | |
| `Reminder` | → target (generic), remind_at, → StaffUser, channel, sent_at, kind | Celery sends; idempotent on `sent_at` |
| `Activity` | → Client, at, actor (generic, nullable for system), verb, object (generic), summary, data (JSON) | the per-client timeline, the same through all stages (decision 13). Written by signals; not the audit log |

### Fleet and releases

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Server` | → Client (unique: one server per client, decision 3 keeps UAT and Live on it), name, public_ipv4, ssh_port, host_key_fingerprint, provider, bought_by (`us`/`teacher`), provider_ref (nullable; hook for a provider API later, decision 2), state, app_dir, backup_dir, current_version, previous_version, last_health_at, health_state | |
| `ServerCredential` | → Server, kind (`ssh_edtech_ops`/`ssh_bootstrap`/`health_token`), public_part (public key / fingerprint), secret → Secret, created_at, rotated_at, revoked_at | one active row per (server, kind). **One SSH key per server** |
| `ServerFileSet` | → Server, deploy_sh_sha256, compose_sha256, scripts_sha256 (JSON per file), from_version, installed_at, installed_by | which server files are on the server (C5); recorded when a human installs them |
| `HealthSample` | → Server, probe (`api`/`site`/`dashboard`/`detailed`/`tls`), at, ok, http_status, latency_ms, version, detail (JSON, no secrets) | kept 30 days, then downsampled |
| `BackupSignal` | → Server, kind (`nightly`/`predeploy`/`offsite`), at, ok, stamp, size_bytes, detail | source depends on OPEN_QUESTIONS.md Q6 |
| `Release` | version (unique `vX.Y.Z`), git_sha, previous_version, published_at, state, release_json (JSON, as fetched), release_json_sha256, changelog_markdown, has_server_file_changes, withdrawn_reason | |
| `ReleaseImage` | → Release, app (`backend`/`frontend`/`dashboard`), → Client (null for backend), image, digest, ref, size_bytes, mirror_state (`pending`/`mirrored`/`failed`), mirrored_digest | unique (release, app, client) |
| `ReleaseMigration` | → Release, name, source, policy (`safe`/`compatible`/`incompatible`/`unreviewed`/`needs-review`), reason | from `release.json` `migrations` |

### Engine

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Deployment` | → Client, → Server, → Release (target), from_version, stage_at_request (`uat`/`live`), requested_by, state, checks (JSON), dry_run_job → Job, run_job → Job, exit_code, result (JSON), warning (text), backup_path, started_at, finished_at, → batch (nullable, for deploy-many) | one active (non-terminal) deployment per server: partial unique index |
| `DeploymentStep` | → Deployment, seq, step, status (`ok`/`failed`/`planned`/`warning`), start, end, duration_ms, exit_code, output (≤1500 chars, as deploy.sh sends) | one row per JSON line |
| `Approval` | → Deployment, approver → StaffUser, decided_at, decision (`approved`/`rejected`), reason, dry_run_digest | approver ≠ requester (enforced in the service and by a DB check) |
| `DeploymentBatch` | name, → Release, created_by, state, concurrency, stop_on_failure | phase 6 |
| `Job`, `JobLogLine` | see ARCHITECTURE.md §3 | |
| `Alert` | kind, severity, → target (generic), → Client (nullable), opened_at, last_seen_at, acked_by, acked_at, resolved_at, dedupe_key (unique while open), count | |
| `Notification` | → recipient, → Alert (nullable), channel, title, body, sent_at, read_at | |
| `AuditEvent` | seq (bigserial), at, actor_type, actor_id, session_id, ip, user_agent, action, target_type, target_id, client_id, result (`ok`/`denied`/`failed`), reason, changes (JSON, secrets redacted), request_id, job_id, prev_hash, hash | append-only (SECURITY_AND_PERMISSIONS.md §7) |
| `Secret` (`vault`) | kind, key_version, dek_wrapped, nonce, ciphertext, aad, fingerprint, created_at, destroyed_at | plaintext never leaves the `vault` service |

Relations in short: `Client 1─1 Server`, `Client 1─* Contact/Contract/Subscription/Payment/Note/Todo/Activity`,
`Contract 1─* SupportPeriod`, `Release 1─* ReleaseImage/ReleaseMigration`, `Server 1─* Deployment 1─* DeploymentStep`,
`Deployment 1─2 Job` (dry-run, run), `Deployment 0─* Approval`, `StaffUser *─* Role` via `UserRole`.

## 2. State machines

All transitions go through one service function per machine (`transition(obj, to, actor, reason)`), which
checks the table below, writes `AuditEvent` + `Activity`, and uses `select_for_update`. No code sets `state`
directly (a test greps for it).

### 2.1 Client pipeline (data-driven)

Default rows of `PipelineTransition` (editable by `pipeline.configure`, except the checks, which are code):

```
lead ─► proposal ─► contract ─► intake ─► brand_build ─► server ─► deploy ─► uat ─► live ─► support
  │         │           │                                                              │       │
  └─────────┴───────────┴──► lost (terminal, reopen → lead)                             └───────┴──► offboarded (terminal)
```

| Transition | Check (code) |
| --- | --- |
| contract → intake | `has_signed_contract` |
| server → deploy | `server_ready` (Server.state = `ready`) |
| deploy → uat | first deployment `succeeded*`; sets `Client.stage = uat` |
| uat → live | `uat_signed_off` (a note of kind sign-off by the client, recorded by staff); sets `Client.stage = live`; needs `clients.go_live` (dangerous) |
| live → support | automatic when the client goes live (support starts), or manual |
| any → offboarded | WORKFLOWS.md §12 finished |

### 2.2 Release

```
detected ─► fetching ─► validating ─┬─► available ──► withdrawn (manual, terminal for new deploys)
                                     ├─► not_deployable (terminal for that tag: no/invalid release.json, pre-release, CI not green)
                                     └─► fetching (retry on network error, max 5, then not_deployable + warning)
```

`available` is per release. Deployability **per client** is derived: the client has frontend + dashboard rows in
`ReleaseImage` with digests, and (with a registry) `mirror_state = mirrored` for its three images. A client listed in
`skipped_clients` cannot deploy that release until `build-client` adds it and the next sync picks it up.

### 2.3 Deployment

```
draft ─► checking ─┬─► rejected_by_checks                              (terminal)
                   └─► dry_running ─┬─► dry_run_failed                 (terminal; exit ≠ 0)
                                    └─► awaiting_confirmation ─┬─► cancelled / expired (terminal)
                                                               └─► awaiting_approval (live only) ─┬─► rejected / expired
                                                                                                    └─► queued
                               awaiting_confirmation (uat) ─────────────────────────────────────────► queued
queued ─► running ─┬─► succeeded                 exit 0, result "deployed", no warning step
                   ├─► succeeded_with_warning    exit 0, a step with status "warning" (prune)
                   ├─► unchanged                 exit 0, result "unchanged"
                   ├─► failed_nothing_changed    exit 2, 3, 4, 10, 11, 12, 126
                   ├─► blocked_by_migration_gate exit 13
                   ├─► failed_after_migrate      exit 14 (running version unchanged; some compatible migrations applied)
                   ├─► rolled_back               exit 20
                   ├─► needs_human               exit 21                         → critical alert (Telegram)
                   └─► unknown                   no result line / connection lost / exit 255 / 130 / other → critical alert
succeeded* / unchanged ─► verifying (post-deploy health, 10 min) ─► verified | degraded (→ warning alert)
unknown ─► reconciled_<one of the above> (human, after WORKFLOWS.md §2.4)
```

Expiry: `awaiting_confirmation` and `awaiting_approval` expire 30 min after the dry-run (the plan can be stale).

### 2.4 Server

```
draft ─► awaiting_access ─► bootstrapping ─┬─► bootstrap_failed ─► bootstrapping (retry) | decommissioned
                                             └─► verifying ─► ready
ready ⇄ maintenance   (manual; health alerts muted, deploys blocked)
ready ─► decommissioning ─► decommissioned (terminal; credentials destroyed)
```

`health_state` is separate from `state`: `unknown`, `up`, `degraded` (version mismatch, TLS < 14 days, backup stale),
`down` (3 consecutive failed probes). Deploys require `state = ready`, `health_state` not `down`, and a fresh backup
(WORKFLOWS.md §1.2). `degraded` because of a version mismatch or TLS expiry does not block a deploy.
