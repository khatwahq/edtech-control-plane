# Workflows

Platform references: `platform:<file> §n` (repo `edtech-platform-fullstack`, `main` `ea6f31b`). Changes the
platform would need are numbered **P1…P8** in §14; none is made by this repository.

## 1. Release → available

```
tag vX.Y.Z → platform release.yml (CI, images, release.json, GitHub release)
          → GitHub "release published" webhook (HMAC)  ─┐
          → daily poll / "sync now"                     ─┴─► release.sync(tag)  [idempotent per tag]
```

`release.sync(tag)`:

| # | Check | On failure |
| --- | --- | --- |
| 1 | webhook: `X-Hub-Signature-256` valid (constant time), delivery id not seen | 401, audit `webhook.rejected`, rate-limited warning log; no job |
| 2 | tag matches `^v\d+\.\d+\.\d+$`; GitHub release exists and is **not** pre-release or draft | `not_deployable` ("pre-release" / "no release") |
| 3 | release asset `release.json` exists, ≤ 5 MB, valid JSON, `schema == 1`, `version == tag`, `stable == true`, `git_sha` 40 hex | `not_deployable` ("missing/invalid release.json") |
| 4 | CI green: implied by step 3, because the platform publishes the release only after the whole `release.yml` passed (platform:RELEASES.md "Stable release"). Also check the tag commit's check runs via the API as a second signal | `not_deployable` ("CI not green") |
| 5 | backend image has `digest` (`sha256:` + 64 hex) and `ref`; for each client in `images.clients`: frontend and dashboard with digests | that client is not deployable for this release; others are fine |
| 6 | clients in `skipped_clients`: recorded with their reason | not deployable for them until `build-client` runs and a re-sync adds them |
| 7 | store `release_json` + its sha256, `ReleaseImage`, `ReleaseMigration`, changelog | — |
| 8 | (with a registry) enqueue `release.mirror`: copy each image **by digest** from GHCR to the registry, then read the digest back and compare | image `mirror_state = failed`, warning alert, retry ×3 |

The release is then `available`: list with changelog, migrations (with policy) and per-client
deployability. A re-sync of the same tag is a no-op unless `release.json` changed. A changed `release.json` for a
published tag (only `build-client` may add a client) updates the client rows. Any change to an existing digest is
refused and raises a critical alert.

## 2. Deploy (one client)

### 2.1 Request

A user with `deploy.uat` (client `stage = uat`) or `deploy.live` (client `stage = live`) chooses a client and an
available version. The control plane creates a `Deployment` in `draft`, then `checking`.

### 2.2 Pre-checks (all must pass; each result stored in `Deployment.checks`)

| Check | Rule |
| --- | --- |
| permission | `deploy.<stage>` at scope all, or own for this client |
| release | `available`, not `withdrawn`, client deployable (§1 step 5), images mirrored (if registry) |
| support policy | inside a support period → allowed up to `pinned_version` if set. After the end: `stop_updates` → refused; `keep_updating` → allowed up to `pinned_version` if set. **Never a version > pinned** (decision 7) |
| version newer | target > `Server.current_version` (semver). Equal → only as "re-run" (deploy.sh answers `unchanged` when healthy). Older → refused (downgrade guard here, because deploy.sh has none: P5) |
| migrations | the union of `ReleaseMigration` of every release in (current, target]: any `incompatible` or `unreviewed` → **blocked** (dry-run cannot see this, see below). `needs-review` → shown, not blocking |
| server files | if a release in (current, target] has `has_server_file_changes` (major version), `ServerFileSet` must show the new files installed (§6) |
| no other deploy | no non-terminal `Deployment` for this server (DB unique index) and no `unknown` one unresolved |
| server | `state = ready`, `health_state ≠ down`, last detailed probe < 10 min old, `version == current_version` |
| backup | newest nightly backup signal ≤ 26 h old and ok (§9). deploy.sh makes its own pre-deploy backup anyway; this check proves the nightly chain works |

