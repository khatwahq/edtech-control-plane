# Phase 3 design: server access, signed features, suspension, one-click deploy, alerts

Status: **proposal**. Nothing here is decided. Every choice marked **Decision** is Moataz's; the recommendation next to
it is the architect's. When a decision is made it goes into [DECISIONS.md](../DECISIONS.md) and this file is updated to
match.

Sources: this repository's [ARCHITECTURE.md](../ARCHITECTURE.md), [WORKFLOWS.md](../WORKFLOWS.md),
[SECURITY_AND_PERMISSIONS.md](../SECURITY_AND_PERMISSIONS.md), [DATA_MODEL.md](../DATA_MODEL.md),
[PHASES.md](../PHASES.md) and [DECISIONS.md](../DECISIONS.md); the platform repository's `docs/DEPLOY_SCRIPT.md`,
`docs/EDTECH_OPS.md`, `docs/SERVER_CONTRACT.md`, `docs/FEATURE_ENTITLEMENTS.md` and `docs/FEATURES_SIGNING.md` (read
at platform `main` `f630bdb`). Platform documents are cited as `platform:<file>`.

## 0. Scope, and what the item codes mean here

The task names items by code. **The codes C1, C3, C4, M1, M3, X1, "open decision 27" and the platform's "L10 plan"
are not defined in this repository or the platform repository** (searched 2026-12-05), so this document uses the
task's own descriptions, and each heading says which:

| Code | Taken to mean | Section |
| --- | --- | --- |
| C1 | one-click deploy of a tagged release | §5 |
| C3 | feature flags from the panel: the panel signs the platform's `edtech-features/1` file | §3 |
| C4 | suspend a client: a signed file that turns on `suspended_mode` | §4 |
| M3 | alerts | §6 |
| M1 (base) | the monitoring base the alerts read: health state, backup freshness, deploy results, flags-file state | §6 |
| P10 | this repo's P10 (WORKFLOWS.md §14): deploy.sh verifies a signed `release.json` | §5.3 |
| decision 27 | how the panel reaches client servers: the conflict between decisions 17/20 ("no credential in the panel") and the design's encrypted per-server SSH key, `ServerCredential` (PHASES.md, "Open decisions") | §2 |
| X1 | **not defined anywhere this document could read.** Nothing here designs it; give its definition and it is added | — |
| L10 (platform) | no plan with this name exists in the platform repo; §4.3 lists what the platform code is missing for suspension instead | §4.3 |

**Decision 0.** Confirm the meanings above, and give X1's definition.

Hard rules that bind every option below (DECISIONS.md and the task):

- **No data export** (decision 22): nothing in the panel downloads, copies out or prints a file. A signed features file
  is delivered to a server by the panel's own channel, never handed to a person to carry.
- **No technical access for business roles** (decision 21): every permission below is technical unless it says
  otherwise, and the default business roles do not hold it.
- **Every action is audited** (decision 9, §7 of SECURITY_AND_PERMISSIONS.md): each section lists its audit events.
- **No secrets in the repository** (or in images, logs, the audit log, API answers or URLs).
- **Host commands are Owner-only**: key generation, key rotation and anything that needs the host are `manage.py`
  commands run by an Owner in a root shell, never an API.

## 1. The phase in one page

| Need | What the panel does | What must exist on the platform first |
| --- | --- | --- |
| Reach servers (decision 27) | one of three channels (§2) | (a): nothing new; (c): an agent |
| Signed features (C3) | signs `edtech-features/1` files, delivers them, renews them before they expire (§3) | a delivery path for the file under the chosen channel |
| Suspension (C4) | a signed file with `suspended_mode` (§4) | **the platform does not act on `suspended_mode` yet** (§4.3) |
| One-click deploy (C1) | the deploy flow of WORKFLOWS.md §2 behind one guided screen (§5) | P2, P4, P5; P10 before the first live client |
| Alerts and the monitoring base (M3, M1) | health state, backup freshness, deploy results, features state, one alert model (§6) | P2 (backup heartbeat), or the agent's reports under (c) |

Order of work and the PR list: §7. Decisions for Moataz: §8.

## 2. How the panel reaches client servers (decision 27)

