# Security and permissions

The control plane can start a deploy on every teacher server, so its compromise is the worst event for the business.
Design rule: **a single bug or a single stolen credential must not reach every server.** Decisions:
[DECISIONS.md](DECISIONS.md).

## 1. Threat model

Assets, most valuable first: the per-server SSH keys, the registry mirror (push) account, staff sessions with deploy
rights, HEALTH_TOKENs and heartbeat keys, client personal data, the audit log.

| # | Threat | Impact | Mitigation |
| --- | --- | --- | --- |
| T1 | Internet attacker on the panel | deploy, data theft | mandatory TOTP; argon2id; per-IP and per-account limits + lockout; server-side sessions; `cp.<domain>` can later go behind a VPN/allowlist |
| T2 | Phished password | as T1 | a password alone is useless (TOTP); step-up for dangerous actions |
| T3 | Phished TOTP (real-time proxy) | session theft | session key rotated at login and step-up; `SameSite=Strict`; TOTP replay blocked; session bound to IP prefix + user agent (§5.4); new-session email; passkeys later |
| T4 | Malicious or careless insider | wrong deploy, data leak | least privilege; no grant escalation; separation of duties (§6.1); 24 h delay on dangerous grants. Live deploy: a second approver **when at least two people hold deploy permission for that client** (decision 15, configurable per client). Otherwise one person deploys alone and the audit marks it `single_holder`. An Owner may approve their own request only as a bypass, with a written reason and a Telegram alert. Every action is audited and shipped off the host |
| T5 | Code execution in `web` | read/write the DB; act as any user | `web` holds no SSH key, no SSH_KEK, no registry credential, no signing key. **But** with DB write it can forge a deploy request and approval, which the ssh-worker will run (ARCHITECTURE.md §3, "plain statement"): it can deploy any mirrored release to any server. It cannot steal keys |
| T6 | Full compromise of the control-plane host | as T5, plus key theft (SSH_KEK in ssh-worker), plus pushing a malicious image with the mirror account | per-server keys + `from=` pin (§4.2): stolen keys only work from the control plane's IP; edtech-ops can only run `deploy vX.Y.Z` (no shell); downgrade guard (P5) and image signatures (Later) are platform proposals; fleet key revocation in [BREAK_GLASS.md](BREAK_GLASS.md) §4 |
| — | **Summary** | a compromised control plane = T5/T6 **minus key theft** unless the ssh-worker is also taken | the protections that hold even then: the server only runs deploy.sh; deploy.sh checks image labels, the migration gate, health and rollback; the shipped audit log; break-glass |
| T7 | Compromised client server attacks the control plane | lateral movement | the only credentials on a server are: during a deploy, the pull password for its own three repositories (revoked at the end, §4.3); and the backup heartbeat key, which can only post heartbeats for that server. No path from a server to the panel |
| T8 | Forged webhook / malicious release | untrusted code | HMAC before parsing; `release.json` re-fetched from the API; stable releases only; digests; staging first (decision 3); a human picks the version |
| T9 | Compromised GitHub / CI | a "valid" malicious release | platform branch protection; staging, then UAT, then live with approval |
| T10 | Secrets in logs, errors, backups | key exposure | write-only secret fields; a log redaction filter; backups hold ciphertext only; KEKs stored separately |
| T11 | Lost control plane | no deploys or monitoring | servers keep running; [BREAK_GLASS.md](BREAK_GLASS.md); restore (OPEN_QUESTIONS.md Q2) |

## 2. Web security baseline (decision 9)

- Cookies `__Host-cp_session` (staff), later `__Host-portal_session` (client users): `httpOnly`, `Secure`,
  `SameSite=Strict`. CSRF cookie + `X-CSRFToken`. No token in `localStorage`.
