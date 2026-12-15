# GAP 11b: the first gated deploy of a fresh server (status: accepted, 2026-12-15)

Decision (Supervisor, 10 Dec 06:25): a server with no running release can take its first v1.3.0+ deploy from the
panel, and the panel ships the client's signed features file with it: Owner only, step-up, audited, refused if the
server reports any running version. Servers already running a release (v1.2.0) follow the deploy-day d12 order; this
note gives them no new path. References are to panel `main` and platform `main` unless a PR is named. Approved by the
Supervisor (15 Dec 11:40) with the answers of §8; the freshness signal of §3 (4) was replaced by Platform PR 197
(15 Dec 13:16). Built in the GAP 11b PR (`feat/first-gated-deploy`).

## 1. The problem

- PR #107 makes `gating_keys("v1.3.0")` non-empty (`backend/features/services.py:456`). Then `prechecks.check`
  refuses `features_file_not_confirmed` unless the client's newest **confirmed** file has 10+ days left
  (`backend/deployments/prechecks.py:197-198`, `features/services.py:465-471`).
- A file becomes `confirmed` only through a server's `features install` (`deployments/delivery.py:11-13, 632-650`).
- The platform installer verifies inside the **deployed** backend image. With no `.deploy/current_version` it refuses
  `no_verifier_image`, exit 40 (platform `docs/FEATURES_INSTALL.md:77-83, 225`). So a fresh client server can never
  get a confirmed file, and the panel can never deploy a gated release to it.

## 2. What the platform already does (no platform change is needed)

