# Data model

Postgres. Every table has `id` (UUIDv7), `created_at`, `updated_at` unless stated. "→" = foreign key. Business rows
use soft delete (`archived_at`); only sessions and expired tokens are hard-deleted. Secrets are never plain columns:
they are `vault` ciphertext fields (SECURITY_AND_PERMISSIONS.md §3).

## 1. Entities

### People and access

| Entity | Key fields | Notes |
| --- | --- | --- |
| `StaffUser` | email (unique, citext), name, password (argon2id), is_active, totp_secret (encrypted), totp_confirmed_at, last_totp_step, invited_by → StaffUser, invited_at, dangerous_suspended_until, last_approver_action_at | `invited_by` + `invited_at` feed the approver-independence window; `last_approver_action_at` feeds the approver-removal bar (SECURITY_AND_PERMISSIONS.md §6.1 rule 11) |
| `ClientUser` | email, name, → Client, password, totp…, is_active | Teacher Panel users; separate table, auth backend and cookie; never has staff roles |
| `RecoveryCode` | → user (generic), code_hmac, used_at | 10 per user (SECURITY_AND_PERMISSIONS.md §5.2) |
| `LoginLock` | → user, network, failures, locked_until | unique per (user, network), SELF scope |
| `UserSession` | → user (generic), session_key_hash, created_at, last_seen_at, ip, ip_prefix, ua_hash, user_agent, sign_in_network, mfa_at, step_up_at, revoked_at, revoked_reason | server-side, revocable, bound to the device cheaply (§5.4 there) |
| `AccountLink` | → StaffUser, purpose (`password_reset`/`host_password`/`enrolment`), token_hmac, expires_at, used_at, created_by → StaffUser | single-use links, 30 min (SECURITY_AND_PERMISSIONS.md §5.3); added in phase 1 PR 2 |

**As built in phase 1 PR 2** (differences from the rows above):

- `StaffUser.email` is stored lower-case with a unique constraint on `lower(email)`, not `citext` (Django 5.1 removed
  the citext fields). The encrypted `totp_secret` is four columns: `totp_key_version`, `totp_nonce`,
  `totp_ciphertext`, `totp_fingerprint`. Added: `enrolment_link_required` (after a TOTP reset the password alone never
  enrols) and a **temporary** `is_owner` flag (host commands only; PR 3 replaces it with the Owner role).
- `RecoveryCode.user` and `UserSession.user` are foreign keys to `StaffUser`, not generic: `ClientUser` will get its
  own tables, as §5.5 there says ("a separate table, cookie and URL prefix").
- `UserSession` also has: `stage` (`mfa_pending`/`enrolment`/`full`), `mfa_failures`, `via_recovery_code`,
  `via_enrolment_link`, `pending_totp_key_version`, `pending_totp_nonce` + `pending_totp_ciphertext` (the seed being enrolled, encrypted),
  `step_up_purpose` (the proof is for one purpose, used once) and `ip_change_pending`.
- In PR 3b, `UserSession.session_key_hash`, `RecoveryCode.code_hmac` and `AccountLink.token_hmac` store
  `<key id>$<64 hex digits>`. The sign-in email uses the network recorded when the session becomes full.
- Primary keys are UUIDv4 from `core.BaseModel` (Python 3.13 has no `uuid7`).

**As built in phase 1 PR 3** (rbac):