**Note on the migration gate.** `deploy.sh --dry-run` runs only `preflight` and prints the other steps as
`planned`. It does **not** run `release_gate` (platform `scripts/server/deploy.sh`, dry-run branch). So the
control plane blocks on `release.json` data before the run, and deploy.sh's gate (exit 13) is the second line.

### 2.3 Dry-run, confirmation, approval

1. Job `deploy.dry_run`: `ssh edtech-ops@<server> deploy vX.Y.Z --dry-run` with stdin closed (no token).
   Exit 0 → show the plan (steps, "registry login needed", rollback target, prune). Exit ≠ 0 → `dry_run_failed`
   with the mapped reason (§2.5). The dry-run digest = sha256 of its step lines.
2. The requester confirms by typing the client slug (TOTP step-up).
3. **UAT**: queued at once. **Live** (OPEN_QUESTIONS.md Q2): a second user with `deploy.approve`, who is not the
   requester, approves within 30 min, with step-up. The approval is bound to (deployment, version, dry-run
   digest). Owner break-glass: an Owner may approve their own live deploy with a written reason. That sends a critical
   Telegram message and is listed in the weekly report.

### 2.4 Run

1. Job `deploy.run` (queue `ssh`, lock `server:<id>`). Mint a registry pull credential: 15 min, pull only, the
   client's three repositories (OPEN_QUESTIONS.md Q1). Write it to stdin, then close stdin.
2. Read stdout line by line. Each line is JSON → `DeploymentStep` + job log (the SPA streams it). Non-JSON lines are stored
   as `raw` and never parsed further.
3. Mute health alerts for this server from the start until 5 min after the result (platform:SERVER_CONTRACT.md §10:
   15–25 s of downtime is expected).
4. The result line + the process exit code → state (§2.5). If they disagree (for example the result says
   `deployed` but the exit is 255), the state is `unknown`.
5. Post-deploy: detailed health every 30 s for 10 min. It must report `"status":"ok"` and `"version"` = expected
   (target, or previous after exit 20) → `verified`, else `degraded` + warning alert.
6. Update `Server.current_version/previous_version` from the **result line** (`version`, `previous`), never from the request.
7. Audit event + client timeline entry + notification.

**Connection lost** (no result line, SSH exit 255, worker died): state `unknown`, critical alert. **No automatic
retry.** Reconcile:

- check detailed health (version and status);
- run `deploy <same version> --dry-run`: exit 3 = deploy.sh is still running (it holds the lock), so wait and
  repeat; exit 0 = it finished;
- if health shows the target and ok → `reconciled_succeeded`. If it shows the previous version and ok →
  `reconciled_rolled_back`. Otherwise `needs_human`.

Whether deploy.sh survives a dropped SSH session is **unverified**. From reading the code, its `emit` writes to stdout,
and `trap 'exit 130' INT TERM HUP` exits on HUP. So a disconnect between `switch` and `verify` might stop it with no
rollback (P1). Until P1 is tested, the `ssh-worker` uses keep-alives and a 25 min timeout and never drops the session itself.

### 2.5 Exit-code map

