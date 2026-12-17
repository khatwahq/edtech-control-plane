# Workflows

Platform references: `platform:<file> §n` (repo `edtech-platform-fullstack`, read at `44c8518`, the head of PR #37, merged into main as `12bec79`). Platform changes
this design needs are numbered **P1…P10** in §14; this repository changes nothing there. Decisions:
[DECISIONS.md](DECISIONS.md). Manual procedures: [BREAK_GLASS.md](BREAK_GLASS.md).

## 1. Release → available

`release.sync(tag)` runs after a signed webhook, the daily poll, or "sync now". It is idempotent per tag.

| # | Check | On failure |
| --- | --- | --- |
| 1 | webhook: `X-Hub-Signature-256` valid (constant time), delivery id not seen | 401, audit `webhook.rejected`; no job |
| 2 | tag `^v\d+\.\d+\.\d+$`; GitHub release exists, not draft, not pre-release | `not_deployable` |
| 3 | asset `release.json` ≤ 1 MiB (deploy.sh's bound; its `release.json.sig` ≤ 16 KiB), valid JSON, `schema == 1`, `version == tag`, `stable == true`, `git_sha` 40 hex | `not_deployable` |
| 4 | CI green: implied by 3 (the platform publishes only after the whole `release.yml` passed, platform:RELEASES.md "Stable release"); also check the tag commit's check runs | `not_deployable` |
| 5 | backend digest and ref present; per client in `images.clients`: frontend + dashboard digests | that client is not deployable for this release |
| 6 | `skipped_clients` recorded with their reason | not deployable for them until `build-client` + re-sync |
| 7 | store `release_json` + sha256, images, migrations, changelog | — |
| 8 | `release.mirror` (worker, mirror account) under the mirror rules (SECURITY_AND_PERMISSIONS.md §4.3): re-fetch `release.json` from GitHub itself (never from the `Release` row), accept only `ghcr.io/<platform owner>/<expected repo>@sha256:…` refs, copy each image **by digest** to `registry.<cp-domain>/edtech/…:vX.Y.Z`, read the digest back, compare; never overwrite an existing tag | network: `mirror_state = failed`, warning, retry ×3. Foreign ref, sha256 mismatch with the stored row, or a tag with another digest: refused, critical, no retry |

A changed digest for a published tag is refused, with a critical alert. A customer client is deployed to directly: a
release needs no verification on an internal client first (decision 39, amending decision 3).
Testing on an internal client is our own practice, not a pre-check.

## 2. Deploy (one client)

### 2.1 Request

A user with `deploy.uat` (client `stage = uat`, or a first deploy of a client that is not yet live) or `deploy.live`
(`stage = live`, **including a first deploy on a replacement server** of a live client) picks a client and a version. For an
`internal` (staging) client, `deploy.uat` is enough. A `Deployment` is created in `draft`, then `checking`.

### 2.2 Pre-checks

| Check | Update (`Server.state = ready`) | First deploy (`awaiting_first_deploy`) |
| --- | --- | --- |
| permission | `deploy.<stage>` covering the client, effective (not in a grant delay, not suspended) | `deploy.uat`; `deploy.live` if the client's `stage = live` (replacement server) |
| release | `available`, not withdrawn, client deployable, mirrored (no staging gate, decision 39) | same |
| support policy | never > `pinned_version`; after `ends_on`: `stop_updates` → refused, `keep_updating` → allowed up to the pin (decision 7) | same (a SupportPeriod exists from the contract stage) |
| version | > `current_version` (equal only as a reconcile re-run; older → refused: deploy.sh has no downgrade guard yet, P5) | no current version: skipped |
| migrations | any `incompatible`/`unreviewed` in the releases of (current, target] → blocked; `needs-review` shown | the gate only reports on an empty DB (platform:MIGRATION_POLICY.md); shown, not blocking |
| server files | releases in (current, target] with `has_server_file_changes` need `ServerFileSet` updated (§6) | the bootstrap installed the target's files |
| concurrency | no non-terminal or `unknown` deployment on the server. **Exception**: a reconcile re-run (§2.4) is allowed while the deployment it reconciles is `unknown`/`reconciling`/`needs_human`, and is the only other active one | same |
| server health | `health_state ≠ down`, detailed probe < 10 min old, version = `current_version` | not applicable (nothing runs); the bootstrap verification (§4 step 7) passed < 7 days ago |
| backup | an ok nightly signal ≤ 26 h old (§9). Not required in the first 26 h after `ready_at`: deploy.sh's own pre-deploy backup covers that window. A server **without the agent** (no health row, or the agent never reported) has no backup the panel can see: not refused, but warned (`backup_unverified_no_agent`, in the deploy dialog), the deployment keeps it (its page shows the backup line as a warning, not a pass) and the run's `deployment.started` event records it. A server with the agent and no fresh backup is refused | not applicable: no data yet; deploy.sh still makes its pre-deploy backup. A server without the agent shows the same warning |

**Features file** (design/phase-3.md §3.8 item 5): a release that gates modules needs the client's newest confirmed
file with 10 or more days left (`features_file_not_confirmed`). **The first gated deploy of a fresh server**
([design/first-gated-deploy.md](design/first-gated-deploy.md), GAP 11b): only a server that runs a release can
confirm a file, so an Owner may ship the client's signed file with the first deploy of a fresh server (one server,
the client's slug typed, step-up `deploy.first_gated`). That row is then replaced by: `owner_required`;
`first_gated_not_needed` (the release gates no module: a plain first deploy does); `not_fresh`
(the server is `provisioned` with no installed release, its agent's last report has no `release` key at all, none of
its deployments ever ran and no delivery to it ever reached the installer; and its dry-run's result line says
`dry_run: true`, `exit_code: 0` and `fresh: true`, strict booleans, or the dry-run ends `not_fresh`); and
`first_gated_file_not_shippable` (the client's newest file, signed or delivered, signed by the active key, not a
rotation's pair, no `suspended_mode`, 10 or more days left). The deploy dialog offers it only when the refusal says
`first_gated_available`. Right after the run ends `deployed`, the ssh-worker installs the file in the same job
(`features install`, a `first_deploy` delivery); an install that does not confirm is a critical alert ("deployed,
gated modules OFF") and the deployment still verifies normally. A delivery to a server with no release is refused
before SSH (`server_has_no_release`).

A reconcile re-run (§2.4) runs the permission, release and support-policy rows again (a release withdrawn, under an
integrity alert, no longer mirrored for the client or now above the pin is refused) and the server's own checks
(state, host key, SSH key); it skips the version, migrations, health, backup and features rows (deployments.prechecks
`check_reconcile` says why).

The first deploy has no previous version. A failure after the switch therefore gives exit 21 (`needs_human`). On a fresh server the
human re-runs the deploy after fixing the cause; there is no data to lose. Whether `--dry-run`'s preflight passes on a
freshly bootstrapped server before any stack ran is **unverified**: test it in phase 5.

**Migration gate.** Today `--dry-run` runs only `preflight` and prints the rest as `planned`; it does not run `release_gate`.
So the control plane blocks from `release.json` before the run, and deploy.sh's gate (exit 13) is the second line. P9 proposes a
dry-run that also runs the read-only gate.

### 2.3 Dry-run, confirmation, approval

1. `deploy.dry_run`: `ssh edtech-ops@<server> deploy vX.Y.Z --dry-run`, stdin closed. Exit 0 → show the plan; ≠ 0 →
   `dry_run_failed` with the mapped reason (§2.5). Dry-run digest = sha256 of its step lines. If it reports a `recover` step
   (an earlier interrupted switch, platform:DEPLOY_SCRIPT.md "Interruptions"), the UI shows it and the deploy becomes a
   reconcile (§2.4).
2. The requester confirms by typing the client slug (step-up).
3. Approval (decision 15, SECURITY_AND_PERMISSIONS.md §6.1 rule 11), recorded in `Deployment.approval_rule`:
   "Live" means `Client.stage = live`, a first deploy on a replacement server included.
   - uat or internal deploys, and first deploys of a client that is not live → `not_required`, queued at once;
   - live with `live_approval = single` → `single_mode`, queued at once, **Telegram alert**;
   - live with at least one eligible approver (`auto`, `always_two`) → `second_person`: an eligible approver within 30 min,
     bound to version + dry-run digest; or, if the requester is an Owner, `owner_bypass` with a written reason + Telegram;
   - live, `auto`, no eligible approver → `single_holder`, with a written reason + Telegram;
   - live, `always_two`, no eligible approver → blocked (Owner bypass only);
   - the requester is under the **approver-removal bar** (they removed, deactivated or re-granted a `deploy.approve` holder in
     the last 30 days): `single_mode` and `single_holder` are not available; `second_person`, or, with no eligible approver, an
     Owner bypass only.

### 2.4 Run, verify, reconcile

**Run.**

1. `deploy.run` (ssh-worker, lock `server:<id>`). The ssh-worker re-validates the deployment
   (ARCHITECTURE.md §3), sets a pull password valid for this deploy only (SECURITY_AND_PERMISSIONS.md §4.3), writes it to stdin,
   closes stdin.
2. Each stdout JSON line → `DeploymentStep` + job log. Non-JSON lines are stored raw and never parsed.
3. Health alerts for the server are muted from the start until 5 min after the result (15–25 s of downtime is expected).
4. The result line + the SSH exit code → state (§2.5). If they disagree, or there is no result line, the state is `unknown`.
5. `Server.current_version/previous_version` are taken from the **result line** (`version`, `previous`). After exit 20, the running
   version is `previous`.
6. At the end, whatever the result, the pull password is revoked.

**Verify** (DATA_MODEL.md §2.3). After `succeeded`, `succeeded_with_warning` and `unchanged` the expected version is the target.
After `rolled_back` it is the previous version. Detailed health every 30 s for 10 min must report `"status":"ok"` and the
expected `"version"`. Then the state is `verified` (or `verified_rolled_back`); otherwise `degraded` + a warning alert. A first
deploy that is `verified` moves the server to `ready`.

**Reconcile** (`unknown`: lost connection, worker died, missing result; or `needs_human`). No automatic retry. It does
**not** depend on a dry-run returning exit 3. Whether a dry-run takes the lock is **unverified**: DEPLOY_SCRIPT.md says the lock
comes after preflight and that a dry-run creates nothing, though the code reads as if a dry-run takes the lock when `.deploy/`
exists.

The control plane can **only** run `ssh edtech-ops@<server> deploy vX.Y.Z [--dry-run]`. It never reads `deploy-log.jsonl`,
`current_version` or `in_progress` on the server; it learns the outcome from health probes and from the JSON lines and exit code
of a re-run (ARCHITECTURE.md §4). Reading those files is for a human (BREAK_GLASS.md §3).

1. Wait and observe for up to 15 min (≥ 2 × `HEALTH_TIMEOUT` + margin). Poll detailed health every 30 s and record each
   (status, version). Since platform PR #37 (merged, `12bec79`), deploy.sh does not stop on a lost session from the switch
   until verify or rollback ends (platform:DEPLOY_SCRIPT.md "Interruptions").
2. Once health is stable for 3 polls in a row:
   - ok at the target → `reconciled: succeeded (unrecorded)`;
   - ok at `current_version` (the previous one) → `reconciled: not switched or rolled back`;
   - not ok, or no stable answer → `needs_human`, critical alert.
3. Either way, the server's state files may be stale (a killed run leaves `.deploy/in_progress`). The control plane offers a
   **reconcile** (a new `Deployment` of kind `reconcile`, `reconciles` = the original, same target, `approval_rule =
   not_required`). It needs `deploy.<stage>` + step-up, no new approval. It is exempt from the concurrency pre-check and the
   one-active-deployment index (DATA_MODEL.md §1); the ssh-worker re-validates it with the reconcile column of ARCHITECTURE.md §3.
   Per platform PR #38 (**merged**, main `0c20455`), re-running `deploy <target>` after a completed rollback is a **new attempt**
   (another switch), so a reconcile always starts with a dry-run, which changes nothing:
   - `deploy <target> --dry-run` reports **`recover`** (an unfinished switch) → run `deploy <target>`: it finishes or rolls back
     that switch first; its result line is authoritative (`unchanged`, 20 or 21).
   - It reports **`unchanged`** (the target already runs) → run `deploy <target>` to have deploy.sh verify it: exit 0 `unchanged`,
     no backup, no switch.
   - Anything else (the earlier run finished with a rollback, or never switched) → **no re-run**. The reconcile closes with the
     observed result (step 2). Trying the target again is a new `update` deployment with all pre-checks and approval.
   - Exit 3 (the earlier run still holds the lock) → wait 5 min, offer the dry-run again.
   The control plane never re-runs automatically, and never after an exit 20 or a finished rollback.
4. If the control plane cannot reach the server at all: BREAK_GLASS.md §3 (read the state by hand).

**Run the deploy again** (FINDING-10). A deployment left `needs_human` (typically exit 21 on a first deploy: on a
fresh server with no agent nothing reports a version, and a reconcile's dry-run finds nothing to finish, so it closes)
may be run again from the panel by an **Owner**, typing the client's slug, with step-up `deploy.confirm`
(`POST /api/deployments/<id>/rerun/`, audit `deployment.rerun_requested`). It is a deployment of kind `reconcile`
(`reconciles` = the original, the same release, server and job) with **no dry-run** (`dry_run_result` = `rerun`),
queued at once and run by the same ssh-worker task as any run: the same `deploy <tag>` command, the same signed frame
on stdin, a new pull password revoked at the end. The worker's re-check reads the Owner who asked (still active,
enrolled, still an Owner, the session live), the reconcile pre-checks, and that the original still needs a person
(locked after the re-run; settled meanwhile → `original_settled`, nothing runs). Then:
- a known end (`succeeded`, `succeeded_with_warning`, `unchanged`, `rolled_back`) settles the original `reconciled` /
  `rerun_<state>`, the re-run verifies as usual, and the client is free once it is final. If the original was a first
  gated deploy and the target now runs (`succeeded`, `succeeded_with_warning`, `unchanged`), its features file was
  never installed: a critical alert says the gated modules are OFF (a `rolled_back` re-run keeps its own warning);
- any other end leaves the original `needs_human` with the re-run's exit code and result (a refusal before anything
  ran changes nothing on it); a re-run that ends `unknown` or `needs_human` itself (or whose worker died) is `closed`,
  so the original stays the one row a person follows. Its alerts stay open.
One active re-run or reconcile per original (the unique index): two clicks give one run.

### 2.5 Exit-code map

| deploy.sh exit / result `status` | Deployment state | Running version after | Alert |
| --- | --- | --- | --- |
| 0 `deployed`, no warning step | `succeeded` | target | info |
| 0 `deployed`, a step `status: "warning"` (prune) | `succeeded_with_warning` (§8) | target | warning |
| 0 `unchanged` | `unchanged` | target | info |
| 0 `dry-run` | dry-run ok | unchanged | — |
| 2 bad arguments | `failed_nothing_changed` | unchanged | warning (a control-plane bug) |
| 3 lock busy | `failed_nothing_changed` | unchanged (another or an interrupted run is active) | warning |
| 4 preflight, or a corrupt `in_progress` marker | `failed_nothing_changed` | unchanged; a corrupt marker → a human decides | warning; critical if the output names `in_progress` |
| 10 backup | `failed_nothing_changed` | unchanged | **critical** |
| 11 images / password / labels | `failed_nothing_changed` | unchanged | warning |
| 12 DB/Redis, `check --deploy`, gate error | `failed_nothing_changed` | unchanged | warning |
| 13 migration gate | `blocked_by_migration_gate` | unchanged, nothing migrated | warning |
| 14 `migrate` failed | `failed_after_migrate` | unchanged images; **some compatible migrations may be applied** | warning |
| 20 rolled back healthy | `rolled_back` | previous | warning |
| 21 rollback failed / no previous | `needs_human` | **unknown** | **critical** |
| 126 dispatcher refused | `failed_nothing_changed` | unchanged | critical |
| 130 before the switch | `failed_nothing_changed` | unchanged | warning |
| 130 after the switch, 255, no result line, other | `unknown` → reconcile | unknown | **critical** |

## 3. Client lifecycle

One record and one timeline from lead to offboarding (decision 13). Stage names, order and SLAs are data; transitions and
checks are code in v0 (DATA_MODEL.md §2.1).

| Stage | Done when | Reminders |
| --- | --- | --- |
| lead / proposal | contact recorded / proposal sent | follow up after 3 / 7 days |
| contract | contract signed, `SupportPeriod` set (after_end, optional pin); `live_approval` starts at `auto` (only an Owner changes it, 24 h delayed: SECURITY_AND_PERMISSIONS.md §6.1 rule 11) | first payment |
| intake | brand assets, domain, content plan | DNS access |
| brand_build | `clients/<slug>/` merged in the platform repo, `build.json` `apiOrigin` set, `build-client` run | — |
| server | `Server.state = awaiting_first_deploy` (§4) | — |
| deploy | first deployment verified, server `ready`, `Client.stage = uat` | — |
| uat | the teacher tests on the final domains, on the same stack | sign-off every 3 days |
| live | sign-off recorded; `clients.go_live` (dangerous, step-up, audited; refused until the image-integrity gate passes, SECURITY_AND_PERMISSIONS.md §4.4); off-site backup verified (platform:SERVER_CONTRACT.md §9.3); `Client.stage = live` (the same stack flips, decision 3; test accounts deleted by the teacher) | restore drill within 7 days |
| support | support period running | renewal 30/14/7 days before `ends_on` |

## 4. Server bootstrap

Goal: the end state of platform:SERVER_CONTRACT.md §2.1. **No password is ever typed or pasted into the control plane, chat, a
ticket or any assistant.** A password is only typed by the owner into the server's own prompt. This differs from the planned
flow in SERVER_CONTRACT §2.1 / C10 (OPEN_QUESTIONS.md Q5).

**A. Access (the owner)**

1. The control plane creates the `Server` (`awaiting_access`) and generates two per-server Ed25519 keys: the edtech-ops key
   and a one-time bootstrap key. It shows both public keys and a one-line snippet (public keys only). **The bootstrap key's 24 h
   deadline starts now** (below). Issue it only when the server is about to be bought or handed over.
2. We buy the server: paste the bootstrap public key into the provider's "SSH key" field. Root has key login and no
   password is ever used.
3. The teacher bought it: the teacher gives access once. The owner logs in as root from their own terminal or the provider
   console, typing the password there only. Then: `passwd` (rotation 1: the new root password comes from the owner's
   password manager), and the snippet creates `deploy` with the owner's key, asks for `deploy`'s new password, and adds the
   bootstrap key to root's `authorized_keys` with `from="<cp IP>"` and the comment `cp-bootstrap-<slug>`.
4. The owner confirms the host key fingerprint from the provider console; the control plane pins it.

**B. Bootstrap job** (`servers.bootstrap`, step-up; **each call notifies all Owners**; one SSH session as root per mode)

5. `bootstrap.sh run <slug> <domain>` from a sha256-checked bundle: platform files from the starting release tag
   (`edtech-ops-setup.sh`, `deploy.sh`, `edtech-ops-dispatch`, compose file, `deploy/*.sh`, nginx templates, `00-default-deny.conf`)
   and our `bootstrap.sh`. Nothing else is sent. Steps print JSON lines.
6. `run`: read-only inspection (stop unless Ubuntu 24.04 x86_64); packages; ufw (`limit OpenSSH`, `Nginx Full`); fail2ban with
   the contract settings, **without** the control plane in `ignoreip`; swap; `Africa/Cairo`; unattended upgrades (Docker
   blacklisted); NTP; `/opt/edtech/<slug>` layout; `.env` and `backend/.env.prod` generated **on the server** (`SECRET_KEY`,
   `DB_PASSWORD` never leave it); the first report token from the control plane on stdin (decision 33; no `HEALTH_TOKEN` or heartbeat key);
   `client-config.json`; backup cron; nginx + catch-all + reload check; certbot when DNS resolves (else the step is `pending_dns`
   and resumable); `edtech-ops-setup.sh --pubkey … --app-dir /opt/edtech/<slug> --backup-dir /opt/edtech/<slug>/backups --from <cp IP>`.
   Records `ServerFileSet` (source `bootstrap`).
7. Checks, one connection each, ≥ 10 s apart: `deploy v0.0.0 --dry-run` → not 126; `id` → 126.
8. **Gate**: the owner confirms a fresh `deploy` login with their key and that `sudo -i` works.
9. `bootstrap.sh harden` (near the end, C10): writes `00-hardening.conf` (`PermitRootLogin no`, `PasswordAuthentication no`,
   keeping `Match User deploy` at the end), `sshd -t`, checks effective settings, reloads, removes the bootstrap key line.
10. The control plane checks that root login with the bootstrap key is refused, destroys the bootstrap key, and moves the server to
    `verifying` → `awaiting_first_deploy`.
11. The owner configures restic in the tmux root shell (its credentials never enter the control plane). Then the first deploy (§2).

**Bootstrap key deadline.** The bootstrap key opens root access (pinned by `from=`), so it lives at most **24 h from issue**, in
every state that holds it: `awaiting_access`, `bootstrapping` (including the wait at the gate in step 8) and `bootstrap_failed`
(DATA_MODEL.md §2.4). Warning alert at +12 h, critical at +20 h.

**Close order: close first, destroy second.** `bootstrap.sh close` connects as root **with the one-time key itself**, so it must
run while that key still exists. From +20 h (with the critical alert), if the server has not finished bootstrap, the control plane:

1. runs `bootstrap.sh close` as root with the bootstrap key, if the host key is pinned (it only removes the bootstrap key line and
   is safe at any point);
2. checks that a root login with the bootstrap key is now refused;
3. only then destroys the private key and moves the server to `bootstrap_closed`.

If `close` fails (no answer, no pinned host key, an error), the key is **kept**, the alert stays critical, and `close` is retried
every 15 min until +24 h. At +24 h the private key is destroyed whatever happened (the installed public key is then useless) and
the server moves to `bootstrap_closed`; if `close` never succeeded, the alert stays critical and the owner removes the line by hand
(BREAK_GLASS.md §4 step 3). A retry of the bootstrap needs a new bootstrap key (new 24 h), installed by the owner as in step 3.
The normal end of a bootstrap (steps 9–10) already follows this order: `harden` removes the line, the refusal is checked, then the
key is destroyed.

The root password after bootstrap is known only to the owner (for the provider console). Root cannot use SSH.

## 5. Updating deploy.sh on a server

The sudoers rule pins deploy.sh's sha256 (platform:EDTECH_OPS.md). Only re-running `edtech-ops-setup.sh` as root updates it.

1. The control plane marks servers whose `ServerFileSet.deploy_sh_sha256` differs from the target tag's file as "deploy.sh outdated".
2. It builds a bundle from the tag (`deploy.sh`, `edtech-ops-dispatch`, `edtech-ops-setup.sh`) with each file's sha256. The bundle
   holds no secrets, so downloading it needs only **`servers.manage`** (audited).
3. The owner runs the manual setup procedure ([BREAK_GLASS.md](BREAK_GLASS.md) §5) with the server's current public key.
4. The control plane runs `deploy <current> --dry-run`; exit 0 = the new script runs under sudo. The owner records the hashes
   (`ServerFileSet`, source `manual`). With P4, the control plane reads them from the preflight output instead.

## 6. Compose file and deploy/*.sh per release (C5)

A change to these files is a major version. Today: the same manual flow as §5, run **before** the deploy of that release; the
"server files" pre-check blocks until it is recorded. P3 proposes shipping them inside the backend image.

## 7. Health polling and alerts

Per platform:SERVER_CONTRACT.md §10: public probes every 60 s, detailed every 5 min (`X-Health-Token`), TLS daily.

| Condition | health_state | Alert |
| --- | --- | --- |
| 3 consecutive failures of one probe (incl. API 503) | `down` | critical |
| detailed version ≠ `current_version` | `degraded` | warning (a hand deploy or a rollback) |
| TLS < 14 days | `degraded` | warning; < 3 days critical |

Muted during a deploy and in `maintenance`; a resolve message when it clears.

## 8. "Succeeded with warning"

deploy.sh returns exit 0 and `status: "deployed"` even when `prune` failed; the `prune` step line has `status: "warning"`. The
control plane reads the **step status** (not the text): `succeeded_with_warning` counts as a success, plus a warning alert
"old images not removed". Two in a row on the same server raise it to critical, because disk usage is invisible to the control plane.

## 9. Backup freshness

Today a failed backup raises nothing, and SSH polling is forbidden (platform:SERVER_CONTRACT.md §10). Decided
(decision 33, replacing the signed heartbeat): `backup.sh` and `offsite-restic.sh` end every run, success or failure,
by writing a status file `{kind, ok, stamp, size, dump_entries}`; the server's checker reads it and the agent reports it
to the panel within about 5 minutes (design/observability.md §2.2). A failed write must never fail the backup.

| Rule | Result |
| --- | --- |
| a signal with `ok: false` | critical at once |
| newest ok nightly > 26 h old, after the first 26 h of `ready` | critical "backup stale" |
| off-site not ok for 48 h | critical |

Until the agent reports backups, an operator records a "backup verified on <date>" entry (`BackupSignal` source `operator`, ≤ 7 days old for the pre-check).

## 10. Support expiry

Daily: reminders 30/14/7/1 days before `ends_on`. On `ends_on + 1`, `after_end` applies: `stop_updates` → the pre-check
refuses with "support ended"; monitoring continues. `keep_updating` → deploys up to the pin. A new `SupportPeriod` lifts the block.

## 11. Payments and subscriptions

Manual records. `past_due` 7 days after `renews_on` without a payment → a reminder. Never blocks deploys by itself.

## 12. Offboarding

1. `clients.archive` + reason; pipeline → `offboarded` only after each step below (each audited).
2. Final backup: the owner runs `deploy/backup.sh` in the tmux root shell; data handed over per the contract.
3. Remove the registry account; revoke the report token.
4. Our server: wipe, `decommissioned`. The teacher's server: the owner removes the edtech-ops access (BREAK_GLASS.md §4 steps,
   one server) and hands over credentials per the contract.
5. The control plane destroys the SSH key and revokes the report token; probes stop; alerts close.
6. Client users deactivated; records kept per retention.

## 13. Control-plane incidents

Fleet key revocation, hand deploys and reading server state by hand: [BREAK_GLASS.md](BREAK_GLASS.md). Audit chain break or
shipping gap: critical alert; an Owner switch freezes all dangerous permissions until reviewed.

## 14. Platform changes this design needs (proposals; nothing changed in the platform repo)

| # | Change | Why | Needed |
| --- | --- | --- | --- |
| P1 | **Merged** in platform PR #37 (main `12bec79`, head `44c8518`): a lost session no longer stops deploy.sh after the switch; `.deploy/in_progress` + recovery on the next run | §2.4 | re-test against `12bec79` with our reconcile flow in phase 2.5 |
| P2 | `backup.sh` / `offsite-restic.sh` write a status file on success and failure that the agent reports (decision 33; replaces the signed heartbeat); a failed write never fails the backup | §9 | before phase 3 |
| P3 | ship the compose file and `deploy/*.sh` in the backend image; deploy.sh installs them | §6 (C5) | phase 6 |
| P4 | deploy.sh prints its own sha256 and the compose file's in the `preflight` output | §5 | before phase 3 |
| P5 | deploy.sh refuses a target older than `current_version` | T6; with option B it also stops the replay of an older signed `release.json` | before phase 3; required together with P10 |
| P6 | deploy.sh verifies image signatures (cosign) against a key pinned at bootstrap | T6 (SECURITY_AND_PERMISSIONS.md §4.4, option A) | **gate before the first live client**, if phase 2 picks A |
| P8 | `deploy` reads a `docker save` stream on stdin | only if there is no registry (OPEN_QUESTIONS.md Q1) | if chosen |
| P9 | `--dry-run` runs `release_gate` (read-only) in a throwaway container of the new backend image, and reports `blocked` with exit 13. With a registry the images are not local at dry-run time, so the dry-run also reads the pull password and pulls them (no switch, no state; prune removes them later) | §2.2: show a blocking migration before the run | before phase 3 |
| P10 | deploy.sh accepts a signed `release.json` on stdin, verifies it (`ssh-keygen -Y verify`, one fixed namespace) with a public key pinned at bootstrap, refuses it unless its version equals the requested `vX.Y.Z` and it lists the server's slug, and pulls and checks images **by the digests it lists**. Ships with P5 | T6 (SECURITY_AND_PERMISSIONS.md §4.4, option B, recommended) | **gate before the first live client**, if phase 2 picks B |

P7 (two stacks per server) is withdrawn: decision 3.
