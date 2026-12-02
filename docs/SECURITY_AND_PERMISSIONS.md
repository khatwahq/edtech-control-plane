# Security and permissions

The control plane can start a deploy on every teacher server. Its compromise is the worst event for the business.
Rule of the design: **a single bug or a single stolen credential must not reach every server.**

## 1. Threat model

Assets, from most to least valuable: per-server SSH keys (deploy on that server), the registry and its
signing key (what a server runs), staff sessions with deploy rights, HEALTH_TOKENs, client personal data (contacts,
payments), the audit log.

| # | Threat | Impact | Mitigation |
| --- | --- | --- | --- |
| T1 | Internet attacker on the panel (credential stuffing, auth bypass) | deploy, data theft | mandatory TOTP; argon2id; per-IP and per-account rate limits + lockout; server-side sessions; `cp.<domain>` can later go behind a VPN/allowlist without other changes (ARCHITECTURE.md §1) |
| T2 | Phished staff password | as T1 | TOTP required (a password alone is useless); step-up TOTP for dangerous actions; a second person for live deploys |
| T3 | Phished TOTP (real-time proxy) | session theft | sessions bound to a new key at login and after step-up; `SameSite=Strict`; dangerous actions re-ask TOTP with a fresh code (no replay: `last_totp_step`); new-session notification by email; WebAuthn later (OPEN_QUESTIONS.md Q12) |
| T4 | Malicious or careless insider | wrong deploy, data leak | least-privilege roles; nobody grants what they lack; live deploy needs a second person; every action audited and hash-chained |
| T5 | Code execution in `web` (dependency bug, deserialisation) | read DB, use the app's powers | SSH keys encrypted with `SSH_KEK`, present only in `ssh-worker`; `web` can only *enqueue* deploys, which still pass the deploy service checks; secrets never in API output; dependencies pinned with hashes |
| T6 | Full compromise of the control-plane host | can deploy any **existing, mirrored** release to every server; cannot get a shell: edtech-ops runs only `deploy vX.Y.Z` (platform:EDTECH_OPS.md). Could deploy an **older** release (deploy.sh does not refuse downgrades: platform change P5) or a malicious image if it can also write the registry | per-server keys + `from=` IP pin; registry writes only by the mirror job, mirrored by digest from GHCR; image signature check in deploy.sh (OPEN_QUESTIONS.md Q9); fleet key revocation runbook (WORKFLOWS.md §13); offline backups of KEKs and audit anchors |
| T7 | Compromised client server attacks the control plane | lateral movement | servers have no credentials to the control plane except a per-deploy pull token (expires in 15 min, pull-only, its own 3 repositories) and, if chosen, a per-server backup heartbeat token (can only post heartbeats for itself); no inbound path from servers to the panel |
| T8 | Forged GitHub webhook / malicious release | deploy of untrusted code | HMAC verified before parsing; release.json re-fetched from the GitHub API (the webhook body is only a trigger); only stable releases with release.json; images by digest; a human picks the version |
| T9 | Compromised GitHub account / CI | malicious but "valid" release | branch protection and required reviews on the platform repo (platform side); staged rollout: UAT first, then live with a second person; deploy-many has stop-on-failure |
| T10 | Secret leakage in logs, errors, backups | key exposure | secret fields are write-only in serializers; a log filter redacts known secret patterns; deploy.sh output is already sanitised server-side; the backup holds ciphertext only, the KEKs are stored apart |
| T11 | Lost control plane (disk, provider) | no deploys | servers keep running; manual fallback (platform runbook); restore (OPEN_QUESTIONS.md Q5) |

## 2. Web security baseline (decision 9)

- Cookies: `__Host-cp_session` (staff), `__Host-portal_session` (client users later), `httpOnly`, `Secure`,
  `SameSite=Strict`, `Path=/`. CSRF cookie + `X-CSRFToken` header on unsafe methods. No token in `localStorage`.
- No CORS: the SPA is served from the same origin as `/api/`. `CORS_ALLOWED_ORIGINS` empty.
- Headers: CSP `default-src 'self'` (no inline scripts), HSTS (two-step rollout as platform:SERVER_CONTRACT.md §5.3),
  `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`.
- Rate limits (DRF throttles in Redis + nginx `limit_req`): login 5/min per IP and 10/hour per account; TOTP
  5/min per session; webhooks 60/min; `/token` 30/min per client account.
- Secret comparison: `hmac.compare_digest` only (a test greps for `==` on any name containing token, secret,
  signature or password).
- Every queryset comes from `Model.objects.for_user(user)` (`ScopedQuerySet`); a plain `.all()` in a view
  fails a lint test. Every serializer lists explicit `fields`; a test fails on `__all__` or `exclude`.