| deploy.sh exit / result `status` | Deployment state | Running version after | Alert | Who acts |
| --- | --- | --- | --- | --- |
| 0 `deployed`, no warning step | `succeeded` | target | info | — |
| 0 `deployed`, a step `status: "warning"` (prune) | `succeeded_with_warning` (§10) | target | warning | operator cleans images in a window |
| 0 `unchanged` | `unchanged` | target (already) | info | — |
| 0 `dry-run` | (dry-run job only) ok | unchanged | — | — |
| 2 bad arguments | `failed_nothing_changed` | unchanged | warning (control-plane bug: should never happen) | developer |
| 3 lock busy | `failed_nothing_changed` | unchanged | warning | wait; a hand deploy may be running |
| 4 preflight | `failed_nothing_changed` | unchanged | warning | operator (config, files, Compose ≥ 2.17, `PLATFORM_VERSION` in `.env`) |
| 10 backup | `failed_nothing_changed` | unchanged | **critical** (backups are broken) | operator |
| 11 images / token / labels | `failed_nothing_changed` | unchanged | warning | operator (registry, mirror) |
| 12 DB/Redis, `check --deploy`, gate error | `failed_nothing_changed` | unchanged | warning | operator |
| 13 migration gate blocked | `blocked_by_migration_gate` | unchanged, nothing migrated | warning | developer + owner plan a manual deploy |
| 14 `migrate` failed | `failed_after_migrate` | unchanged images; **some compatible migrations may be applied** | warning | developer; the previous release tolerates them (platform:MIGRATION_POLICY.md) |
| 20 rolled back, healthy | `rolled_back` | previous | warning | developer |
| 21 rollback failed or no previous version | `needs_human` | **unknown** | **critical (Telegram)** | owner, in the tmux root shell (platform:SERVER_CONTRACT.md §7) |
| 126 dispatcher refused | `failed_nothing_changed` | unchanged | critical (the server or the control plane is not what we think) | operator |
| 130 interrupted, 255 SSH error, no result line, any other | `unknown` | unknown | **critical** | §2.4 reconcile |

Note: the prompt's group "4/10/11/12/14 = nothing changed" is not exact for 14 (see the table).

## 3. Client lifecycle (lead → live → support)

One record and one timeline from the first contact to offboarding (decision 13). The stages are data
(`PipelineStage`). The checks are code (DATA_MODEL.md §2.1).

| Stage | Done when | Typical todos/reminders (created from a stage template) |
| --- | --- | --- |
| lead | contact recorded | follow up in 3 days |
| proposal | proposal sent (file attached) | follow up in 7 days |
| contract | contract signed, `SupportPeriod` set (after_end, optional pin) | first payment recorded |
| intake | brand assets, domain, content plan collected | ask for DNS access |
| brand_build | `clients/<slug>/` merged in the platform repo, `build.json` `apiOrigin` set, `build-client` run | — |
| server | `Server` `ready` (§4) | — |
| deploy | first deployment `succeeded` | — |
| uat | client tests; `Client.stage = uat` | UAT sign-off reminder every 3 days |
| live | sign-off recorded, `clients.go_live` by a second person, `Client.stage = live`, off-site backup verified (platform:SERVER_CONTRACT.md §9.3: MUST before live) | restore drill within 7 days |
| support | support period running | renewal reminders 30/14/7 days before `ends_on` |

## 4. Server bootstrap

