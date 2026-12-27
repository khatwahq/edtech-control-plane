# Phase 3 design: server access, signed features and packages, suspension, one-click deploy, alerts

Status: **decided** by Moataz on 2026-12-05 (DECISIONS.md, decisions 25 to 32). Points still marked **proposed** are
design details inside those decisions; they are settled in the PR that builds them, and a change to a decision goes
back to the owner.

Sources: this repository's [ARCHITECTURE.md](../ARCHITECTURE.md), [WORKFLOWS.md](../WORKFLOWS.md),
[SECURITY_AND_PERMISSIONS.md](../SECURITY_AND_PERMISSIONS.md), [DATA_MODEL.md](../DATA_MODEL.md),
[PHASES.md](../PHASES.md) and [DECISIONS.md](../DECISIONS.md); the platform repository's `docs/DEPLOY_SCRIPT.md`,
`docs/EDTECH_OPS.md`, `docs/SERVER_CONTRACT.md`, `docs/FEATURE_ENTITLEMENTS.md`, `docs/FEATURES_SIGNING.md`,
`docs/TESTING_AND_DEPLOYMENT_GUIDE.md` §4.1 and `backend/core/feature_file.py` (read at platform `main` `b34984d`,
which contains the flags-file delivery merged as `e146a6b`). Platform documents are cited as `platform:<file>`.

## 0. Scope and the item codes

The item codes are the owner's. The readings below were confirmed by Moataz (decision 31):