- No CORS: the SPA and `/api/` share one origin.
- CSP `default-src 'self'`, HSTS (two steps as platform:SERVER_CONTRACT.md §5.3), `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`.
- Rate limits: login 5/min per IP, 10/hour per account; TOTP and recovery code 5/min per session; webhooks 60/min.
- Secret comparison with `hmac.compare_digest` only (a grep test fails on `==` near token/secret/signature/password).
- Every queryset from `Model.objects.for_user(user)`; every serializer has explicit `fields` (lint tests).
- Redirects: only relative paths starting with `/` and not `//`.
- Unauthenticated endpoints, the complete list: login, TOTP verify, `/hooks/github/` (HMAC), `/hooks/backup/` (per-server
  HMAC), the control plane's own health (`{"status":"ok"}`). The registry has its own auth (§4.3).

## 3. Secret storage

v0: AES-256-GCM via `cryptography` with **one KEK per purpose**, each read from env: `DATA_KEK` (TOTP seeds,
HEALTH_TOKENs, heartbeat keys) in `web`/`worker`, and `SSH_KEK` (SSH private keys) in `ssh-worker` only. Each value
stores `key_version`, `nonce`, `ciphertext`, `fingerprint`; AAD = `table|row id|field|key_version`, so ciphertext
cannot be moved between rows. KEKs are generated at install and kept offline in two places, never in git or in the
backup. The API exposes only `fingerprint` and dates. There is no endpoint that returns plaintext. Destroying =
overwrite the ciphertext and set `destroyed_at`. Per-row DEKs and a re-wrap rotation job are in the Later list.
`key_version` is stored now, so they can be added without a migration of meaning.

## 4. Server access

### 4.1 SSH keys (one key per server)

- Ed25519, generated **in the ssh-worker**, encrypted at once; the public key and its fingerprint are shown.
- A separate one-time **bootstrap key** per server, for root during bootstrap only (WORKFLOWS.md §4). It is destroyed at
  the end, or at the 24 h `bootstrap_failed` deadline.
- Host key pinned at first contact (confirmed by the owner); a mismatch fails closed with a critical alert.
- Rotation: yearly, on the departure of anyone with dangerous rights, or on suspicion. Needs root
  (edtech-ops cannot change its own key): [BREAK_GLASS.md](BREAK_GLASS.md) §5. The old key is destroyed after the new one passes a dry-run.

### 4.2 The pinned IP (`from=`)

`authorized_keys`: `restrict,command="…/edtech-ops-dispatch",from="<cp egress IP>" ssh-ed25519 …` (written by
`edtech-ops-setup.sh --from`).

- **Protects against:** a copied private key used from any other address (a leaked backup, a stolen laptop).
- **Does not protect against:** an attacker on the control-plane host, or anyone who takes over that IP at the
  provider. It does not filter port 22: SSH stays open to the world under `ufw limit`. It does not change the `deploy`
  user's password login.
- The control plane IP is **not** in fail2ban `ignoreip`. One connection per deploy never trips `ufw limit` or fail2ban,
  and a compromised control plane must be banned like anyone else if it tries the `deploy` password.

### 4.3 Registry accounts (Zot, recommended; decided in phase 2: OPEN_QUESTIONS.md Q1)

Images live under the namespace `edtech/` (`REGISTRY_HOST=registry.<cp-domain>/edtech`, platform:SERVER_CONTRACT.md §5.2).

| Account | Zot `accessControl` | Where its password lives |
| --- | --- | --- |
| `<slug>` (one per client) | `read` on `edtech/edtech-backend`, `edtech/edtech-frontend-<slug>`, `edtech/edtech-dashboard-<slug>`; nothing else | not stored between deploys (below) |
| `mirror` | `read`, `create`, `update` on `edtech/**`; no `delete` | `worker` env only |
| anyone else | `defaultPolicy: []`, `anonymousPolicy: []` | — |

Pull password lifecycle (per deploy):