### 2.1 What is fixed whatever the choice

- On the server, only `deploy.sh` changes the platform (platform:DEPLOY_SCRIPT.md). Its contract stays: pre-deploy
  backup verified with `pg_restore --list`, migration gate, health verification, automatic rollback, never a database
  restore, JSON step lines and a result line, the exit-code table.
- deploy.sh runs as root through one sudoers rule pinned to its sha256 (platform:EDTECH_OPS.md). No option adds a
  shell, a generic command or the `docker` group.
- With P10 (SECURITY_AND_PERMISSIONS.md §4.4 option B), deploy.sh accepts only a `release.json` signed by the
  platform's CI, for exactly the requested version, listing its own slug; with P5 it refuses a downgrade. **This is
  what limits a stolen panel under every option**: it can trigger genuine, newer releases, never an arbitrary image.
- Health is polled over HTTPS from outside (platform:SERVER_CONTRACT.md §10), never over SSH.

### 2.2 The three options

**(a) The panel pushes over SSH with a key per server** (today's design: ARCHITECTURE.md §3–4). The `ssh-worker`
holds one Ed25519 key per server, encrypted with `SSH_KEK`; it runs `ssh edtech-ops@<server> deploy vX.Y.Z` with the
registry pull password on stdin; `authorized_keys` pins the key to the panel's address (`from=`) and to the dispatcher.

**(b) A separate deploy host holds the keys.** A second small machine holds the per-server SSH keys and does what the
ssh-worker does in (a). It takes jobs from the panel (it polls the panel for approved deployments, so the panel never
connects to it) and re-validates each one against the panel's database through a read-only API before it runs.

**(c) A pull agent on each server.** A small program on every client server polls the panel over HTTPS (outbound only),
fetches **instructions signed by the panel** (`deploy vX.Y.Z`, `install features file`), verifies them against a public
key pinned on the server at bootstrap, and applies only those two actions, through the same pinned sudoers rule as
edtech-ops (plus one more pinned script for the features file). It posts the step lines and result back, signed with
its own per-server key. **The panel holds no server login**: it stores each agent's public key only.

### 2.3 Comparison

| | (a) push over SSH | (b) deploy host | (c) pull agent |
| --- | --- | --- | --- |
| **Panel stolen (host or DB + KEKs)** | the attacker gets every per-server SSH key. Each key only reaches the dispatcher (`deploy vX.Y.Z [--dry-run]`) and only from the panel's address (`from=`), so: genuine, newer releases to any server, from the panel's IP. No shell. Every key must be rotated as root on every server (BREAK_GLASS.md §5) | no SSH key on the panel. The attacker can still write "approved" deployments into the database; the deploy host runs them unless its re-validation needs something the panel cannot forge (a second factor per approval, §2.4). Stolen deploy host = (a) | no login at all. With the instruction-signing key (if it lives on the panel host): genuine, newer releases to any server, and any features file (same as (a), whose features path also runs from the panel). Without the key (signer elsewhere): nothing reaches a server. No server credential to rotate; the agent's pinned public key is replaced only if the signing key leaked |
| **Panel down** | servers keep running; no deploys, no features changes, no renewals, no monitoring (T11) | the same, and the deploy host idles | the same; agents keep the last valid state and retry with backoff. **Under every option, a features file expires if the panel is down longer than its remaining lifetime** (§3.5) |
| **Installed on each server** | `edtech-ops` user, sshd drop-in, dispatcher, pinned sudoers rule (exists: `edtech-ops-setup.sh`, tested in containers) | the same as (a) | an `edtech-agent` user (no shell, no login, no inbound port), the agent, a systemd timer, the pinned sudoers rules for deploy.sh and the features installer, the panel's public key. **No sshd change, no inbound SSH from the panel** |
| **Shared test server** (a host that also runs other sites) | needs the `edtech-ops` login, an sshd `Match User` drop-in and inbound SSH from the panel on a host other people run; the setup script refuses if `deploy`/`root` sshd settings change, but SERVER_CONTRACT §2 also requires "no other login users", which a shared host cannot meet | the same as (a), plus the deploy host | outbound HTTPS only; no sshd change. Still needs root once to install, and a sudoers drop-in. **Under every option** the platform's own compose stack expects a dedicated host (nginx owns 80/443, `/opt/edtech/<slug>`); a shared test server needs the platform's equivalent of the panel's proxy mode first |
| **Bootstrap** | as WORKFLOWS.md §4: a one-time root key, held by the panel for ≤ 24 h | as (a), from the deploy host | can stay a human step: the owner runs one install script in a root shell (as today for edtech-ops). The panel never holds even a one-time root credential |
| **Learning the result** | reads the JSON lines and exit code over the SSH session; a lost session → `unknown` → reconcile | as (a) | the agent posts each JSON line and the exit code (signed). A lost post is retried; the agent also reports `current_version` and the backup state it reads locally (§6.2) |
| **Monitoring it adds** | none (no SSH polling, §2.1) | none | the agent's check-in is a liveness signal; it can report backup results and disk usage, which SERVER_CONTRACT §10 says the panel cannot see today |
| **Decision 17/20 ("no credential in the panel")** | conflicts (per-server private keys in the panel) | satisfied for the panel; the deploy host holds them | satisfied, except the instruction-signing key (§2.5) |
| **Work: panel** | designed (ARCHITECTURE.md §3–4, WORKFLOWS.md §2), not built: `remote`, ssh-worker, host-key pinning, asyncssh | (a) plus a second service, its API, hardening, backups and break-glass | an agent API (enrol, poll, report), instruction signing, result ingestion; no SSH code at all |
| **Work: platform** | done (deploy.sh, edtech-ops, tests); a features command for the dispatcher (§3.6) | as (a) | new: the agent, its installer, the features installer script, tests in the throwaway-server container |
| **Latency of "one click"** | immediate | one poll interval (seconds) | one poll interval (proposed 30 s; the agent can long-poll) |

### 2.4 Why (b) is weaker than it looks

A deploy host protects the keys, not the decision to deploy. If it trusts the panel's database, a stolen panel still
deploys through it, exactly as in (a) without the keys. It only adds protection if each approval carries something the
panel cannot forge, such as a WebAuthn signature from the approver's device checked by the deploy host. That is a large
piece of work (passkeys are in the Later list) for one more host to run, patch and back up.

### 2.5 Recommendation

**(c), the pull agent**, with its instruction-signing key outside `web` (a `signer` worker, like the ssh-worker in (a),
§3.2). Reasons: it is the only option that keeps decision 17/20 without an exception for login credentials; nothing
connects into a client server; it works on a shared host without touching sshd; and it gives the monitoring base the
two signals the panel cannot get today (backup results, disk). Costs: a new platform component that runs on every
server, and an agent that turns signed instructions into root actions must be small and verify the signature before it
parses anything.

**If speed to the first UAT client matters more**, (a) is the shorter path: the platform side exists and is tested, and
the panel side is designed. It needs an explicit exception to decision 17/20 for the encrypted per-server keys, and a
features command on the dispatcher (§3.6). A later move from (a) to (c) is possible: both run the same deploy.sh.

**Decision 1.** (a), (b) or (c). If (a): the written exception to decisions 17/20 for `ServerCredential`.

### 2.6 What (c) needs, in more detail (only if chosen)

- **Identity.** At install the agent creates its own Ed25519 key pair on the server; the owner enters its public key
  fingerprint in the panel (`servers.set_host_key`-style dangerous permission and step-up), which also pins the server
  to its client. The panel stores the public key only.
- **Requests from the agent** are signed with its key (timestamp ± 5 min, a nonce kept 10 min), over HTTPS to
  `agent.<domain>`, a new site block with only the agent endpoints. An unknown key gets 404.
- **Instructions from the panel** are a small JSON payload signed with Ed25519 the same way as the features file
  (a fixed prefix, e.g. `edtech-instruction/1\n`, plus the exact payload bytes): `{server_id, seq, issued_at,
  expires_at, action, args}`. `action` is `deploy` or `install_features`; `args` is `{version, dry_run}` or the
  features file. The agent refuses another server's id, a `seq` not above the last one it ran (stored on the server),
  an expired instruction (lifetime: minutes), and any other action. Then it runs exactly
  `sudo -n /usr/local/lib/edtech/deploy.sh <version> [--dry-run]` with the signed `release.json` (P10) and the pull
  password on stdin, or the features installer (§3.6).
- **The registry pull password** (SECURITY_AND_PERMISSIONS.md §4.3) is created per deploy, as today, and sent inside
  the response to that agent's own signed poll only (over TLS; never in the signed instruction, never logged), and
  revoked after the result. Encrypting it to the agent as well would need a second, encryption key pair per agent
  (an Ed25519 key signs, it does not encrypt): a detail for PR 3e.
- **The agent never runs anything else**, and has a test corpus like ARCHITECTURE.md §4's: a tampered signature, an
  older `seq`, another server's id, an unknown action, extra fields, huge input, a shell string in `version`.

## 3. Signed features from the panel (C3)

### 3.1 The format: the platform's, exactly

From platform:FEATURE_ENTITLEMENTS.md (the server-side verifier is the authority; the panel must produce exactly this):

- File: UTF-8 JSON, **at most 64 KiB**: `{"format": "edtech-features/1", "payload": "<base64url of the payload
  bytes>", "signature": "<base64url of Ed25519(\"edtech-features/1\\n\" + payload bytes)>"}`.
- Payload: UTF-8 JSON `{"client": "<slug>", "version": <int ≥ 1>, "issued_at": <Unix s>, "expires_at": <Unix s>,
  "enabled": [<catalog keys>]}`. The signature covers the prefix plus the **exact payload bytes** (no
  canonicalisation), and is checked before any payload field is read.
- The server refuses (every feature OFF): another client's slug, expired, `issued_at` more than 300 s in the future,
  a `version` lower than the highest it ever accepted (stored in its database), a bad signature or envelope. It
  ignores unknown keys in `enabled` and extra payload fields. A **same** version with different content is accepted,
  so the panel must never re-sign an existing version.
- The server reads it from `/etc/edtech/features/features.json` (mounted read-only into the containers as a
  directory), notices a change within about 2 s, and needs it **written atomically** (a temporary file in the same
  directory, then `rename`).
- `FEATURES_PUBLIC_KEY` (32 raw bytes, base64url) is in each server's `backend/.env.prod`. One key per server; no key
  id yet (rotation, §3.3).
- The catalog today: `interactive_questions`, `lecture_chapters`, `lecture_studio`, `ai_speaking`, `payment_gateway`
  (released or not, per release) and the control switch `suspended_mode`, which `--all` never enables.

The panel's own tests must include a byte-for-byte fixture: a file signed by the panel verifies with the platform's
verifier (the platform's `core.features` code run in CI against a panel-made file, or a shared test vector committed to
both repositories).

### 3.2 Where the signing key lives

Today the private key is on the owner's computer (platform:FEATURES_SIGNING.md); "Phase 3 of the control plane
replaces this script".

| Option | Panel stolen → | Cost |
| --- | --- | --- |
| **K1. In the panel's vault, used only by a `signer` worker** (its own Celery queue and container, its own KEK `SIGN_KEK`, which `web` and `worker` never get; the same pattern as `SSH_KEK` in the ssh-worker) | with the host: any features file for any client (switch paid features on, suspend or un-suspend). `web` alone (T5) cannot read the key but can forge a "signed by a human" request in the database, which the signer re-validates (§3.4) | one container, one KEK, a re-validation step |
| K2. Offline: the panel prepares the payload, the owner signs on their computer and gives the signature back | nothing | a human step for every change and every renewal; renewals before expiry become a chore that fails closed (features OFF) when missed |
| K3. A cloud KMS / HSM holding the key, the signer calling it | the key cannot be copied, but the signer can still ask for signatures while the attacker holds the host | a provider dependency and network calls from the signer |

**Recommendation: K1.** It matches how the panel already separates `DATA_KEK` and `SSH_KEK`, and renewals can run
unattended. K3 is the upgrade if the panel ever holds many clients. Under option (c) of §2, the same signer also holds
the **instruction-signing key** (a different key: one key per purpose, so a features key can never sign a deploy).

**Decision 2.** K1, K2 or K3. Under K1 or K3 this is a credential held by the panel: decisions 17/20 need a written
exception for signing keys (they are not fleet records, but the rule says "no credential of any kind").

Key handling (K1):

- **Generation is an Owner host command** (`manage.py features_key generate`): it creates the key in the signer, stores
  it encrypted, and prints only the public key and its fingerprint. Never an API, never shown again, never in a log,
  backup in plaintext, the audit log or an API answer. The public key and fingerprint are shown in the UI.
- **Rotation**: the platform accepts one public key per server today. Rotating means: a new key, the new public key in
  every server's `.env.prod` (a redeploy), then re-sign every client's file. Proposed platform change: a key id in the
  envelope and a list of accepted public keys, so old and new overlap.
- **Suspected leak**: BREAK_GLASS.md gains a section: new key, new public key on every server, re-sign everything; the
  old key's files keep verifying until each server has the new key, which is why the key-id change above matters.

### 3.3 Who may sign

| Action | Permission | Dangerous (24 h wait) | Step-up | Notes |
| --- | --- | --- | --- | --- |
| change a client's enabled features | `features.manage` (new, scope all/own) | **yes** | each time | a written reason; all Owners notified for a `live` client |
| suspend / un-suspend (§4) | `clients.suspend` (new) | **yes** | each time | a written reason; all Owners notified; Telegram alert for a `live` client |
| renew an unchanged file before expiry | none (system, beat) | — | — | same `enabled` set, new version; audited as `system` |
| generate / rotate the signing key | Owner, host command | — | — | never an API |

Neither permission is in a business role by default (decision 21). **Decision 3**: whether sales request a feature
change and a technical holder approves it (request/approve, like a deploy), and whether a live client's feature change
needs a second approver as a live deploy does (decision 15).

### 3.4 Version, signing and re-validation

- A `FeatureFile` row per signed file: client, version, issued_at, expires_at, enabled keys, reason, requested_by,
  the file bytes (not secret), sha256, state (`signed` → `delivered` → `confirmed` / `superseded` / `failed`).
- **Version always increases, even after the panel's database is restored from a backup**: `version = max(last
  version for the client + 1, current Unix time)`, taken under a row lock on the client, unique per (client, version).
  A restored panel database cannot reissue a version a server already accepted (the server would refuse it and turn
  every feature OFF). Unix seconds fit the platform's cap of 2^63−1.
- The `signer` re-reads the request from the database and re-checks, as the ssh-worker does for a deployment
  (ARCHITECTURE.md §3): the requester is still active, enrolled and holds the effective permission; the step-up was
  fresh; every key is in the catalog of the release the client's server runs; `suspended_mode` appears only through
  §4's action; the client is not archived. Only then does it sign.
- **The catalog the panel uses** must match the platform release: proposed platform change, the release's catalog
  (keys, released, control) in the signed `release.json` (with P10), so the panel never offers a key the server does
  not know. Until then, a catalog table in the panel updated by a PR.

### 3.5 Lifetime, renewal and what expiry does

- **The platform turns every feature OFF when the file expires, including `suspended_mode`.** So expiry fails closed
  for paid features and **fails open for a suspension**.
- Proposed lifetime: **30 days**, renewed by a beat task when fewer than **10 days** remain (a new version with the same
  `enabled` set), so the panel can be down for up to about 10 days without any client losing a feature. The platform's
  own note asks for "days".
- Alerts (§6): renewal not confirmed with 7 days left → warning; 3 days → critical; expired → critical.
- **Platform mismatch:** `features_status` warns from 30 days before expiry, so a 30-day file would always warn there.
  Proposed platform change: a warning threshold relative to the lifetime, or a setting.
- **Platform database restore** lowers the server's stored version, so an older unexpired file could be accepted again
  (platform note). Short lifetimes bound this; after a platform restore the panel re-issues the current file at once
  (a step in the platform's restore runbook).

**Decision 4.** The lifetime and the renewal window. Also: should a suspension file have a longer lifetime than a
normal one, or should the platform treat an expired file that had `suspended_mode` as still suspended? (The second is
a platform change and makes a lapsed panel lock a client out.)

### 3.6 How the file reaches the server

| Channel | How | Platform change |
| --- | --- | --- |
| (a) SSH | a second dispatcher command, `features install`, with the file on stdin; a new root-owned script pinned in sudoers like deploy.sh, which checks size ≤ 64 KiB and the envelope shape, writes a temporary file in `/etc/edtech/features/` (root:root 0644) and renames it | the dispatcher's regex, a second sudoers rule, the script, tests (EDTECH_OPS.md) |
| (b) deploy host | as (a), from the deploy host | as (a) |
| (c) agent | an `install_features` instruction carrying the file; the agent verifies the features signature itself (the pinned `FEATURES_PUBLIC_KEY`, its own slug, a version above the installed one) before calling the same pinned installer script | the installer script and its sudoers rule, in the agent's installer |

**Confirmation without a shell, under every option:** the platform's public `GET /api/features/` returns the sorted
list of enabled keys. The panel's health poller reads it after each delivery and every 5 min, and marks the file
`confirmed` when the list equals what it signed. A mismatch for longer than 10 min is an alert. (It cannot see the
version or expiry; `features_status` is for a human on the server.)

**No interim manual delivery**: the panel never offers the signed file for download (decision 22). Until the channel
exists, the owner keeps using `scripts/features_sign.py` on their computer, as today.

### 3.7 Audit events

`features.file_signed` (client, version, enabled keys, expires_at, reason, actor), `features.file_delivered` (server,
version, sha256, channel result), `features.file_confirmed` / `features.file_mismatch`, `features.file_renewed` (actor
`system`), `features.renewal_failed`, `features.key_generated` / `features.key_rotated` (fingerprints only, actor
`host`). Never the signature, never the private key, never the full file in the audit log (the row keeps it).

## 4. Suspending a client (C4)

### 4.1 What suspension is

A suspension is a new signed file for the client whose `enabled` list is the client's current features **plus
`suspended_mode`**. Keeping the paid features in the list means un-suspending restores exactly what the client had.
It goes through §3's signer and channel, with the `clients.suspend` permission (§3.3), a written reason, a step-up,
and all Owners notified (Telegram for a `live` client). `fleet.Client.status` becomes `suspended` in the same
transaction as the signing request; the existing rules then apply: no deploys to a suspended client
(DATA_MODEL.md, `client_suspended`), and its live server may be taken off it (decision 20).

**Un-suspending** signs a new, higher version without `suspended_mode` and sets the status back to `active`. Both are
audited: `client.suspended` / `client.unsuspended` with the reason and the version of the file.

### 4.2 Timing and failure

- The platform applies a new file within about 2 s of it landing on the server.
- If delivery fails, the client is shown as **"suspension pending"** (status `suspended`, file not confirmed) with an
  alert; the panel retries. It never reports a suspension as done until `GET /api/features/` lists `suspended_mode`.
- A suspension **lapses when the file expires** (§3.5): renewals keep it in force while the panel is up.

### 4.3 What the platform is still missing

Checked in the platform repository at `f630bdb`: `suspended_mode` exists in the catalog (`backend/core/features.py`,
`control=True`), `--all` can never enable it, and the frontends' generated key lists include it. **Nothing reads it**:
no backend gate, no student notice, no dashboard banner. Before C4 is useful, the platform needs:

1. A backend gate: with `suspended_mode` on, the student-facing API answers with one fixed "suspended" response for
   content endpoints. **Decision 5** (with the platform): what stays open (sign-in, the notice text, staff dashboard
   read-only or not, payments, public pages).
2. The student app: a notice screen instead of content (text and contact line from the client's configuration, no
   client name in core code).
3. The dashboard: a banner, and whatever Decision 5 keeps or blocks for staff.
4. Tests, and an entry in the platform's operations guide.
5. Optional: the relative warning threshold of §3.5.

Data is untouched by a suspension: nothing is deleted, backups continue, health polling continues (with the API up,
health stays `ok`).

## 5. One-click deploy of a tagged release (C1)

### 5.1 The flow

"One click" is a guided screen over the deploy flow already designed in WORKFLOWS.md §2. Nothing in it is new
behaviour; it removes steps a person would otherwise do by hand:

1. On a client (or a release), **Deploy**: the panel lists only releases the client may receive (decision 7's pin,
   decision 23's eligibility, P10's signed `release.json` listing the client's slug, P5: not older than the running
   version).
2. The pre-checks of WORKFLOWS.md §2.2 run at once and are shown as a checklist (backup fresh, server `ready`, health
   ok, no active deployment, support policy, staging rule).
3. A **dry-run** starts automatically; its gate result (`passed`, `blocked`, ...) is shown.
4. **Confirm** (a typed confirmation for a `live` client) with a step-up; the second approval of decision 15 when it
   applies.
5. The run: deploy.sh does the pre-deploy backup, the image checks, the migration gate, the switch, the verification
   and, on failure after the switch, the **automatic rollback** (platform:DEPLOY_SCRIPT.md). The panel shows each step
   line as it arrives.
6. Verify (WORKFLOWS.md §2.4) and the final state (§2.5's exit-code map), with an alert where the map says so.

Permissions as designed: `deploy.uat` / `deploy.live`, `deploy.approve`; none in a business role (decision 21).

### 5.2 How the panel learns the result

- (a)/(b): the JSON lines and the exit code over the SSH session (WORKFLOWS.md §2.4); a lost session → `unknown` →
  reconcile.
- (c): the agent posts each step line and the result (signed with its key) as they happen; a lost post is retried
  from the agent's local copy (`deploy-log.jsonl` is on the server, readable by the agent). If no result arrives
  within `HEALTH_TIMEOUT` × 2 + margin → `unknown` → the same reconcile rules (§2.4 of WORKFLOWS.md), with the
  agent's report of `current_version` as one more input.
- Under every option the verification is the detailed health probe (`version` equals the target), never the panel's
  own belief.

### 5.3 P10 and the platform prerequisites

- **P2** (backup heartbeat) or the agent's backup report: the "backup fresh" pre-check needs one of them.
- **P4** (deploy.sh prints its own sha256): to know which deploy.sh a server runs.
- **P5** (no downgrade) and **P10** (signed `release.json`): required before the first `live` client (the gate in
  PHASES.md). Under (c) the agent passes the signed `release.json` to deploy.sh on stdin exactly as (a) would.

## 6. Alerts (M3) and the monitoring base (M1)

### 6.1 One alert model

An `Alert` row: subject (server, client or the panel), kind, severity (`info`, `warning`, `critical`), a dedup key
(one open alert per key), opened_at, last_seen_at, resolved_at, acknowledged_by/at. Opening and resolving are audited.
Channels (decision 12): in-app and email for every alert; **Telegram for critical only**. A resolve message when it
clears. Muted during a deploy and in `maintenance` (WORKFLOWS.md §7).

### 6.2 The signals

| Signal | Source | Rule → alert |
| --- | --- | --- |
| server health | HTTPS probes (SERVER_CONTRACT §10) | 3 failures → `down`, critical; version mismatch → `degraded`, warning; TLS < 14 d warning, < 3 d critical |
| backup freshness | P2 heartbeat to `hooks.<domain>/hooks/backup/` (HMAC per server), or the agent's report under (c) | `ok: false` → critical; newest ok nightly > 26 h → critical "backup stale"; off-site not ok for 48 h → critical (WORKFLOWS.md §9) |
| deploy result | §5.2 | per the exit-code map (WORKFLOWS.md §2.5); exit 10 and 21 critical |
| "succeeded with warning" | the `prune` step's `status: "warning"` | warning "old images not removed"; two in a row on one server → critical (WORKFLOWS.md §8) |
| features file | §3.6 confirmation and §3.5 renewal | not confirmed 10 min after delivery → warning; renewal not confirmed with 7 d left → warning, 3 d → critical; expired → critical; suspension pending → warning |
| agent check-in (only (c)) | the agent's poll | no poll for 10 min → warning, 30 min → critical (the server may be fine; the channel is not) |
| disk (only (c)) | the agent's report | > 85 % warning, > 95 % critical |
| release integrity | existing `integrity_alert` (PHASES.md phase 3 items) | critical |
| audit anchor | a scheduled Telegram message with the chain head (PHASES.md, PR 4 deferral) | not an alert; a heartbeat of the audit log |

### 6.3 The monitoring base (M1)

A `ServerHealth` row per server (current state, since when, last probe of each kind, last version seen, last backup
signal, last features confirmation) updated by the pollers, and an append-only `HealthSample` table kept 30 days for
the server page's history. Pollers run in `worker` (HTTPS only, through one small `probes` module, the only network
code besides `releases.github`, with an import-linter contract like it). Nothing here needs server access.

## 7. Order of work

### 7.1 Platform first (the platform repository's own PRs; nothing changes there from this repo)

1. **P2**: the backup heartbeat (if §2 is not (c); under (c) the agent reports instead).
2. **P4**, **P5**, then **P10** with its signing environment (gate before the first live client).
3. **The `suspended_mode` gate, notice and banner** (§4.3), once Decision 5 is made.
4. Under (a): the `features install` dispatcher command and installer (§3.6). Under (c): the agent, its installer,
   the features installer, and their tests in the throwaway-server container.
5. Optional: a key id and a list of accepted features keys (§3.2); the relative expiry warning (§3.5); the catalog in
   `release.json` (§3.4).

### 7.2 Panel PRs (one task per PR, in this order)

| # | PR | Needs | Server access? |
| --- | --- | --- | --- |
| 3a | **Alert model and channels**: `Alert`, in-app + email + Telegram (critical), dedup, resolve, audit; the audit-anchor Telegram message | — | no |
| 3b | **Monitoring base**: `probes` module, HTTPS health and TLS polling, `ServerHealth` / `HealthSample`, health alerts | 3a | no |
| 3c | **Backup freshness**: the signed heartbeat endpoint and rules (or the agent's report, after 3e) | 3a, P2 | no |
| 3d | **Features signer**: `signer` container and `SIGN_KEK`, the Owner host command for the key, `FeatureFile`, versioning, re-validation, the catalog, `features.manage`, UI to request and review; signing only, no delivery; the cross-repo test vector | 3a, Decisions 2–4 | no |
| 3e | **The server channel** chosen in Decision 1: (a) `remote` + ssh-worker + host-key pinning, or (c) the agent API (enrol, poll, report, instruction signing) | Decision 1, platform §7.1 item 4 | yes |
| 3f | **Deploy engine**: jobs, deployments, pre-checks, dry-run, approval (decision 15), run, exit map, verify, reconcile, deploy alerts | 3b, 3c, 3e, P4, P5 | yes |
| 3g | **One-click deploy screen** over 3f | 3f | yes |
| 3h | **Features delivery**: delivery through 3e, confirmation via `/api/features/`, renewal task, features alerts | 3d, 3e | yes |
| 3i | **Suspension**: `clients.suspend`, the status transition, suspension pending, audit | 3h, platform §7.1 item 3 | yes |
| 3j | **P10 integration and the go-live transition** (`clients.go_live`, the gate) | 3f, P10 | yes |

3a to 3d need no server, no platform change beyond P2, and no answer to Decision 1, so they can start first.

## 8. Decisions for Moataz

0. Confirm the meanings of the item codes (§0) and give X1's definition.
1. **How the panel reaches servers**: (a) SSH push, (b) deploy host, or (c) pull agent (**recommended: (c)**; (a) if
   the first UAT client must come sooner). If (a): a written exception to decisions 17/20 for the per-server keys.
2. **Where the features signing key lives**: K1 vault + `signer` (**recommended**), K2 offline, K3 KMS; and the written
   exception to decisions 17/20 for signing keys under K1/K3.
3. **Who may change features**: `features.manage` as a dangerous technical permission (**recommended**), or a
   request by sales approved by a technical holder; and whether a live client's change needs a second approver.
4. **Lifetime and renewal** of a features file (**recommended**: 30 days, renew at 10 days left); and what an expired
   suspension does (lapses, as today, or a platform change that keeps it).
5. **What a suspended platform shows and allows** (students, staff, payments, sign-in): the platform's work in §4.3
   depends on it.
6. The order of §7 (**recommended**: 3a–3d first, they need no other decision).