| Code | Meaning | Section |
| --- | --- | --- |
| C1 | one-click deploy of a tagged release | §5 |
| C3 | feature flags from the panel: the panel signs the platform's `edtech-features/1` file; packages | §3 |
| C4 | suspend a client: a signed file that turns on `suspended_mode` | §4 |
| M3 | alerts | §6 |
| M1 (base) | the monitoring base the alerts read: health state, backup freshness, deploy results, flags-file state | §6 |
| P10 | this repo's P10 (WORKFLOWS.md §14): deploy.sh verifies a signed `release.json` | §5.3 |
| decision 27 (owner's numbering) | how the panel reaches client servers; settled as decision 25 here | §2 |
| X1 | **dropped** (it was never defined) | — |
| L10 (platform) | no plan with this name exists; §4.3 and §3.8 list what the platform must change | §3.8, §4.3 |

Hard rules that bind everything below:

- **No data export** (decision 22): the panel never offers a signed file, a key or any record for download, copy or
  print. A features file reaches a server only through the panel's own SSH channel (§3.6).
- **No technical access for business roles** (decision 21). Server access, keys, releases and deployments stay
  technical. **Feature packaging (choosing a client's package) is a business function** (decision 27, confirmed by
  decision 32 A): this is how "any role with the permission" fits decision 21. `features.manage` reaches no server
  itself; the system delivers what it signs.
- **Every action is audited**; each section lists its events. Audit entries, logs and alert texts never contain a
  secret, a private key, a signature, a token or a student's personal data.
- **No secrets in the repository** (or in images, logs, the audit log, API answers or URLs).
- **Host commands are Owner-only**: generating and rotating keys are `manage.py` commands an Owner runs in a root
  shell on the panel host, never an API.

## 1. The phase in one page

| Need | What the panel does | What the platform must have first |
| --- | --- | --- |
| Reach servers | SSH push, one key per server, forced command only (§2) | a `features install` command on the dispatcher, with a verifying installer (§3.6) |
| Signed features and packages (C3) | packages, signing, delivery, renewal, days left (§3) | **every module behind a flag** (§3.8), the deploy.sh features guard (§3.8), fail-closed suspension (§4.3), features state in the detailed health answer (§3.6) |
| Suspension (C4) | a signed file with `suspended_mode` (§4) | the suspended pages and the suspension latch (§4.3) |
| One-click deploy (C1) | the deploy flow of WORKFLOWS.md §2 behind one guided screen (§5) | P2, P4, P5; P10 before the first live client |
| Alerts and monitoring (M3, M1) | one alert model; health, backups, deploys, features (§6); monitoring in [observability.md](observability.md) | the reporting agent and backup status file (observability.md §8.1) |

**Because every module is behind a flag (decision 30), a missing, expired or invalid file turns the whole platform
off for that client.** Renewal, its alerts and the deploy guard are therefore critical paths, not conveniences.

## 2. How the panel reaches client servers (decision 25)

### 2.1 The choice

**SSH push with one key per server** (option (a) of the proposal; ARCHITECTURE.md §3–4, WORKFLOWS.md §2):

- The `ssh-worker` holds one Ed25519 key per server, encrypted with `SSH_KEK` in the vault (`ServerCredential`,
  DATA_MODEL.md). `web` and `worker` never hold `SSH_KEK`.
- The key reaches only the platform's dispatcher (`authorized_keys`: `restrict,command="…/edtech-ops-dispatch",
  from="<panel egress IP>"`). The dispatcher accepts exactly two commands, each matched by a fixed regex; anything
  else exits 126:
  - `deploy vX.Y.Z [--dry-run]` (exists: platform:EDTECH_OPS.md);
  - `features install` (new, §3.6), the signed file on stdin.
- **No shell, no pty, no forwarding, no generic command**, on either side: the panel's `remote` module exposes only
  `{deploy, dry_run, bootstrap, install_features}`, with the argv-corpus tests of ARCHITECTURE.md §4 extended to the
  new function (GAP 7 added the fifth, `rotate_features`: `features rotate`, design/signer.md §6.6).
- **The one exception is the existing bootstrap key** (`ssh_bootstrap`, ARCHITECTURE.md §4, WORKFLOWS.md §4): a
  one-time root key per server that runs only the fixed `bootstrap.sh` command, destroyed at the end of the bootstrap
  or 24 h after it is issued. Decision 25 does not change it.
- **Host-key pinning**: the host key is pinned at first contact (confirmed by the Owner); unknown or changed fails
  closed with a critical alert. The address and the pin change only through `servers.set_host_key` (dangerous, fresh
  step-up each time, decision 20); every change notifies all Owners. The ssh-worker re-reads the address and pin from
  that record at connect time (review note 14).
- **What a forged address and pin change exposes** (re-verify note 4; not covered by the owner's accepted risks): the
  ssh-worker would connect to the attacker's host and, during a deploy, write the per-deploy registry pull password to
  it on stdin. That password reads the client's images only, until it is revoked (§5.2). The attacker learns no SSH
  private key (public-key authentication does not reveal it); a features file it receives is signed, not secret.
- **A short hold after every pin change**: after any change of a server's address or host-key pin, SSH jobs for that
  server wait **1 hour**; all Owners are notified at once and any Owner can revert the change during the hold. This
  stops a stolen staff session or a mistake from sending a password before an Owner sees the notice. It does not stop
  code running in `web`, which can backdate the change in the database: that residual exposure is the one above.
- **What a revert is**: an instant revert may only restore the address and pin **in force before the current hold
  began** (the last values whose hold completed, or the values pinned at first contact). It applies at once and
  ends the hold. Changing to **any other value**, including an intermediate pin from a chained change, is a new
  change and starts a new 1-hour hold. Tests (PR 3e): A → B (hold) → revert to A applies at once; A → B (hold) → C
  (hold) → "revert to B" is a new change with a new hold, and no SSH job runs before it ends; A → B (hold) → C (hold)
  → revert to A applies at once.
- **This is a written exception to decisions 17 and 20** (decision 25): the panel holds per-server SSH private keys,
  encrypted in the vault. It covers `ServerCredential` only (kinds `ssh_edtech_ops` and `ssh_bootstrap`); the guard
  that fails on credential-like fields outside `accounts` gets one named exception for it when PR 3e adds it.

### 2.2 What a stolen panel gets, and what holds

- **With the host (or the DB and `SSH_KEK`)**: every per-server key. Each key runs only the dispatcher's two commands,
  only from the panel's address. So: deploy a release, and install a features file.
  - **Before P5 and P10 ship**, "a release" means **any image** pushed to the registry (T6): deploy.sh checks labels
    only. **After P5 and P10**, only genuine, newer releases signed by the platform's CI (review note 10). P10 is the
    gate before the first live client (PHASES.md).
  - A features file must pass the installer's own verification (§3.6): a stolen SSH key **without** the signing key
    cannot install junk, an older file, or a file for another client. With the signing key (same host, `signer`
    container), it can install any valid file: the accepted risk of decision 26.
  - Recovery: rotate every per-server key as root on every server (BREAK_GLASS.md §5), and the signing key (§3.2).
- **Panel down**: servers keep running; no deploys, no feature changes, **no renewals**. With 30-day files renewed at
  10 days left, the panel can be down about 10 days before the first file expires, and then that client's whole
  platform turns off (decision 30). Restoring the panel within that window is a Break-glass priority.
- **Shared test server**: the `edtech-ops` login, an sshd `Match User` drop-in and inbound SSH from the panel are
  needed, as on any server; SERVER_CONTRACT §2 assumes a dedicated host. A shared test host also needs the platform's
  equivalent of the panel's proxy mode. Not in this phase.

### 2.3 Not chosen

- **A pull agent on each server** was considered: it would keep the panel free of server logins and report disk and
  backups. It was not chosen because SSH push is simpler, and operations on the server stay easy (decision 25): the
  platform side already exists and is tested, and there is no extra program to run, update and debug on every server.
- **A separate deploy host** holds the keys but not the decision to deploy: a stolen panel still deploys through it.

### 2.4 Audit events (review note 12)

`server.ssh_key_generated` / `server.ssh_key_rotated` / `server.ssh_key_destroyed` (fingerprints only),
`server.host_key_set` (old and new fingerprint, actor), `server.host_key_mismatch` (critical alert),
`remote.command_run` (server, command name from the enum, version or features version, exit code, duration; never
stdin), `remote.bootstrap_run` (as ARCHITECTURE.md §4).

## 3. Signed features and packages (C3)

### 3.1 The format: the platform's, exactly

Checked against the platform's verifier (`backend/core/feature_file.py`); the panel produces exactly this:

- File: UTF-8 JSON, **at most 65 536 bytes in total, after base64** (the signer checks the final envelope size, review
  note 15): `{"format": "edtech-features/1", "payload": "<base64url of the payload bytes>", "signature": "<base64url of
  Ed25519(\"edtech-features/1\\n\" + payload bytes)>"}`.
- Payload: UTF-8 JSON `{"client": "<slug>", "version": <int ≥ 1>, "issued_at": <Unix s>, "expires_at": <Unix s>,
  "enabled": [<catalog keys>]}`, plus the optional top-level `"support_whatsapp_url": "<https://chat.whatsapp.com/...>"`
  when the client has a valid support link at signing time (agreed with the platform, 2026-12-09; the field is
  OMITTED otherwise, so a file without one is byte-for-byte the five-field form, and the format is not bumped). The
  signature covers the prefix plus the **exact payload bytes**, and is checked before any payload field is read.
  Also optional and top level: `"powered_by_khatwa": false`, written only while the client's "Powered by Khatwa"
  switch is off (`Client.powered_by_khatwa`, default on; a file with it on is unchanged). A platform that does not know
  the field ignores it and keeps showing the signature. Switched with
  `POST /api/clients/<id>/features/powered-by/` (`features.sign`, step-up, reason, client version; audited
  `features.powered_by_set`); it takes effect with the next file signed.
- The server refuses (every feature OFF): another client's slug; `version < 1`; `expires_at <= issued_at`; expired;
  `issued_at` more than 300 s in the future; a `version` lower than the highest it ever accepted (in its database); a
  bad signature or envelope. It accepts an **equal** version, so the panel never re-signs an existing version. It
  ignores unknown keys in `enabled` and extra payload fields.
- The signer sets `issued_at` to the real time of signing, never to the version (review note 15).
- The file lives at `/etc/edtech/features/features.json` (root:root 0644), in a folder mounted read-only into `django`
  and `worker` at `/run/edtech/features`; a replace is seen within a few seconds without a restart, and must be atomic
  (a temporary file in the same folder, then `rename`). `FEATURES_PUBLIC_KEY` (32 raw bytes, base64url) is in
  `backend/.env.prod`; changing it needs `django` and `worker` recreated (a deploy).
- `manage.py features_status` reports present, signature, client, version, enabled keys and days to expiry, and exits
  `0` valid (or no file), `1` invalid, `2` valid but fewer than `--warn-days` days left (default 30), `3` no file with
  `--require-file`. The relative-threshold change the proposal asked for is not needed: callers pass `--warn-days 10`.
- **No interim signer** (owner, 2026-12-08: signing off the owner's computer was a day-one requirement). The panel's
  `signer` is the only signer from the first file on, and the owner's existing key is retired by a migration, never
  imported ([signer.md](signer.md) §6.4; a pre-3h path only if needed, S5).

The panel's tests include a shared test vector committed to both repositories: a panel-signed file that the platform's
verifier accepts, and the same file with one byte changed that it refuses.

### 3.2 The signing key (decision 26)

- **K1**: the private key is in the panel's vault, encrypted with its own KEK, `SIGN_KEK`, and used only by a
  `signer` background worker: its own container and Celery queue. `web`, `worker` and `ssh-worker` never hold
  `SIGN_KEK`; `signer` holds no SSH key and no `DATA_KEK`.
- **Every signing needs a fresh step-up by the requester and is audited** (§3.7). Renewals are the one exception: the
  system re-signs an unchanged set (§3.5).
- **Accepted risk** (decision 26, review note 2): code running in `web` can write the database rows the signer
  re-checks (requester, grants, step-up time, package, client state), so it can make the signer produce **any flags
  file for any client**: a package switched on, a client suspended or un-suspended, or a client's whole platform
  turned off. The signer's re-checks stop mistakes and bugs, not that attacker. Recorded in SECURITY_AND_PERMISSIONS.md
  §1 (T5 and the summary).
- **Generation** (review note 9) is an Owner host command run **inside the `signer` container**, so `SIGN_KEK` never
  enters another process: `docker compose run --rm signer python manage.py features_key generate`. It stores the key
  encrypted and prints only the public key and its fingerprint; the private key is never shown, logged, exported or
  put in a backup in plaintext. The public key goes into each server's `FEATURES_PUBLIC_KEY`.
- **`SIGN_KEK` is kept offline in two places, like the other KEKs** ([deploy/RUNBOOK.md](../../deploy/RUNBOOK.md)
  §10), never in git or in the backup. PR 3d adds `SIGN_KEK` and `SSH_KEK` to that section's offline-copy list. Losing
  it means a new key and a new `FEATURES_PUBLIC_KEY` on every server, then a re-sign of every client.
- **Rotation and suspected leak** (decision 36: a signed rotation file replaces the key id below,
  [signer.md](signer.md) §6, S4): today the platform accepts one public key per server, so rotation is: new key,
  new public key on every server (a deploy), re-sign every client. Proposed platform change: a key id in the envelope
  and a list of accepted keys, so old and new overlap. BREAK_GLASS.md gains a section for a suspected leak.

### 3.3 Who may sign (decision 27)

[signer.md](signer.md) (decision 36) adds a separate `features.sign` permission and holds for risky files (S1, S2); they override this
section where the two differ.

| Action | Permission | Second approver | Step-up | Notes |
| --- | --- | --- | --- | --- |
| define or edit a package | `features.manage` | no | each time | audited |
| apply a package or a custom set to a client | `features.manage` | no | each time | a written reason |
| suspend / un-suspend (§4) | `clients.suspend` (the Admin role holds it, decision 32 C) | no | each time | a written reason; all Owners notified; Telegram |
| renew an unchanged file | none (system) | — | — | §3.5 |
| generate / rotate the signing key | Owner host command | — | — | never an API |

- **Any role** may hold `features.manage` (decision 27): there is no fixed role and no second approver. Holding it is
  enough; step-up and audit apply each time.
- **The 24 h wait is on the grant** (decision 32 B): `features.manage` and `clients.suspend` are dangerous
  permissions, so when either is **granted** to a person (directly or through a role), the grant takes effect 24 h
  later, as for every dangerous permission (SECURITY_AND_PERMISSIONS.md §6.1 rule 6). It is a one-time wait per
  grant, never per action: a holder acts at once, with a step-up each time.
- **One step-up covers one bulk action** (re-verify note 13): a bulk re-apply (§3.4) needs one step-up with the purpose
  `features.bulk_apply`, used once and valid 5 min (SECURITY_AND_PERMISSIONS.md §5, step-up proof). It creates one
  signing request per client, each carrying the bulk id. The signer accepts a member request when the bulk request
  was created within those 5 min of the step-up, whenever the queue reaches it; a new bulk action needs a new step-up.
- Scope: `all` only. A per-client "own" scope is not offered, so no grant reaches part of the fleet by accident.

### 3.4 Packages

A **package** is a named set of catalog keys (decision 30), for example "Courses only" or "Everything".

- `features.Package`: name, description, the enabled keys, archived. Edited with `features.manage` + step-up; never
  deleted (archived), so old files stay explainable.
- **Applying a package** to a client creates a signing request with the package's keys; `suspended_mode` follows the
  rule of §3.5 (present exactly while the client is suspended). A client may also get a custom set. The client
  records which package (and version of it) its current file came from.
- **Editing a package does not re-sign anyone.** The page lists the clients on the older version of the package, and
  re-applying is a per-client action (or a bulk action that is one request per client, each audited), so one edit can
  never change many platforms silently.
- The panel shows, per client (decision 30(d)): the current package (or "custom"), the enabled modules, the file's
  version, **days left**, and whether the server confirmed it (§3.6). The clients list shows days left and sorts by it.

### 3.5 Version, signing and re-validation

- A `FeatureFile` row per signed file: client, version, issued_at, expires_at, enabled keys, package, reason,
  requested_by, the file bytes (signed, not secret), sha256, state (`signed` → `delivered` → `confirmed` /
  `superseded` / `failed`).
- **Version always increases**: `version = max(last version for the client + 1, current Unix time)`, under a row
  lock on the client, unique per (client, version). A restored panel database therefore never reissues a version a
  server already accepted.
- The `signer` re-reads the request and re-checks: the requester is active, enrolled and holds `features.manage` (or
  `clients.suspend` for §4); the step-up is fresh; every key is in the catalog of the release the client's server
  runs (**a new server with no release running yet: the catalog of the target release of its first deploy**, which
  must be chosen before the file is signed; re-verify note 6); the client is not archived; the final envelope is
  ≤ 65 536 bytes; the client is not on hold (below), except for an explicit §4 suspend or un-suspend. Only then
  does it sign.
- **`suspended_mode` is in a client's file if and only if `Client.status == suspended`** (re-verify note 1). The
  signer enforces it on **every** request: a package change, a custom set, a renewal, a hold release. A suspension
  and an un-suspension change the status and request the file in one transaction (§4.1), so they are the only
  requests that change `suspended_mode`; any other request whose result would add or drop it is refused with a
  critical alert. **"Would add or drop" is compared against the verified installed payload**: for a client that is
  not on hold, the newest file the server confirmed as installed (§3.6), its signature checked again by the signer;
  for a hold release, the installed file's payload fetched and verified as below.
- **While a file is pending** (signed but not yet confirmed, for example a suspend or un-suspend of §4.4), renewals
  and package changes for that client compare against the **newest confirmed** file and are **refused until the
  pending file confirms** (or is marked `failed`, after which the newest confirmed file is the base again). So a
  renewal or a package change can never overtake, or undo, a pending suspension, un-suspension or package change.
- **Renewal** (review note 3) has no human requester. The signer takes `enabled` **from the signed payload of the
  client's newest genuine file** (it verifies that file's signature with its own public key; never from a database
  column), and changes only `version`, `issued_at` and `expires_at`. A renewal never changes `enabled`. If that
  file's `suspended_mode` disagrees with `Client.status`, the renewal is refused with a critical alert (the rule above);
  it never fixes the difference itself. This prevents a bug from changing a package or a suspension through renewal;
  it does not stop code running in `web` (accepted risk, §3.2).
- **After a panel database restore** (review note 4), changes made after the backup are lost, and a renewal could
  re-sign an old set (for example without `suspended_mode`) with a higher, time-based version that the server would
  accept. So:
  - **`features_hold --all` is a mandatory step of the panel restore runbook**
    ([deploy/RESTORE.md](../../deploy/RESTORE.md) step 8a), run before the panel's workers start: every client is on **hold**, so no renewal and no change is
    signed for it (re-verify note 3).
  - Outside a restore, a client whose server reports a features version **higher** than the panel's newest file is
    put on hold automatically, with a critical alert.
  - **A held client is not renewed until the panel has read the server's current features version** through the
    detailed health answer (§3.6 (2)). That read is required: without it a hold cannot be released, so §3.6 (2) is a
    prerequisite of PR 3h.
  - An Owner releases a hold per client (a host command, or a screen with step-up; audited), after the version read
    above. **The set to re-sign comes from one of two places only** (re-verify note 2): the signed payload of the file
    installed on the server, fetched through the token-protected health endpoint and **verified with the panel's own
    public key** (signature, client, a version equal to the one the server reports and at least the panel's newest);
    or a set the Owner picks explicitly on that screen. **Never from a list the server reports** (a compromised server
    is T7).
  - **A hold release never changes a suspension** (re-verify blocker). It is **refused, with a critical alert**, when
    the verified installed payload's `suspended_mode`, or the `suspended` state the server reports, differs from
    `Client.status`, in either direction. The same refusal applies to a set the Owner picks explicitly. Only an
    explicit §4 suspend or un-suspend, with `clients.suspend`, a written reason, the notice to all Owners and the
    Telegram alert, may settle the difference; after it, the release can be tried again. That §4 action is signed
    even while the client is on hold: its set is the verified installed payload's keys, with only `suspended_mode`
    added or removed, so it changes nothing but the suspension. A status the Owner merely
    confirms on the release screen **never** sets or drops `suspended_mode`.
  - **When there is no verified installed payload** (the installed file is missing, junk, or signed by another key),
    the server's reported `suspended` state is the only signal, and it is not trusted (T7). Then:
    - an Owner-picked release is **refused unless the server reports `suspended: true` and `Client.status` is
      `suspended`**; its set gets `suspended_mode` from that status;
    - in every other case the client leaves the hold only through an explicit §4 suspend or un-suspend: **the Owner
      picks the set explicitly** on the §4 screen, and `suspended_mode` follows the §4 action (present for a suspend,
      absent for an un-suspend), with the full §4 ceremony.
  - Tests (PR 3h): a release refused when the installed payload is suspended and the client is `active`; refused when
    the installed payload is not suspended and the client is `suspended`; refused the same way when the server's
    reported `suspended` differs; an explicit un-suspend (or suspend) and then the release succeeds; an Owner-picked
    set refused on a mismatch in either direction; with no verified payload, an Owner-picked release refused when
    the server reports `suspended: false` or the client is `active`, accepted when both say suspended; with no
    verified payload, an explicit un-suspend with an Owner-picked set succeeds.
- **The catalog**: proposed platform change, the release's catalog (keys, released, control, core) in the signed
  `release.json` (P10). Until then, a catalog table in the panel updated by a PR.

### 3.6 Lifetime, renewal, delivery and confirmation (decision 28)

- **Lifetime 30 days. Automatic renewal when 10 days are left**, retried every hour until confirmed.
- **Telegram alerts** (critical, decision 12) when a client's renewal has not succeeded at **10 days left** (the
  renewal starts at that point, so this alert fires when it is not confirmed within 1 hour of it) and again at
  **3 days left**; expired is critical too (the platform is off).
- **Delivery**: `ssh edtech-ops@<server> features install` with the file on stdin. On the server, a new root-owned
  installer, pinned by sha256 in sudoers like deploy.sh, **verifies before it installs** (review note 1, decision 25):
  - size ≤ 65 536 bytes, the envelope, the Ed25519 signature against the server's `FEATURES_PUBLIC_KEY`, the
    `client` equal to the server's slug, `version ≥ 1`, `issued_at < expires_at`, not expired, `issued_at` not more
    than 300 s ahead;
  - `version` **≥** the **floor**. An **equal** version is accepted only when the file is byte-identical (same
    sha256), and then it is a no-op that reports success: a retry after a lost result is safe (review note 6);
  - **the floor** (re-verify note 5) is the highest of: the version the installer recorded at its last install
    (`/var/lib/edtech/features/floor`, root:root 0600, outside the containers' mount); the version of the installed
    file **if its signature verifies for this client, even when it is expired**; and the version in the `suspended`
    marker (§4.3). A removed, junk or wrongly signed file is ignored, so it **never lowers the floor**;
  - **the floor file always exists on a server that can receive a file**: `bootstrap.sh` writes it at install
    (version 0, root:root 0600), before the first `features install` (§3.8 item 6). A server bootstrapped before the
    installer existed gets it in the same root step that installs the installer, set to the highest of the verified
    installed file and the marker, or 0 when neither exists. After that, **a missing or unreadable floor file is the
    only case that refuses** for the floor (a critical result, naming the other two sources' highest version); the
    installer never recreates it and never assumes 0. An Owner restores it by hand in a root shell, to at least that
    version;
  - then a temporary file in `/etc/edtech/features/`, root:root 0644, and `rename`. It never follows a symlink.
  - It prints one JSON result line: `{"step":"features","status":"installed"|"unchanged"|"refused","version":…,
    "sha256":…,"reason":…}`; exit 0 installed or unchanged, a non-zero code per refusal reason.
  The installer is written in a language available on every server (proposed: Python 3 from Ubuntu with the
  `cryptography` package, or a small binary; the platform chooses), and its tests run in the throwaway-server
  container: junk, a wrong slug, an older version, an equal version with other bytes, an expired file, a symlink;
  a fresh bootstrap followed by the first `features install` (accepted, floor 0); and the floor file removed or made
  unreadable later (refused, even with a valid installed file).
- **Confirmation** (review note 7): `GET /api/features/` cannot confirm a renewal, because the keys do not change.
  Confirmation comes from two places:
  1. the installer's result line and exit code (`installed` / `unchanged` with the expected version and sha256);
  2. **proposed platform change**: the detailed health answer (behind `X-Health-Token`) gains
     `features: {valid, version, expires_at, suspended}`. The panel marks a file `confirmed` when the server reports
     that version. This is also where the panel reads days left and the restore check of §3.5.
  (2) also serves the installed file's envelope, for a hold release (§3.5). Until (2) exists, (1) alone confirms
  a delivery, and `/api/features/` is checked for the key list; renewals from the panel (PR 3h) need (2).
- **Server-side check, both ways**: `features_status --warn-days 10` on the server reports the same, for a human.
- **The support group link** (`Client.support_whatsapp_url`) travels in the signed features file (§3.1,
  `support_whatsapp_url`), so the staff dashboard's alert can show "contact Khatwa Support" (the platform's part:
  OPEN_QUESTIONS.md Q12, built on platform main).

### 3.7 Audit events

`features.package_created` / `features.package_changed` / `features.package_archived`; `features.file_signed`
(client, version, package, enabled keys, expires_at, reason, actor); `features.file_delivered` (server, version,
sha256, installer result); `features.file_confirmed` / `features.file_mismatch`; `features.file_renewed` (actor
`system`); `features.renewal_failed`; `features.hold_set` / `features.hold_released`; `features.key_generated` /
`features.key_rotated` (fingerprints only, actor `host`). Never a signature, a private key or a whole file in the
audit log (the `FeatureFile` row keeps the file).

### 3.8 Every module behind flags (decision 30): what the platform must do

Goal: Khatwa sells packages per teacher (a small teacher gets courses only, even for free; a bigger one gets
everything), controlled per client from the panel.

1. **An inventory** of every platform module, made in the platform repository: courses, videos, exams/quizzes, the
   question bank, student registration, orders/payments, reports, and every add-on (today's catalog:
   `interactive_questions`, `lecture_chapters`, `lecture_studio`, `ai_speaking`, `payment_gateway`). Each gets a
   catalog key, its backend endpoints, its frontend routes and its dependencies (for example the question bank under
   exams).
2. **A core that is never behind a flag**: sign-in and accounts, the suspended and "service unavailable" pages, the
   health endpoints, `/api/features/`, and what staff need to read their data. Without it, staff could not even sign
   in to see the banner.
3. **Gating**: every module answers 404 when off (as signed features do today) and is hidden in both frontends. **No
   data is deleted when a module is off**; turning it on again shows the data as it was.
4. **What a client sees with no valid file**: students see a "service temporarily unavailable" page; staff can sign
   in and see a banner "the platform's licence file is not valid; contact Khatwa" with the contact details from the
   server's configuration (no client name in core code).
5. **The deploy.sh guard** (decision 30(b)): deploy.sh refuses a deploy, **before it changes anything**, when the
   features file is missing, invalid, or has fewer than 10 days left. Proposed: in `preflight`, using the running
   image (`features_status --require-file --warn-days 10`), so it fails before the backup; on a first deploy (no
   running image) in a step after `verify_images` and before `migrate` and `switch`, using the target image. A new
   exit code (platform to assign), mapped in WORKFLOWS.md §2.5 to `failed_nothing_changed` + critical alert. The
   panel's pre-check (§5.1) refuses the same case first, from its own records.
   **The deploy-blocked window** (re-verify note 14): renewal starts when 10 days are left, and the guard refuses
   below 10 days, so every client has a short window, normally minutes, between the two where deploys are refused
   until the renewal is confirmed. If renewal fails, **every deploy to that client, hotfixes included, is refused**
   until it succeeds. Break-glass (a new BREAK_GLASS.md section with PR 3h): find why renewal fails (the signer, the
   SSH channel, or the installer refusing), fix it, and run the renewal at once with an Owner host command
   (`features_renew <client>`). The guard is never bypassed: a valid file comes first, then the deploy.
6. **A new server gets its file right after its first deploy** (decision 30(c), replaced by platform QUESTIONS #162 Q1
   option (c) and the panel's [first-gated-deploy.md](first-gated-deploy.md), GAP 11b): the order is bootstrap, the
   first deploy, then `features install`. The installer verifies inside the deployed image (with no
   `current_version` it refuses `no_verifier_image`, exit 40), and deploy.sh's features gate passes on a first
   install (nothing runs, so nothing is lost). For a release that gates modules, an Owner ships the client's signed
   file with the first deploy of a fresh server ("First deploy with features file", step-up `deploy.first_gated`):
   the ssh-worker installs it in the same job, right after `deployed`. Until then gated modules are OFF; on a fresh
   server there is no data and no user yet.
7. **Roll-out order**: the release that gates all modules must not reach a server without a valid file. So the guard
   (5) ships in a release before it, and every server gets a valid file with its current package (signed by the panel's
   `signer`, delivered by PR 3h, [signer.md](signer.md) §10) before that release is deployed.

## 4. Suspending a client (C4)

### 4.1 What suspension is

A suspension is a new signed file whose `enabled` list is the client's current package **plus `suspended_mode`**;
un-suspending signs a new, higher version without it, so the client gets back exactly its package. It needs
`clients.suspend`, a written reason and a step-up; all Owners are notified and a Telegram alert is sent. **Owner,
17 Dec:** a suspend waits in the signer's hold for 15 minutes (`FEATURES_SUSPEND_HOLD_MINUTES`); during it any Owner may
cancel it and a **second, different Owner** may approve it now (step-up `features.suspend_approve`, audited), after which
the signer re-checks that approval and signs at once (design/signer.md §5). An **un-suspend is immediate**: no hold, the
signer's same re-checks, then the delivery.
`fleet.Client.status` becomes `suspended` in the same transaction as the signing request; no deploys to a suspended
client (DATA_MODEL.md, `client_suspended`).

**A suspend or un-suspend that restores agreement** is allowed even when `Client.status` already shows the target:
for example a suspend of a client the panel shows as `suspended` whose server is not suspended, or an un-suspend of
an `active` client whose server is. It is the same §4 action with the same ceremony (`clients.suspend`, a written
reason, step-up, all Owners notified, Telegram); the status stays or becomes the target, and the new file settles
the difference (§3.5). Another example (PR #27 re-verify): with no verified installed payload, a server that reports
not suspended and a client that is `active` leave a hold only through an un-suspend of the already-active client,
which needs `clients.suspend`; a `features.manage` holder without it cannot return such a client to its package.

**As built (PR 3i):** SECURITY_AND_PERMISSIONS.md §6.2o, PHASES.md "From: Phase 3 PR 3i". The status changes only
through these actions (409 `use_suspend_action` on a plain edit); one undecided action per client at a time.
"The client's current package" is, as built, its **newest signed file's set** (the latest intent: a file signed after
the installed or confirmed one, even one not yet confirmed or one that failed), falling back to the base when there is
no newer file: a pending change never blocks a suspension, and the un-suspension restores that change rather than the
older confirmed set (PR 3i review; `features.signer.intent_of`). One exception: a feature that needs screens and is on
no server yet is left out (SECURITY_AND_PERMISSIONS.md, "A feature that needs screens").

### 4.2 What a suspended platform does (decision 29)

- **Students** see a "service temporarily suspended" page and no content.
- **Staff** can sign in **read-only**, with a clear banner: the platform is suspended, contact Khatwa (the contact
  details come from the server's configuration).
- **No new payments.** **No data is deleted**; backups and health polling continue.

### 4.3 A suspension fails closed (decision 28)

A suspension **stays in force** if the file expires, is deleted, or is replaced by an older or junk file. Today the
platform does the opposite (any of those turns every feature OFF, including `suspended_mode`). The platform must
change exactly this (review note 8):

1. **A suspension latch the backend keeps.** When the backend accepts a file with `suspended_mode`, it records
   `suspended = true` with that version (next to `FeatureFileState`). Only a **valid file with a higher version and
   without `suspended_mode`** clears it. An expired, missing, invalid, older or other-client file leaves it set.
2. **A host marker that survives a database restore.** The root installer (§3.6) writes
   `/etc/edtech/features/suspended` (root:root 0644, holding the version) when it installs a file with
   `suspended_mode`, and removes it only when it installs a valid, higher-version file without it. The backend reads it
   through the same read-only mount, so a platform database restore cannot lift a suspension.
3. **The effective state**: suspended if the valid file says so, **or** the latch is set, **or** the marker exists.
   Suspended wins over "no valid file".
4. **The pages and gates** of §4.2: the student page, the read-only staff mode, the banner, payments refused.
5. **Tests** in the throwaway-server container: suspend, then expire, delete, replace with junk, replace with an
   older valid file, restore the database: still suspended. A valid higher un-suspension file: un-suspended.

What still lifts it: root on the server (removing the marker and the file and editing the database). Root on a client
server is outside this design's protection, as everywhere else.

### 4.4 Timing, failure and audit

- **Timing (owner, 17 Dec):** a suspend is signed after its 15-minute hold, or as soon as a second Owner's approval
  verifies; an un-suspend is signed at once and the delivery tick sends it like a file released from a hold. The
  "one at a time" rule still applies to both: a new suspend or un-suspend waits until the signer has decided the last
  one, which for an un-suspend is its next run (seconds). The client's pending alert says which of the two it waits for.
- If delivery fails, the client shows **"suspension pending"** with an alert, and the panel retries. It reports a
  suspension as done only on the installer's `installed` result and, once §3.6 (2) exists, the server reporting
  `suspended: true`.
- Audit: `client.suspended` / `client.unsuspended` (reason, file version, actor), plus §3.7's file events. As built:
  the reason's text is never audited (`reason_given`; the text stays on the signing request and in the Owners'
  notice), and the file version, known only after the signer's hold, is in `features.file_signed` (same request id)
  and in `client.suspension_confirmed` (request, kind, file version) when every server installed it. A second Owner's
  early approval is `features.suspend_approved` (approver, requester, request, the hold's start, `reason_given`), and
  `features.file_signed` then names the approver; one the signer refuses is `features.hold_approval_refused`.

## 5. One-click deploy of a tagged release (C1)

### 5.1 The flow

A guided screen over the deploy flow of WORKFLOWS.md §2:

1. **Deploy** on a client: only releases it may receive (decision 7's pin, decision 23's eligibility, P10's signed
   `release.json` listing the client, P5: not older than the running version).
2. The pre-checks of WORKFLOWS.md §2.2 at once, as a checklist, plus **the features check** (§3.8 item 5): a confirmed
   file with 10 or more days left.
3. A **dry-run** starts automatically; its gate result is shown.
4. **Confirm** (typed for a `live` client) with a step-up; the second approval of decision 15 when it applies.
5. deploy.sh does the pre-deploy backup, the image checks, the features guard, the migration gate, the switch, the
   verification and the **automatic rollback** (platform:DEPLOY_SCRIPT.md). Each step line shows as it arrives.
6. Verify (WORKFLOWS.md §2.4) and the final state from the exit-code map (§2.5), with its alert.

Permissions: `deploy.uat` / `deploy.live`, `deploy.approve`; none in a business role (decision 21).

### 5.2 How the panel learns the result

The JSON lines and the exit code over the SSH session (WORKFLOWS.md §2.4). A lost session is `unknown`, then the
reconcile rules. The verification is always the detailed health probe reporting the target version.

**The registry pull password** (review note 13) is created for one deploy and revoked when the result line arrives,
when the deployment becomes `unknown`, or at the latest `2 × HEALTH_TIMEOUT` + 15 min after the run started, whichever
comes first.

### 5.3 Platform prerequisites

- **P2** (the backup status file reported by the agent, decision 33), for the "backup fresh" pre-check.
- **P4** (deploy.sh prints its own sha256).
- **P5** and **P10**: required before the first `live` client (PHASES.md gate). P10 puts a second item on deploy.sh's
  stdin after the registry token (today one line); **P10 defines that framing** (review note 13), and the panel
  follows it.
- The features guard (§3.8 item 5).

### 5.4 Audit events (review note 12)

`deployment.requested`, `deployment.approved` / `deployment.approval_bypassed` (decision 15), `deployment.started`,
`deployment.finished` (state, exit code, running version), `deployment.reconcile_requested`,
`deployment.pull_password_revoked` (no password). The step lines are stored as `DeploymentStep` rows, not in the
audit log.

## 6. Alerts (M3) and the monitoring base (M1)

### 6.1 One alert model

An `Alert` row: subject (server, client or the panel), kind, severity (`info`, `warning`, `critical`), a dedup key,
opened_at, last_seen_at, resolved_at, acknowledged_by/at. **Opening, acknowledging and resolving are audited**
(`alert.opened`, `alert.acknowledged`, `alert.resolved`; review note 12). Channels (decision 12): in-app and email for
every alert, **Telegram for critical only**; a resolve message when it clears. Muted during a deploy and in
`maintenance`, **except features alerts, which are never muted** (decision 30). Alert texts name the client and server
and the condition; they never contain a secret, a token, a key or a student's personal data.

### 6.2 The signals

| Signal | Source | Rule → alert |
| --- | --- | --- |
| server health | HTTPS probes (SERVER_CONTRACT §10) | 3 failures → `down`, critical; version mismatch → `degraded`, warning; TLS < 14 d warning, < 3 d critical |
| backup freshness | the agent's report (decision 33; observability.md §6.1) | `ok: false` → critical; newest ok nightly > 26 h → critical; off-site not ok 48 h → critical (WORKFLOWS.md §9) |
| deploy result | §5.2 | the exit-code map (WORKFLOWS.md §2.5); exit 10, 21 and the features guard critical |
| "succeeded with warning" | the `prune` step's `status: "warning"` | warning; two in a row on one server → critical (WORKFLOWS.md §8) |
| features renewal | §3.6 | renewal not succeeded (not confirmed within 1 hour of reaching 10 d left) → **critical (Telegram)**; still not succeeded at 3 d left → **critical (Telegram)**; expired → critical |
| features delivery | installer result, detailed health | refused or not confirmed 10 min after delivery → critical; server reports invalid → critical; restore hold → critical |
| suspension pending | §4.4 | critical |
| release integrity | `integrity_alert` | critical |
| audit anchor | a scheduled Telegram message with the chain head | not an alert; a heartbeat of the audit log |

### 6.3 The monitoring base (M1)

A `ServerHealth` row per server (state, since when, last probe of each kind, last version seen, last backup signal,
features version and days left as the server reports them) updated by the pollers, and an append-only `HealthSample`
table kept 30 days. Pollers run in `worker`, HTTPS only, through one small `probes` module with an import-linter
contract. Nothing here needs SSH.

**Superseded (decision 33, 2026-12-06):** the monitoring base, the health and backup rows of §6.2 and the per-server
status pages are redesigned in [observability.md](observability.md): the inventory, the external probe (kept, IP
only), a reporting agent on each server that pushes to the panel, storage, thresholds and the pages. The detailed
health probe with `X-Health-Token` is retired.

## 7. Order of work (decision 31)

### 7.1 Platform first (the platform repository's own PRs)

1. **The module inventory and the core set** (§3.8 items 1–2).
2. **The deploy.sh features guard** (§3.8 item 5), in a release before the gating release.
3. **The `features install` dispatcher command and its verifying installer with its floor** (§3.6), and the
   features state and installed envelope in the token-protected health answer (§3.6 (2)).
4. **Fail-closed suspension and the suspended pages** (§4.2, §4.3), and the "no valid file" pages (§3.8 item 4).
5. **Module gating** (§3.8 item 3), deployed only after every server has a valid file (§3.8 item 7).
6. **P2**, **P4**, **P5**, then **P10** with its signing environment (gate before the first live client).
7. Optional: a key id and a list of accepted features keys (§3.2); the catalog in `release.json` (§3.5).

### 7.2 Panel PRs (one task per PR, in this order)

| # | PR | Needs | Server access? |
| --- | --- | --- | --- |
| 3a | **Alert model and channels**: `Alert`, in-app + email + Telegram (critical), dedup, acknowledge, resolve, audit; the audit-anchor message | — | no |
| 3b | **Monitoring base**: replaced by [observability.md](observability.md) §8.2, PRs O1–O5 (inventory and probe, ingest, rules, status pages, business section) and the platform's A1–A5 | 3a | O2b only |
| 3c | **Backup freshness**: now part of observability O3 (the rules on the agent's backup values; no heartbeat endpoint, decision 33) | O2, P2 | no |
| 3d | **Features signer and packages**: `signer` container and `SIGN_KEK`, the key host command, `Package`, `FeatureFile`, versioning, re-validation, renewal logic, holds and the `features_hold` host command (holds exist from the first signing; their release ships in 3h), the catalog, `features.manage`, the package and days-left screens, the shared test vector; signing only, no delivery. Split: **3d-1** packages, record only (#48, done); **3d-2** the signer ([signer.md](signer.md), decision 36), before 3h | 3a | no |
| 3e | **The SSH channel**: `remote` (`deploy`, `dry_run`, `bootstrap`, `install_features`), ssh-worker, `ServerCredential` with its guard exception, host-key pinning, the argv corpus | platform 7.1 item 3 | yes |
| 3f | **Deploy engine**: jobs, deployments, pre-checks (incl. features), dry-run, approval, run, exit map, verify, reconcile, pull-password revocation, deploy alerts | O1 (was 3b); O2/O3 for the reported version and backups; 3e, P4, P5 | yes |
| 3g | **One-click deploy screen** over 3f | 3f | yes |
| 3h | **Features delivery**: delivery through 3e, confirmation, the renewal task, the release of holds, features alerts, `features_renew` | 3d, 3e, platform 7.1 item 3 incl. §3.6 (2) | yes |
| 3i | **Suspension**: `clients.suspend`, the status transition (including a suspend or un-suspend that restores agreement when the status already shows the target, §4.1), suspension pending, audit | 3h, platform 7.1 item 4 | yes |
| 3j | **P10 integration and the go-live transition** | 3f, P10 | yes |

3a to 3d need no server and start after this design merges.

Rows 3b and later: monitoring, the alerts on server data, the status pages and the platform's agent follow
[observability.md](observability.md) §8 (decision 33). 3c's backup rules move into O3 and read the agent's report; 3f
reads the reported version and backups and mutes O1's alerts during a deploy.

## 8. The decisions (Moataz, 2026-12-05)

Recorded in DECISIONS.md as decisions 25 to 32:

- **25** Server access: SSH push, one key per server, forced command only (deploy, install the features file),
  host-key pinning; a written exception to decisions 17/20 for the encrypted per-server keys. The pull agent is
  dropped.
- **26** Signing key: K1 (the vault, a `signer` worker), step-up and audit for every signing; the T5 risk accepted.
- **27** Features: any holder of the features permission, whatever the role; no second approver; step-up and audit.
- **28** Lifetime: 30 days, renewed at 10 days left, Telegram at 10 and 3 days; a suspension fails closed.
- **29** A suspended platform: students see a suspended page; staff read-only with a banner; no new payments; no
  data deleted.
- **30** Every module behind flags; packages; the whole-platform consequences (renewal critical, the deploy.sh
  guard, the file before first start, package and days left in the panel).
- **31** The order of §7; the §0 readings confirmed; X1 dropped.
- **32** Confirmations: (A) choosing a client's package is a business function; (B) a 24 h wait when
  `features.manage` or `clients.suspend` is granted, once per grant; (C) the Admin role holds `clients.suspend`.

### Re-verify notes on the decided design (PR #25), and where each is answered

| Note | Answered in |
| --- | --- |
| 1 `suspended_mode` if and only if suspended | §3.4, §3.5 |
| blocker of the PR #26 re-verify: a hold release could lift a suspension | §3.5 (refused on a mismatch; only an explicit §4 action settles it) |
| 2 where a hold release takes its set | §3.5; a hold release is refused on a `suspended_mode` mismatch (§3.5, the "would add or drop" rule and the hold-release refusal) |
| 3 renewal after a panel restore | §3.5, §3.6, deploy/RESTORE.md step 8a |
| 4 a forged address or pin; a hold after pin changes | §2.1 |
| 5 the installer's version floor | §3.6 |
| 6 the catalog for a new server | §3.5 |
| 7 Admin holds `clients.suspend` | §3.3; SECURITY_AND_PERMISSIONS.md §6 (decision 32 C) |
| 8 ARCHITECTURE.md: `remote`, the signer, `SIGN_KEK` | ARCHITECTURE.md §2, §5 |
| 9 SECURITY_AND_PERMISSIONS.md: `SIGN_KEK`, the T6 row | SECURITY_AND_PERMISSIONS.md §1, §3 |
| 10 the RUNBOOK pointer; the offline-copy list | §3.2 |
| 11 the bootstrap key | §2.1 |
| 12 the 24 h grant wait | §3.3 (decision 32 B) |
| 13 one step-up for a bulk action | §3.3 |
| 14 the deploy-blocked window; Break-glass | §3.8 item 5 |
| 15 one alert wording | §3.6, §6.2 |

### Review notes on the proposal, and where each is answered

| Note | Answered in |
| --- | --- |
| 1 installer must verify | §3.6, §2.2 |
| 2 T5 can produce any file | §3.2; SECURITY_AND_PERMISSIONS.md §1 (accepted, decision 26) |
| 3 renewal source | §3.5 |
| 4 panel restore | §3.5 (holds) |
| 5 agent `seq` | no longer applies: the agent is dropped (decision 25) |
| 6 equal version | §3.6 |
| 7 renewal confirmation | §3.6 |
| 8 suspension lapses | §4.3 (fails closed, decision 28); under SSH push no outbound path can be blocked by the server, and a blocked panel is §2.2's "panel down" |
| 9 key generation, `SIGN_KEK` backup, instruction key | §3.2; the instruction key went with the agent |
| 10 before P5/P10 | §2.2 |
| 11 the 24 h wait; scope | §3.3 |
| 12 audit events; alert texts | §2.4, §3.7, §4.4, §5.4, §6.1 |
| 13 stdin framing; pull password lifetime | §5.2, §5.3 |
| 14 key binding | §2.1 (host key and address) |
| 15 format details | §3.1 |
| 16 platform delivery | §3.1, §3.6 (checked at `b34984d`; `e146a6b` was already in `f630bdb`) |