1. At the start of `deploy.run`, the ssh-worker generates a random password, writes its bcrypt hash for `<slug>` into Zot's
   htpasswd file (Zot watches the file and reloads it, per its docs), and checks a login to `/v2/` with it.
2. It sends the password on stdin. deploy.sh logs in once and may pull all three images over a long backup step and
   several repositories. The password stays valid for the **whole deploy**, up to the 25 min job limit, and allows any
   number of pulls.
3. At the end of the run, whatever the result (`unknown` included), the ssh-worker replaces the hash with the hash of a
   discarded random value. Between deploys the account has **no usable password**.
4. Offboarding: the account and its `accessControl` entry are removed.

Fallback if the reload proves unreliable in phase 2 (timing is **unverified**): a static password per account, rotated
every 90 days, encrypted with `SSH_KEK`, sent at deploy time, revoked on offboarding. Adding or removing a client
changes `accessControl`. Whether that needs a Zot restart is not in Zot's docs: **unverified**.

## 5. Sessions and 2FA

### 5.1 Login and step-up

Email + password → a `mfa_pending` session (TOTP endpoints only, 5 min) → TOTP → full session. The session key
rotates at each step. TOTP is mandatory for every staff user (RFC 6238, 6 digits, 30 s, ±1 step, replay blocked by
`last_totp_step`); enrolment comes before any other endpoint. Idle timeout 30 min, absolute 12 h, every request checks `revoked_at`.
Dangerous permissions need a TOTP within the last 5 min (step-up) and a typed confirmation. All of a user's sessions are
revoked on password change, TOTP reset, deactivation, or removal of a dangerous permission.

### 5.2 Recovery codes

- 10 codes at TOTP enrolment, each 10 characters from a 32-symbol alphabet (50 bits), shown once, downloadable once.
  Stored as HMAC-SHA256 with a server pepper (`DATA_KEK`-derived). Single use.
- A recovery code replaces TOTP for one login only. That session must enrol a new TOTP before anything else. Then all other
  sessions are revoked, the unused codes are replaced, **dangerous permissions are suspended for 24 h**, and the user
  (email) and all Owners (in-app + email) are notified.
- Regenerating codes needs a step-up and invalidates the old set.

### 5.3 Account recovery

| Case | Procedure |
| --- | --- |
| lost password, has TOTP | email reset link (single use, 30 min) **and** a TOTP code |
| lost TOTP, has a recovery code | §5.2 |
| lost TOTP **and** codes | an Owner verifies the person out of band (call with video, or in person), then resets the TOTP with step-up and a written reason. The user gets a single-use enrolment link (30 min). **Dangerous permissions return only after a wait of 48 h** (configurable 24–72 h), and the user can see the countdown. The user and all other Owners are notified at the reset and again when the permissions return; any Owner can cancel during the wait. An Owner's own TOTP can only be reset by another Owner |
| the **last Owner** lost both factors | host-side procedure below |

**Last-Owner recovery (host side).** Only when no other active Owner with TOTP exists; the command refuses otherwise.

