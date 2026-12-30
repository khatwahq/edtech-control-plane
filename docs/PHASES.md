# Phases

In order. A phase starts only when the owner accepts the previous one. Platform changes (P*) are made in the platform
repository by its own PRs; this repository only proposes them (WORKFLOWS.md §14).

| Phase | Scope | Acceptance criteria | Main risk |
| --- | --- | --- | --- |
| **0 Design** | these docs | owner reviewed this PR; [DECISIONS.md](DECISIONS.md) confirmed; open questions Q1–Q5 answered | designing what the platform cannot do yet |
| **1 Skeleton, security, roles** | the Django apps Phase 1 needs (`core`, `accounts`, `rbac`, `audit`, `vault`); the others are created in the phase that fills them, and the import-linter contracts are extended with each new app (amended 2026-12-02, owner-confirmed), SPA shell, CI, `vault`, `accounts` (password + mandatory TOTP, recovery codes, recovery rules, session binding, step-up), `rbac` (catalog v0, dynamic roles, grant, delay and separation-of-duty rules), `audit` (hash chain with a head-row lock; off-host shipping deferred to before the first real use, decision 16), DataTable/dialogs/toasts/route gating, the control plane's own deploy and backups, `recover_owner` command | tests: only the listed endpoints are unauthenticated; no CORS anywhere (no `corsheaders`, no `Access-Control-Allow-Origin`; dev uses the Vite proxy); no `__all__`/unscoped querysets; no grant escalation and no acting on a non-subset user (table-driven tests over role combinations); a dangerous permission added to an existing role stays off for 24 h for every holder and counts as a grant by its adder; the last Owner cannot be removed; a revoked or UA-changed session fails; TOTP and recovery codes cannot be replayed; dangerous permissions stay off during the 48 h wait; secrets never in any API response; shipped audit batches verify off-host; one control-plane restore drill | auth subtly wrong; everything sits on it. Mitigation: an external review of the auth code before phase 2 |
| **2 Fleet and policy** | `releases` (webhook, poll, validation), basic `crm.Client` (with `kind`, `stage`, `live_approval`), **`SupportPeriod` with policy and pin**, `fleet.Server` (manual entry, keys, host key pin), registry decision (Q1) + Zot + mirror under the mirror rules (SECURITY_AND_PERMISSIONS.md §4.3), **the image-integrity decision: option A (P6) or B (P10)** (§4.4 there), release list | a real tag is `available` within 1 min by webhook, and by the poll with the webhook off; a forged signature is rejected and audited; pre-release and no-`release.json` → `not_deployable`; mirrored digests = `release.json`; a `Release` row edited in the DB to point at a foreign image is not mirrored (the worker re-fetches `release.json`), a ref outside the platform's GHCR namespace or repositories is refused, and an existing tag is never overwritten (tested on the real Zot); a client account cannot pull another client's image, and has no usable password after a deploy (tested on the real Zot); the pin/policy check refuses a version above the pin (unit level); `live_approval` can be changed only with `clients.live_approval` (Owner at install, not Admin), every change stays pending 24 h, notifies all Owners and can be cancelled | registry ACL wrong → cross-client image access |
| **2.5 Platform prerequisites** (platform repo) | **P1: PR #37 merged (`12bec79`) and re-tested** with a lost session against our reconcile flow; P2 backup status file reported by the agent (decision 33), P4 hashes in preflight, P5 downgrade guard, P9 dry-run gate | each merged with tests in `scripts/server/tests/run.sh` | platform work blocks phase 3 |
| **3 Engine** | `remote`, `jobs`, `deployments` (pre-checks incl. support policy (no staging gate, decision 39), dry-run, decision-15 approval, run, exit map, verify, reconcile), health polling, alerts, backup freshness, the internal staging server, BREAK_GLASS drills | on the throwaway server, every DEPLOY_SCRIPT exit code maps to the right state (fault injection); a lost session → `unknown` → reconcile re-run, never an automatic retry; a version above the pin is refused end to end; the second-approver rule matches decision 15 (amendments (a) and (b)) in all three `live_approval` modes and every row of the worked cases (SECURITY_AND_PERMISSIONS.md §6.1 rule 11: 1, 2 and 3 people, inside and after the 30-day window, counted from the later of invite and `effective_at`); a live deploy in `single` mode is `single_mode` and sends a Telegram alert; removing, deactivating or re-granting a `deploy.approve` holder alerts all Owners at once, and for 30 days the actor gets neither `single_holder` nor `single_mode` (Owner bypass only when no approver is eligible); a first deploy on a replacement server of a live client needs `deploy.live` and the decision-15 approval; `approval_rule` is set on every deployment (`not_required` only for uat/internal/reconcile and first deploys of a non-live client); a reconcile re-run is accepted while the original is `unknown` (index, pre-check, ssh-worker) and needs no approval; down/up alerts open and resolve once; BREAK_GLASS §6 phase-3 tests pass; first panel deploy on the staging server, then the first client (UAT path), with no 2 weeks of dry-runs (decision 39) | the first automated deploy on a live server |
| **Gate: first live client** | the image-integrity option chosen in phase 2 (P6 or P10) merged in the platform repo and installed on the server. For B (P10), also written down and in place: the signing key stored as a GitHub Actions **environment secret** whose environment has **required reviewers**, and the list of who can trigger a signing; one fixed `ssh-keygen -Y` namespace; signed version and slug checked against the request; **P5 (downgrade guard) shipped with it**; the procedure to rotate and revoke the pinned public key on every server (as root, BREAK_GLASS.md §5). B does not cover a compromised GitHub or Actions (T9) | on the staging server: an image with correct labels but not in the signed `release.json` (or unsigned) is refused by deploy.sh; a genuine signed `release.json` of another version (replay) or one that does not list the server's slug is refused; an older version is refused (P5); a rotated public key is accepted and the revoked one refused; until this passes, the `uat → live` transition (dangerous, step-up, audited) is refused and the control plane refuses any deploy to a client with `Client.stage = live`; `stage` cannot be edited directly, only `uat → live` writes `live` (test) | a compromised worker deploying an arbitrary image (T6) |
| **Revenue** (design: [design/finance.md](design/finance.md), accepted with the owner's answers 2026-12-09, §11 there; FQ14 open) | the `finance` app: versioned contracts and commission terms per contract from a default in panel Settings (no rate in code), the student-band revenue share, the signed monthly transactions report (`edtech-monthly/1`, Ed25519 per server, over the agent's channel), payments recorded by hand, invoices and credit notes, server cost per month, the overdue alert and a suspension **proposal** (a person suspends through 3i), the revenue dashboard. It takes contracts and manual payments from phase 4. **PR split** (§8 there): F0 this note; F1 app, permissions and contracts (no screens, neutral); F2 monthly report ingest (no screens, neutral); F3 server cost history (no screens, neutral); F4 payments (no screens, neutral); F5 finance Settings and invoices (F5a backend; F5b the Settings screen); F6 overdue and the proposal (no screens; days from Settings); F7 the client's finance page (screens); F8 revenue dashboard (screens); F9 invoice delivery as the email body (FQ6 (1)). Platform: M1 report generator, M2 report signing key and sending, M3 refunds if FQ3 wants them | the test vector verifies in both repositories and a changed byte fails; a report with an untrusted key, a reused version with other bytes, an open month or a personal-data key is refused; no rate means no commission line; an issued invoice cannot be changed and `finance_verify_invoices` detects a database edit; a payment with the same kind and reference (ignoring case and spaces) is caught as a duplicate (decision 45); no finance answer carries an amount, cost or margin to a user without its permission (tests per endpoint and permission); nothing in `finance` can suspend a client | a money rule built before the owner decides it; numbers shown to the wrong staff |
| **4 Business** | **CRM for prospective teachers** ([design/crm.md](design/crm.md), accepted with the owner's answers 2026-12-09, §11 there): prospects, pipeline (stages as data, transitions in code), activities, notes, follow-ups and reminders, conversion to a fleet client. PRs: C0 the note; C1 prospects backend (`crm` app, permissions, encrypted contacts); C2 activities, notes, follow-ups backend; C3 list and prospect sheet (screens); C4 board (screens); C5 My follow-ups and in-app reminders (screens; the digest waits for its channel); C6 conversion (screens; no undo, no step-up); C7 pipeline settings (screens; stages editable); C8 retention and erasure (12 months; waits for Q9's legal check). Then, for clients: contacts, notes, todos, reminders, timeline; contracts, subscriptions, manual payments (to the Revenue phase if finance's FQ10 (3) is confirmed) | a client goes from lead to support with one timeline (the client links its prospect's history); stage names/order editable without code; reminders fire once (one digest per person per day, one toast per follow-up); `own` scope hides other clients, and other assignees' prospects, activities and follow-ups (tests per endpoint); a prospect converts once (two concurrent requests make one client); no contact data in a list answer, URL, log or audit event | scope creep into a full CRM |
| **5 Onboarding wizard** | bootstrap (WORKFLOWS.md §4) as a guided flow with its deadline, DNS check, certbot resume, first deploy from `awaiting_first_deploy`, go-live checklist | a fresh VPS reaches `ready` with no password in the control plane, root SSH off at the end, the bootstrap key destroyed; `bootstrap.sh close` runs with the bootstrap key **before** the key is destroyed, a failed `close` keeps the key, alerts and retries until the deadline; a bootstrap key is destroyed 24 h after issue at the latest, in every state (`awaiting_access`, `bootstrapping` at the gate, `bootstrap_failed`), with an alert; each bootstrap call notified the Owners; end state checked against SERVER_CONTRACT §2.1 | lockout or a half-hardened server |
| **6 Fleet operations** | pin management across clients, server-file updates (WORKFLOWS.md §5/§6, P3), release withdrawal | pinned and `stop_updates` clients are listed per release with the reason; a server-file update is recorded and unblocks the deploy | stale server files |
| After: **Teacher Panel** | `portal` API + screens, client users | its own security review | client users seeing other clients' data |

Phase 6 differs from the original brief: deploy-many moved to the Later list after review.

## How this list is kept

New deferred items are added under the heading for when they must be done. The index with triggers also lives
in the project's "Deferred Items Register". Each item keeps the heading it was recorded under ("From ...").

## Before first deployment of the panel

### From: UI overhaul part 1 (recorded 2026-12-04)

Done in the UI-foundation PR: shadcn-style primitives, `DataTable`, toolbar, status tabs, `StatCard`, the collapsible
sidebar and user menu, the Overview dashboard and the Clients page (tabs with counts, instant search, Filter popover,
column choice, sorting, selection with bulk archive/restore, the side sheet with Details / Contacts / Releases). Part 2
(Servers, Releases, Roles with the permission editor as tabs and switches, Staff, Audit) follows. Notes:

- **Sorting orders the page on screen only.** The list endpoints have no `ordering` parameter; with more than one page
  (50 rows), a sort does not reorder across pages. Needed endpoint change: an allow-listed `ordering` on
  `/api/clients/` (and later the other lists).