- **deploy.sh's features gate passes on a first install.** `step_features_gate` runs `manage.py features_gate
  --current "$CURRENT"` (platform `scripts/server/deploy.sh:613-621`). With an empty `--current` it passes: "a first
  install has nothing to lose" (`backend/core/management/commands/features_gate.py:12-16, 83-85`). Exit 15 is
  reachable only with a running version and a newly gated module that has data.
- **The agreed order is already deploy first, then install.** Platform QUESTIONS #162 Q1 was settled as option (c):
  "bootstrap, then the first deploy, then `features install`"; 40 stays, with no root override
  (`docs/FEATURES_INSTALL.md:234-239`). Phase-3 §3.8 item 6 (the panel's) still says the opposite; this note
  replaces it.
- **Between the switch and the install, gated modules are OFF** ("No file = every signed feature OFF",
  `docs/SERVER_CONTRACT.md:181`). On a fresh server that is safe: there is no data and no user yet.
- **The server tells us it is fresh.** Platform PR 197 adds an explicit `"fresh":true|false` to every deploy.sh result
  line, dry-run included. `"previous":"none"` is **not** a freshness signal: an exit-0 dry-run can print it on a server
  that IS running a release (an interrupted first deploy, a first deploy that failed after the switch, or a junk
  `current_version`). `previous` is information only.
- `features install` is a plain dispatch request (`scripts/server/edtech-ops-dispatch:46`); it needs only
  `current_version`, no `in_progress`, and the local image of that version (`FEATURES_INSTALL.md:77-85`). All three
  hold right after a healthy first deploy.

**So the file does not travel in the P10 frame.** Putting it in the frame (`<token>\n<L>\n<L bytes><S>\n<S bytes>`,
PR #101 `remote/services.py:216-230`) or having deploy.sh install it would change deploy.sh's stdin contract and
give deploy.sh root writes to `/etc/edtech/features`, for no gain over the order the platform already agreed. The
file travels as a **separate `features install` step right after the deploy, in the same panel job**.

## 3. "Fresh": the exact test (all must hold; any doubt refuses)

Panel signals, checked at request, confirm, run and again in the ssh-worker (`fresh_server()`, new):

1. `server.status == provisioned` and `server.installed_release` is null (the existing `first` rule,
   `prechecks.py:185-189`).
2. **No release key at all in the agent's report.** Today `reported_version` drops a malformed version to ""
   (`prechecks.py:81-85`), which would read as "nothing runs": fail open. The new test refuses `not_fresh` when
   `ServerHealth.current.detail.release` exists in any form (a version, junk, or a `features` block).
3. No `Deployment` of this server ever reached `running` (any kind, any outcome), and no `FeatureDelivery` to it ever
   reached the installer (`confirmed`, `refused` by the installer, `unknown`, mismatch).
4. **The server's own word** (Platform PR 197, 15 Dec 13:16): a `step:"result"` line with `dry_run:true`,
   `exit_code:0` **and** `fresh:true`, each a strict JSON value (`exitmap.fresh_dry_run`). A missing `fresh` (an older
   deploy.sh) is **not** fresh: fail closed; so is a string (`"true"`), a number or null. `previous` stays information
   only: never a freshness signal. Anything else ends the dry-run `dry_run_failed` / `not_fresh`.

`ServerHealth.first_report_at` is **not** a freshness signal: an agent may report before any release (it is the backup
grace only, `prechecks.py:151`). The last word is the server's: if deploy.sh finds a `current_version` at run time,
it runs its gate with that version and refuses 15 where a module with data is not covered (§6).

## 4. The flow

Panel (an Owner, on a fresh server, a release with `gating_keys` non-empty):

1. The deploy dialog gets `features_file_not_confirmed` plus `first_gated_available` when §3 (1-3) hold and the client
   has a **shippable file**: its newest `FeatureFile`, state `signed` or `delivered`, not a rotation's paired file,
   no `suspended_mode`, signed by the active key, 10+ days left. Else the plain refusal stands.
2. The dialog "First deploy with features file" shows the server, the release, the file (version, sha256 prefix,
   modules, expiry) and the line "This server has never run a release. Gated modules stay OFF until the file is
   installed, right after the deploy." The Owner types the client's slug and gives a step-up, purpose
   **`deploy.first_gated`** (new, `accounts/services.py:40`).
3. `request(..., first_gated_file_id=...)`: `is_owner` or `owner_required`; `prechecks.check(..., first_gated=file)`
   takes the exception only for kind `first`, §3 (1-3) and the shippable file; the `Deployment` row stores
   `first_gated_file` (FK, write-once). Audit **`deployment.first_gated_requested`** (job, server, tag, file id,
   version, sha256).
4. Dry-run as today; §3 (4) is added. Confirm and run as today (`deploy.confirm`, typed slug); the exception is
   re-checked at each step, against the same file id.
5. Server: deploy.sh with the P10 frame, unchanged. Empty `CURRENT`: backup "first install: no dump", features gate
   passes, migrate, switch, healthy; it writes `current_version` and raises `.deploy/features_floor`.
6. On `deployed`/exit 0 the ssh-worker, still holding the server's job, runs `features install` with the stored
   file (new `FeatureDelivery` trigger **`first_deploy`**, linked to the deployment; the busy rule
   `prechecks.py:161-175` lets this one delivery through). It is not a second Owner action: the step-up of step 2
   covered both.
7. The server's installer verifies in the image just deployed (floor 0 → file version) and answers `installed`.
   The existing confirmation (`delivery.py:162-176, 632-650`) makes the file `confirmed` once every server of the
   client in service confirmed it; older files become `superseded`. From then on `confirmed_file_ok` is true, the
   renewal alerts run, and the next deploy needs no exception. Audit `features.file_confirmed` (existing) and
   **`deployment.first_gated_finished`** (outcome, file state).
8. Install refused, lost or mismatched: the deployment still verifies normally; a **critical** alert
   `deployment.first_gated_features_failed` says "deployed, gated modules OFF". The Owner retries with the normal
   delivery (`features.deliver`), which now works because the server has a release. No rollback: nothing has data.

## 5. Panel changes

- `prechecks.py`: `fresh_server()` (§3), the `first_gated` exception (kind `first` only, never `update`/`reconcile`),
  new refusals `not_fresh`, `first_gated_file_not_shippable`, `owner_required`.
- `delivery.py`: a delivery to a server with no release is refused before SSH (`server_has_no_release`), for persons
  and the tick (`_auto_files`, `delivery.py:806-817`). Otherwise an installer 40 could fail the very file the first
  gated deploy must ship (`_fail_if_on_no_server`, `delivery.py:598`). Trigger `first_deploy`; busy exception.
- `exitmap.parse`: keep `fresh` as a strict boolean (Platform PR 197); missing or non-boolean is not fresh. `previous`
  is information only.
- Models: `Deployment.first_gated_file` (nullable FK, PROTECT); a check constraint: set only with kind `first`.
- Step-up purpose `deploy.first_gated`; audit `deployment.first_gated_requested`, `deployment.first_gated_finished`,
  alert `deployment.first_gated_features_failed` (`audit/catalog.py:443-470`).
- Frontend: the dialog and the codes; screenshots for approval before merge.
- Docs: phase-3 §3.8 item 6 (the order), WORKFLOWS §2.2, the prechecks table.

## 6. Threat model

| Threat | What stops it |
| --- | --- |
| A non-fresh server pretends to be fresh (lost agent report, a hand-cleared panel record) | Four signals, all needed; the server's own `fresh: true` from the dry-run (a missing or non-boolean `fresh` is not fresh). If `current_version` exists at run time, deploy.sh runs its own gate with it and refuses 15 for any uncovered module with data. A server whose `current_version` was deleted by hand has a root-level problem the panel cannot see; the gate then passes, and data on gated modules would be OFF until the install a minute later (not lost: OFF hides, never deletes). |
| A stolen session uses the exception | Owner only, step-up `deploy.first_gated` used once, the typed slug, audit; the exception never covers `update` or a server with a release. |
| Replay of the request or of the file | The step-up proof is single-use; the file id is pinned on the row and re-checked at every step; the server's floor refuses an older version (20) and an equal one that differs (21) (`FEATURES_INSTALL.md:215-221`). A second first-gated deploy to the same server is impossible: after step 5 it is not fresh. |
| A stale file | Shippable only with 10+ days left, re-checked in the ssh-worker before SSH; the installer refuses `expired` (19). A file failed or superseded meanwhile is refused. |
| Hold rules for signing | Unchanged. The exception ships only a file the signer already signed; it never asks for a signing. A client's first file signs at once (`docs/design/signer.md:78-85`); a file with `suspended_mode` or a removal is held and is not shippable until signed. A suspended client is refused by `_check_client` anyway. |
| A file signed by another key (a rotation in progress) | Shippable only if signed by the active key and not a rotation's pair. |

## 7. Tests

- prechecks: each §3 signal alone refuses; a junk `release` key refuses; kind `update`/`reconcile` never takes the
  exception; non-Owner, no step-up, a used step-up, a file with < 10 days, failed, superseded, a rotation pair, a
  `suspended_mode` file, another client's file.
- exitmap (Platform PR 197): `fresh` true, false, missing, `"true"` (a string), and a non-zero exit with `fresh:true`;
  only the first is fresh. `previous` (`none`, a version) never decides. A first gated dry-run that is not fresh ends
  `dry_run_failed` / `not_fresh`.
- engine: run `deployed` then install `installed` makes the file `confirmed` and the next deploy passes the plain
  precheck; install refused (40, 19), lost, mismatch give the critical alert and a verified deployment; the busy
  exception covers only the linked delivery; the tick never delivers to a server with no release.
- Remote: the in-process SSH server answers the deploy and then `features install` in one job.
- Audit: the new events carry no token, file bytes or signature.

## 8. Questions, answered (Supervisor, 15 Dec 11:40; item 4 by Platform, 15 Dec 13:16)

1. A client with two servers, one fresh and one on v1.2.0: the file becomes `confirmed` only when both confirm
   (`delivery.py:638`). **Answer: allowed; the v1.2.0 server confirms by the d12 order.** (A person's delivery is
   refused `server_has_no_release` while the fresh server is among its targets: deploy the fresh server first; its
   confirmation then excludes it from the next delivery, which goes to the v1.2.0 server only.)
2. A `live` client is still refused `live_gate_closed` (`prechecks.py:96-100`) until PR 3j. **Answer: the fresh client
   deploys while `uat`; `live_gate_closed` is unchanged.**
3. Should step 6 wait for the deployment's `verified` instead of deploy.sh's `deployed`? **Answer: no; install on
   `deployed`.** The installer's own checks (`current_version`, no `in_progress`, the running image) are stricter.
4. ~~Platform: confirm `"previous":"none"` on a dry-run with empty `current_version` is contract.~~ **Replaced by
   Platform PR 197:** `previous:"none"` is not a freshness signal (an exit-0 dry-run can print it on a server that IS
   running a release). deploy.sh adds `"fresh":true|false` to every result line, and the 4th signal is exactly a
   `step:"result"` line with `dry_run:true`, `exit_code:0` and `fresh:true` (§3 (4)).

**Effort:** M, about 10-14 hours (backend 6-8, frontend 2-3, tests and docs 2-3).