1. From a machine that has the `deploy` key of the control-plane VPS: `ssh deploy@cp`, `tmux new -s recover`,
   `sudo -i` (deploy's password, typed by the owner).
2. `cd /opt/cp && docker compose exec web python manage.py recover_owner --email <owner email> [--reset-password]`.
3. The command: checks the user holds the Owner role; revokes all their sessions; clears TOTP and recovery codes; prints a
   single-use enrolment link (and with `--reset-password` a password link), valid 30 min, to the terminal only; suspends dangerous
   permissions for 48 h; writes `AuditEvent(actor_type=host, action=owner.recovered_on_host)`; sends Telegram + email.
4. The owner opens the link, sets the password if needed, enrols TOTP, stores the new recovery codes.
5. Record it in the control plane's ops log; `exit`, `tmux kill-session -t recover`.

### 5.4 Session binding (cheap)

At login the session stores `ua_hash` (sha256 of the User-Agent) and `ip_prefix` (IPv4 /24, IPv6 /48). On each request: a
different `ua_hash` → revoke the session. A different `ip_prefix` → reads continue, the next write asks for a TOTP step-up,
and the new prefix is stored. This is not device-bound cryptography; passkeys are in the Later list.

### 5.5 Client users (Teacher Panel, later)

The same mechanisms with a separate table, cookie and URL prefix; every query is scoped to `request.user.client_id`.

## 6. Permissions

### 6.1 Rules

Decision 8:

1. The catalog is code (`rbac/catalog.py`). Roles are data, edited at any time by `roles.manage`.
2. Scopes: `all` or `own`. `own` = clients where the user is `account_manager` or an assignee. For objects without a client: created by the user.
3. **No escalation**: you can put a permission into a role, or give a role to a user, only if you hold that permission at
   the same or wider scope.
4. Nobody edits roles they hold, or changes their own role assignments.
5. The Owner role holds everything; it cannot be deleted, renamed or edited; the last active Owner cannot be removed or deactivated.
6. Granting or removing a dangerous permission needs step-up, notifies all Owners, and a grant **takes effect after 24 h**
   (`UserRole.effective_at`). An Owner can make it immediate with a written reason (audited, Telegram).
7. Every change of a role, its permissions or a user's roles writes an `AuditEvent` with before/after.
8. No field-level permissions.

Added after review:

9. **Acting on users**: you may reset TOTP, change the roles of, deactivate, or revoke the sessions of a user only if that user's
   effective permissions (with scopes) are a **subset of yours**. Only Owners act on Owners.
10. **Assignment is a grant**: making a user `account_manager` or an assignee of a client extends their `own`-scoped permissions
    to that client. It passes rule 3: the actor needs `clients.edit` on the client and must hold, at a scope that covers that
    client, every `own`-scoped permission the user holds.
11. **Live approval** (decision 15):
    - **Required when**: `Client.live_approval = auto` and at least two active users, TOTP-enrolled and not suspended,
      hold an effective `deploy.live` covering this client; or `always_two`. With `single`, it is never required.
    - **Who may approve**: someone other than the requester, with `deploy.approve`, who did not invite or create the
      requester, was not invited or created by the requester, and did not receive `deploy.approve` from a grant made by
      the requester.
    - **No eligible approver**: under `auto` with fewer than two holders, the requester deploys alone (`single_holder`).
      Under `always_two`, it is blocked.
    - **Owner bypass**: an Owner may approve their own request only as a bypass. It needs a written reason, sends a
      Telegram alert and is recorded as `owner_bypass`.

### 6.2 Catalog v0

| Permission | Scopes | Dangerous |
| --- | --- | --- |
| `clients.view` / `clients.edit` / `clients.move_pipeline` | all, own | |
| `clients.create` / `clients.archive` | all | |
| `clients.go_live` (uat → live) | all, own | **yes** |
| `contacts.view` / `contacts.edit`, `notes.view` / `notes.create`, `todos.manage` | all, own | |
| `contracts.view` / `contracts.manage`, `subscriptions.view` / `subscriptions.manage`, `payments.view` / `payments.record` | all, own | |
| `support_policy.manage` (after_end, pin, `live_approval`) | all | **yes** (it gates deploys) |
| `pipeline.configure` (stage names, order, SLA) | all | |
| `servers.view` | all, own | |
| `servers.manage` (metadata, maintenance, downloading the server-file bundle) | all | |
| `servers.bootstrap` | all | **yes** |
| `servers.secrets` (rotate/destroy keys, HEALTH_TOKEN, heartbeat key) | all | **yes** |
| `servers.decommission` | all | **yes** |
| `releases.view` / `releases.sync` | all | |
| `releases.withdraw` | all | **yes** |
| `deploy.uat` / `deploy.live` | all, own | **yes** |
| `deploy.approve` | all | **yes** |
| `alerts.view` / `alerts.ack` | all, own | |
| `audit.view`, `users.view` | all | |
| `users.manage` (invite, deactivate, reset TOTP, assign roles) | all | **yes** |
| `roles.manage`, `sessions.revoke_any`, `settings.manage` | all | **yes** |
| `portal_users.manage` | all, own | **yes** |

### 6.3 Default roles at first install (4)

| Role | Holds |
| --- | --- |
| **Owner** (system) | everything |
| **Admin** | users, roles, sessions, settings; all `clients.*`, contacts, notes, todos, contracts, subscriptions, payments, `support_policy.manage`, `pipeline.configure`; `servers.view`, `releases.view`, `alerts.*`, `audit.view`. **No `deploy.*`, no `servers.bootstrap/secrets/decommission`** |
| **Operator** | `clients.view`, `notes.*`; `servers.view/manage/bootstrap`; `releases.*`; `deploy.uat`, `deploy.live`, `deploy.approve`; `alerts.*` |
| **Viewer** | every `.view` except `audit.view` and `users.view` |

`servers.secrets` and `servers.decommission` are Owner-only at install. Account manager, Sales and Finance roles are in
the Later list; an Admin can create them at any time.

### 6.4 Review finding: Admin + users.manage + deploy.live + deploy.approve

In the first draft, Admin held `users.manage`, `deploy.live` and `deploy.approve`, so an Admin could self-approve. The
Admin could invite a second account, give it a role with `deploy.approve` (allowed by rule 3, because the Admin holds
it), and approve their own live deploy with it. Fixed by four independent rules: Admin no longer has any `deploy.*`
permission; rule 11 forbids an approver invited by, created by, or given `deploy.approve` by the requester; rule 6 delays
the new grant 24 h with an Owner notification; and the puppet account would count toward the decision-15 holder count
only after its delay.

## 7. Audit log

- **Recorded**: every API write; every denied request on a protected endpoint; logins, logouts, TOTP and recovery
  code use; every job start and end; state transitions; webhooks (accepted or rejected); secret create, rotate and destroy
  (fingerprint only); role and permission changes; every `remote.bootstrap` call; host-side commands (`actor_type=host`).
- **Fields**: `AuditEvent` in DATA_MODEL.md; `changes` = before/after, secrets as `"<redacted:fingerprint>"`.
- **Chain**: `hash = sha256(prev_hash || canonical_json(row))`. `audit.record()` takes `pg_advisory_xact_lock(<audit key>)`, reads
  the last hash and inserts inside the caller's transaction, so concurrent inserts are serialised into one linear chain.
  The app's DB role has `INSERT, SELECT` only on the table; migrations use another role.
- **Off host**: every 5 min `audit.ship` writes the new events as one JSONL object (`first_seq`, `last_seq`, `last_hash`) to
  object storage with **Object Lock in compliance mode** (retention 3 years), using a credential that can only put objects.
  Once an object is written, nobody with that credential, including the app, can overwrite or delete it. Which providers
  offer this is **unverified** (OPEN_QUESTIONS.md Q6). The nightly job compares the DB chain with the shipped objects.
  A missing batch, or a shipping failure for over 30 min, raises a critical alert.
- **What is tamper-evident if the host is compromised**:

| | Tamper-evident? |
| --- | --- |
| events already shipped (older than ≈ 5 min) | **yes**: altering or deleting them in the DB no longer matches the locked copy |
| events not yet shipped | **no**: they can be changed or dropped before shipping |
| events after the compromise | **no**: the attacker can write valid-looking new events |
| the attacker stopping the shipper or the alerts | detectable only from outside: the owner's monthly off-host verification (a script run on the owner's machine against the bucket) sees the gap; alerts sent from the compromised host cannot be trusted |

- **Retention**: 3 years, a placeholder to confirm (OPEN_QUESTIONS.md Q9).