- **Counts cost one request each.** The status tabs and the dashboard ask the list endpoints with `page_size=1` (five
  requests for the Clients tabs, about fifteen for a full reader's Overview). Fine at today's size; a single
  `/api/summary/` returning the counts per permission would replace them. Sidebar counts are not shown until such an
  endpoint exists.
- **"Needs attention" reads one page of 200** active clients and servers. Beyond 200 it says so ("Checked the first
  200"); a server-side `attention` filter would make it complete.
- **The Clients "All" tab is the server's default list (archived excluded)**; archived clients are under their own tab,
  and `?status=all` in the URL still lists everything.
- **The bundle passed 500 kB** (Vite's warning) with the Radix and TanStack additions. Split per route when part 2 lands.
- **The pin picker inside the sheet is still a native `<select>`**, as are the forms (Client, Contact, Server). They move to
  the Select primitive in part 2.
- Review notes (independent review of PR #21, verdict MERGE, no blocker):
  - After a partial bulk failure the selection stays; confirming again sends the refused clients on the refreshed
    list's version, a second explicit decision but without the change being visible. Drop failed rows from the
    selection, or show what changed, in part 2.
  - The selection bar counts every selected row, while the bulk action keeps only rows matching the tab (archived or
    not); the two can differ if a list ever mixes statuses.
  - Left by the cleanup PR (2026-12-05): the two notes above need a design choice (drop the refused rows or show
    what changed; which count the bar shows). The Overview wording note was fixed there (History).

### From: Deployment readiness (recorded 2026-12-04)

Done in the deployment-readiness PR: `deploy/compose.prod.yml` (gunicorn, worker, beat, postgres, redis, the SPA image
and the edge; only the edge publishes 80/443), the Caddy edge (automatic TLS, HSTS first step, HTTP→HTTPS, 1 MB body
limit, optional IP allowlist), `deploy/env.example`, `generate-secrets.sh`, `check-env.sh`, `backup.sh`,
`deploy/RESTORE.md` and `deploy/RUNBOOK.md`. Still to do before the panel is first deployed:

- The owner follows `deploy/RUNBOOK.md` on the server (steps 0 to 16) and keeps the offline copy of `deploy/.env`.

### From: Phase 2 PR 2b, releases by polling (recorded 2026-12-03)

- Done in PR 2c: the releases page (list with filters, the poll state, "Check now" with the cooldown answer, withdraw
  and restore with the 409 handling, a visible integrity alert).

### From: Phase 2 PR 2a, fleet data (recorded 2026-12-03)

- PR 2c: the fleet pages in the frontend (clients, contacts, servers), including the step-up prompt for
  `servers.set_host_key` and the 409 rebase on a stale `version`, as the Roles and Staff forms do.

### From: RBAC follow-ups after PR 3

- Phase 2 or later adds the default roles beyond Owner.

### From: Review notes on PR 4 (recorded 2026-12-03)

- Open (left by the cleanup PR, 2026-12-05: two possible fixes, a design choice): `details` lists are cut at 200 items; a role assignment of more than 200 roles would record a truncated
  before/after list. Limit role lists to 200 in the serializer, or store a count and a digest beyond that.

## After first deployment

### From: Deployment readiness (recorded 2026-12-04)

- The images are built on the server from a checked-out commit (pinned bases, hashed requirements, `npm ci`). Phase 3
  replaces this with images built by CI and pulled by digest (ARCHITECTURE.md §9).
- The edge serves `cp.<domain>` only; `hooks.<domain>` (the GitHub webhook) and `registry.<domain>` (Zot) are added as
  their own site blocks with those features.
- IPv4 only: no AAAA record, and the edge publishes on `0.0.0.0`. Serving IPv6 needs Docker's IPv6 with real client
  addresses at the edge first (otherwise every IPv6 client would share one address for throttles and the allowlist).
- Redis has no password: it is reachable only on the internal `data` network. Add one (in a config file, not on the
  command line) if anything else ever joins that network.
- beat has no healthcheck (it exposes nothing to probe); the restart policy covers a crash, not a hang. Phase 3's health
  polling can watch the time of the last sweep instead.
- The edge writes no access log (Caddy's default); add one, without query strings and headers, if troubleshooting
  needs it.

### From: Phase 2 PR 2d, clients and servers linked to releases (recorded 2026-12-04)

- The client choices list stops at 500 rows (`truncated` says so, and the Servers page shows a note). If the fleet
  grows past that, add a search-as-you-type picker on the server pages instead of one list.
- The release pickers (pin, installed release) read one page of 200 releases, newest first. Older releases cannot be
  chosen from the picker once there are more; add a search to the picker then.

### From: Phase 2 PR 2b, releases by polling (recorded 2026-12-03)

- The GitHub webhook for releases (it needs the panel's public URL): a signed endpoint on the unauthenticated
  allowlist with a written reason, its signature checked in constant time, the poll kept as the fallback.

### From: Auth follow-ups after PR 3b (recorded 2026-12-03)

- New-session email through an outbox with per-session deduplication, so a queue or mail outage cannot lose it.
- Migration `accounts 0003`: document that a rollback strips digests to 64 characters (credentials minted under a
  later key stop verifying) and measure how long its credential-table updates hold their locks on production data.
- Measure login timing for unknown, inactive, locked and active accounts and record whether it is uniform.

### From: Follow-ups after PR 3d (recorded 2026-12-03)

- The invitation email is sent inside the request after the commit (up to `EMAIL_TIMEOUT`, 10 s); an outbox is a later
  option.
- `update_role` locks its holders' sessions (step 3) without their account rows (step 1): the holders are known only
  under the Role lock (step 2), and locking accounts there would invert the order `set_roles` and `deactivate` use.
  Deadlock interleaving: (1) `update_role` holds the Owner Role and the edited Role and locks holder H's existing
  session S_b; (2) H signs in (H's account row, insert session S_a whose id sorts before S_b) and commits;
  (3) a deactivation of H locks the actor's and H's account rows, then H's sessions by ascending id: it takes S_a and
  waits on S_b; (4) `update_role` reaches `revoke_all(H)`, whose re-scan includes S_a, and waits on the deactivation.
  Fix later with a holder set taken before the Role lock (lock the holders' accounts by ascending id, lock the role,
  re-scan the holders, retry if the set changed), or by revoking only the sessions locked in step 3.

### From: Follow-ups after PR 3c (recorded 2026-12-03)

- The SPA's CSP has no `report-to` endpoint: violations are visible only in the browser console. Add a reporting
  endpoint when the API has a place for it.
- The Permissions-Policy deny-list needs review when browsers add features: a feature not listed keeps its browser
  default. Recheck with `document.permissionsPolicy.allowedFeatures()` in Chrome on the served page (empty on
  2026-12-03).
- `verify-spa.mjs` checks a fixed list and cannot see Chrome's effective policy; the Chrome re-check above stays manual.

## Before first real use

### From: Owner decisions (recorded 2026-12-08)

- **The client lock is one epic** (decision 35): (P1) **3h**, delivery of signed features files over the 3e channel,
  using the panel's server-side signer (design note: PR #50); (P2) the platform's suspended mode (the
  platform builds it); (MAIN) **3i**, "suspend client" in the panel, wiring P1 and P2. Each client's Support WhatsApp
  group link travels with the delivered file, for the staff dashboard's "contact Khatwa Support" alert.
- **Order of the panel's work** (decision 35): the registry PR (decision 34, checks V1–V8 on a throwaway Zot), the
  signer design note (reviewed by the Supervisor, delegated by the owner), the WhatsApp link, the mirror PR, then 3h.
- **Registry outbound hosts** (decision 34, D6): the registry PR confirms the exact redirect hosts behind `ghcr.io` and
  the release-asset download (V8) and writes them into decision 34.

### From: Proxy mode on a shared server, PR #22 (recorded 2026-12-04)

- ~~Proxy mode trusts every local process~~: **done in PR #93** (the secret-header option). Host nginx sends
  `X-Panel-Proxy-Secret: <PANEL_PROXY_SECRET>` (from `deploy/.env`, rendered into root-only site files); the edge
  (`Caddyfile.proxy`) refuses every request without it with 421, before the allowlist or any forwarded header is read
  (never a fallback to the TCP peer, which every local caller shares), and removes it before Django. check-env and
  `update.sh` refuse proxy mode without a good secret. Tested by `deploy/smoke/smoke-edge-proxy.sh` (CI) and
  `smoke-proxy.sh` steps 6 and 7 (a host process without the secret is refused and never counted).
  SECURITY_AND_PERMISSIONS.md §2, "Shared server". On the live shared server the owner applies it once:
  deploy/RUNBOOK-shared-server.md, "The hop secret on an installed panel" (secret, then nginx, then the update).

### From: Deployment readiness (recorded 2026-12-04)

- Run the restore drill of `deploy/RESTORE.md` on the server and record the result (the Phase 1 acceptance item "one
  control-plane restore drill").
- Off-site copies of the database backups: by hand until then (RUNBOOK step 16); an automatic, encrypted copy off the
  server, with its own freshness alert. **Built** (the copy and its drill, off by default): `deploy/scripts/offsite.sh`
  and `offsite-drill.sh`; what remains is under "From: The panel's off-site backups" below.
- Raise HSTS to one year after a week of working HTTPS (RUNBOOK step 17).
- Review NOTEs on the last fix commit of the deployment-readiness PR (fresh-context subagent, read-only):
  - `backup.sh`: a run killed between `ln` and `rm` (or before `ln`) leaves a `.partial.XXXXXXXX` file in the backup
    folder, a hard link to the dump or a half-written one. Retention matches only `control-plane-*.dump`, so these are
    never removed and keep the dump's data on disk (mode 0600) after the dump expires. Clean up stale `.partial.*`
    files older than a day at the start of each run.
  - `RESTORE.md` step 5: after a disconnect `$NEW` is empty (the doc says to retype `R=` but not `NEW=` or `OLD=`). The
    first rename then commits and the second fails, leaving no database under `POSTGRES_DB` (nothing is lost; the live
    data is under `$OLD`). Tell the operator to retype `NEW=` and `OLD=`, refuse to run with either empty, and document
    how to undo a half-done rename.
  - `RUNBOOK.md` step 10: `install` replaces an existing destination, so a rerun in the same second overwrites the
    earlier server-side copy (the same file). Use a no-overwrite copy.
  - `RUNBOOK.md` step 10: `shred -u /home/<your-user>/control-plane-*.env` destroys every file in the home folder that
    matches the pattern, not only the copy just made. Shred the exact printed name instead.

### From: The panel's off-site backups (recorded 2026-12-07)

- **Choose the storage target** (Moataz): until then it is a placeholder (`deploy/restic.env.example`, RUNBOOK
  Appendix A) and the weekly copy by hand of RUNBOOK step 16 stays. Then set it up (RUNBOOK step 16, "Off-site copy")
  and run `offsite-drill.sh` on the server, with the result in the deploy log.
- **Deferred by the owner, an accepted risk (decision 38)**: the panel goes live with no automated off-site backup
  of its database or the signer's encrypted key; the weekly copy by hand above stays, so a loss reaches back about a
  week. The mitigation is that copy, the KEKs in the password manager (Bitwarden, RUNBOOK step 10) and each client
  server's own installed features file. It ends when the target above is chosen (not at Contabo, decision 37(a)) and the first
  backup is restored in a test with `offsite-drill.sh`.
- **Off-site freshness feeds a panel alert** (not built: not trivial). The panel runs in containers and does not read
  the host's cron log; nothing in it knows whether last night's `offsite.sh` ran. Proposal: `offsite.sh` writes a small
  status file (time, exit code, snapshot id; no secret) that a read-only mount gives the worker, and a rule opens an
  alert when the last OK is older than 48 h (the same limit as a client server's off-site rule, WORKFLOWS.md §9).
  Until then, read `/var/log/control-plane-backup.log` (its last line is `offsite: OK ...` or the failure).
- **Deletion by an attacker who is root on the panel's server**: the server holds the bucket key, so it can delete the
  snapshots (prune needs delete rights). A bucket with object lock, or a second, append-only repository, would prevent
  it. Decide with the target.
- **As designed vs as built** (docs/ARCHITECTURE.md "Own backups"): the design said every 6 h and an extra `age` layer
  to an offline public key. Built: nightly (after `backup.sh`) and restic's own encryption only; the retention is the
  designed 7 daily, 4 weekly, 12 monthly. Moving to 6 h means a cron line for `backup.sh && offsite.sh` every 6 h and a
  local retention in hours.
- `offsite-drill.sh` restores with `--no-lock` (it never writes to the repository). A prune running at the same moment
  can remove data the restore is reading: the drill then fails with exit 3, and is run again. Not run at 02:30.

### From: Review notes on PR 2d (recorded 2026-12-04; moved here by the deployment-readiness PR)

The review (Codex, read-only, verdict MERGE) found no blocker. Its notes, not fixed in PR 2d:

- A refused clear is audited under the set action: `set_pin` and `set_installed` record a refusal as
  `clients.pin_set` / `servers.installed_set` even when the request cleared the link. Pick the refusal's action from
  whether the release id is empty.
- The release a link names is looked up by id after a reader-permission check, not through the releases' scoped
  queryset (`for_user`). The same today (release permissions are scope `all` only); use the scoped queryset if release
  visibility ever narrows.
- The release pickers show a failed release request as an empty list: show the error and a retry instead.
- The `withdrawn` attention text says the release was withdrawn "after it was linked here", which is wrong for an
  installed release recorded while already withdrawn: say "This release is withdrawn".
- The 500-client notice on the Servers page sends readers to the Clients page, which a server-only reader cannot open:
  offer a name search on the Servers page instead (the choices endpoint already takes `search`).

### From: Auth follow-ups after PR 3b (recorded 2026-12-03)

- Bind a step-up proof to the exact action (method, route and target), not only to its purpose, and spend it only after
  the request has passed validation.
- Encrypt TOTP seeds with a key derived independently from the key ring (HKDF per purpose), not with the ring entry.
- `recover_owner` when another Owner exists but is suspended: today that Owner blocks host recovery even though they
  cannot perform the in-app reset.

### From: Skipped by PR 5, frontend basics (recorded 2026-12-03)

PR 5 is frontend only and uses only endpoints that exist. Done: the audit log page (`/audit`), "My account and
security" (`/account`; `/account/security` redirects there), the home page from `GET /api/me/`, a 404 page, route error
boundaries, list skeletons, and the test that Redux DevTools stay off in production builds. Skipped, because the API
has no endpoint for it:

- **Change password while signed in**: there is only the reset link (`/api/auth/password-reset/`). The account page
  points to "Forgot password". Needs an endpoint that asks for the current password and a step-up, and ends the other
  sessions.
- **Sign out all other sessions at once**: no endpoint; each session is signed out on its own.

### From: Deferred by PR 4, the audit chain (recorded 2026-12-03, decision 16)

- **Before the first real use**: ship the audit log off the host to an object-lock (compliance mode) bucket with a
  put-only credential (`audit.ship`, `AuditShipment`), and the nightly comparison (SECURITY_AND_PERMISSIONS.md §7).
  Until then the owner stores `audit_anchor` lines off the server.

## Phase 3 (engine)

The phase 3 design (server access, signed features and packages, suspension, one-click deploy, alerts) is
[design/phase-3.md](design/phase-3.md), decided by the owner on 2026-12-05 (decisions 25 to 32). Its §7 is the order of
work; PRs 3a to 3d need no server and start first. The platform-side prerequisites (§7.1) are the platform
repository's own PRs: the module inventory and gating, the deploy.sh features guard, the verifying `features install`
command, fail-closed suspension.

### From: the client's support WhatsApp group link (recorded 2026-12-08)

`Client.support_whatsapp_url` (https://chat.whatsapp.com/<invite code> only, `clients.manage` on the client's
version, audited as set or cleared without the link; SECURITY_AND_PERMISSIONS.md §6.2k). Nothing calls WhatsApp.

- **Done: it travels in the signed features file.** The signer adds it as the top-level payload field
  `support_whatsapp_url` when it is set and valid at signing time, and omits it otherwise (design/phase-3.md §3.1), so
  the client's staff dashboard can show "contact Khatwa Support" (the platform's part, OPEN_QUESTIONS.md Q12, is on
  platform main). A changed link reaches a server with the next file signed for the client (a signing, a suspension
  or the renewal). It stays out of the audit log, log lines and task arguments.

### From: PR 3f, the deploy engine (recorded 2026-12-08)

Built: `deployments` (jobs, deployments, parsed steps, the ssh-worker's event outbox), the pre-checks with stable
refusal codes, the dry-run and the run through `remote.deploy_jobs`, the exit map (platform deploy.sh at `65b510a`,
exit 15 included), confirmation, verify, reconcile, the deploy window's mute, the deploy alerts and the API for 3g.
Left:

- **P4 (not shipped by the platform): image digests in preflight.** deploy.sh's preflight prints no sha256 per image,
  so the engine cannot compare what the server pulled with `ReleaseImage.digest`. When P4 ships, map the new step and
  refuse a mismatch.
- **P5 (not shipped): deploy.sh's own downgrade guard.** The panel refuses a downgrade (`downgrade`, from the higher of
  the recorded and the reported version); deploy.sh only checks the features floor (exit 4). When P5 ships, map its
  exit code.
- **P10: signed `release.json` on stdin (the panel's side built, GAP 8).** The platform shipped it (deploy.sh's
  frame; platform PR 172 and the shared vector of PR 182). The mirror fetches and stores the `release.json` pair, and
  `deploy` and `dry_run` send deploy.sh's frame (the token line, then the two length-prefixed parts; a dry-run's
  token line is empty; an unsigned release: the token line only, as before), proved byte for byte against the
  platform's vector (`tests/remote/vectors/deploy_frame`). Every deploy to a `live` client is still refused
  (`live_gate_closed`) until PR 3j (since built, decision 55: rule 11 and `deploy.approve` are checked, the
  `uat → live` transition exists, and a live deploy is refused only without its go-live record or the other checks of
  SECURITY_AND_PERMISSIONS.md §4.4).
- **Not checkable from the panel today**: the release's migration gate (deploy.sh refuses with exit 13, mapped to
  `blocked_by_migration_gate`) and the server's own files.
- **The features floor**: a release that gates modules (`features.catalog` `gated_since`) needs a confirmed features
  file with 10 days left (`features_file_not_confirmed`); no module is gated today and confirmed files come with 3h.
- **3g: the deploy screen.** The API is `/api/clients/<id>/deployments/` (GET jobs, POST request),
  `/api/deployments/` and `/api/deployments/<id>/` (with parsed steps), and POST `confirm/`, `run/`, `cancel/`,
  `reconcile/` on a deployment. Step-up purposes: `deploy.request`, `deploy.confirm`, `deploy.reconcile`.
  `/api/deployments/` is paged (100 rows by default, `page_size` up to 200) and filtered by `client`, `server`, `state`
  (states, or the groups `active` and `failed`) and `since` (a day); its `summary.failed_30_days` counts the reader's
  failed deployments requested in the last 30 days (narrowed by `client` and `server` only).
- **Scope `own`** for `deploy.uat`/`deploy.live` is not offered (scope `all` only) until "own" is defined.

### From: The follow-ups to PR 3f (#58 review notes; recorded 2026-12-08)

Built: a run with no result (hard-killed, its `finally` skipped) is recorded `pull_access_revoked = false` by the tick
with the critical `deploy.pull_password_not_revoked` alert (one per deployment); a confirmed revoke of the client's
account (a late result of that run, or the client's next run) records it confirmed and resolves the alert, and so
does it for an earlier revoke that was not confirmed. The ssh-worker's claim needs the requester's session (the one
that confirmed, then asked for the run) still live (`requester_session_ended`). Cancel locks the client first. A
reconcile re-run checks the release again (withdrawn, integrity alert, mirrored and built for the client, the pin).
The leak test (tests/deployments/test_leak.py) covers every way a run ends and a server that echoes the password.
Left:

- **The registry sweep cannot confirm a revoke.** `registry.sweep` replaces a stale password's hash but has no
  password to try against Zot, and records nothing in the database. So a not-revoked alert stays open after the sweep
  until a confirmed revoke of the client's account (its next deploy) or a person resolves it after checking the
  registry. To close it from the sweep, the sweep would need a confirmation it can make without the password (for
  example, Zot reporting that it reloaded htpasswd) and an outbox row for the default worker.
- **The session check uses the idle timeout too** (60 minutes): a run that waits longer in the ssh queue behind
  other deploys is refused unless the person's session stayed in use (the 3g screen should keep polling the
  deployment while it waits).

### From: The registry PR, decision 34 (recorded 2026-12-08)

Built: Zot in `deploy/compose.prod.yml`, `deploy/zot/config.json`, the edge's registry host (both modes, and the host
nginx template), the htpasswd writer and the generated access rules in the ssh-worker (`remote.registry`), the reserved
slugs, and checks V1-V7 on a throwaway Zot (`deploy/zot/check.sh`; results in design/registry.md §4). Left:

- **Done in PR 3f.** `remote.deploy_jobs.run` calls `registry.set_password(slug)`, then `services.deploy`, then
  `registry.revoke(slug, password)` in `finally`, in one ssh-worker task, and records
  `deployment.pull_password_revoked` (confirmed or not; not confirmed is a critical alert).
- **V5 on a real server.** deploy.sh's `docker login --password-stdin` and pull against the registry, on the staging
  server, before the first client deploy. The local check could not run docker against the throwaway Zot.
- **V8 on the staging server.** The mirror PR added `ghcr.io`, `pkg-containers.githubusercontent.com` (GHCR layers)
  and `release-assets.githubusercontent.com` (the `release.json` download) to the import-linter contract and the
  network guard, for the worker's `releases.mirror` only. They are from GitHub's docs: the PR sent no request to them.
  To confirm on the staging server with the first mirror (deploy/RUNBOOK.md step 18b): a download that redirects
  elsewhere fails as `redirect`, and skopeo's layer host shows in a failed copy. A different host is a change to
  decision 34 first.
- **A Caddy rate limit, if wanted.** Stock Caddy has none; Zot's limit (20 requests a second over all clients) and its
  CPU cap stand in on a standalone server. A per-address limit needs a Caddy build with the rate-limit plugin (a new
  supply-chain item: owner's call).
- **Zot updates.** The image is pinned by digest (v2.1.24-nonroot); a new Zot release is a PR that re-runs
  `deploy/zot/check.sh` against the new image.

### From: The mirror PR, decision 34 (recorded 2026-12-08)

Built: `release.mirror` (`releases.tasks.mirror_release` on the worker; `releases.mirror` for GitHub and skopeo,
`releases.mirroring` for the rules), the `releases.manage` trigger (`POST /api/releases/<id>/mirror/`), the host
commands `mirror_release <tag>` and `mirror_needed`, `ReleaseImage` and the release's mirror fields, the audit events
`release.mirror_requested`, `release.mirrored` and `release.mirror_refused` and their alerts, skopeo 1.18.0 from
Debian's packages in the backend image, the worker's credentials (`GHCR_USERNAME`, `GHCR_TOKEN`,
`REGISTRY_MIRROR_PASSWORD`; refused in every other service) and the `registry` network, and the mirror's hash
(`REGISTRY_MIRROR_HTPASSWD_HASH`, ssh-worker only) kept in htpasswd at start and on every sync. Tested with GitHub and
skopeo faked; the local check ran Debian's skopeo against local OCI layouts only (its flags, the digest it writes and
reads back, the signature policy), with no registry. Left:

- **The first real mirror on the staging server**, which also settles V8 (above) and Q4 (which GHCR credential
  works): deploy/RUNBOOK.md step 18b.
- **A release whose clients are added later.** The platform's `build-client` workflow rewrites a release's
  `release.json` to add or rebuild one client. Accepted since GAP 8 when the new pair verifies with the pinned release
  key and only that client changed (SECURITY_AND_PERMISSIONS.md §4.3 rule 1; agreed with the platform). A REBUILT
  client the panel already mirrored is built in GAP 8b (§6.2zc): its new images go under `<version>-r<N>` (the version
  tag stays immutable) and an Owner accepts the rebuild before deploys send the new pair. One more client changed on
  top of a pending rebuild waits with a warning (`rebuild_pending_blocks`) until the pending one is accepted.
- **No automatic retry.** A failed mirror opens a warning alert and waits for someone to ask again (WORKFLOWS.md §1
  step 8 planned three retries).
- **Time limit.** A run copies the backend and two images per client, 20 minutes at most per image, inside the
  worker's 30-minute task limit (CELERY_TASK_TIME_LIMIT): with many new clients the first mirror of a release may need
  `mirror_release` from the host, which has no Celery limit.

### From: Phase 3 PR 3d, the package part without signing (recorded 2026-12-08)

**Packages are built; signing is not.** Built: the panel's copy of the platform's feature catalog
(`backend/features/catalog.py`, copied from the platform's `backend/core/features.py` at `61475cb`; **updated by a PR
until P10** puts the catalog in the signed `release.json`, design/phase-3.md §3.5), with a consistency test;
`features.Package` (name, description, catalog keys, archived, a version raised by every change; never deleted);
`features.ChosenPackage`, the package (and its version) or the custom set a client is **meant** to have; the dangerous
permission `features.manage` (step-up purpose `features.manage` for every write; audited); the list of clients on an
older version of a package and the per-client re-apply; the Packages page and the client sheet's "Package" tab.

- **Record only.** Nothing signs, writes or sends a features file, and nothing reaches a server: the chosen package is
  not the installed set. The answer and the UI say "not delivered yet". An import-linter contract keeps `features`
  away from `remote`, `vault`, `monitoring`, `notifications`, crypto and network modules.
- **Done in PR 3d-2 (the signer, backend; decision 36).** The `signer` container (queue `sign`, concurrency 1) and
  `SIGN_KEK`, `features_key` (generate, show, retire, add-external), `SigningKey`, `SigningRequest`, `FeatureFile`,
  `FeaturesHold`, the `SignEvent` outbox chained by `worker`, the sign request and cancel API, versioning, the §3.5
  re-checks, the 1 h hold for risky changes, renewal at 10 days left, `features_hold`, and the shared test vector
  (backend/tests/features/vector/). Still open from it:
  - **TODO(3d screens).** The sign action, the held requests (with the Owner's cancel) and the files on the client
    sheet, with before/after screenshots. The API is in place.
  - **Still open after 3h. The installed payload.** `features.signer.installed_file` still returns nothing: no server
    report carries the installed envelope, only its version, expiry and state. The base of the risky check stays the
    newest **confirmed** file, which 3h's delivery now confirms.
  - **Still open after 3h. Releasing a restore hold** (`FeaturesHold`): needs the installed envelope from the server
    (design/signer.md §5). Until then a held client stays held; `features_hold` releases by hand.
  - **Done in PR 3h. Delivery and confirmation** (`FeatureFile.state` `delivered`/`confirmed`/`superseded`; see
    "From: Phase 3 PR 3h" below).
  - **Done (P-ROT, panel side; backend only).** `features_key rotate --client <slug> | --all` writes `rotation`
    requests. The signer holds each one for 1 h, then signs, in one transaction, the rotation file
    (`edtech-features-rotation/1`, by the `active` key; `features.RotationFile`) and the paired features file (the
    client's current set, by the `next` key), linked to the request. The `next` key signs nothing else. The state
    changes after delivery are built as service functions: `mark_rotation_delivered`, `confirm_rotation`,
    `fail_rotation`, and `finish_rotation` (`next` becomes `active`, the old key `retired`). design/signer.md §6.5.
  - **TODO (after 3h; P-ROT Q7(b)). Delivering a rotation.** Install the pair in one `features install` call, rotation first. Call
    `mark_rotation_delivered` and `confirm_rotation` with the health answer's trusted fingerprint, then the paired
    file's own confirmation; call `fail_rotation` when the install is refused. Call `finish_rotation` once every server
    confirmed. Until 3h, a rotation request ends as a signed pair that nothing delivers, and the client gets no other
    file meanwhile (`rotation_in_progress`): use `fail_rotation` from a Django shell in the signer to free it.
  - **Done in PR 3i. Suspend and un-suspend**: the actions create them (`features.suspension`), and the signer checks
    `clients.suspend` for them (see "From: Phase 3 PR 3i" below).
- **Platform item (decision 36, S-V1). The shared test vector.** The platform must add the same vector to its own
  tests: the public key, `features.json` and `features-one-byte-changed.json` from this repo's
  `backend/tests/features/vector/`, signed by the Ed25519 key whose seed is `sha256(b"edtech-features test vector
  v1")` (re-derived in the test, never committed). Its `verify` must accept the first and refuse the second
  (`bad_signature`). This repo never edits the platform.
- **Platform item (P-ROT, S-V7). The shared rotation vector.** The platform commits **the same bytes** in its own
  tests: the five files of this repo's `backend/tests/features/rotation_vector/`:
  - `old_public_key.txt` (S-V1's key) and `new_public_key.txt`, whose seed is `sha256(b"edtech-features rotation
    vector v1")`, re-derived in the test and never committed;
  - `rotation.json` (signed by the old key, for `vector-client`, issued 1764800000, expires 7 days later);
  - `features-new-key.json` (S-V1's set, re-signed by the new key, version 1764800001);
  - `rotation-one-byte-changed.json`.

  Its `verify_rotation` must accept `rotation.json` and refuse the changed copy (`bad_signature`). With the new key,
  it must accept `features-new-key.json` and refuse S-V1's `features.json`. A features signature must never verify as
  a rotation, nor the reverse. The panel's port of its rules (`tests/features/platform_verifier.py`) follows P-ROT.md
  §4.1's order; when the platform's `verify_rotation` lands, the port is changed to match it exactly.
- **Partly done in PR 3h. Days left, confirmation and the file version** (§3.4, decision 30(d)): the Features file
  tab shows the confirmed file's days left, each server's delivery and what each server reports. **TODO:** the
  clients list shows none of them yet, nor sorts by days left.
- **TODO(3h). Applying creates a signing request.** Today choosing or re-applying a package only records it. When the
  signer exists, a choice becomes a signing request, the client records which package (and version) its current file
  came from, and a bulk re-apply (one step-up, purpose `features.bulk_apply`, §3.3) can be added.
- **Chosen as the most restrictive option, for the owner to confirm**: only holders of `features.manage` read
  packages (no read-only view for other roles); choosing a client's package also needs a client reader; a package may
  hold only released, non-control keys (no `suspended_mode`, no unreleased key such as `vstream_video`); an empty set is
  refused; a package that a client is meant to have cannot be archived; core keys are forced into every package, but
  no catalog key is core today (§3.8 item 2 keeps the core outside the catalog).

### From: Phase 3 PR 3i, suspending a client (recorded 2026-12-08)

**Built (panel half):** the dangerous permission `clients.suspend` and its step-up purpose; Suspend and Un-suspend
(`POST /api/clients/<id>/suspend/`, `…/unsuspend/`: a reason, a step-up, the client's version; the status and the
signing request in one transaction; every Owner told; the critical `clients.suspension_pending` alert with Telegram);
the signer re-checks `clients.suspend` for them; "Suspension pending" / "Un-suspension pending" until every server in
service installed the file and none reports the other state (`deployments.suspension`, `GET
/api/clients/<id>/suspension/`), with the file sent again every hour (`suspension_retry`); `client.suspended`,
`client.unsuspended`, `client.suspension_confirmed`; the status is no longer a plain edit (409 `use_suspend_action`);
the client sheet's badge, note and dialogs. design/phase-3.md §4; SECURITY_AND_PERMISSIONS.md §6.2o.

- **Not built (out of scope):** the platform's suspended mode, latch and marker (P2, §4.3); the support link's delivery
  to the platform (Q12); any platform change; automatic suspension from finance (later, with FINANCE, as a proposal
  only). Until P2 and the installer ship, every server answers 126, so a suspended client shows "Suspension pending".
- **To confirm:**
  - every suspend and un-suspend waits the signer's 1-hour hold (design/signer.md §5, unchanged): the status changes at
    once (deploys stop at once), the file only after the hold;
  - the set is the newest confirmed file's set, else the chosen package (the signer itself uses its verified base);
    a client with neither is refused (`no_features_set`), so a client that never had a package cannot be suspended;
  - a cancelled or refused suspend leaves the status as the action set it: the client stays "Suspension pending"
    until a suspend (restoring agreement) or an un-suspend settles it. Cancelling does not roll the status back;
  - one undecided suspend or un-suspend per client (`suspension_waiting`); a new one is allowed once the last is
    signed, even while its file is still being delivered;
  - the explicit Owner-picked set of §3.5 for a held client with no verified installed payload is not built: the §4
    action signs the set above;
  - restoring an archived client brings it back `suspended` when its last action was a suspend; an archived client's
    pending alert is resolved (nothing is delivered to it);
  - the action's alert keeps its first text while open; the reading (and the sheet's note) says why it is pending.

### From: Phase 3 PR 3h, features delivery (recorded 2026-12-08)

**Built:** `remote.install_features` (`features install`, the file on stdin); `deployments.FeatureDelivery` (one per
file and server; queued, running, confirmed, refused, unknown, failed) and its `DeliveryEvent` outbox; the Deliver
action (`features.sign`, step-up `features.deliver`); automatic delivery of a renewal (retried hourly until confirmed,
the same bytes) and of a file signed after its hold; the renewal alerts (1 h after the 10-days point, at 3 days left,
expired); `features_renew <slug>` and `features_key mac-retired <fingerprint>`; the Delivery column on the Features
file tab. The deliveries live in `deployments` (the jobs and pre-checks the deploy engine already has).

- **Not built (out of scope):** delivering a rotation file with its first new-key file in one call (P-ROT Q7(b), and
  §6.4 step 2's install over SSH); the support WhatsApp link's delivery (platform Q12); any platform change.
- **To confirm:** the installer's refusal reasons (shown as sent); the server's report of its file (today
  `release.features` in the agent's report, read in both shapes, and absent on most servers); a file confirmed only
  once every server in service confirmed it; a file is `failed` only once an installer refused it and every server in
  service has answered that it does not hold it (none confirmed, queued, running, unknown or mismatched), or it
  expired unconfirmed; a renewal re-signs the newest confirmed file's set and is refused (`newer_file_removed`) when a
  newer failed file left a module out of it; the server's report (no sha256) confirms only a lost delivery of the
  client's newest deliverable file, never on a server that mismatched it, and closes no mismatch alert.

### From: Phase 3 PR 3e, the SSH channel (recorded 2026-12-07)

**3e is done** (`install_features` came with 3h). Built: `remote` with exactly `deploy`, `dry_run` and `bootstrap`; the
`ssh-worker` (own container and Celery queue `ssh`, the only holder of `SSH_KEK`); `fleet.ServerCredential` with the
credential guard's one named exception; per-server Ed25519 keys (`manage.py ssh_key`, in the ssh-worker); host-key
pinning that fails closed with the critical alert `server.host_key_mismatch`; the 1-hour hold and the Owner's revert;
the bootstrap key's fixed command and its 24 h destruction by beat; the argv corpus; a throwaway-container SSH test
(docs/DEVELOPMENT.md).

- **Done in PR 3h: `remote.install_features`** (decision 25; design/phase-3.md §3.6, `features install` with the
  signed file on stdin), with its argv-corpus cases; `tests/remote/test_surface_and_argv.py` asserts the four
  functions.
- **Done in PR 3f. The deploy engine wraps `remote`.** The tasks are `remote/deploy_jobs.py` (import-linter keeps
  `remote.tasks` away from the SSH client); `deployments.services.claim_run` re-checks the person, the approval rule,
  the pre-checks and the per-client serialization under the client's row lock (instead of a `server:<id>` lock; the
  per-server unique index covers the server) before `remote` connects.
- **3f / phase 5. The bootstrap bundle upload.** `remote.bootstrap` runs the fixed command but does not upload the
  bundle or check its sha256 list (WORKFLOWS.md §4): that comes with the onboarding flow, as do the +12 h and +20 h
  bootstrap-key alerts and the automatic `close` at +20 h. Today the key is destroyed after a successful
  `harden`/`close` (once root refuses it) or by beat at 24 h.
- **UI follow-up: built in the host-key UI PR (awaiting the owner's screenshot approval).** The create and edit forms
  show the address and fingerprint read only, for everyone, and never send them; holders of `servers.set_host_key`
  use "Set address and host key" (step-up, explains the 1-hour hold). During a hold the server panel shows a banner
  with its end in Cairo time and the new values against the prior ones; an Owner gets "Revert" (step-up). `/api/me/`
  marks the Owner role with `is_system` in `roles` (UI only). **Still open:** the per-server SSH key fingerprints
  (`fleet.ServerCredential.fingerprint`) are not in any API answer yet, so the panel cannot show them.
- **Audit names.** `server.host_key_set` (with the hold's end and whether it was a revert) is recorded instead of
  `servers.host_key_changed`, which stays in the catalog as a legacy name (`legacy=True`: old events keep their label
  and the log's filter finds them; `record` refuses it).
- **The ssh-worker holds `SSH_KEK` and the database only** (ARCHITECTURE.md §9). It writes `fleet.SshEvent` rows; the
  default worker records them, opens the alerts and tells the Owners (`fleet.tasks.chain_ssh_events`).
- **Done in PR 3f (the leak test in tests/deployments/test_leak.py). The registry password never travels through
  Celery.** The per-deploy pull password must never be a task
  argument or a task result (both sit in Redis): the ssh-worker mints or fetches it itself, inside the task, and passes
  it only to `remote.deploy`. A task's result never includes the command's stdout or stderr either (`remote` returns
  them to the caller; the deploy engine stores only the parsed state and the exit status, never the raw lines).

### From: Re-verify notes on PR #26, phase 3 design follow-ups (recorded 2026-12-05)

- `docs/design/phase-3.md` §3.5: the bullet that names `features_hold --all` wraps the RESTORE link onto its own
  line. Cosmetic.
- When `clients.suspend` is first registered as a dangerous permission (PR 3i), say how
  SECURITY_AND_PERMISSIONS.md's rule for a key that becomes dangerous ("affected grants stop…") applies to existing
  Admin holders: whether they wait 24 h like a new grant (decision 32 B).

### From: Re-verify notes on PR #27, phase 3 design follow-ups (recorded 2026-12-05)

None of these can lift a suspension or leak anything: every case fails closed. Grouped by the PR that settles them.

Before PR 3h (features delivery), in `docs/design/phase-3.md`:

- §3.5 item 4, pending files. Say plainly that renewals and package changes are refused while any file is pending,
  and that the newest confirmed file is the base once nothing is pending. Say that §3.6's hourly renewal retry
  re-delivers the same bytes (the equal-version no-op), so the rule does not block the retry itself. Name what marks a
  pending file `failed`, and when: without it, a suspension that never confirms on an unreachable server blocks
  renewals until the file expires. Say whether a second §4 action can be signed while one is pending.
- §3.6 item 1, the floor. Name where the floor file is written on servers set up before the installer existed
  (BREAK_GLASS, the 3h roll-out or §3.8 item 7), and point §3.8 item 5's break-glass at restoring the floor by hand, so
  an Owner finds it before the file expires (a refused floor blocks renewals).
- §2.1 item 2, the pin revert. Lead with the definition "the last values whose hold completed": in a chain A→B→C,
  "in force before the current hold began" could be read as B. The tests are already right (a revert to B is a new
  hold, a revert to A applies at once).

In PR 3i (suspension):

- §3.5 item 3, a junk file with both sides active. With no verified payload, a server that reports not suspended and a
  client that is active leave the hold only through a §4 "un-suspend" of an already-active client, which needs
  `clients.suspend`. Name this case in the §4.1 examples or the 3i row; a `features.manage` holder without
  `clients.suspend` cannot return such a client to its package.

With the next docs change to `deploy/RESTORE.md`:

- Step 7: "a hold release is refused while the server and the client disagree about the suspension" should read
  "disagree, or cannot be verified (§3.5)".
- Step 7: optionally name `features.hold_*` (§3.7), so the reader knows `features.*` includes holds.

Nothing to do:

- §4.1 and the 3i row are consistent (the full ceremony is kept).
- §2.1 lines with "→" are over 120 bytes but within 120 characters. Cosmetic.

### From: Phase 2 PR 2b, releases by polling (recorded 2026-12-03)

- Deployments read releases only through the signed `release.json` (P10); a release row alone is never trusted.
- Give withdrawal its own dangerous key (the design's `releases.withdraw`) once a withdrawn release blocks deploys.
- Send an alert (Telegram, with the alerts work) when `integrity_alert` turns on; today it shows in the API and the
  audit log only.

### From: Phase 2 PR 2a, fleet data (recorded 2026-12-03)

- Done (decision 55): the `uat -> live` transition (`clients.go_live`, step-up, the image-integrity gate).
  `live_approval` (decision 15) did not move into `fleet.Client`: every live client behaves as `auto`.
- Done in PR 2d: the pinned release of a client's support policy (display only; enforcement below).

### From: Phase 2 PR 2d, clients and servers linked to releases (recorded 2026-12-04)

- **Enforce what PR 2d only shows.** A deployment must refuse a client whose `update_eligibility.allowed` is false and,
  for a pinned client, any release newer than the pin (decision 7). Today both are display only: nothing reads them.
  Decide how the two combine (a pinned client whose support ended under `stop`, a `continue` client with a pin).
- **Re-evaluate pin changes as dangerous** once a pin decides what gets deployed: a dangerous permission of their own
  (24 h wait, step-up), and possibly a second approval for a live client's pin like a live deploy (decision 15).
  SECURITY_AND_PERMISSIONS.md §6.2d.
- **The installed release from the server, not by hand.** `Server.installed_release` is a manual record today; the
  engine should set it from the deployment result and the server's signed manifest and health checks, and flag a
  mismatch with the manual record.
- **A pin whose release goes bad** (`pin_attention`): today it is only flagged. Decide with the alerts work whether it
  sends an alert and whether a deployment may run while it is set.

### From: Later (not scheduled)

- **A Contabo API integration** (decision 37; the provider-API hook of decision 2, `provider_ref`): read each server's plan, renewal date and status, list snapshots;
  provisioning later. It needs a design note first (a new outbound destination under decision 18, a read-only API
  credential held by one service, and what happens when Contabo and the panel disagree). Not before the panel is live.

- ~~Zot htpasswd write locking~~: done in the registry PR (one writer, `remote.registry`, under a file lock).
- A holder count lowered by a recent suspension or TOTP reset keeps "approval still required": closes the 2-person suspension
  route; needs a rule for how long.

### From: RBAC follow-ups after PR 3

- Phase 3 implements the approver-removal rule for `deploy.approve`.

### From: Deferred by PR 4, the audit chain (recorded 2026-12-03, decision 16)

- Done in phase 3 PR 3a: the beat sends the `audit_anchor` line to the alert Telegram chat once a day
  (`notifications.tasks.send_audit_anchor`). The owner still keeps their own copies.

### From: Phase 3 PR 3a, alerts and channels (recorded 2026-12-05)

Left by PR 3a, each for the PR named:

- **Muting** during a deploy and in `maintenance` (design §6.1; features alerts never muted): with the first alerts
  that are muted, health in 3b and the deploy window in 3f. **Done:** maintenance (O3) and the deploy window (PR 3f, the probe's down
  alert only).
- **The `integrity_alert` Telegram alert** (the PR 2b item above): open a critical alert when a poll sets it. Not in
  the 3a row; any later releases change can call `open_alert`.
- `accounts.notify.owners()` still only logs its in-app notice. The inbox per person now exists over the alerts
  (DATA_MODEL.md, "The inbox as built"), but these notices are not in it. Decide whether security notices (ARCHITECTURE.md §6, `security`) become alerts.
- Delivery is at least once: a worker that dies after Telegram or SMTP accepted a message, before its commit, sends it
  again on the next attempt. A duplicate, never a loss.
- Done: decision 18 amended by the owner on 2026-12-06 (the four outbound destinations).
- **Upgrade note**: production now refuses to start without `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Add both
  lines to `deploy/.env` (RUNBOOK step 9) before the update that brings PR 3a; `check-env.sh` reports them missing.

### From: Review notes on PR #30, observability O1 (recorded 2026-12-06)

Decided by Moataz on 2026-12-06: note 5 keeps the stricter rule (`servers.costs` plus a server read permission; the
design wording is fixed in this commit); note 6 is accepted (client and TLS names in alert texts are fine). Open, for
the PR named:

- **O3. Down detection when the pool is congested** (note 1). Each server's probes run in parallel inside a 45 s cycle
  budget; when many servers time out together, late probes count as `timeout`, and the same servers at the end of the
  queue could build failure streaks. Size the pool from the fleet, or rotate the queue order each cycle.
- **O3. A status read without a lock** (note 2). A cycle racing the start of maintenance can open one alert just as
  the window begins. Harmless; read the status under the health lock if a rule ever needs it exact.
- **O3. A server that loses its probe target** (note 3). Clearing a client's domain, or a server's address that is no
  longer a public IP, silently resolves an open down alert and ends its outage (the edit itself is audited). Open a
  warning "no probe target" for a `ready` server instead.
- **O3. `maintenance.excess` after a server leaves the probe set** (note 4). `_sweep_others` does not close it; close
  it there with the other rules.
- **When an Owner-only channel exists. The 48 h-in-7-days warning** (note 7). §6.1 says "to Owners"; it goes to every
  alert reader today, because there is no per-Owner channel.
- **Done in this commit.** Note 5's wording: observability.md §1 and §7.3 now say that the cost needs a server read
  permission as well; the `set_cost` docstring says the same.

### Settled in observability O2 (2026-12-06)

The owner's decisions on the PR #29 notes above, built in O2:

- **Note 3, an unconfirmed rotation**: the new token is revoked after 7 days (reason `unconfirmed`, audited) with a
  warning; the old one keeps working. The 24-hour warning stays.
- **Note 4, the per-address block**: failures are counted, and addresses blocked, only for requests without a valid
  token; a report with a valid token is never blocked by that rule.
- **Note 5, a stolen token**: reports are accepted only from the server's registered IP; any other address is refused
  and opens a critical alert. observability.md §9 now says what a token used from the server itself can still hide
  (backup, features and image-digest failures) and that the outside probe still catches a dead server. Whether the
  features check needs a second source stays with **O3** (3h's delivery confirmation).
- **Note 6, T7 wording**: SECURITY_AND_PERMISSIONS.md T7 now says "no path beyond the ingest endpoint".
- **Done in the hooks-site PR. The report host on a shared server.** deploy/edge/Caddyfile.proxy serves the report
  path for a request whose Host is `HOOKS_DOMAIN`; host nginx now has its own server block for that name
  (deploy/nginx/hooks.conf.template: `/hooks/report/` and `/hooks/monthly/` only, everything else 404, its own rate
  limit) and RUNBOOK-shared-server has the steps, "The agents' report host (before the first agent)": render, test,
  reload, certbot, verify and undo. deploy/ONBOARDING-FIRST-SERVER.md step 5 now uses the platform's real commands.

### From: Review notes on PR #31, observability O2 (recorded 2026-12-06)

Decided by Moataz on 2026-12-06 and **done in the first commit of O3**: note 1, a request with a valid token is
checked first and limited only per server (one live report per 50 s); the 600-a-minute total and the per-address
block apply only to requests without a valid token. Note 2, the first report of a rotated token locks every live
token of the server in `created_at` order, the order revoke and rotate use, so the two cannot deadlock. Open, for the
PR named:

- **O3. Summaries after a long rollup outage** (note 3). `rollup` rebuilds only the last 3 hours; if the hourly task
  fails for longer, those hours never get a `MetricHour` row although the samples are kept 48 h. Rebuild back to the
  last hour written, at most 48 h.
- **O2b. Spool order** (note 4). `seq` must increase, so a live report accepted before spooled late reports makes all
  of them ignored (and `agent.ignored` counts only live reports). The agent sends its spool first; say so in §5.5 and
  in the agent's contract.
- **Docs. 64 KB is two numbers** (note 5). Caddy's `64KB` is 64,000 bytes, Django's `MAX_BYTES` 65,536: the edge is
  slightly stricter. Harmless; state it in §5.2 or align them.
- **O3. A server archived during a report** (note 6). The status is read before the transaction, so one report can be
  accepted from a server archived in that moment; the next cycle retires its tokens. Re-read the status under the
  health lock.
- **O3. Untested interleaving** (note 7). The wrong-source sweep is correct when a report holds the health row while
  the sweep waits (Postgres re-checks the condition), but no test covers that case.
- **O3. A misleading lock** (note 8). In `_sweep_ingest_alerts`, `select_for_update()` before `.update()` does
  nothing (the UPDATE takes the row lock itself); drop it or fix the comment.
- **O3. `_sweep_others` is not isolated** (note 9). If it raises, the token and ingest-alert sweeps wait a cycle.
  Wrap it like the others.
- **Docs. Caddyfile formatting** (note 10). `caddy adapt` warns that `deploy/edge/Caddyfile.proxy` is not formatted
  (`caddy fmt`). Cosmetic.

### Settled in observability O3 (2026-12-06)

Built in O3 (design/observability.md §6.3), on the owner's answers of 2026-12-06:

- **PR #30 note 1**: the probe queue starts one place further each minute, so the same servers are not always last.
- **PR #30 note 2**: no change. The race opens at most one alert as a window begins; no rule needs the status exact.
- **PR #30 note 3**: a `ready` server with no probe target opens a warning `probe.no_target` (the reason, never the
  address); it clears when the target is back or the server leaves `ready`.
- **PR #30 note 4**: `_sweep_others` closes every alert kind of a server that left the probe set: `maintenance.excess`,
  `probe.no_target`, the agent kinds and every O3 rule, not only down, TLS and silent.
- **PR #31 note 3**: `rollup` rebuilds back to the last `MetricHour` written (at most 48 h) and every day it touched.
- **PR #31 note 6**: the ingest re-reads the server's status under the health lock; a server archived or out of
  service in that moment is refused with 401.
- **PR #31 notes 7 and 8**: the wrong-source sweep is one conditional `UPDATE` (no separate lock); a thread test on
  Postgres holds the row in a report while the sweep waits and checks the alert stays open.
- **PR #31 note 9**: `_sweep_others` is wrapped like the other sweeps.

Deferred by the owner on 2026-12-06, for the PR named:

- **3d / 3h. Rules that need deploy and release data**: version differs from the last deploy, image digest not the
  release's, unapplied migrations after a deploy's verify window, the features file differs from the signed one
  (never muted, decision 30). Whether the features check needs a second source stays with 3h.
- **Done in PR 3f. Muting during a deploy window**: the probe's down alert, from the run's start until 5 minutes after
  its result (`Deployment.mute_until`). The other O1 alerts (TLS, renewal, containers) are not muted by a deploy.
- **Platform A-rows. The expected container set.** Until the platform names its set, `containers_down` counts every
  reported container not `running`; then compare with the named set (a missing container is down too).
- **O2b. The 5xx share needs `app_rpm`.** The agent reports `app_5xx` and `app_rpm` over the same last hour (rpm as
  the hour's average per minute); the share is `app_5xx / (app_rpm × 60)`.
- **O4. The limits editor** moves from the server sheet into the status page's "Alert limits" tab. **Settled in O4**:
  the tab reads with a server reader's permission and edits with `monitoring.limits`; the server sheet links to the
  status page instead.

### From: Review notes on the O3 PR (recorded 2026-12-06)

The review's one blocker (a removed override's version reused, so a stale write passed) is fixed in the PR: a
removed override keeps its row, inactive, and its version only grows. Notes taken in the same commit: a report that
leaves out a failed backup kind no longer clears `backup.failed` (the newest stored run per kind decides); an empty
container list is no value; the rotation and wrong-source alerts are left to their own sweeps (no flapping). Open:

- **O4. A sweep racing a server's promotion** (note 2). `_sweep_others` closes a server's alerts without re-reading
  its status under a lock; a server made `ready` in that second can lose an alert opened in the same moment (rule
  alerts reopen at the next report). Re-check the status under the health lock. **Settled in O4**: the sweep reads
  the server again after taking its health lock and leaves it alone if it is back in the probe set.
- **O4. Rule state after a long absence** (note 7). `ServerHealth.rules` is kept when the sweep closes a server's
  alerts, so a server back after weeks can open critical at its first report. Reset the rule state in the sweep.
  **Settled in O4**: the sweep empties `ServerHealth.rules` when it closes the server's alerts.
- **O2b. An empty port list** (note 6). `[]` reads as "no unexpected port" and clears the alert; the agent must send
  `null` when it cannot read the ports.
  **Done for the panel side in `edtech-report/2`** (2026-12-07): `security.public_ports` may be `null` (unknown);
  `null` neither clears nor raises the port alert, and the status page shows "unknown".
- **Note 8.** An exception in `limits.evaluate` rolls back the report (500); agent-silent catches a repeat. No
  trigger found; keep it in mind if a rule ever reads untyped data.
- **O2b (platform agent PR). Backup sessions are excluded from three database numbers** (reviewer's question 2,
  2026-12-07). `oldest_tx_s`, `long_queries` and `idle_in_tx` must leave out every session of the dedicated backup
  database role, matched on `usename` (`application_name = 'pg_dump'` only as a second condition, never alone);
  design/observability.md §2.2. The agent PR implements it and tests it (a long-running backup-role transaction is
  not counted; an app-role session named `pg_dump` still is). **The platform also needs that dedicated backup
  database role**: today's backup may run as the app user, and then nothing can tell the two apart. Without both,
  a backup longer than 10 minutes opens a false `db_oldest_tx` warning every night.
  Two more rules for the same agent PR (review of `4f6ad33`, owner's decision 2026-12-07):
  - **Not a dedicated role, no exclusion.** If the backup role is the same database user as the app, the agent must
    **not** exclude it (that would hide every app session); it reports "backup role not dedicated" instead.
  - **A hung `pg_dump` stays visible.** The exclusion applies only while the backup session is younger than a
    ceiling (proposed 6 h); past it the session counts again. A separate "backup running too long" signal is reported
    as well, so a stuck backup is seen before `backup.stale` (26 h).
  **Done for the panel side in `edtech-report/2`** (Supervisor's approval for Moataz, platform QUESTIONS §20 option A,
  2026-12-07): the report's `database` carries `backup_role_dedicated`, `backup_session_s` and `backup_overdue`,
  each nullable, with three warning rules (`backup_role`, `backup_session` at 6 h, `backup_overdue`; design/
  observability.md §6.3). The panel accepts `/1` and `/2`; the agent moves to `/2` by copying the panel's
  `report_schema.py` and `schema/report-v2.json` whole (its VENDORED.md rule). The platform side is still open.
- **Settled (reviewer's question 1, 2026-12-07).** Warning and critical must be strictly ordered (equal is refused;
  reversed for `db_cache_hit`); a save is judged on its final pair. The six rules whose warning and critical minimum
  were both 1 (`db_long_queries`, `db_deadlocks`, `db_locks`, `app_exceptions`, `app_timeouts`, `jobs_failed`) now
  have a critical minimum of 2; no default changed. `tests/guards/test_alert_bounds.py` checks every rule's edges.

### Settled after the O4/O5 reviews (owner's decisions, 2026-12-07)

Accepted as known behaviour:

- **O4-a.** The status page shows the client's domain and the probe URLs to `servers.view` holders
  (design/observability.md §7.2).
- **O4-b.** Open alert texts (labels, dates and counts only) show on the status page to `servers.view` holders who do
  not hold `alerts.view`.
- **O4-d.** A server made ready during a sweep can have an alert closed. The alert reopens on the next cycle or
  report: it arrives late but is never lost.
- **O5-c.** A report in flight during a business-source change can write one day row for the old source. The next,
  newer report replaces it.

Fixed in the follow-up PR:

- **O5-a. The business source never drops numbers silently.** The candidates are the client's servers **in service**:
  `ready` or `maintenance` (a server in maintenance still reports), not archived. A client with exactly one candidate
  and no source gets that server as its source, audited `client.business_source_changed` with actor `system`
  (`automatic: true`). The rule runs wherever it can become true: a server made ready, assigned, moved, decommissioned,
  archived or restored, and maintenance started, ended by hand or expired. A beat sweep
  (`fleet.tasks.settle_business_sources`, every 5 minutes) runs it on every client as well, and it is the backfill for
  rows written before the rule. With two or more candidates and no source the panel does not guess (starting
  maintenance on one of two servers picks neither): the client sheet and the business page show a "no business
  source" warning (`business_source_missing`, `source_missing`; a flag, never a number). With no candidate there is no
  warning: there is nothing to choose, and the first server to come into service is set. A source in maintenance stays
  the source. **An archived client is left alone** by the rule and the sweep (no change, no warning), as the manual
  change refuses it. A manual change keeps its version (409 `stale_version`) and audit rules.
- **O5-b.** A decommissioned or archived source, or one taken off its client, stops being the source in the same
  transaction; then the rule above runs again: one remaining candidate becomes the source (also one in maintenance, so
  its numbers keep counting), several show the warning.
- **O5-d.** The `BusinessDay` lock is in DEVELOPMENT.md's lock order (step 2e).
- **O4-c.** `seed_status_demo` marks its clients and servers (a fixed note, `monitoring.demo.MARK`). It refuses, with
  nothing written, when a client or server with one of its names exists without the mark. The `DEBUG` and not-`prod`
  refusals stay.

### From: Re-verify notes on PR #29, fleet observability (recorded 2026-12-06)

Design gaps in design/observability.md, each for the PR named:

- **Settled in O5. Business values stay out of `ServerHealth`** (note 1). Business numbers go only to `BusinessDay`,
  read with `clients.business_metrics`; the ingest keeps them out of `ReportSample` and `ServerHealth.current`, and a
  test reads every `servers.view` answer for them (SECURITY_AND_PERMISSIONS.md §6.2i).
- **Settled in O5. `Client.business_source` is versioned** (note 2). A change names the client's version: missing,
  428; stale, 409 `stale_version`; audited `client.business_source_changed`.
- **Still open after PR 3f (moved to the replacement-server flow). The deploy engine switches the business source**
  (deferred by O5; decision 17, design/observability.md
  §7.3). When a replacement server takes over a client, the deploy engine sets `Client.business_source` to it. Until
  then the source is set by the system when the client has exactly one server in service, cleared when it leaves
  the client or is decommissioned or archived, and changed by hand with `servers.manage` (the follow-up of 2026-12-07
  above).
- **Before O2. A rotation that is never confirmed** (note 3). Both tokens stay live with no end date; only a warning
  opens. Set an upper limit, for example revoke the unconfirmed new token after 7 days and alert.
- **Before O2. What a stolen token can hide** (note 5). A forged "all healthy" cannot hide a dead server, but it can
  hide backup, features or image-digest failures on that one server. Say so in §9, and decide whether the
  features check needs a second source (3h's delivery confirmation).
- **O2. The failure block is per source address** (note 4). A caller sharing a NAT or egress address with a client
  server can get that server's reports blocked for an hour. Availability only; the probe still covers a dead server.
  Decide whether a valid token bypasses the block.
- **O2. T7 wording** (note 6). SECURITY_AND_PERMISSIONS.md T7 says "No path from a server to the panel" next to a
  server that posts to `/hooks/report/`. Reword it to "no path beyond the ingest endpoint, bounded by
  observability.md §5".
- **3e. A stale `ServerCredential` clause** (note 7). Done in PR 3e: DATA_MODEL.md now describes the built model.
- **Next alerts or accounts change. Personal data in logs** (note 8). The PR #28 note 7 above (`telegram()` logs staff
  email addresses at WARNING) is existing code; fix it soon.
- **A3 and A4. How the token reaches the agent** (note 9). The agent container runs as non-root and its token file is
  root-only (0600). Name the path (Docker `env_file`, read by the daemon), so the platform's A3 and A4 agree.
- **Done in this commit.** The stale HEALTH_TOKEN comment in `backend/vault/services.py`.

### From: Review notes on PR #28, alerts and channels (recorded 2026-12-06)

Not fixed in 3a or 3b; each for a later alerts change:

- **One bad row stops the sweep** (note 1): `notifications.services.deliver_due` calls `deliver` in a plain loop. An
  unexpected exception (not a channel error) ends that sweep, and the rows after it wait for the next one. Nothing is
  lost, but with the broker down one failing row can hold back the rest. Catch, log and continue per row.
- **A wrong token or chat is retried for about 10 hours** (note 4): only `not_configured` fails at once.
  `unauthorized` and `bad_request` are retried 24 times; the channel alert still opens after 3 attempts. Decide
  whether they fail at once.
- **A missed anchor is not caught up** (note 5): the anchor is a 05:00 crontab and beat keeps its schedule in tmpfs, so
  a beat that is down at 05:00 skips that day. The per-day dedupe would make a catch-up on start safe.
- **Every backend container holds the Telegram token** (note 6): the keys are in the shared `backend_env`, so web,
  beat and migrate get them, not only the worker; prod settings require them in each. Consider passing them to the
  worker only, with a settings check that knows which process it is.
- **`accounts/notify.py` docstring is wrong, and personal data reaches the logs** (note 7; PR #29 review note 15): it
  says nothing logs a body, but `telegram()` logs the full text at WARNING, and the host-command texts include staff
  email addresses. Staff identity is allowed in the audit log, not in plain logs: log the kind only, not the text.
- **Long dedupe keys are cut silently** (note 8): `open_alert` cuts a caller's `dedupe` to 200 characters, so two
  long keys with the same first 200 characters would merge. Reject a key that is too long.

## Phase 4 and later

### From: CRM design note (recorded 2026-12-08)

- **Encrypt client contacts like prospect contacts.** design/crm.md §2.6 encrypts a prospect's phone, WhatsApp and
  email under `DATA_KEK` with keyed digests for exact search; the conversion copies them into `fleet.ClientContact`,
  which is plain (phase 2 PR 2a). Do the same for `ClientContact`.
- **The conversion sets the account manager** once `fleet.Client` has that field ("own scope for the fleet
  permissions" below): the prospect's assignee.

### From: UI polish of the status pages (recorded 2026-12-07)

- **Dark mode, its own later PR** (owner's decision, 2026-12-07: light mode only in the polish PR). The severity
  tokens (`severity-critical`, `severity-warning`, BRAND.md "Severity") are solid fills already checked against ink
  as a stand-in dark surface (3.67:1 and 8.26:1); the rest of the palette, the CRM status colours and the contrast
  pairs need a dark set, and the `dark` variant in `index.css` stays unused until then.
- **Dates on the other pages.** The polish PR shows every date of the status and business pages relative, with the
  exact Africa/Cairo time on hover and focus (`lib/datetime.ts`, `components/ui/when.tsx`). The other pages still
  format with the browser's locale and zone (`toLocaleString`: alerts, audit, releases, account, roles and staff,
  report tokens, server ops, and `components/ui/day.tsx` on the servers and clients lists). Move them to the same
  helpers.

### From: Phase 2 PR 2b, releases by polling (recorded 2026-12-03)

- A release's first-seen fields are kept: a later change of `prerelease`, `published_at` or the URL on GitHub is not
  copied. Decide whether such changes should update the row (not `commit_sha`, which never changes).
- Clearing an integrity alert after an investigation: no endpoint yet; it should need a dangerous permission or an
  Owner, with a reason code.

### From: Phase 2 PR 2a, fleet data (recorded 2026-12-03)

- `own` scope for the fleet permissions (an account-manager field on `Client`); PR 2a offers `all` only.
- `own` scope for `clients.business_metrics` too (owner's decision, 2026-12-07): O5 ships it with `all` only; `own`
  comes with the same account-manager field.
- The catalog v0's finer client keys (`clients.create`/`edit`/`archive`, `contacts.*`, `servers.decommission`) are
  covered by `clients.manage` and `servers.manage` for now; split them if a role needs less.

### From: Later (not scheduled)

- Deploy-many and batches (`DeploymentBatch`, concurrency, stop-on-failure).
- Editable pipeline transitions and their checks (v0: stages are data, transitions are code).
- Per-row DEKs and a re-wrap/rotation job (v0: one KEK per purpose, `key_version` stored).
- KPI dashboard.
- Escalation re-notifications for unacknowledged alerts (v0: one message on open, one on resolve).
- Property-based (hypothesis) tests (v0: table-driven corpora).
- Roles Account manager, Sales, Finance (v0: Owner, Admin, Operator, Viewer).
- Passkeys (WebAuthn); SSH certificates instead of per-server authorized keys; per-client deploy windows. (Image signatures
  moved to the first-live-client gate above.)
- Separate Postgres roles for `web` and `ssh-worker`, so `web` cannot write `Approval` (narrows T5).
- Rules for verifying the Object Lock objects (reject unexpected or duplicate batches): needed for the owner's off-host check,
  not for shipping itself.

### From: Auth follow-ups after PR 3b (recorded 2026-12-03)

- password hash upgrade on login: not implemented; design later with a credential version column so hash upgrades
  cannot disturb the stored-hash compare; only needed when a second hasher is introduced

### From: Follow-ups after PR 3d (recorded 2026-12-03)

- Derive the permission matrix of the lifecycle routes from the URL conf instead of maintaining it by hand.
- A guard that a caller uses an approved unscoped helper (`# guard: unscoped-ok`) only on a target it is authorized for;
  the queryset guard cannot establish that today.

### From: Skipped by PR 5, frontend basics (recorded 2026-12-03)

- **Edit own name or email**: no profile endpoint.
- **A user status on the home page**: `GET /api/me/` has no status field (only a signed-in, active user gets an
  answer). The page shows the roles, a dangerous-permission suspension and pending grants instead.
- **Audit filters by actor name and an action list**: the API filters by actor id (a row's actor sets it) and by an
  exact action key; there is no endpoint listing the action catalog or searching actors by name.
- **Permission names on the home page**: `GET /api/permissions/` needs a roles or staff permission, so the home page
  shows permission keys and scopes, not their labels.

### From: Deferred by PR 4, the audit chain (recorded 2026-12-03, decision 16)

- **Later**: retention and monthly partitioning as a host-level procedure (DEVELOPMENT.md, "Audit log"), once
  OPEN_QUESTIONS.md Q9 is answered.

### From: Review notes on PR 4 (recorded 2026-12-03)

- Open: nested `audit.batch()` blocks share one list: if a caller catches the rollback of an inner savepoint and then
  commits the outer transaction, the inner block's events are still appended. No caller does this today; give each
  savepoint its own list if one ever does.

### From: Follow-ups after PR 3g (recorded 2026-12-03)

- Deleting a role, inviting and re-inviting take no version: a delete needs the role to have no holders (409
  otherwise), and an invitation or re-invitation sets the first role set of an account nobody else can be assigning
  roles to at that moment (re-invitation still raises `roles_version`). Add a version to a delete if roles become
  editable by many people at once.
- A role edit that changes only the name or description also needs the version, and raises it, so an open permission
  edit of the same role is then stale. Split the versions if that proves noisy.
- Review notes on PR 3g (independent review, verdict MERGE):
  - The version is compared before the Owner-only `immediate` check (`_check_immediate`) in both write paths, so a
    non-Owner who passes every other check gets 409 with the current state for a stale `immediate` request and
    `owner_only` on the current version. The 409 body shows only what the actor may already read; move the version
    check after `_check_immediate` if the answers should match.
  - A stale rename can answer `name_taken` (checked before the transaction), and a stale Staff save can answer 404 when
    a role in the draft was taken from the user and then deleted (role ids are resolved by the view). Neither answer
    triggers the form's rebase: the person reloads.
  - A re-invitation raises `roles_version` even when the old and new role sets are both empty, and it takes no
    version: an old re-invite dialog can still submit after the account went through another invitation and back to
    inactive.
  - The role form stays editable while a save is pending and rebases from the draft taken at submit: a 409 can drop
    edits made during the request. Disable the form while saving, as the Staff assignment form does.

### From: Follow-ups after PR 3f (recorded 2026-12-03)

- Review note: the dangerous-role hint in the staff role picker now says that only a permission the user does not hold
  yet needs a step-up and waits 24 hours, and that for an invitation the wait starts at activation. If the server
  exposes which dangerous permissions an assignment would newly grant, show exactly those instead of a hint per role.

### From: Follow-ups after PR 3c (recorded 2026-12-03)

- The image-digest guard handles quoted `"image":` keys and covers flow-style YAML and `.yaml` files (a line-based
  heuristic: an image spread over several lines, or set through YAML anchors or variables, is not seen).

## Platform and owner items

### From: Phase 2 PR 2b, releases by polling (recorded 2026-12-03)

- P10, the signed `release.json` in the platform repository: the gate before the first live client, and what
  deployments will trust instead of a tag.
- On the panel host: set `RELEASES_GITHUB_REPO`, and if the rate limit needs it, a read-only fine-grained token in
  `RELEASES_GITHUB_TOKEN` (contents: read, on that repository only); rotate it like any secret.

### From: Phase 1 additions from the review of PR #2 (recorded 2026-12-02)

- Dependabot works with the hashed requirements files (or is replaced by a job that recompiles them).

### From: Follow-ups after PR 3c (recorded 2026-12-03)

- Dependabot may not open a security PR that needs a major bump while majors are ignored: GitHub's docs say plainly
  that `allow` `update-types` affect version updates only, but not what an `ignore` of semver-major does to security
  updates. Verify in the repository's GitHub settings and on the first such alert (alerts are never suppressed); if the
  PR was suppressed, do the update by hand.
- Dependabot and the uv-compiled, hashed requirements files: confirm on the first pip PR that it rewrites both files with
  hashes; if it cannot, replace it for pip with a scheduled job that recompiles them (an item from the review of PR #2).

### From: Observability O5, business numbers (recorded 2026-12-07)

- **Platform A1. Per-day counters reset at Cairo midnight** (owner's decision, 2026-12-07). The panel files a report's
  business values under the Africa/Cairo date of its sample time, so the stats endpoint's per-day counters
  (`registrations_day`, `orders`, `watch_hours_day`, `exam_attempts_day`, `interactive_answers_day`,
  `daily_actions`) must count from 00:00 Africa/Cairo, not UTC or the server's own zone.

## Open decisions

### From: PR #21 rework, Deal CRM design with the Khatwa palette (recorded 2026-12-04)

Settled by Moataz on 2026-12-04 (DECISIONS.md 24): the panel uses the Deal CRM design system with the Khatwa logo
palette, and the remaining contrast pins are accepted. **The colours differ from the CRM on purpose; everything else
matches** (BRAND.md, "Style match with the Deal CRM").

- Palette: primary #4F46E5 (hover and pressed: the derived #433BC3), ink #111827, light accent #A5B4FC, soft surface
  #F5F5FF, declared once as tokens in `index.css`. Status colours are the CRM's. A guard
  (`styles/noColourValues.test.ts`) fails on a hex, `rgb()` or `hsl()` value in shipped TypeScript; the charts read the
  tokens at runtime (`lib/themeColor.ts`).
- Contrast pins, accepted: C1 CRM muted text (4.35:1), C2 CRM red (3.61:1, 2.87:1 on the badge hover), C3 CRM input
  border (1.26:1; the focus border is primary, 6.29:1), C4 CRM activity card emerald (3.58:1). The palette change
  removed no pin (none involves a palette colour); the orange card pin was removed earlier when it passed.
- Done: the CRM's table column drag handles (dnd-kit) and the colons after form labels. The column order is not
  persisted (no browser storage); it resets on reload. Unlike the CRM, the handle also moves with the keyboard (focus
  the grip, Space, arrows, Space), and a live region announces the move. Colons are CSS only (`after:content`), so
  accessible names are unchanged; filter drawers, the audit filter card and the sign-in pages have none, as in the
  CRM.
- Fixed in the walk: the 404 and route-error pages and the unused `purple` button variant moved onto the palette
  tokens; the enrol radios and the staff-role and recovery-code checkboxes take the primary accent instead of the
  browser's blue.
- Fixed, stale writes losing a filter. React Router renders a navigation in a transition, so a handler from an older
  render could rebuild the query from its own snapshot and undo a change it had not seen (choose a role, clear the
  search, pick a status: the search came back). Three places did this, and all are fixed:
  - Every list-filter write (`useUrlFilter` and `useFilterSet`) goes through one writer (`lib/useUrlFilters.ts`). It
    starts from the last rendered query plus the writes sent since.
  - Pages and the filter drawer send only the names that changed, never the whole set as a render saw it.
  - The search box no longer resets itself to the echo of its own search, which dropped keys typed meanwhile ("web"
    became "wb").
  Regression tests reproduce each case and fail without the fix. The full suite passed 8 of 8 runs.
- Page banner picture: like the CRM's PageHeader, the banner has a picture set into its bottom right corner. The CRM
  shows a city skyline; the panel shows the campus picture Moataz supplied, resized to 900×300 (343 kB,
  `src/assets/page-header/campus.png`). It is decorative and has no text alternative.
- Audit cards are not links: an audit event has no page to open, so the card keeps the default cursor. Audit keeps
  its read-only and integrity notice; the CRM Activity page has neither.
- The CRM's Excel button is not copied (decision 22, no export).
- Form modals show no description line (the CRM's Add Lead has none); it stays as the dialog's accessible
  description. The host-key, step-up and contacts dialogs keep theirs visible (security and privacy text).
- New dependencies, pinned (`.npmrc` `save-exact`): react-day-picker 9.14.0 and date-fns 4.1.0 (the CRM's date and
  range pickers; the CRM's react-day-picker 8.10.1 does not accept React 19), and @dnd-kit/core 6.3.1,
  @dnd-kit/sortable 10.0.0 and @dnd-kit/utilities 3.2.2 (the CRM's own versions, for the column drag handles).
  @fontsource/ibm-plex-sans-arabic is removed (the CRM's font is used).
- Not checkable on this machine: the SPA image step of verify-spa and the guard
  `test_no_installed_model_outside_accounts_has_a_credential_like_field` need Docker and Postgres, which fail locally
  with disk I/O errors; CI runs both. The CSP was checked in Chrome against the production build served with the nginx
  policy (nonce substituted) on every page and dialog: zero violations.

### From: Review notes on the PR #21 rework (recorded 2026-12-04)

An independent read-only review (fresh-context subagent) of `a8a9fd6..ce7fd9b` found no BLOCKER. Its notes:

- `lib/useUrlFilters.ts`, `indexOf` vs `lastIndexOf` (the queue A, B, A and a render of A). Left by the cleanup PR
  (2026-12-05): `lastIndexOf` is not a safe one-word fix. With the render of the first A, `indexOf` keeps B and A
  (right) and `lastIndexOf` drops them, so a later render of B would then drop a newer write. Each choice is wrong
  for one order of renders; telling them apart needs an id per write (for example the location key), a design change.
- Sidebar "Settings" points to the first visible Admin page, which is Audit for an audit-only reader: cosmetic, not
  an escalation. Left (a navigation choice).
- `vite.config.ts`: the global 15 s test timeout could hide slow or hanging tests. Left: lowering it needs timings
  from CI first, or it trades a hidden slow test for new flaky ones.
- react-day-picker 9 brings @date-fns/tz, date-fns-jalali and a hijri converter as transitive dependencies (bundle
  weight). Left (a dependency choice).
- Fixed by the cleanup PR: the writer's module-level state is reset after every test (History).
- Confirmed unchanged: permission gating, 409 and `stale_version` handling, step-up and host-key flows, the CSP file
  and nonce code. Also confirmed: no browser storage, no export, contact data kept out of URLs, exact dependency
  pins, and no test assertion weakened (the audit hostile-values test allows only the banner's own image).

### From: Review notes on PR #22, proxy mode behind a host nginx (recorded 2026-12-04)

An independent read-only review (fresh-context subagent) of `9ff9a07..e0be002` found no BLOCKER. Still open:

- ~~**Host processes are trusted proxies**~~: done in PR #93 (the hop secret; "Before first real use").
- **The gateway assumption.** It holds for iptables Docker 28/29 with the userland proxy on and off (hairpin
  MASQUERADE), and is less certain with the nftables backend. The smoke test ran on Docker Desktop, so runbook step
  12's audit-IP check is the proof on Linux and stays mandatory. Left: only a Linux server can prove it.
- **Forgetting the second `-f`** starts project `control-plane` with an empty `pgdata`. Ports 80/443 make it fail and
  step 8 catches it, but the stray empty volumes stay behind. Left by the cleanup PR (2026-12-05): preventing it
  needs a design choice (a wrapper script, or a guard compose itself can enforce), and removing the stray volumes on
  the server is deleting Docker data, which only the owner does.

Done: runbook steps 2, 9 and 10, the port in steps 7, 12 and 19, and the `core/net.py` docstring (the PR #22 fix
commit and PR #23); `backup.sh`'s `PANEL_MODE` parsing and the hard-coded rogue address in `smoke-proxy.sh` (the
cleanup PR, History). The PR #23 review notes are all fixed by the cleanup PR (History).

### From: Review notes on PR #24, cleanup of the recorded notes (recorded 2026-12-05)

An independent read-only review (fresh-context subagent) of `c5746fb..24e91a4` found no BLOCKER. Its notes, recorded
without fixes:

1. `backend/accounts/services.py` (`reset_password`): a new password refused by the rule that reads the account
   (too similar to the address) now uses one of the link's 5 attempts, and its TOTP step is spent, so the user waits
   for the next code. If the account has an active login lock, the link is already used (`spent`): the user sees the
   policy message but needs a new email (or `recover_owner` again for a host link). Friction only, no takeover;
   `accept_invitation` has the same trade-off.
2. `backend/audit/services.py` (`verify_chain`): called inside an outer transaction it uses the caller's isolation
   level (READ COMMITTED by default), so the false-break race remains for such callers. Only tests call it that way;
   no production caller may wrap it.
3. `backend/audit/services.py`: on a large log the REPEATABLE READ snapshot is held for the whole run and delays
   vacuum. Harmless for a periodic host command.
4. `deploy/scripts/lib/env-file.sh`, `deploy/scripts/check-env.sh`: check-env now reads every line, so some hand-edited
   lines that passed before get a FIX: `X=foo # comment`, `X=ab"cd`, `'x' # c`, `"a\"b"` (compose accepts that
   escape), `export X=...`, an indented line, any CRLF line. Each is outside the documented format (`env.example`) or
   read differently by compose; `generate-secrets.sh` output passes. Fixing means editing the named line.
5. `deploy/scripts/backup.sh`: a malformed or duplicated `PANEL_MODE` line now makes the backup exit 2 (before, it
   took the last line and stripped quotes), so a cron backup that used to run can now fail. Safer than guessing the
   compose files. **Runbook line added** (`deploy/RUNBOOK.md` step 18, `deploy/RUNBOOK-shared-server.md` step 16): if
   the update stops at check-env, fix the named lines before the next nightly backup; after the first update past
   PR #24, run `check-env.sh` once.
6. `frontend/src/features/auth/auth.test.tsx`: `seen[0]` assumes the first router update after Verify is already the
   new location. True while these routes have no loaders; a loader or lazy route would make the first update a
   loading state on `/login`. Sturdier: assert `/account/security` comes before `/account` in `seen`. The
   subscription is never removed (harmless in a test).
7. `deploy/smoke/smoke-proxy.sh`: the rogue address `${gateway%.*}.200` assumes a /24 with its gateway at .1 (enforced
   by check-env only when the subnet is set; otherwise compose's default applies). .200 could clash if something else
   joins that network.
8. `backend/tests/rbac/test_permission_matrix.py`: if a route and method ever appear twice, the ids repeat (pytest
   adds suffixes). Cosmetic.
9. `deploy/scripts/lib/env-file.sh` is mode 644: it is sourced, never run. Fine.

### From: Phase 2 PR 2c, fleet and releases pages (recorded 2026-12-04)

- The recovery codes' "download once" was removed in PR 2c (the review read it as an export, which the no-export rule
  forbids without exception); the codes are written down or copied by hand. If the owner wants the download back, it
  needs a written exception in guard 13.
- The server-file bundle download that the design gives `servers.manage` (WORKFLOWS.md, BREAK_GLASS.md) conflicts with
  the no-export rule: decide before that feature is built.
- Done in PR 2d: the decisions this PR followed by the owner's numbering are now in DECISIONS.md, numbered after the
  existing entries (19: the merge triage rule, owner's 21; 20: fleet rules and no credentials ever in the panel,
  owner's 25; 21: the panel as the company's operating system, owner's 28; 22: no data export, owner's 29; 23: update
  eligibility computed at request time, owner's 19). The owner may want to replace the wording with their own.

### From: Phase 2 PR 2b, releases by polling (recorded 2026-12-03)

- What a tag-moved alert should do beyond flagging: withdraw the release automatically, or wait for a person.

### From: Review notes on PR 2a (recorded 2026-12-03)

- The review (Codex, read-only) labelled as BLOCKER that `servers.manage` sets a server's address and fingerprint while
  it is `planned`, including in the request that moves it to `provisioned`. This is the rule agreed for PR 2a (only
  after `planned` does a change need `servers.set_host_key`), kept as is. If a provisioned server's first trusted
  address and key should also need the dangerous permission, require `servers.set_host_key` for the move out of
  `planned` when either field is set.
- The same review labelled as BLOCKER that fleet audit events carry the acting staff member's email (`actor_label`)
  and the request address, as every audit event has since PR 4 (DATA_MODEL.md, `AuditEvent`). PR 2a does not change
  the audit writer. Whether staff identity in the audit log should become an id only is an owner decision for the
  audit rules as a whole.

### From: Phase 2 PR 2a, fleet data (recorded 2026-12-03)

- Decided 2026-12-05 (decision 25): the panel holds per-server SSH keys, encrypted in the vault, as a written
  exception to decisions 17/20. The credential guard gets one named exception for `ServerCredential` in PR 3e.

### From: Phase 1 additions from the review of PR #2 (recorded 2026-12-02)

- `npm ci` does not run as root in the frontend dev container. The SPA image builds as `node` since PR 3c; the dev
  container still runs as root (see "Follow-ups after PR 3c").

### From: Later (not scheduled)

- The `id` → 126 probe (WORKFLOWS.md §4 step 7, BREAK_GLASS.md §5) vs the `remote` surface test: make it a fixed probe inside
  `bootstrap`/`dry_run` or drop it; decide in phase 1.

### From: Follow-ups after PR 3c (recorded 2026-12-03)

- Skipped: running `npm ci` as a non-root user in the **dev** frontend container. Its `node_modules` named volume is
  root-owned, so switching the service to `user: node` breaks every existing checkout until the volume is recreated,
  and a fresh volume is root-owned too unless a small dev image creates `/app/node_modules` as `node`. Needs the
  owner's decision: add that dev image and recreate the volume once (`docker compose down` and remove
  `control-plane-dev_frontend_node_modules`).

## History (done or closed, kept for the record)

### From: Cleanup PR, recorded notes only (recorded 2026-12-05)

Fixed, each with a test or a stated proof:

- **Flaky `auth.test.tsx` "goes password → TOTP → the page it came from"** (PR #23 notes). The cause:
  `/account/security` is the old address of the account page and `<Navigate>`s to `/account` at once
  (`app/router.tsx`). The test asserted the current location, so it passed only if `waitFor` polled between the two
  navigations. A 300 ms delay before the check reproduces the CI failure every time (locations
  `["/account/security", "/account"]`). The test now records the navigations: sign-in goes to `next` first and
  settles on `/account`. It passes with the delay, and still fails if sign-in ignores `next`.
- **Hash-randomised test ids** in `tests/rbac/test_permission_matrix.py`: the ids printed sets. They are now
  `route-method` and `route`. Proof: `pytest --collect-only` lists the same ids with `PYTHONHASHSEED` 1, 2 and 3
  (before, the two parametrised tests of that file differed, the only ones in the suite).
- **celery beat's schedule file** was written to the working directory, which is the backend source tree in the dev
  container. `CELERY_BEAT_SCHEDULE_FILENAME` now points to the system temp directory (production still passes its own
  `--schedule=/tmp/...`), and `celerybeat-schedule*` is git-ignored. Test:
  `test_the_beat_schedule_file_is_outside_the_source_tree` (fails without the setting).
- **One shared `.env` reader** (`deploy/scripts/lib/env-file.sh`) for `check-env.sh`, `env-value.sh` and
  `backup.sh` (PR #22 and #23 notes). It reports a name written twice, with leading spaces or `export`, a carriage
  return, an unmatched quote, and a comment after an unquoted value (compose would cut the value there). One pair of
  quotes is still allowed (a password with `$` needs single quotes). `env-value.sh` keeps PR #23's choice to stop on
  quotes, and `check-env.sh` now reports quotes on `PANEL_DOMAIN` and `PANEL_LOCAL_PORT`, so step 5 catches what the
  runbook would stop on. `env-value.sh` also refuses a `PANEL_LOCAL_PORT` that is not 1000 to 65535. `backup.sh`
  given `PANEL_MODE` with `export`, leading spaces, a comment, CRLF or two lines now exits 2 with the reason, not a
  misleading exit 3. Tests: `tests/test_deploy_env_scripts.py` runs the three real scripts (40 cases; 24 of them fail
  against the scripts before this PR).
- **Runbook steps 7, 12 and 15** read their values first, in `if ...; then ... fi`: a STOP runs nothing else in the
  block. Proof: the three blocks, taken from the runbook text, run with stub docker, curl and ss: with a bad `.env`
  only the STOP line is printed; with a good one every command runs (step 15's `sed` checked under GNU sed).
- **`smoke-proxy.sh`'s rogue address** is the web network's gateway with `.200`, so it follows `PANEL_WEB_SUBNET`.
  Proof: the smoke test passes on the default subnet and on `172.30.248.0/24` (rogue `172.30.248.200`).
- **`verify_chain` in one snapshot** (PR 4 notes): a REPEATABLE READ, read-only transaction when called outside one.
  Test: `test_an_append_committed_during_verification_is_not_a_false_break` commits an append from another
  connection while the log is read; without the fix it reports "the head names seq 4, the log ends at 3".
- **`reset_password`'s order** (PR 3d follow-ups): the account-independent password rules first (no attempt used),
  then the attempt, the TOTP, and only then the similarity rule, as `accept_invitation` does. Test:
  `test_a_reset_link_without_the_authenticator_learns_nothing_about_the_address` (before, a link holder without the
  authenticator got "too similar to the email" and spent no attempt).
- **The credential-race tests in `tests/rbac/test_lock_order.py`** check the writer's outcome (the codes, the ended
  session, or a clean finish, as the lock order gives), so an unrelated writer failure no longer passes. Proof: 5 of 5
  runs pass; a writer replaced by one that raises an unrelated error fails.
- **`useUrlFilters`' module-level state** is reset after every test (`resetQueryWriter`, called only from
  `src/test/setup.ts`).
- **Overview's "Checked the first 200" note** now says "the first 200 active clients and the first 200 servers": the
  server scan is not limited to active servers.

Skipped: `.gitleaksignore` for known test false positives. gitleaks finds nothing in the history or the tree, so there
is no fingerprint to add; the one entry there is already by fingerprint. (A local `gitleaks dir .` also flags the
git-ignored dev `.env`, which is a real local secret file and must never be ignored.)

### From: Deployment readiness (recorded 2026-12-04)

- Closed: the PR 3c item "a production compose file and the edge nginx (TLS, the four server blocks, HSTS)". The edge
  is Caddy instead of nginx (automatic certificate renewal with no certbot timer for the owner to watch); it proxies
  `/` to the SPA image on 8080 and `/api/` straight to gunicorn, maps no host port for either, and sets
  `Strict-Transport-Security` (SECURITY_AND_PERMISSIONS.md §2, "Edge"). One site block today, not four (see "After
  first deployment").
- Found by the first runtime-only image: `kombu`'s Redis transport imports `packaging`, which nothing in
  `requirements/base.txt` declared (it came from the dev requirements). Added to `base.in`.
- Review (Codex, read-only, verdict DO NOT MERGE), nine BLOCKERs, all fixed in the second commit and checked on the
  throwaway stack: (1) the running services used the database owner, which can disable the audit triggers: they now
  connect as a DML-only role (`deploy/postgres/10-app-role.sh`), the owner is used only by the one-shot `migrate`
  service, and its password is not in their environment (compose lists each service's variables instead of passing the
  whole env file); (2) the RUNBOOK printed `deploy/.env` to the terminal: it is now copied to the password manager as a
  file and shredded; (3) a `.env` placed in a build context could enter an image: `.dockerignore` excludes it for the
  backend and the edge; (4) RESTORE.md dropped the live database after checking only the archive's table of contents:
  the dump is now loaded fully into a new database, checked, and swapped in by renaming, the old one kept; (5) the
  undo backup was taken while writers ran: writers stop first; (6) that backup's retention could delete the chosen
  dump: the dump is staged outside the backup folder first; (7) restored sessions revoked after the dump became valid
  again: every session is ended after a restore, and post-dump events are listed from the kept database to be redone
  before the panel reopens to everyone; (8) a backup could replace an earlier one with the same name: it is published
  with `ln` and never replaces; (9) the update procedure continued after a failed backup: it is one `&&` chain. The
  NOTE (an invalid CIDR passed `check-env.sh`) is fixed too.
- Re-verify (Codex, read-only, verdict DO NOT MERGE): items 1, 2, 5, 6, 7 and 9 confirmed fixed. Not fixed: (3) a
  nested `.env` (for example `backend/config/.env`) still reached the image; (4) the scratch restore database had a
  fixed name, so a live database configured with that name would have been dropped; (8) a run killed between `ln` and
  `rm` left a temporary name that a same-second retry reopened, truncating the published dump. New: the app-role script
  could log its `CREATE ROLE` statement, password included, when the role name already existed (for example
  `pg_monitor`); the RUNBOOK's `scp` could overwrite an older `control-plane.env` on the owner's computer. Addressed in
  the third commit, **after the re-verify and not reviewed again** (no third round): `**/.env` and `**/.env.*` in
  `backend/.dockerignore`; the scratch database is `restored_<time>`, created with `createdb` (which refuses an
  existing name) and never dropped; `backup.sh` writes to a fresh `mktemp` name every run; the role script refuses an
  existing role before any statement carries the password and turns statement logging off for that session; the env
  copy gets a unique name and lands in a new empty folder. Each was checked on the throwaway stack.
- Re-verify NOTE, open: `deploy/postgres/10-app-role.sh` runs only on an empty data volume. A stack started from the
  first commit of this PR would need the role created and granted by hand; no such stack exists outside the local smoke
  tests, so no migration step is written.

### From: Review notes on PR 2c (recorded 2026-12-04)

- Fixed in PR 2c after the review (Codex, read-only), each with a test: contacts stayed on screen in another tab after
  a sign-out (sign-out is now announced to every tab, which goes to its login page and empties its cache; `/api/me/`
  is asked again on focus); Redux DevTools in development recorded authenticator codes and contacts (now off in every
  build); an open Assign selection or confirmation (unassign, remove a contact, archive, restore, withdraw) sent a
  version that arrived after the person decided, so a concurrent change could be overwritten (each now sends the
  version seen when the person chose or opened it, and the server refuses a newer state with 409); the export guard
  allowed the recovery codes' download (removed, no exception left).
- Review NOTEs: the docs said someone else's change "is shown, not overwritten" after a 409, but when both people
  changed the same field the form shows this person's value (the docs now say so; a side-by-side view of both values
  is a possible later improvement); a contact write that failed kept its answer (the client with its contacts) in the
  mutation state while the dialog stayed open (each request is now reset through its own handle).
- Re-verify (Codex, read-only, verdict DO NOT MERGE): items 2 to 5 and both NOTEs confirmed fixed. Item 1 was only
  partly fixed: in a browser without `BroadcastChannel` another tab's sign-out did not reach this one. Addressed in
  the last commit of PR 2c, after the re-verify and not reviewed again: in such a browser the signed-in user is asked
  for every 60 s, so the tab finds the 401 within a minute and goes to the login page, which empties the cache.
- Re-verify NOTE, open: the header announces a sign-out to the other tabs even when the logout request failed, so
  they go to the login page while the server session may still be valid (this tab does the same today). Announce only
  after the server confirmed, or keep it as is: a failed sign-out is safer treated as done.

### From: Review notes on PR 2b (recorded 2026-12-03)

- Fixed in PR 2b after the review (Codex, read-only), each with a test that fails without the fix: a token holding a
  newline reached `http.client`, whose header check raises an error quoting the whole header (the review's BLOCKER;
  the token is now checked first and refused as `not_configured`, and that error is caught); an older poll finishing
  after a newer one could overwrite the newer poll's state (results now apply only to the poll that holds the latest
  claim); the tag filter accepted leading zeros in numeric prerelease identifiers (`v1.2.3-01`; now refused in code
  and in the database check); the network-import guard scanned listed packages only (it now scans every backend
  module but the tests, `manage.py` included).
- Re-verify notes on PR 2b (Codex, read-only, verdict MERGE): every fix confirmed. Two notes, addressed in the last
  commit (after the re-verify, not reviewed again): a token ending in a newline passed the `$`-anchored check and was
  then caught as `network`, not `not_configured`; every pattern in `releases.github` now uses `fullmatch`, and the
  tests cover a trailing newline in the token and the tag, and the leading-zero prerelease tags the filter test
  missed. The re-verify also noted that `releases 0001_initial` was regenerated inside this PR: a development
  database that applied the earlier version keeps the looser tag check until it runs `migrate releases zero` and
  `migrate` again (no shared database has it; the PR is not merged).

### From: Review notes on PR 2a (recorded 2026-12-03)

- Fixed in PR 2a after the review: renaming a server to a taken label answered 500 (now 409 `label_taken`);
  archiving a server whose client changed between the first read and the lock could miss a live client (now 409
  `stale_version`); `ram_mb` and `disk_gb` above the column range answered 500 (now 400). Each has a test that fails
  without the fix.
- Review note: the PHASES.md reorganisation and the new PR 2a items are separate commits; the first one is moves
  only.

### From: Phase 1 additions from the review of PR #2 (recorded 2026-12-02)

Acceptance of **phase 1, PR 3**, before the first scoped model:

- `Model.objects.for_user(user, permission)` with `all`/`own` scope: every manager requires a user **and** a permission
  (ARCHITECTURE.md §2).
- The queryset guard also scans services, serializers and mixins, and catches `get_object_or_404`, related managers and
  `prefetch_related`.
- The SPA's CSP at nginx (`sonner` injects a style element, so `style-src` needs a nonce or hash, not `'unsafe-inline'`).
  Done in PR 3c (hash for sonner, a per-response nonce for Radix's scroll lock).
- The image digests in `docker-compose.dev.yml` and CI are verified against the registries. Done 2026-12-03 in PR 3c
  (all four matched); the `image digests` guard now requires a digest on every image.
Acceptance of **phase 1, PR 2**:

- The absolute session timeout (14 h) and the idle timeout (60 min), enforced server-side; `SESSION_COOKIE_AGE` is only
  the cookie lifetime and is renewed on each session save.
- The endpoint guard does not trust any 401/403 by itself: every view or action whose permissions are not the standard
  deny-by-default set (login, CSRF, recovery, and later the signed webhooks) is on the allowlist with a written reason,
  and the guard fails on any non-standard permission set that is not listed.
Carried into **phase 1, PR 3** from PR 2 (recorded 2026-12-02):

- Replace the temporary `StaffUser.is_owner` flag with the Owner role and a data migration; keep the guard that no
  serializer exposes, and no API sets, who is an Owner.
- Owners can cancel a dangerous-permission waiting period; notify the user and the Owners when it ends (SECURITY §5.3).
- Revoke a user's sessions when a dangerous permission is removed (SECURITY §5.1); `/api/me/` returns real permissions.
Authentication items carried from the independent review of PR #6 were completed in PR 3b:

- Password and MFA locks apply per account and address (exact IPv4 or IPv6 /64), for at most 15 minutes; no request
  sleeps; each link burns after 5 failed attempts (Q11).
- Only a served unsafe method spends a step-up proof.
- The first Owner uses the host-printed enrolment link with their email and password.
- A failed sign-in records the attempted account as actor and target, including inactive accounts.
- Stored digests and TOTP ciphertext carry a key version. Retired keys can verify or decrypt old credentials.
- A full sign-in queues a new-session email after commit (T3).
- A valid recovery link is spent before credential checks while any network is locked.

### From: RBAC follow-ups after PR 3

- PR 3d adds the invitations endpoint and staff deactivation before the frontend pages (done:
  SECURITY_AND_PERMISSIONS.md §6.1b).

### From: Follow-ups after PR 3d (recorded 2026-12-03)

- PR 3f: the frontend enrolment page must accept invitations (send `new_password`, not `password`, for an invitation
  link). Done in PR 3f.

### From: Review notes on PR 5 (recorded 2026-12-03)

The independent review (a fresh-context subagent; the Codex run stopped at its usage limit before a verdict) found
no BLOCKER. Its NOTEs:

- Fixed: `/enrol`, `/forgot-password` and `/reset-password` had no `errorElement`, so React Router's default error
  screen (with the stack in development) would show. They now use the same error page as the other routes.
- Fixed: DEVELOPMENT.md said to reset the recovery-code mutation "once copied". The code resets it as soon as the
  request settles, which is safer, and the doc now says that.
- Confirmed, no change: the audit page uses only the `cursor` of the server's page links and never follows or renders
  them; every API value is rendered as React text (`ip` and `hash` are not shown); the audit page makes only GET
  requests; the `/audit` gate matches the server's check; the error page never reads the error; nothing in the
  frontend writes browser storage or cookies or logs to the console; the PHASES.md items removed by PR 5 are done.

### From: Review notes on PR 4 (recorded 2026-12-03)

The independent review (Codex, read-only) found four BLOCKERs, all fixed before the push: free-text reasons and role
names were stored (now `reason_given` and ids), a client-chosen `X-Request-ID` was stored (now the server-generated
id only), and an anonymous lockout or password-reset event was labelled with the target account (now `anonymous`).
Its NOTEs:

- Fixed: `verify_audit_chain --from-seq N+1 --prev-hash H` with no rows after the anchor did not compare the head hash
  with `H` (it now does); the `audit` log line was written before the commit (now after it, only for what committed);
  `auth.new_session_email_sent` was recorded when the mail backend failed (now only on success) and the reset event's
  label claimed an email was sent (now "link made, emailed next").

### From: Follow-ups after PR 3g (recorded 2026-12-03)

PR 3g closed two items of PR 3f: role edits and role assignments now carry a version, checked by the server (409
`stale_version`, step-up retries included), and the Roles and Staff forms keep the person's unsaved edits on a stale
save (the 409 carries the current state, so no second read can fail and replace the form).

- A stale role assignment whose role set gained, meanwhile, a role the actor could not have built answers 403
  `escalation`, not 409: the "you give or take only roles you could have built" check is an authorization check and runs
  before the version comparison. Nothing changes; the form shows the refusal, and reopening the panel shows why.

### From: Follow-ups after PR 3c (recorded 2026-12-03)

- Review notes on PR 3c, all addressed in the PR: the verification script now compares the whole Permissions-Policy
  list in both modes (it checked two features and skipped the header when live); the image-digest guard also reads
  `.yaml` files and flow-style `image:` keys; the github-actions updates follow the same minor/patch grouping, cap and
  manual majors; a missing asset's 404 no longer carries the one-year immutable cache header.
- Re-verification notes on PR 3c: `unload` and the client hints are now denied too (`ch-ua-high-entropy-values` also
  gates `navigator.userAgentData.getHighEntropyValues()`); the digest guard reads quoted `"image":` keys; the docs say
  the immutable header is added on success statuses only, not that a 404 is never cached. The verify script compares a
  fixed list; it cannot see the browser's effective policy, which stays a manual check (above).