- Redirects: only relative paths that start with `/` and not `//`; validated by one helper.
- No unauthenticated endpoint except: login, TOTP verify, `/hooks/github/` (HMAC), `/hooks/backup/` (per-server
  HMAC, if chosen), `/token` (registry basic auth), health of the control plane itself (`{"status":"ok"}` only).

## 3. Secret storage

| Secret | Where | Who can decrypt |
| --- | --- | --- |
| `DATA_KEK` (TOTP seeds, HEALTH_TOKENs, other app secrets) | env of `web`, `worker` | app |
| `SSH_KEK` (per-server SSH private keys) | env of `ssh-worker` only | ssh-worker |
| `REGISTRY_SIGNING_KEY` (Ed25519, signs registry JWTs) | env of `web` (token endpoint) | app |
| GitHub App private key, webhook secret, Telegram bot token, SMTP password, DB password | env files, root 0600 | app |

- Envelope encryption: each `Secret` row has its own random 256-bit DEK; data is encrypted with AES-256-GCM;
  the DEK is wrapped by the KEK; AAD = `kind|row id|key_version`, so a ciphertext cannot be moved to another
  row. Library: `cryptography` (`AESGCM`).
- KEK rotation: a new `key_version`, rewrap all DEKs in a job, then remove the old KEK. Destroying a secret =
  delete the wrapped DEK (crypto-shred) and set `destroyed_at`.
- KEKs are generated once at install, copied to two offline places (owner's password manager + paper in a
  safe), never in git, never in the backup.
- Serializers expose only `fingerprint` and `created_at` for secrets. Writing is a separate endpoint; reading
  plaintext through the API is impossible (there is no such endpoint).

## 4. SSH key handling (one key per server)

- Ed25519, generated **in the ssh-worker** when the server record moves to `awaiting_access`. The private key is
  encrypted at once; the public key and its fingerprint are shown.
- `authorized_keys` line (written by `edtech-ops-setup.sh`, platform side):
  `restrict,command="…/edtech-ops-dispatch",from="<cp egress IP>" ssh-ed25519 … cp-<slug>-<yyyymmdd>`.
- A separate one-time **bootstrap key** per server for root during bootstrap (WORKFLOWS.md §4). Destroyed in the
  control plane and removed from the server at the end of bootstrap.
- Host key pinned at first contact (fingerprint confirmed by the owner from the provider console or the first
  root session output); mismatch = fail closed + critical alert.
- Rotation: yearly, on staff departure with dangerous rights, or on suspicion. Needs root on the server
  (edtech-ops cannot change its own key), so it is a human tmux step: re-run `edtech-ops-setup.sh --pubkey <new>`
  with the new public key from the control plane; then the control plane tests the new key with a dry-run and destroys
  the old one.
- No key is ever shown, exported or downloadable in plaintext.

## 5. Sessions and 2FA

- Login: email + password → `mfa_pending` session (can only call TOTP endpoints, 5 min) → TOTP → full session.
  The session key rotates at both steps.
- TOTP mandatory for every staff user (RFC 6238, SHA-1, 6 digits, 30 s, ±1 step). Enrolment on the first login,
  before any other endpoint works. Replay blocked by storing the last used step. 10 one-time recovery codes,
  stored hashed.
- Session lifetime: idle 30 min, absolute 12 h. Record in `UserSession`; the Django session points to it; each
  request checks `revoked_at`. Users see and revoke their own sessions; `sessions.revoke_any` for admins.
- Automatic revocation of all a user's sessions on: password change, TOTP reset, deactivation, removal of a
  dangerous permission.
- Step-up: dangerous permissions (§6) require a TOTP within the last 5 minutes (`step_up_at`), and the action
  is confirmed with a typed target name in the UI.
- Password reset by email link (single use, 30 min) **also** requires TOTP; losing both password and TOTP =
  an Owner resets the TOTP after an out-of-band check (audited, critical notification to all Owners).
- Client users (Teacher Panel, later): the same mechanisms, a separate table, cookie and URL prefix; every
  query is scoped to `request.user.client_id`; staff permissions never apply.

## 6. Permissions

### 6.1 Rules (decision 8)

1. The catalog is code (`rbac/catalog.py`). Roles are data. An admin with `roles.manage` creates and edits roles at
   any time.
2. Each permission allows the scopes `all` and/or `own`. `own` = the client's `account_manager` or an
   assignee, or for objects without a client: created by the user.