- `StaffUser.is_owner` is gone: an Owner is a user whose `UserRole` points at the Owner role (migration `rbac 0002` moved
  the flagged users, `accounts 0002` dropped the column). Added `StaffUser.dangerous_return_notice_pending` (the "dangerous
  permissions are back" notice is still to be sent).
- `Role.is_system` (not `is_owner`) marks the Owner role; a partial unique constraint allows one. Role names are unique
  case-insensitively. The Owner role has no `RolePermission` rows: it holds the whole catalog in code.
- `UserRole` links staff users and roles with a unique (user, role) pair. Owner is exclusive. The role FK is
  `PROTECT`, so a role in use cannot be deleted. `RolePermission` and `UserRole` carry `effective_recorded_at`, set when
  beat records `grant.became_effective`. Grants effective immediately start with that field populated.

**As built in phase 1 PR 3g** (migrations `rbac 0005_role_version`, `accounts 0006_staffuser_roles_version`):
`Role.version` and `StaffUser.roles_version`, positive integers starting at 1, for optimistic concurrency on the two
whole-list writes (SECURITY_AND_PERMISSIONS.md §6, "Concurrent whole-list writes"). `Role.version` rises by one with
every change of the role's name, description or permission map; `roles_version` with every change of the user's role
set (assignment, reinvitation, the host Owner commands). Each is raised in the transaction that makes the change, on
the row it already holds locked; nothing else writes them. Editing a role does not change its holders'
`roles_version`.

**As built in phase 1 PR 3d**: `StaffUser.activated_at` (null: an invited account, which holds no usable permission;
set when the invitation's first TOTP enrolment is confirmed). Migration `accounts 0005` sets it to `created_at` for
every account that existed before. No Invitation table: SECURITY_AND_PERMISSIONS.md §6.1b.

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Permission` | *code, not a table*: `rbac/catalog.py` (name, scopes, dangerous) | decision 8 |
| `Role` | name (unique), description, is_system | Owner: cannot be deleted or edited |
| `RolePermission` | → Role, permission (validated against the catalog), scope (`all`/`own`), added_by → StaffUser, added_at, effective_at, retained_holder_scopes | unique (role, permission). A **dangerous** permission added to an existing role is effective 24 h after `added_at` for holders gaining access (rule 6). A retained scope is tied to the existing assignment, and `added_by` counts as the grantor for rule 11. Seeded rows: `added_by` null, effective at install |
| `UserRole` | → StaffUser, → Role, assigned_by → StaffUser, assigned_at, effective_at, retained_scopes | The union takes the widest effective scope. During an assignment delay, retained scopes preserve dangerous access already held. Empty role lists grant nothing. |

### Business

| Entity | Key fields | Notes |
| --- | --- | --- |
| `PipelineStage` | key, name, order, phase (`sales`/`delivery`/`operations`), is_terminal, sla_days, is_active | **data** (decision 13): names, order, SLA and active flag are editable. Seeded: lead, proposal, contract, intake, brand_build, server, deploy, uat, live, support, lost, offboarded |
| *transitions* | code in v0: the allowed moves and their checks (§2.1) | editable transitions are in the Later list |
| `Client` | slug (unique, `^[a-z0-9]+(-[a-z0-9]+)*$`, = platform `clients/<slug>`), name, legal_name, kind (`customer`/`internal`), → pipeline_stage, stage (`uat`/`live`, null before the first deploy), live_approval (`auto`/`always_two`/`single`, default `auto`), live_approval_pending, live_approval_effective_at, live_approval_requested_by → StaffUser, account_manager → StaffUser, assignees (M2M), domain, archived_at | `kind=internal` = our staging server (decision 3). `live_approval`: decision 15; set only with `clients.live_approval` (Owner), any change effective 24 h later (rule 11) |
| `Contact` | → Client, name, role, phone, email, is_primary | personal data, scoped like the client |
| `Contract` | replaced by finance's `Contract` and `ContractVersion` (design/finance.md §1.1; as built: "Finance as built" below) | |
| `SupportPeriod` | → Client, → Contract (nullable), starts_on, ends_on, after_end (`stop_updates`/`keep_updating`), pinned_version (nullable) | decision 7; built in phase 2 because deploys need it |
| `Subscription` | replaced by the plan on a `ContractVersion` (design/finance.md §1.1) | |
| `Payment` | replaced by finance's `Payment` (design/finance.md §1.3; PR F4): immutable from creation, a reversal row instead of an edit (FQ10 confirms), no receipt file | manual (decision 5) |
| `Note`, `Todo`, `Reminder` | as named; Reminder → target (generic), remind_at, → StaffUser, sent_at | |
| `Activity` | → Client, at, actor, verb, object (generic), summary | the per-client timeline. **Separate from the audit log**: see below |

**Why `Activity` is not merged with `AuditEvent`.** The audit log must be append-only, hash-chained, shipped off the
host (deferred to before the first real use, decision 16) and readable only with `audit.view`. It holds refused
requests, sign-ins and client addresses. The timeline
is shown to everyone who can see the client, shows business events in plain words, and must allow erasing personal
data on request. One table cannot be both immutable and erasable, and both restricted and widely visible. So they
stay separate. Both rows are written in the same transaction, so the timeline never shows something the audit log lacks.

### Fleet and releases

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Server` | → Client (unique among servers not `decommissioned`), name, public_ipv4, ssh_port, host_key_fingerprint, host_hold_until, host_prior_address, host_prior_fingerprint (the 1-hour hold after a change of address or host key, and what an Owner's revert restores; PR 3e), provider, bought_by (`us`/`teacher`), provider_ref (hook for a provider API later, decision 2), state, state_deadline, bootstrap_key_deadline (issued + 24 h; null once the key is destroyed), app_dir, backup_dir, current_version, previous_version, health_state, ready_at | one stack per client (decision 3). A replacement server's first deploy is a live deploy when the client is live (SECURITY_AND_PERMISSIONS.md §6.1 rule 11) |
| `ServerCredential` | → Server, kind (`ssh_edtech_ops` / `ssh_bootstrap`; `health_token` and `backup_heartbeat` dropped by decision 33), public_key (OpenSSH line), fingerprint (`SHA256:…`), private_key_version, private_nonce, private_ciphertext (the private key, encrypted), expires_at (bootstrap only: issue + 24 h), created_at, rotated_at, destroyed_at | built in PR 3e. One active row (neither rotated nor destroyed) per (server, kind); **one SSH key per server**. Encrypted with `SSH_KEK` (only the ssh-worker has it; AAD `ssh|table|row|field|version`). Destroying overwrites the nonce and ciphertext with nothing and sets `destroyed_at`; the row stays for the record. A bootstrap row must have `expires_at`. The one named exception of the credential guard (decision 25) |
| `SshEvent` | action (one of the six SSH audit actions), actor (`host`/`system`), server_ref, outcome, details (checked against the audit catalog), alert_text, owners_subject, owners_body, chained_at | built in PR 3e: the ssh-worker's outbox. It has no `DATA_KEK`, so it never writes the audit chain; the default worker turns each row into its audit event, the critical host-key alert and the Owner notice, and sets `chained_at` in the same transaction |
| `RegistryAccount` | → Client, username (= slug), repositories (the three `edtech/…` names), state (`no_password`/`active`/`revoked`), password_set_at, revoked_at | no password stored in the per-deploy model (SECURITY_AND_PERMISSIONS.md §4.3) |
| `ServerFileSet` | → Server, deploy_sh_sha256, dispatch_sha256, compose_sha256, scripts_sha256 (JSON), from_version, installed_at, installed_by, source (`bootstrap`/`manual`) | which server files are installed |
| `HealthSample` | → Server, probe, at, ok, http_status, latency_ms, version, detail | 30 days |
| `BackupSignal` | → Server, kind (`nightly`/`predeploy`/`offsite`/`manual`), at, ok, stamp, size_bytes, detail, source (`agent`/`operator`) | superseded by `BackupRun` (design/observability.md §4, decision 33) |
| `Release` | version (unique), git_sha, previous_version, published_at, state, release_json, release_json_sha256, changelog_markdown, has_server_file_changes, withdrawn_reason, staging_verified_at | |
| `ReleaseImage` | → Release, app, → Client (null for backend), image, digest, ref, size_bytes, mirror_state, mirrored_digest | unique (release, app, client) |
| `ReleaseMigration` | → Release, name, source, policy, reason | from `release.json` |

### Engine

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Deployment` | → Client, → Server, → Release, from_version, kind (`first`/`update`/`reconcile`), reconciles → Deployment (only for `reconcile`), stage_at_request, requested_by, approval_rule (`not_required`/`second_person`/`single_holder`/`single_mode`/`owner_bypass`), bypass_reason, state, checks (JSON), dry_run_job, run_job, exit_code, result, warning, backup_path, expected_version, started_at, finished_at | one non-terminal deployment per server: partial unique index on `server` where the state is non-terminal **and** `kind ≠ reconcile`; a second partial unique index on `reconciles` (one active re-run per deployment). The deployment being reconciled waits in `reconciling` |
| `DeploymentStep` | → Deployment, seq, step, status (`ok`/`failed`/`planned`/`warning`), start, end, duration_ms, exit_code, output | one row per JSON line |
| `Approval` | → Deployment, approver, decided_at, decision, reason, dry_run_digest | rules: SECURITY_AND_PERMISSIONS.md §6.1 rules 9–11 |
| `Job`, `JobLogLine` | ARCHITECTURE.md §3 | |
| `Alert`, `Notification` | kind, severity, target, client, opened_at, acked_*, resolved_at, dedupe_key / recipient, channel, sent_at, read_at | |
| `AuditEvent` (as built in PR 4) | seq (unique, gapless from 1), created_at (server UTC), actor (→ StaffUser, null for `host`, `system` or nobody signed in), actor_label (snapshot: the staff email, or `host` / `system` / `anonymous`), action (a key of the fixed catalog in `audit/catalog.py`; `GET /api/audit/` also returns `action_label`, the catalog's English label for it, computed on read and not stored, and the key itself for an action no longer in the catalog; `actor_name` and `target_name` are looked up on read too, never stored), target_type, target_id, outcome (`success`/`refused`), request_id, ip (the address the lockout logic reads; may be empty), details (JSON, the action's whitelisted fields only), prev_hash, hash (HMAC-SHA256), key_id (the `DATA_KEK` ring key) | append-only: refused by the model and by database triggers on UPDATE, DELETE and TRUNCATE (SECURITY_AND_PERMISSIONS.md §7). Indexes: seq (unique), created_at, actor, action, (target_type, target_id), outcome. The first event's `prev_hash` is 64 zeros |
| `AuditChainHead` (PR 4) | id (always 1), seq, hash, updated_at | the one row `record()` locks to append; a trigger lets it move only forward, to an existing event, and refuses its deletion |
| `AuditShipment` (deferred, decision 16) | first_seq, last_seq, last_hash, object_key, shipped_at, verified_at | one row per off-host batch, when shipping is built. The full design's `client_id` and `job_id` arrive with the apps that need them; session ids and user agents are not stored in the audit log |

### Fleet as built (phase 2 PR 2a, app `fleet`; decision 17)

The rows above are the design. PR 2a builds clients and servers as data only (no SSH, no network call):

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Client` | name, slug (unique, `^[a-z0-9]+(-[a-z0-9]+)*$`), kind (`customer`/`internal`), stage (`uat`/`live`, default `uat`; read-only in the API), status (`active`/`suspended`/`archived`; `suspended` and back only through the suspend actions, PR 3i), support_policy (`stop`/`continue`, default `stop`), support_until, contract_start, contract_end (dates, optional), notes (1000 characters), version | `support_until` and `contract_end` may not precede `contract_start` (validation and database checks). Once the client has a contract in finance (PR F1), `contract_start` and `contract_end` are finance's read-only mirror: a direct edit answers 409 `contract_managed_by_finance` ("Finance as built" below). Archived, never deleted; archived clients are hidden from lists unless asked for. The pinned release: see "Clients and servers linked to releases" below |
| `ClientContact` | → Client, name, email, phone, role_label | personal data: shown with the client's permissions, never in the audit log. Written only under the client's row lock; a contact change raises the client's version. Removing a contact deletes it |
| `Server` | label (unique, slug form), provider, region, address (an IP address or a fully qualified host name), os, vcpu, ram_mb, disk_gb, status (`planned` → `provisioned` → `ready` → `decommissioned`, forward only, `decommissioned` reachable from any status and terminal), renewal_date, ssh_host_key_fingerprint (public, OpenSSH `SHA256:` form), notes, → Client (nullable: inventory), archived_at, version | a server belongs to at most one client; a client may have several. Assignable only to a client that is not archived. The server of a `live` client that is `active` cannot be taken off it, decommissioned or archived (409 `client_live`) until the client is suspended or archived. After `planned`, only `servers.set_host_key` changes the address or the fingerprint |

No fleet field holds a credential (decision 17; a guard checks the field names). `Client 1─* Server` as built,
instead of the planned `1─1`: one stack per client still holds (decision 3); the extra rows are replacements and
inventory history.

### Releases as built (phase 2 PR 2b, app `releases`; decision 18)

The `Release` row above is the design for deployments. PR 2b records what GitHub shows, and nothing more:

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Release` | tag (unique; strict `vMAJOR.MINOR.PATCH` with an optional semver `-prerelease`, numeric identifiers without leading zeros; also a database check), commit_sha (40 lowercase hex, database check), published_at, prerelease, html_url (`https://github.com/<configured repository>/releases/tag/<tag>`, checked when read), withdrawn (default false), integrity_alert (default false), first_seen_at, version | `commit_sha` is the commit the tag pointed at when first seen and is never overwritten: a later poll that sees another commit sets `integrity_alert`. No release notes or other text from GitHub. Never deleted; a withdrawn release stays in history. Record only: not trusted for a deployment |
| `ReleasePollState` | one row (id 1, database check): last_attempt_at, last_success_at, last_error_code (fixed: `network`, `rate_limited`, `unauthorized`, `bad_response`, `not_configured`, or empty; database check), consecutive_failures, releases_seen | `last_attempt_at` is also the cooldown claim: a poll starts only if it is unset or older than 60 s |
| `Release` (added by the mirror PR, decision 34) | release_json_sha256 (64 hex or empty, database check), mirror_state (empty, `mirrored`, `failed`, `refused`; database check), mirrored_at | written by the mirror job only (`releases.mirroring`), never by the API: the sha256 of the `release.json` the mirror stored; a later mirror that fetches another file is refused, except the platform's one-client change signed with the release key (SECURITY_AND_PERMISSIONS.md §4.3) |
| `Release` (P10, the deploy-frame PR) | release_json (bytes, null or 1 to 1 048 576), release_json_sig (bytes, null or 1 to 16 384), release_signature (empty, `unsigned`, `verified`, `signature_unverified`), signature_failures (consecutive mirror runs whose pair failed to verify, a `.sig` gone from a release that had one included; 0 only after a run whose pair verified against the pinned key; the 3rd opens the critical alert); database checks: the bounds, and the pair and its state together (no signature without a file, a stored file has its sha256) | the `release.json` and `release.json.sig` byte for byte as the mirror fetched them in one run (sha256(release_json) = release_json_sha256), sent on deploy.sh's stdin by `remote.services`; written by the mirror job only, never by the API, never logged or shown |
| `ReleaseImage` (the mirror PR) | → Release, app (`backend`/`frontend`/`dashboard`), → Client (null exactly for the backend, database check), repository (`edtech/edtech-backend` or a client's frontend or dashboard path, database check), digest (`sha256:` + 64 hex, database check), mirrored_at | unique (release, repository). What the mirror copied and read back, equal to GitHub's `release.json`; the design's ref, size and mirror state per image are not stored (the ref is GHCR's, the state is the release's). Never deleted |
| `ReleaseRebuild` (GAP 8b) | → Release, → Client, slug, number (N, from 1, unique per release and client), tag (`<version>-r<N>`, database check), old and new frontend and dashboard digests (`sha256:` + 64 hex, database check), base_sha256 (the release's stored pair it replaces), release_json_sha256, release_json and release_json_sig (bytes, deploy.sh's bounds), state (`pending`/`accepted`/`superseded`), accepted_by, accepted_at, superseded_at, version | one `pending` per release and client (partial unique index); the state and its who/when fields together (database check). A client's images rebuilt under the same version: the mirror copies them under the derived tag and keeps the verified pair here; an Owner's acceptance makes it the release's pair and the client's `ReleaseImage` digests. Written by the mirror job and the accept service only; never deleted; the pair is never shown or logged |

### Alerts as built (phase 3 PR 3a, app `notifications`; design/phase-3.md §6.1)

The `Alert` and `Notification` row above is the design. PR 3a builds it as an alert plus an outbox of messages:

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Alert` | kind (`area.condition`, database check), severity (`info`/`warning`/`critical`, database check), subject_type (`panel`/`server`/`client`), subject_id (null exactly for `panel`, database check), dedupe, text (at most 500 characters), opened_at, last_seen_at, times_seen, resolved_at, acknowledged_by + acknowledged_at (both or neither, database check), version | at most one open alert per `dedupe` (a partial unique index where `resolved_at` is null): a condition seen again moves `last_seen_at`; a higher severity escalates it (severity never goes down while open). The text is the caller's: the condition and its server or client, never a secret or a student's personal data. Never deleted. In-app is these rows |
| `Notification` | → Alert (null for a plain message), event (`opened`/`escalated`/`resolved`/`message`), severity, channel (`email`/`telegram`), recipient (→ StaffUser for email, null for Telegram; database check), dedupe (for a plain message, e.g. the day's audit anchor), subject, body, state (`pending`/`sent`/`failed`/`cancelled`), attempts, next_attempt_at, sent_at, last_error (a fixed code) | an outbox row written in the transaction of the alert change. Unique per (alert, event, severity, channel, recipient): no duplicate message. The recipient's id is stored, never the address; never the Telegram token or chat |
| `Alert` (added, finance) | audience (`""`: every alert reader; `finance.view`: its holders and Owners, F2; `finance.manage`: its holders and Owners, notifications migration 0008; `finance.expenses.view`: whoever may read expenses, `finance.expenses.manage` included, and Owners; `owners`: Owners alone, F6, no permission reaches it), link (a panel path, FQ12) | database checks on both (notifications migrations 0002–0005, 0008). An alert with an audience is never sent to Telegram |
| `Alert` (added, inbox) | revision (from 1; an escalation adds one, an acknowledgement does not), escalated_at (the last escalation, or null) | notifications migration 0006. An alert escalated before it keeps revision 1 |
| `Alert` (added, news) | message (false; true: news that a piece of work finished well, not a condition) | notifications migration 0007, with a database default so the release before can still insert. A message is `info`, already resolved when written and never acknowledged (database check), and unique by dedupe for good (partial unique index) |

#### The inbox as built (panel v2, screen 26; `notifications.inbox`)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `InboxState` | → StaffUser (`PROTECT`), → Alert (`CASCADE`: only the development seed deletes an alert), revision, read_at, done_at (null: not put away) | unique per (user, alert). One person read, and maybe put away, one alert as it was at `revision`. Personal: read through `for_user(user, SELF)` only, never audited, never deleted by the application |

- **Only the state is stored, beside the alert; no item per person.** The list is the alerts the person may see now
  (`services.visible_alerts`) joined with their own rows. A copy per person would have to be made for every new alert,
  corrected at every role change, and would keep texts of things they may no longer read. This way a permission taken
  away hides the item and lowers the count at once, and one given back shows it as it was left.
- **State**: `done` or `read` when the row holds the alert's present `revision`; also `read` when the alert has cleared
  or was raised (opened, or last escalated) before the person's account was activated; else `unread`.
- **Escalated**: a new revision, so unread again for everyone, and back in the list if it was done. **Seen again** at
  the same severity: nothing changes. **Cleared**: out of the list and the counts, kept under `state=cleared`.
  **Raised again** after clearing: a new alert, so a new unread item.
- **A new colleague** starts with a count of zero and no rows: what was open before their activation is in the list as
  read. Someone who gains a permission later sees what is open for it as unread (never the cleared history).
- **Category** (`needs_action`, `money`, `platform`): one table, `notifications/categories.py`, one line per kind.
- **Typed fields** (`client`, `server`, `invoice`, `vendor`, `period`) are read from the objects at each request, by the
  reader's permission (`notifications.details`); never stored.
- **News** (`notifications.services.tell`): a server was prepared (`server.prepared`), a deployment succeeded
  (`deploy.succeeded`: verified by the server's own report), a client's domain is connected (`clients.domain_connected`:
  the wizard's `dns_pointed`). An item with `source` `message`, under `platform`, for whoever reads alerts. It is
  written already resolved, so nothing that reads open alerts (health, Today, the counts of problems) sees it, and
  `/api/alerts/` leaves it out; no email and no Telegram. It stays in the list until put away, at most 30 days.
  Writing it never fails the work: it is logged and the work stands.
- **The count** reads the current items only (the open alerts and the news of the last 30 days),
  in one query, so it does not grow with the history.

### Monitoring base as built (observability O1, app `monitoring`; design/observability.md §1–§6)

O1 adds entered inventory facts to fleet and the outside probe. Reported facts arrive with O2.

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Client` (added) | domain (253 characters, optional; lower case, at least one dot, no scheme, path, port or trailing dot, the last label not all digits) | unique when set (partial unique index; 409 `domain_taken`). Edited with `clients.manage`, audited as `clients.updated` (field names only) |
| `Server` (added) | provider_ref, plan (100 characters each); cost_amount (decimal 10,2), cost_currency (3 letters, upper case), cost_period (`month`/`year`); status gains `maintenance` | `address` is now an IPv4 or IPv6 literal only (validation; a host name recorded before O1 stays and is reported `no_ip`, never resolved). The cost is all three fields or none, amount ≥ 0 (database check); read and written only with `servers.costs` (`POST /api/servers/<id>/cost/`), dropped from every server answer for anyone else. `ready ⇄ maintenance` only through the maintenance actions: a PATCH that sets or leaves `maintenance` is refused (409 `maintenance_action_required`), and a server in maintenance cannot be archived (409 `in_maintenance`) |
| `MaintenanceWindow` | → Server, started_at, planned_end (5 minutes to 24 h after the start), ended_at, reason (200 characters), started_by, ended_by (→ StaffUser; null when the system ended it) | at most one open window per server (partial unique index); `ended_at`/`planned_end` after `started_at` (database check). Never deleted: the history of every window. Read with the server's readers |
| `ServerHealth` | one per server: state (`unknown`/`ok`/`degraded`/`down`/`silent`/`maintenance`), since, down, target_error (why the server is not probed: `no_client`, `no_ip`, `no_domain`, `not_public`), last_probe_at; per probe (`api`, `site`, `dashboard`): consecutive failures and successes, since, last error code; tls_checked_at, tls_not_after, tls_missing (names the certificate lacks), tls_error | the probe cycle's memory, locked first in its transaction. Error codes are fixed (`connect`, `timeout`, `tls_name`, `tls_verify`, `tls`, `redirect`, `status`, `body`, `too_large`, `protocol`); never an exception text, a body or an address |
| `ProbeSample` | → Server, at; per probe: ok, HTTP status, ms, error code | one row per server per cycle (each minute); kept (no deletion). Index (server, at) |
| `Outage` | → Server, started_at, ended_at, probe (the first that failed), cause (`down`, later `silent`, `deploy`) | opened with the down state (from the first failed check of the streak), closed when it clears; at most one open per server. Kept for the life of the client |
| `UptimeDay` | → Server, day (UTC), probed, up | cycles run and cycles where all three probes answered; unique per server and day. Kept for the life of the client |

### The agent's reports as built (observability O2; design/observability.md §4, §5)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `ServerHealth` (added) | last_report_at, current (the last live report's typed values and lists; never business values), skew_seconds and skew_in_row, refused_in_row, ignored_in_row, late_minute and late_count, wrong_source_at | written by live reports only (a late report touches only its counters). `silent` is set by the cycle: a live token and no live report for 5 minutes, unless the server is down, unknown or in maintenance |
| `ReportToken` | → Server (`PROTECT`), key_id (12 letters and digits, unique, public), secret_sha256 (64 hex), created_by (→ StaffUser, null for none), replaces (→ ReportToken: the token a rotation replaces, cleared once confirmed), first_used_at, last_used_at, revoked_at, ended (`rotated`/`revoked`/`unconfirmed`/`retired`) | the token is never stored: its secret cannot be rebuilt from the hash (decision 33). `ended` set exactly when `revoked_at` is (database check). At most two live per server (one rotation). A year after a token is revoked its secret_sha256 is blanked (64 zeros); no row is deleted |
| `ServerHealth` (added, O3) | first_report_at, rules (per rule: level, value, since times, muted), drift (entered against reported vCPU, RAM, root disk above 10 %) | written by live reports only, under the health lock |
| `AlertRule` | rule (a key of `monitoring.rules.RULES`), → Server (`CASCADE`, null for the fleet value), warning, critical (null where the rule has no such level), sustained (seconds), version, active, updated_by (→ StaffUser) | one fleet row per rule and one override per rule and server (partial unique indexes). A removed override is kept with `active` false and its version raised, so a version never repeats and a stale write stays refused. Only the rules' hard bounds are accepted (design/observability.md §6.3); every change audited with the values |
| `ReportStream` | → ReportToken, stream (16–64 characters), last_seq, started_at, retired_at | unique (token, stream); at most one current stream per token (partial unique index). A new stream retires the current one; a retired stream's reports are refused |
| `ReportSample` | → Server, sampled_at (receive time minus `age_s`), received_at, stream, seq, late, detail (os, kernel, mounts, containers, docker, queues, the last beat run, public ports, error groups, release; JSON); one nullable column per reported number (51) and flag (6) | one row per stored report; kept (no deletion). Index (server, sampled_at) |
| `RouteStatHour` | → Server, hour, route (a route template), requests, p95_ms, mean_ms, max_ms, http_4xx, http_5xx | unique (server, hour, route); the latest report of an hour replaces that hour's rows. No age-based deletion |
| `MetricHour` | → Server, hour, samples, stats (`{column: [min, mean, max]}`) | unique (server, hour); rebuilt each hour for the last 3 hours, so a late report still counts. Kept (no deletion) |
| `MetricDay` | → Server, day, samples, stats (the hours, weighted by samples) | unique (server, day); kept for the life of the client |
| `BackupRun` | → Server, kind (`nightly`/`predeploy`/`offsite`), stamp, ok, size_bytes, dump_entries, reported_at | unique (server, kind, stamp): a run reported again is one row. Kept (no deletion) |

### Business numbers as built (observability O5; design/observability.md §2.2, §4, §7.3)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Client` (added) | business_source (→ Server, `PROTECT`, null) | the one server whose reported business numbers count for the client. Set by the system to the client's first server that reaches `ready` (a status change to `ready`, or a `ready` server assigned to a client without one); cleared when that server is taken off the client; changed by hand with `servers.manage` on the client's version (`POST /api/clients/<id>/business-source/`: a server of the client, not archived or decommissioned). Every change raises the client's version and is audited `client.business_source_changed` (`server_id`, `previous_server_id`, `automatic`). The switch by the deploy engine when a replacement server takes over (decision 17) is deferred (PHASES.md) |
| `BusinessDay` | → Client (`PROTECT`), day, → Server (`PROTECT`: the source that reported it), sampled_at, students_total, active_7d, active_30d, registrations, orders (`[{currency, count, amount}]`, at most 10), watch_hours, exam_attempts, interactive_answers, daily_actions, and from `edtech-report/4` the detailed counts (students active today and paying, courses, enrolments, lectures, exams submitted, Speaking), courses (at most 20) and orders_by (gateway and status, at most 60) (numbers null when not measured) | unique (client, day). Counts and sums only, never a per-person row. Written by the ingest from the business source's reports only (any other server of the client keeps its business values out). **The day** is the Africa/Cairo date (the panel's `TIME_ZONE`) of the report's sample time; the platform resets its per-day counters at Cairo midnight. **A rollup of the day's reports**: a report replaces the values (totals and per-day counters alike) only if its sample time is not older than the stored one; a value it did not measure leaves the one measured earlier that day, unless the source server changed; a late report (at most 1 hour old, §5.5) can fill a day without a row, or a value nobody measured that day, never overwrite a newer one; a report with `business: null` changes nothing. Read with `clients.business_metrics` only. Kept for the life of the client |

### The support group link as built (stored only; delivered with 3h)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Client` (added) | support_whatsapp_url (64 characters, null = not set; never "", a check constraint) | `https://chat.whatsapp.com/<invite code>` only (20 to 24 letters and digits). Set or cleared with `clients.manage` on the client's version; read on the client's detail by any client reader. Audited as `clients.created`/`clients.updated` with `support_whatsapp: "set"`/`"cleared"`, never the link: a join credential for the support group (SECURITY_AND_PERMISSIONS.md §6.2k) |
| `Client` (added) | powered_by_khatwa (boolean, default true) | Whether the client's platform shows "Powered by Khatwa"; in the signed features file only when false (docs/design/phase-3.md §3.1). Set with `features.sign`, a step-up and a reason on the client's version |

### CRM prospects as built (phase 4 PR C1, app `crm`; docs/design/crm.md §2)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Stage` | slug (unique, fixed), name, order, color (`neutral`, `info`, `primary`, `warning`, `success`, `danger`), kind (`open`/`won`/`lost`), is_active, is_system, version | seeded (the note's neutral default): `new`, `contacted`, `qualified`, `demo_scheduled`, `demo_done`, `offer_sent`, `negotiating`, then the system stages `converted` (won) and `lost`. A check constraint: exactly those two are not open, keep their slugs and stay active. Edited by `pipeline.configure` (PR C7, `crm/pipeline.py`): open stages numbered 10, 20, ...; the system stages fixed last (1000, 1010); a new stage's slug made by the server; never deleted |
| `LostReason` | slug, name, order, requires_description, is_active, version | seeded: `not_interested`, `price`, `chose_other_provider`, `no_response`, `not_a_fit`, `timing`, `other` (requires a description) |
| `Source` | slug, name, order, is_active, version | seeded: `referral`, `facebook`, `instagram`, `whatsapp`, `website`, `event`, `outreach`, `other` |
| `Prospect` | name, brand_name, subject, → Source (by slug), notes, → Stage (by slug), → assignee (StaffUser, nullable: the `own` owner field), → created_by, → LostReason (by slug), lost_description, lost_at, → converted_client (`fleet.Client`, unique), converted_at, → converted_by, erased_at (PR C6 reads it; PR C8 sets it), phone / whatsapp / email (each `*_key_version`, `*_nonce`, `*_ciphertext` under DATA_KEK and a keyed `*_digest`), version | check constraints: the lost reason and time exactly on the `lost` stage (and no description elsewhere); the converted client, time and person exactly on `converted` (so nothing reaches `converted` but the conversion, PR C6); each contact stored whole or not at all. `PROTECT` everywhere: never deleted. `fleet` keeps no field pointing back |
| `Prospect` (PR C2) | last_activity_at (null until the first activity) | the newest `occurred_at` of an activity a person logged (system rows do not count); written with it, without raising the version; the list sorts by it (no activity last) |
| `Prospect` (design/crm.md §2.8) | estimate_minor (null), estimate_currency, → features `Package` (nullable, display only) | a check constraint: the amount (≥ 0) and the currency (ISO 4217; a new one from the currencies list) together or neither. Stay on the lead through every move, the conversion included; nothing is made from them |
| `ProspectActivity` (PR C2) | → Prospect, kind (`call`, `whatsapp`, `meeting`, `demo`, `note`; system: `created`, `stage_changed`, `assigned`, `lost`, `reopened`, `converted`, `erased`), outcome (fixed per kind), occurred_at, duration_minutes (calls, meetings, demos: 1–1440), body (2000 characters, plain text), → author, from_stage / to_stage (slugs), → assignee / previous_assignee (system rows) | **append-only**: no update or delete through the model, its queryset or any database client (triggers, crm migration 0004). Check constraints: the outcome belongs to the kind; a person's kind has an author; a duration only on calls, meetings and demos. `occurred_at` up to 30 days back, never ahead (the service). `own` through `prospect__assignee` |
| `FollowUp` (PR C2) | → Prospect, → assignee, kind (`call`, `whatsapp`, `meeting`, `demo`, `other`), title (200 characters), due_on (a Cairo date), due_time (Cairo wall time, optional), → created_by, done_at + → done_by + → done_activity, cancelled_at + → cancelled_by, version | the status is derived, never stored: `done`, `cancelled`, or `upcoming` / `due` (its Cairo day; a timed one from 30 minutes before its time) / `overdue` (after its Cairo day; a timed one from 30 minutes after). Check constraints: done and cancelled each recorded with who and when, never both; a title. A partial index on open follow-ups by (assignee, due_on). `own` through `prospect__assignee` |
### Finance as built (PR F1, app `finance`; design/finance.md §1.1)

F1 builds the contract part only: no invoice, payment, monthly report, server cost or dashboard yet (PRs F2 to F8).
Every amount is an integer of minor units with an ISO 4217 code; rates are integer basis points; no float exists in
the app (a guard test). A currency a person chooses comes from the currencies list (`catalogs.Currency`); the database
checks only its three letters, because old rows and what servers report may hold any code.

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Contract` | → Client (`PROTECT`), number (40 characters, the reference on the signed paper, unique per client), ends_on (null: open-ended), end_reason (500 characters), ended_by, ended_at, created_by, version | one per signed agreement; its terms live in its versions. Created with its first version. `ends_on` is set once, with a reason and a step-up, on or after its newest version's start. A client's contracts never overlap (a new one starts after every earlier one has ended). Never deleted; a database trigger keeps its client, its number and its end once set |
| `ContractVersion` | → Contract, version (1, 2, …), starts_on, plan (100 characters), → features `Package` (nullable, display only), base_fee_minor (≥ 0, null: none), currency, billing_period (`month`), payment_terms_days (null: no code sets it until FQ7 is answered), signed_on, supersedes (→ the previous version), created_by | **append-only**: no update or delete through the model, its queryset or any database client (triggers refuse UPDATE, DELETE and TRUNCATE). Unique (contract, version) and (contract, starts_on); an insert trigger accepts only the next number starting strictly after the newest version, so one version is in force on any day. A version's end is derived, never stored: the day before its successor's start, else the contract's `ends_on` |
| `CommissionTerms` | → ContractVersion (one-to-one; absent: no commission), model (`percent`/`flat`/`tiered`/`hybrid`), rate_bp (0–10 000, null), tiers (≤ 10 `{from_minor, rate_bp}`, strictly increasing, tiered only), minimum_minor, cap_minor (≥ 0, null; cap ≥ minimum), base (`paid_orders`), currency, created_by | written with its version and append-only like it. **No default**: no rate, minimum, cap or tier in code, settings, fixtures or migrations (guard tests). Terms without a rate (no `rate_bp` and no tier) mean no commission line (`finance.models.commission_terms_in_force`) |

**The client's dates.** `Client.contract_start` and `contract_end` mirror the client's newest contract (its first
version's start and its end), written by the finance service through `fleet.services.mirror_contract_dates` in the
same transaction, raising the client's version. A contract that would start after the client's `support_until` is
refused (409 `support_before_contract`).

### Server cost history as built (PR F3; design/finance.md §1.6, §1.7, §9.5)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `fleet.ServerCostChange` | → Server (`PROTECT`), sequence (1, 2, … per server), effective_on (a Cairo day), amount (decimal, 2 places, null: no cost from that day), currency, period (`month`/`year`), provider, plan (copied from the server), changed_by (null: the backfill) | **append-only** (model, queryset, triggers refusing UPDATE, DELETE and TRUNCATE; an insert must be the next sequence and not before the newest change). Written by `POST /api/servers/<id>/cost/` in the same transaction as the server's fields; fleet migration 0008 backfilled one row per server from its cost then, dated its creation (Cairo). The amount is the server field's exact copy: the conversion to minor units happens once, in the month row |
| `finance.ServerCostMonth` | → Server, month (first day), → Client (null: inventory), provider, plan, amount_minor, currency, days_counted | one row per server, month and currency (unique). Computed for a closed Cairo month (beat on the 2nd, or `finance_cost_months --month`); a re-run replaces the month's rows in one transaction. A yearly cost is one twelfth a month; a change inside the month counts by days (from the server's creation through its archive day); one `ROUND_HALF_UP` rounding per row, in the currency's minor unit. The client is the server's client when the month is computed (no assignment history yet) |
| `finance.FxRate` | month, from_currency, to_currency, rate (decimal, 10 places), entered_by, source_note (100 characters) | entered by hand with `finance.manage` and step-up `finance.fx` (PR F8); **append-only** (finance migration 0014): a change is a new row and the newest of a (month, from, to) wins; used by the revenue dashboard in its own direction only |

### Payments as built (PR F4; design/finance.md §1.3, §9.3)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `finance.Payment` | → Client (`PROTECT`), kind (`payment`/`refund`/`reversal`), method (`bank_transfer`/`instapay`/`wallet`/`cash`/`other`), purpose (`upfront`/`revenue_share`/`other`, nullable: not classified; finance migration 0020; a reversal carries its row's, enforced by the insert trigger), amount_minor (> 0), currency, fx_rate (numeric 20,10, nullable: EGP for one unit of the currency on the day, as entered; the API requires it for a new row in another currency, older rows may have none; never for EGP; finance migration 0031), received_on (a Cairo day, not in the future; a reversal's: the day it was recorded), reference (100 characters, empty: none), note (500 characters), reverses (→ Payment, one-to-one), reason (a reversal's, 500 characters), duplicate_confirmed, duplicate_reason (`separate_payment`/`other`), recorded_by, recorded_at | **immutable from creation** (model, queryset, triggers refusing UPDATE, DELETE and TRUNCATE; finance migration 0007). A reference is not unique: a repeated one (same kind, compared after NFKC, whitespace removal and casefold) is a warning the person confirms with a reason (decision 45; migration 0012 dropped the unique constraint). A reversal names the row it cancels, with a reason and no reference, and copies its amount, currency, method and rate (an insert trigger); a row is reversed at most once and a reversal never. The invoices it pays are `PaymentAllocation` rows. No receipt file |
| `finance.PaymentServiceTag` | → Payment (`PROTECT`), number (1, 2, … per payment), service (`lms`/`khatwa_ai`/`vstream`, empty: taken back), tagged_by | which service a payment or refund is for; the highest number counts (design/finance.md §1.8). **Append-only** (model, queryset and triggers, finance migration 0024); none on a reversal, which follows its row |
| `finance.PaymentPurposeTag` | → Payment (`PROTECT`), number (1, 2, … per payment), purpose (`upfront`/`revenue_share`/`other`, empty: what the row itself says), tagged_by | what a payment or refund is for, classified or corrected after it was recorded; the highest number counts (design/finance.md §1.3). **Append-only** (model, queryset and triggers, finance migration 0025); none on a reversal |
| `finance.PaymentAllocation` | → Payment (`PROTECT`), → Invoice (`PROTECT`), amount_minor (> 0), cancels (→ PaymentAllocation, one-to-one), reason (a cancellation's, 500 characters, never audited), recorded_by, recorded_at | a part of a payment that pays an invoice of its client and currency (design/finance.md §1.9). **Append-only** (model, queryset and triggers, finance migration 0029); the insert trigger keeps the two sums within the payment and what the invoice has open. What is paid on an invoice is derived, never stored |

### Vendors as built (app `expenses`)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `expenses.Vendor` | name (unique, whatever its case), purpose, → ExpenseCategory, currency, paid_from (a label), service, billing (`subscription`/`prepaid`/`postpaid`/`yearly`, empty: not said), due_day (1–31), due_month (1–12, yearly only), → owner (staff, `PROTECT`), note, active, version, created_by | never deleted. Check constraints: no due date for `prepaid` or an empty billing; a yearly one has both parts or neither. The next due date, the day its cycle starts, the due date after it, the newest expense and the expected amount are computed at each read (`expenses.billing`, which has the rules), never stored |
| `expenses.Expense` | number (`EXP-0043`, unique, given in the order rows are recorded, no gap; a reversal has its own), kind, spent_on, → Vendor, → ExpenseCategory, amount_minor, currency, fx_rate, fx_currency, paid_from, cycle, note, reverses (→ self, once), reason, recorded_by, recorded_at | **append-only** (migration 0004). Migration 0010 numbered the rows recorded before it, by recorded_at |
| `expenses.ExpenseCounter` | last | one row; only moves up by one (trigger, migration 0010) |

### Partners as built (app `expenses`; design/partners.md)

Never revenue, an expense or a payment: no report or export reads these tables.

| Entity | Key fields | Notes |
| --- | --- | --- |
| `expenses.Partner` | name (unique, whatever its case), active, version, created_by | the name is typed in the panel; never deleted |
| `expenses.PartnerShare` | → Partner (`PROTECT`), share_bps (0–10,000), starts_on, recorded_by, recorded_at | **append-only** (model and trigger, expenses migration 0006); in force: the latest start up to the day, then the latest recorded; usable only at exactly 10,000 |
| `expenses.PartnerEntry` | → Partner (`PROTECT`), kind (`contribution`/`loan`/`loan_repayment`), happened_on (a Cairo day), amount_minor (> 0), currency, note, reverses (→ self, once), reason, recorded_by, recorded_at | **append-only** (the same); a reversal copies the row and counts against it; loans less repayments never go below zero per partner and currency (checked under the partner's lock) |

### Settings, invoices and credit notes as built (PR F5a; design/finance.md §1.2, §3, §4, §11)

`CommissionTerms` gains the model `student_band` (`model` widened to 12 characters) and `bands` (≤ 10
`{from_students, rate_bp|null}`, the first from 1, strictly increasing; a null rate is "negotiated per contract": the
terms' own `rate_bp` is then the contract's rate). `tiered` stays readable for stored rows and is refused for new terms
(400 `commission_model_retired`). `flat` uses `minimum_minor` as its fee.
The model `per_order` with `per_order_minor` (≥ 0, null: not set) is a fixed amount per paid order in place of the rate
(finance migration 0023; design/finance.md §3.5). Two checks: the amount only with this model, and no rate, tiers or
bands with it. It is refused as the Settings' default.

| Entity | Key fields | Notes |
| --- | --- | --- |
| `finance.FinanceSettings` | one row; commission_model, commission_rate_bp, commission_minimum_minor, commission_bands, commission_currency (all null: no default), student_count_source (`active_30d`/`students_total`, null until FQ14), payment_terms_days (14, 1–365), overdue_proposal_days (30, 1–365), company_name, invoice_footer (one line of plain text, 300, empty: none), updated_by, version | made on first read. The footer is copied into an invoice's snapshot at issue. A new contract version may copy the default terms (`commission_from_settings`); an explicit body overrides it; a later change never reaches a copied version |
| `finance.Invoice` | → Client, → ContractVersion (the newest in force in the month), period (first day), period_start/period_end (the month's days under contract), number (null while draft; `INV-<year>-0001`), status (`draft`/`issued`/`overdue`/`void`), currency, subtotal_minor, total_minor, → MonthlyReport (null), commission_notes (reason codes), newer_data, edited_by/at, built_at, issued_on, due_on, payment_terms_days (copied at issue), snapshot (the exact salted JSON text), snapshot_sha256, issued_by/at, voided_by/at, void_reason, void_reason_code, version | charges_only: an invoice of service charges in a currency that is not the contract's (design/finance.md §4.6). At most one non-void contract invoice per (client, period), and one non-void invoice per (client, period, currency) (partial unique indexes). Once issued nothing changes but the moves issued → overdue and issued/overdue → void (model and trigger, finance migration 0009); only a draft is deleted. No tax column or line (§11.3). No `paid` status: it is derived from `PaymentAllocation` (design/finance.md §1.9), and the void trigger refuses an invoice with one that counts |
| `finance.InvoiceLine` | → Invoice, position, kind (`base_fee`/`commission`/`adjustment`/`charge`/`order_credit`), description (a fixed template), amount_minor, basis (flat JSON), → Adjustment, → ServiceCharge | written, changed or deleted only while the invoice is a draft (trigger) |
| `finance.Adjustment` | → Client, amount_minor (signed, not zero), currency, reason (500), service (`lms` by default), → Invoice (the issued one that carried it), created_by | open until an issued invoice carries it (open again if that invoice is voided); never changed otherwise or deleted (model and trigger) |
| `finance.ServiceCharge` | → Client, service (`lms`/`khatwa_ai`/`vstream`), kind (`extra_minutes`), quantity (> 0), amount_minor (> 0), currency, charged_on (Cairo day), source, source_ref (unique together), created_by | design/finance.md §4.6. Immutable from creation (model and triggers, finance migration 0022). Open until an issued or overdue invoice has a line for it (open again if that invoice is voided): read from the lines, not stored |
| `finance.ServiceChargeReversal` | → ServiceCharge (one-to-one), reason (500), reversed_by | immutable from creation; refused by a trigger while an issued invoice carries the charge; the reason is never audited |
| `finance.BilledOrder` | → InvoiceLine (a per-order commission line), → SalesEvent (the signed `paid` event) | design/finance.md §3.6. Written when the invoice is issued; immutable (model and triggers, finance migration 0027). One issued or overdue invoice at most bills an event. An `order_credit` line names the line it `corrects` |
| `finance.CreditNote` | → Invoice, number (`CN-<year>-0001`), issued_on, amount_minor (> 0), currency, reason (500), for_reversed_orders (null: not asked; design/finance.md §3.6), snapshot, snapshot_sha256, issued_by | immutable from creation (model and trigger); an invoice's credit notes never add up to more than its total (checked under the invoice's lock) |
| `finance.InvoiceCorrection` | → Invoice, number (1, 2, ... per invoice), sales_invoiced_minor / sales_now_minor (null: no share of the sales), orders_invoiced / orders_now (null: no amount per order), invoiced_minor, now_minor, order_credits_minor (≤ 0), settled_minor, difference_minor, → MonthlyReport (null), → SalesTotalsReport (null), since, found_at | an issued invoice whose month has newer numbers (design/finance.md §2.4.1): what its commission lines would be now. The newest row counts; a difference of zero says it is gone. A check keeps `now = invoiced + order credits + settled + difference`. **Append-only** (model, queryset and triggers, finance migration 0032) |
| `finance.CorrectionClosing` | → InvoiceCorrection (one-to-one), outcome (`settled`/`dismissed`), → CreditNote or → Adjustment (each one-to-one; one of them when settled), reason (a dismissal's, 500 characters, never audited), closed_by, closed_at | a person's decision. **Append-only**, as above; the insert trigger keeps the invoice's newest correction and a document of the same client and currency, made later and in the difference's direction |
| `finance.DocumentCounter` | series (`INV`/`CN`), year, last | one row per series and year, locked in the issuing transaction; only moves up by one (trigger), so a failed issue never burns a number |
| `finance.ProposalDismissal` | → Invoice, alert_id (the suspension proposal set aside), dismissed_by (→ StaffUser, an Owner), dismissed_on (Cairo day), reason (500) | PR F6: immutable from creation (model and trigger, finance migration 0013); the reason is never audited. The proposal returns 7 days after `dismissed_on` while the invoice is still overdue |

### Catalogs as built (app `catalogs`; SECURITY_AND_PERMISSIONS.md §6.2zk)

| Entity | Main fields | Notes |
| --- | --- | --- |
| `catalogs.Provider` | name (unique, whatever its case), order, is_active, is_default, version | never deleted: hidden. At most one default, never a hidden one |
| `catalogs.Region` | → Provider (`PROTECT`), the same fields | unique name and one default per provider |
| `catalogs.Plan` | → Provider (`PROTECT`), the same fields, vcpu, ram_mb, disk_gb, monthly_price_minor (integer minor units, null: not said), currency | the price only with `servers.costs`. No foreign key to or from `Server`, which keeps its own text and specs |
| `catalogs.OSImage` | the same fields as a provider | unique name, one default; counts the servers whose OS equals its name |
| `catalogs.Currency` | the same fields as a provider; name is an ISO 4217 code (check constraint: three capital letters) | unique name, one default. The only seeded list (migration 0004: EGP default, USD, EUR, SAR, AED, GBP). Two-decimal currencies only. No foreign key: money stores its own code. New money must use an entry that is not hidden; what is already recorded is never checked again (SECURITY_AND_PERMISSIONS.md §6.2zk) |

### Video billing as built (app `video`, off by default; SECURITY_AND_PERMISSIONS.md §6.2zn)

Money is whole millionths of a US dollar. A plan, a cost list or a selling price list counts from `starts_on` until
the next one's; of one day's the highest version counts. No row is ever deleted.

| Entity | Main fields | Notes |
| --- | --- | --- |
| `video.VideoLibraryJob` | → Client (`PROTECT`), action (`create`/`check`/`apply`/`connect`/`setup`/`rotate`), requested_by, name, domains and colour as asked for, library_uuid, link_version, state (`queued`/`running`/`done`/`failed`/`unknown`), failure_code, settings_before, settings_found, test_sent, deadline, finished_at, chained_at | one request about a client's library at the service, run by the ssh-worker. At most one active per client (partial unique index); it ends once and says why (check constraints). `settings_*`: one row per setting with what is wanted, what the answer held and `same`/`differs`/`not_reported`. `chained_at`: when the default worker put its end in the audit log. It holds no credential and no answer as received |
| ↳ of a `setup` or `rotate` | steps, needs, servers_ready, waited_too_long, sealed_key and sealed_until (a pasted key, sealed to the ssh-worker, ten minutes at most) | SECURITY_AND_PERMISSIONS.md §6.2zn, "Setup" |
| `video.VideoLibraryKey` | → Client (`PROTECT`), library_uuid, fingerprint (16 hex digits, unique with client and library), last4, given_by, current_at (when it was given last), deleted_at, deleted_by | that a library has a key, never the key. The newest is the one its servers must have; an older one is listed until a person says it is deleted at the service |
| `video.VideoServerKey` | → Server (one row each), → Client, held (→ VideoLibraryKey), set_at, unsure | which key a server has; `unsure` after a change without a clear end |
| `video.VideoSealingLock` | public, written_at (one row) | the public half of what a pasted key is sealed to; the ssh-worker writes it, daily |
| `video.VideoLibrary` | → Client (`PROTECT`), version (1, 2, … per client), library_uuid, linked_by, unlinked_at, unlinked_by | who has which library, and since when (`created_at`). Unlinking dates the row, once; linking again is a new row. Among rows not unlinked: one per client and one per library (conditional unique constraints). Nothing else of a row changes (model and triggers, video migration 0002) |
| `video.VideoRate` | version (1, 2, … over the table), storage per GB-month, delivery per GB with Basic and with Enterprise DRM, GPU per hour, the account's monthly minimum (all `*_micro`), free_gpu_minutes_month, starts_on, created_by | what the service charges us. **Append-only** (model, queryset and triggers, video migration 0002) |
| `video.VideoPrice` | version (1, 2, … over the table), storage per GB-month, delivery per GB with Basic and with Enterprise DRM, GPU per hour (all `*_micro`), reason, note, starts_on, created_by | what a client on the `price_list` plan pays. `reason` (`test_client`/`own_client`/`agreement`/`other`) only when an item is at or below our cost; a note only with a reason (check constraint). **Append-only** (the same, video migration 0007) |
| `video.VideoPlan` | → Client (`PROTECT`), version (1, 2, … per client), mode (`price_list`, the default/`pass_through`/`markup`/`package`), markup_bp, package_price_micro, storage_limit_bytes, delivery_limit_bytes, drm_tier (`basic`/`enterprise`), gpu_allowed, reason, note, starts_on, created_by | what a client pays. A check constraint gives each mode its own fields and leaves the others null. Another asks for a reason when there is no margin (`pass_through`, or a package price of 0) and refuses one otherwise; it is `NOT VALID`, so plans made before it stay. **Append-only** (the same) |
| `video.VideoUsageReading` | → Client (`PROTECT`), library_uuid, day, storage_bytes, bandwidth_bytes, views, play_seconds_total, drm_policy, drm_billing_mode, read_at (unique with client, library and day) | what the service said of one library and one day. Any value may be null: not given, never 0. Of each value of a day the newest that is not null counts. Storage, play time and settings stand on the Cairo day of `read_at` only; traffic and views on the service's own date. **Append-only** and never purged (model, queryset and triggers, video migration 0009) |
| `video.VideoExtraUsage` | → Client (`PROTECT`), month (its first day), version (1, 2, … per client and month), gpu_minutes, created_by | what the service gives by no API, typed by a person. The highest version counts; no row is "not typed", not 0. **Append-only** (the same) |

### Clients and servers linked to releases (phase 2 PR 2d)

Display only: nothing here deploys anything or enforces anything on a server. Enforcement belongs to Phase 3
(PHASES.md).

| Field | On | What it is |
| --- | --- | --- |
| `pinned_release` | `Client` | → Release, nullable, `PROTECT` (a pinned release cannot be deleted). The release the client is held at (decision 7). Set or cleared with `clients.manage` on the client's version (`POST /api/clients/<id>/pin/`); setting one also needs a release reader. A pin may name only a release that is neither withdrawn nor under an integrity alert (400 `release_withdrawn` or `release_integrity_alert`). If the pinned release later becomes withdrawn or alerted, the pin is **not** changed |
| `pin_attention` | `Client` (read-only, computed) | `null`, `integrity_alert` or `withdrawn` (an alert outranks a withdrawal): why the pinned release needs a look |
| `installed_release`, `installed_recorded_at` | `Server` | → Release, nullable, `PROTECT`; and when the panel recorded it (server time). Both set or both empty (a database check). A manual record of what runs there, set or cleared with `servers.manage` on the server's version (`POST /api/servers/<id>/installed/`); setting one also needs a release reader. Any recorded release is accepted, a withdrawn or alerted one included: it records reality. The panel does not check the server |
| `installed_attention` | `Server` (read-only, computed) | as `pin_attention`, for the installed release |
| `update_eligibility` | `Client` (read-only, computed) | `{allowed, reason}`, computed on every read (decision 23): no job writes it |
| `client_name` | `Server` (read-only) | the client's name only; nothing else of the client |

**Update eligibility rules**, in order, with "today" the panel's local date (`TIME_ZONE`):

1. the client is archived: not allowed, `client_archived`;
2. the client is suspended: not allowed, `client_suspended`;
3. `support_until` is empty, or today is on or before it: allowed, `support_active` (the last day of support is still
   support);
4. support has ended (today is after `support_until`) and the policy is `continue`: allowed, `policy_continue`;
5. support has ended and the policy is `stop`: not allowed, `support_ended_policy_stop`.

The list filter `updates_blocked` is the same rule as a query (`fleet.eligibility.updates_blocked`; a test compares them).

The pin does not change eligibility: it says which release, eligibility says whether any update at all. Phase 3
decides how the two combine when a deployment is requested.

**Client choices** (`GET /api/clients/choices/`): id, name, kind, stage and status of at most 500 clients, not archived
unless `include_archived=true`, searched by name; `truncated` is true when more matched. Open to client and server
readers (the server pages need names); it never carries contacts, notes, dates or the slug.

Relations: `Client 1─1 Server`, `Client 1─1 RegistryAccount`, `Client 1─* Contact/Contract/SupportPeriod/Payment/Note/Todo/Activity`,
`Release 1─* ReleaseImage/ReleaseMigration`, `Server 1─* ServerCredential/Deployment`, `Deployment 1─* DeploymentStep`, `Deployment 1─2 Job`,
`Deployment 0─* Approval`, `StaffUser *─* Role` via `UserRole`.

### envbackup (decision 51)

| Entity | Fields | Rules |
| --- | --- | --- |
| `SealedCopy` | client, server (nullable), number, armored (age ciphertext), sha256, size, recipient_tag, uploaded_by | unique (client, server, number); append-only (triggers) |
| `RestoreDrill` | copy, result (`passed`/`failed`), performed_on, recorded_by | append-only (triggers); no free text |

## 2. State machines

One service function per machine does every transition (`transition(obj, to, actor, reason)`). It checks the
table, writes the `AuditEvent` + `Activity`, and locks the row. A test fails if code sets `state` directly.

### 2.1 Client pipeline

```
lead ─► proposal ─► contract ─► intake ─► brand_build ─► server ─► deploy ─► uat ─► live ─► support
  └─────────┴───────────┴──► lost (reopen → lead)                                   └───────┴──► offboarded
```

| Transition | Check (code) |
| --- | --- |
| contract → intake | signed contract and a `SupportPeriod` |
| server → deploy | `Server.state = awaiting_first_deploy` |
| deploy → uat | first deployment verified; sets `Client.stage` from null to `uat` (the only other writer of `stage`). A first deploy on a replacement server of a live client changes no stage |
| uat → live | UAT sign-off recorded; `clients.go_live` (dangerous) + step-up; off-site backup ok; **image-integrity gate passed** (SECURITY_AND_PERMISSIONS.md §4.4); sets `Client.stage = live` (the same stack flips, decision 3); audit `client.went_live`. This transition is the **only writer of `live`**; `Client.stage` is read-only in every serializer, and no transition sets it back from `live` |
| live → support | when the client goes live, or manual |
| → offboarded | WORKFLOWS.md §12 finished |

### 2.2 Release

```
detected ─► fetching ─► validating ─┬─► available ──► withdrawn
                                     ├─► not_deployable   (no/invalid release.json, pre-release, CI not green)
                                     └─► fetching (network retry ×5, then not_deployable + warning)
```

Per-client deployability is derived: frontend + dashboard digests for the client, and images mirrored. There is no
staging gate (decision 39): `staging_verified_at`, if recorded, is informational only and never refuses a deploy.

### 2.3 Deployment

```
draft ─► checking ─┬─► rejected_by_checks
                   └─► dry_running ─┬─► dry_run_failed
                                    └─► awaiting_confirmation ─┬─► cancelled / expired
                                                               ├─► awaiting_approval ─┬─► rejected / expired
                                                               │   (live, rule needs   └─► queued
                                                               │    a second person)
                                                               └─► queued   (uat, internal, single holder, single mode, Owner bypass)
queued ─► running ─┬─► succeeded                 exit 0 "deployed", no warning step
                   ├─► succeeded_with_warning    exit 0 "deployed", a step with status "warning"
                   ├─► unchanged                 exit 0 "unchanged"
                   ├─► failed_nothing_changed    exit 2, 3, 4, 10, 11, 12, 126; 130 before the switch
                   ├─► blocked_by_migration_gate exit 13
                   ├─► failed_after_migrate      exit 14
                   ├─► rolled_back               exit 20
                   ├─► needs_human               exit 21
                   └─► unknown                   no result line, SSH 255, worker died, other
succeeded | succeeded_with_warning | unchanged ─► verifying (expected = target)   ─► verified | degraded
rolled_back                                    ─► verifying (expected = previous) ─► verified_rolled_back | degraded
unknown | needs_human ─► reconciling ─► one of the run results above, or needs_human   (WORKFLOWS.md §2.4)

reconcile (kind = reconcile, approval_rule = not_required; WORKFLOWS.md §2.4):
draft ─► checking ─► dry_running ─┬─► `recover` or `unchanged` reported ─► queued ─► running ─► (run results above)
                                  └─► neither ─► closed: no re-run (a new attempt is a new update deployment)
no approval; its result is copied to the deployment it reconciles, which leaves `reconciling`
```

`awaiting_confirmation` / `awaiting_approval` expire 30 min after the dry-run. `approval_rule` is set when the deployment
leaves `awaiting_confirmation`: `not_required` for uat, internal and reconcile deploys and for first deploys of a client that is not
live; for every live deploy (a replacement server of a live client included) per SECURITY_AND_PERMISSIONS.md §6.1 rule 11
(`second_person`, `single_holder`, `single_mode` or `owner_bypass`).

### 2.4 Server

```
draft ─► awaiting_access ─► bootstrapping ─┬─► bootstrap_failed ──(retry before the key deadline)──► bootstrapping
                                             └─► verifying ─► awaiting_first_deploy ─► ready
awaiting_access | bootstrapping | bootstrap_failed ──(bootstrap key deadline)──► bootstrap_closed ─► awaiting_access | decommissioned
ready ⇄ maintenance        ready ─► decommissioning ─► decommissioned
```

- **Bootstrap key deadline.** The clock starts when the bootstrap key is **issued** (`bootstrap_key_deadline = issued + 24 h`)
  and runs in every state that holds it: `awaiting_access`, `bootstrapping` (including the wait at the owner's gate, WORKFLOWS.md
  §4 step 8) and `bootstrap_failed`. A warning alert fires at issue + 12 h, a critical one at + 20 h. Close order (WORKFLOWS.md §4):
  from + 20 h the control plane runs `bootstrap.sh close` as root **with the bootstrap key while it still works**, checks that the
  key is refused, and **then** destroys the private key and moves the server to `bootstrap_closed`. If `close` fails, the key is
  kept, the alert stays critical and `close` is retried every 15 min until + 24 h. At + 24 h the private key is destroyed whatever
  happened (the installed public key is then useless), the server moves to `bootstrap_closed`, and if `close` never succeeded the
  alert asks the owner to remove the line by hand. A new attempt issues a new key with a new 24 h deadline.
- `awaiting_first_deploy`: bootstrap verified, no version yet. It takes the first deploy under its own pre-checks
  (WORKFLOWS.md §2.2). A first deploy that reaches `verified` moves the server to `ready`.
- `health_state` (`unknown`/`up`/`degraded`/`down`) is separate from `state`. Deploys need `health_state ≠ down`,
  except a first deploy (nothing runs yet).