Goal: the end state of platform:SERVER_CONTRACT.md §2.1. **No password is ever typed or pasted into the control
plane, chat, a ticket or any assistant.** A password is only typed by the owner into the server's own prompt
(SSH client or provider console). This differs from the planned flow in SERVER_CONTRACT §2.1 ("the owner enters the
provider's root password once in the control plane's UI"). See the conflicts in the final report.

**A. Access (the owner)**

1. The control plane creates the `Server` (`awaiting_access`). It generates **two** per-server Ed25519 keys: the
   `edtech-ops` key and a one-time **bootstrap** key. It shows both public keys and a one-line bootstrap snippet.
2. Best case (we buy the server): paste the bootstrap public key into the provider's "SSH key" field at purchase. Root
   then has key login and no password is ever used. Go to step 4.
3. The teacher bought it and has a root password: the teacher gives access once (shares the provider panel, or tells the owner
   by phone). The owner logs in as root from their own terminal or the provider console and types the password
   there only. In that session the owner:
   - runs `passwd`. The new root password comes from the owner's password manager. This is **rotation 1**: the
     teacher's password is now invalid;
   - pastes the snippet (only public keys, no secrets). It creates `deploy` with the owner's public key, asks
     the owner to type `deploy`'s new password (`passwd deploy`), and appends the bootstrap public key to
     `/root/.ssh/authorized_keys` with `from="<cp IP>"`.
4. The owner checks the host key fingerprint in the provider console (or from the snippet's output) and enters it in the
   control plane. That pins it.

**B. Bootstrap job (the control plane, `servers.bootstrap`, one SSH session as root with the bootstrap key)**

5. Upload a fixed bundle built from the platform release tag the server will start on: `edtech-ops-setup.sh`,
   `deploy.sh`, `edtech-ops-dispatch`, `docker-compose.prod.yml`, `deploy/*.sh`, nginx templates,
   `00-default-deny.conf`, and our `bootstrap.sh`. Verify the sha256 of each file on the server. Run only
   `bootstrap.sh <slug> <domain>`. No other command is sent. Its steps print JSON lines like deploy.sh.
6. `bootstrap.sh`: read-only inspection (platform SERVER_INSPECTION_CHECKLIST Part B) → stop if not Ubuntu 24.04
   x86_64; packages; ufw (`limit OpenSSH`, `Nginx Full`); fail2ban (cp IP in `ignoreip`); swap; `Africa/Cairo`;
   unattended upgrades with Docker on the blacklist; NTP; `/opt/edtech/<slug>` layout; compose `.env` and
   `backend/.env.prod` **generated on the server** (`SECRET_KEY`, `DB_PASSWORD` from `openssl rand`; they never leave
   the server). `HEALTH_TOKEN` comes from the control plane on stdin, because the control plane must know it.
   `client-config.json`; backup cron + logrotate; nginx sites + catch-all + reload check; certbot (only when DNS
   resolves to the server, else the step is `pending_dns` and resumable);
   `edtech-ops-setup.sh --pubkey <edtech-ops key> --app-dir /opt/edtech/<slug> --backup-dir /opt/edtech/<slug>/backups --from <cp IP>`.
7. The control plane checks, each over its own connection, spaced out for `ufw limit`:
   `ssh edtech-ops@server deploy v0.0.0 --dry-run` → exit ≠ 126 (preflight 4 is expected); `ssh edtech-ops@server id` → 126.
8. **Gate: the owner confirms** in the UI that they logged in fresh as `deploy` with their key and that `sudo -i` works
   with deploy's password. Without this, turning off root SSH could lock everyone out.
9. **Near the end (C10):** in a last root session the control plane writes `00-hardening.conf` (`PermitRootLogin no`,
   `PasswordAuthentication no`, keeping the `Match User deploy` block at the end of `sshd_config`), runs `sshd -t`,
   checks the effective settings, reloads, removes the bootstrap key line from root's `authorized_keys`, and closes the session.
10. The control plane checks that root login with the bootstrap key is now refused, then **destroys the bootstrap key**
    (crypto-shred). The server goes to `verifying`.
11. The owner sets up restic (`/etc/restic/*`, target credentials) in the tmux root shell. Those credentials never
    enter the control plane. Then the first image deploy (§2), then `ready`.

Root password after bootstrap: known only to the owner's password manager, for the provider console. Root cannot log in
over SSH. Rotation 2 happens if the teacher ever had the new one, and yearly (owner, `sudo passwd root` in tmux).
On failure in step 6 or 9, the server stays `bootstrap_failed` with root key access still open (restricted by `from=`). The owner
decides: retry (the steps are idempotent) or wipe the VPS.

## 5. Updating deploy.sh on a server

The sudoers rule pins deploy.sh's sha256 (platform:EDTECH_OPS.md). Only re-running `edtech-ops-setup.sh` as root
updates it. edtech-ops cannot, and must not be able to.

1. The control plane marks servers whose `ServerFileSet.deploy_sh_sha256` differs from the target release's file
   (from the platform tag via the GitHub API) as "deploy.sh outdated".
2. It builds a bundle (deploy.sh, edtech-ops-dispatch, edtech-ops-setup.sh from the tag) and shows each file's
   sha256. Downloading it requires `servers.secrets` and is audited.
3. The owner, in the tmux root shell: copies the files in, compares sha256, runs
   `edtech-ops-setup.sh --pubkey <current pub> --app-dir … --backup-dir … --from <cp IP>` (it re-pins sudoers).
4. The control plane runs `deploy <current> --dry-run`. Exit 0 means the new script runs under sudo. The owner records
   the new hashes. Until P4 exists, the control plane cannot read the installed hash itself.

## 6. Compose file and deploy/*.sh per release (C5)

deploy.sh deploys images only (platform:SERVER_CONTRACT.md §4.1). A change to these files is a **major** version.

- Today: the same human flow as §5, run **before** the deploy of that release. The pre-check "server files"
  (§2.2) blocks the deploy until it is recorded.
- Proposed (P3): ship the compose file and `deploy/*.sh` inside the backend image (for example `/app/server-files/`).
  deploy.sh extracts them from the **verified** image (labels checked), compares them with sha256 values in
  `release.json`, and installs them after the backup and before the switch. Rollback restores the previous copies
  from the pre-deploy backup. deploy.sh itself still needs §5.

## 7. Health polling and alerts

Per platform:SERVER_CONTRACT.md §10: public probes every 60 s (API body `{"status":"ok"}`, site and dashboard 200
within 10 s), detailed probe every 5 min with `X-Health-Token` (version, checks), TLS daily (> 14 days).

| Condition | health_state | Alert |
| --- | --- | --- |
| 3 consecutive failures of one probe (incl. API 503) | `down` | critical (Telegram) |
| detailed `version` ≠ `current_version` | `degraded` | warning ("a hand deploy or a rollback happened") |
| TLS < 14 days | `degraded` | warning; < 3 days critical |
| 1–2 failures | unchanged | recorded only |

Alerts are muted during a deploy (§2.4 step 3) and in `maintenance`. Recovery closes the alert and sends a resolve message.

## 8. "Succeeded with warning"

deploy.sh returns exit 0 and result `status: "deployed"` even when `prune` failed. Its result `output` then
contains `warning: image prune failed` and the `prune` step line has `status: "warning"`. The control plane detects
the **step status** (not the text) → `succeeded_with_warning`. The deploy counts as successful (version updated,
pipeline moves on), plus a warning alert "old images not removed, disk may fill". The detail shows the prune step output.
A second consecutive prune warning on the same server raises the alert to critical: the control plane cannot see disk usage.

## 9. Backup freshness

Today a failed nightly backup raises nothing: the control plane cannot see backups without a shell, and the contract
forbids polling over SSH (platform:SERVER_CONTRACT.md §10). Proposed (OPEN_QUESTIONS.md Q6, P2): `deploy/backup.sh`
ends every run with an HTTPS POST to `https://hooks.<domain>/hooks/backup/` (`{slug, kind, ok, stamp, size,
dump_entries}`, HMAC-SHA256 with a per-server key, timestamp ± 5 min). It sends on failure too.

| Rule (daily 06:00 and on each signal) | Result |
| --- | --- |
| a signal with `ok: false` | critical alert at once |
| newest ok nightly older than 26 h, or never seen since `ready` | critical alert "backup stale/missing" |
| off-site (`offsite-restic.sh`) not ok for 48 h | critical alert |
| deploy pre-check | needs an ok nightly ≤ 26 h (§2.2) |

Until P2 ships: the check shows "unknown". The pre-check then needs a manual "backup verified on <date>" entry by
an operator, ≤ 7 days old.

## 10. Support expiry

Daily job, per client:

- 30/14/7/1 days before `ends_on`: reminder to the account manager, an Activity, and a todo "renew or confirm policy".
- On `ends_on + 1`: apply `after_end`. `stop_updates` → the deploy pre-check refuses with "support ended on <date>".
  Health monitoring and alerts continue (we still hold the server). `keep_updating` → deploys allowed up to
  `pinned_version` (if set).
- A new `SupportPeriod` (renewal) lifts the block at once. Changing `after_end` or the pin needs
  `support_policy.manage` (dangerous, audited).

## 11. Payments and subscriptions (manual)

Record payment → it links to a subscription or contract, and the subscription `renews_on` moves forward. `past_due` 7 days
after `renews_on` without a payment → a reminder to Finance. It never blocks deploys automatically. Blocking is a
support-policy decision.

## 12. Offboarding a client

1. `clients.archive` + reason. Pipeline → `offboarded` only after every step below is ticked (each audited).
2. Final verified backup: the owner runs `deploy/backup.sh` in the tmux root shell (a deploy re-run of the same
   version returns `unchanged` and makes no backup). The data is handed over as the contract says.
3. Revoke the client's registry account and any open pull tokens. Revoke the backup heartbeat key.
4. Server bought by **us**: wipe (provider), then `decommissioned`. Bought by the **teacher**: the owner deletes
   `/var/lib/edtech-ops/.ssh/authorized_keys` and `/etc/sudoers.d/60-edtech-ops` in a root shell
   (platform:SERVER_CONTRACT.md §2.1 "Revoking"), and hands over root/deploy credentials per the contract.
5. The control plane destroys the server's SSH key and HEALTH_TOKEN (crypto-shred), stops probes, closes alerts.
6. Client users (Teacher Panel) deactivated. Business records kept per the retention policy.

## 13. Control-plane incidents

- **Fleet key revocation** (control plane suspected compromised): for each server, the owner deletes the
  edtech-ops `authorized_keys` in a tmux root shell (§12 step 4). That is 15 manual sessions, about 5 min each. The
  `from=` pin limits use from other IPs in the meantime. A future improvement is SSH certificates with short validity
  (OPEN_QUESTIONS.md Q5).
- **Audit chain break**: critical alert; freeze dangerous permissions (a global switch, Owner only) until reviewed.

## 14. Platform changes this design needs (proposals only; nothing changed in the platform repo)

| # | Change | Why | Needed by |
| --- | --- | --- | --- |
| P1 | **Done upstream (platform `44c8518`, read 2026-12-02, not re-tested here):** deploy.sh ignores HUP/PIPE from the switch until verify/rollback ends, writes `.deploy/in_progress`, and the next run recovers it. §2.4 reconcile still to be rewritten around this (review item j). Original proposal: deploy.sh keeps running when the SSH session drops (ignore SIGPIPE/HUP after preflight, or run detached with `setsid` and stream the log). Add a test that kills the SSH client mid-switch | §2.4: a dropped session might stop it between switch and verify (**unverified**, from reading the code) | phase 3 |
| P2 | `backup.sh` and `offsite-restic.sh` send a signed heartbeat (success **and** failure) | §9 | phase 3 |
| P3 | ship the compose file and `deploy/*.sh` inside the backend image; deploy.sh installs them | C5 / §6 | phase 6 |
| P4 | deploy.sh prints its own sha256 and the compose file's in the `preflight` step output | §5: verify server files without a shell | phase 3 |
| P5 | deploy.sh refuses a target older than `current_version` (unless a `--allow-downgrade` flag the dispatcher does not accept) | T6: a stolen key could downgrade to a vulnerable release | phase 3 |
| P6 | deploy.sh verifies an image signature (cosign, key pinned in `deploy.conf`) | T6: a compromised registry could serve a malicious image | later |
| P7 | two stacks per server (per-stack `deploy.conf`, dispatcher `deploy <stack> vX.Y.Z`, configurable host ports, a `<slug>-uat` client folder) | only if UAT and Live must run **at the same time** (OPEN_QUESTIONS.md Q3) | if chosen |
| P8 | `deploy vX.Y.Z` that reads a `docker save` stream on stdin | only if there is no registry (OPEN_QUESTIONS.md Q1) | if chosen |