3. **No escalation**: a user can give a role (or put in a role) a permission only if they hold that permission at
   the same or wider scope themselves. Checked on create/edit role and on assigning a role to a user.
4. Nobody edits the roles they hold themselves, and nobody changes their own role assignments.
5. The Owner role holds every permission, cannot be deleted, renamed or edited, and at least one active user
   must keep it (the last Owner cannot be removed or deactivated).
6. Granting or removing a dangerous permission needs step-up and notifies all Owners.
7. Every change of a role, its permissions or a user's roles writes an `AuditEvent` with before/after.
8. No field-level permissions: a permission covers whole objects; sensitive fields are separate objects
   (for example payments are not fields of the client).

### 6.2 Catalog v0

| Permission | Scopes | Dangerous |
| --- | --- | --- |
| `clients.view` | all, own | |
| `clients.create` | all | |
| `clients.edit` | all, own | |
| `clients.archive` | all | |
| `clients.move_pipeline` | all, own | |
| `clients.go_live` (uat → live) | all, own | **yes** |
| `contacts.view` / `contacts.edit` | all, own | |
| `notes.view` / `notes.create` | all, own | |
| `todos.manage` | all, own | |
| `contracts.view` / `contracts.manage` | all, own | |
| `support_policy.manage` (after_end, pinned version) | all | **yes** (it gates deploys) |
| `subscriptions.view` / `subscriptions.manage` | all, own | |
| `payments.view` / `payments.record` | all, own | |
| `pipeline.configure` (stages, transitions) | all | |
| `servers.view` | all, own | |
| `servers.manage` (metadata, maintenance mode) | all | |
| `servers.bootstrap` | all | **yes** |
| `servers.secrets` (rotate/destroy SSH keys, HEALTH_TOKEN) | all | **yes** |
| `servers.decommission` | all | **yes** |
| `releases.view` / `releases.sync` | all | |
| `releases.withdraw` | all | **yes** |
| `deploy.uat` | all, own | **yes** |
| `deploy.live` | all, own | **yes** |
| `deploy.approve` | all | **yes** |
| `deploy.many` | all | **yes** |
| `alerts.view` / `alerts.ack` | all, own | |
| `reports.view` (KPI) | all | |
| `audit.view` | all | |
| `users.view` | all | |
| `users.manage` (invite, deactivate, reset TOTP, assign roles) | all | **yes** |
| `roles.manage` | all | **yes** |
| `sessions.revoke_any` | all | **yes** |
| `settings.manage` (notification channels, integrations) | all | **yes** |
| `portal_users.manage` (Teacher Panel accounts) | all, own | **yes** |

### 6.3 Default roles at first install

Recommendation (to confirm: OPEN_QUESTIONS.md Q4). All are normal, editable roles except Owner.

| Role | Holds |
| --- | --- |
| **Owner** (system) | everything |
| **Admin** | everything except `servers.secrets`, `servers.decommission`, `deploy.many`; cannot touch the Owner role |
| **Operator** | `clients.view` all, `servers.*` except `decommission`, `releases.*`, `deploy.uat` all, `deploy.live` all, `deploy.approve`, `alerts.*`, `notes.*` |
| **Account manager** | `clients.*` own (not `go_live`), `contacts.*` own, `notes.*` own, `todos.manage` own, `contracts.view` own, `subscriptions.view` own, `payments.view` own, `servers.view` own, `releases.view`, `alerts.view` own |
| **Sales** | `clients.view/create/edit/move_pipeline` own, `contacts.*` own, `notes.*` own, `todos.manage` own |
| **Finance** | `clients.view` all, `contracts.*` all, `subscriptions.*` all, `payments.*` all, `reports.view` |
| **Viewer** | every `.view` with scope `all`, except `audit.view` and `users.view` |

## 7. Audit log

- Every API write, every denied request on a protected endpoint, every login/logout/TOTP failure, every job
  start and end, every state transition, every webhook (accepted or rejected), every secret create/rotate/destroy
  (fingerprint only), every role and permission change.
- Fields: see `AuditEvent` in DATA_MODEL.md. `changes` = before/after of changed fields; secret fields replaced by
  `"<redacted:fingerprint>"`.
- Tamper evidence: `hash = sha256(prev_hash || canonical_json(row))`. The app's DB role has `INSERT, SELECT` only
  on the table (no `UPDATE`, `DELETE`, `TRUNCATE`); migrations run with a separate role. Daily, the chain head is
  sent by email to the Owners and stored in the off-site backup; a nightly job re-verifies the chain and raises a
  critical alert on a break.
- Retention: 3 years (to confirm with a lawyer: **unverified**), then exported and pruned by a separate,
  audited procedure.
