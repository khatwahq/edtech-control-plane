# Phases

In order. A phase starts only when the owner accepts the previous one. Platform changes (P*) are made in the platform
repository by its own PRs; this repository only proposes them (WORKFLOWS.md §14).

| Phase | Scope | Acceptance criteria | Main risk |
| --- | --- | --- | --- |
| **0 Design** | these docs | owner reviewed this PR; [DECISIONS.md](DECISIONS.md) confirmed; open questions Q1–Q5 answered | designing what the platform cannot do yet |
| **1 Skeleton, security, roles** | Django apps of ARCHITECTURE.md §2 (empty where not needed), SPA shell, CI, `vault`, `accounts` (password + mandatory TOTP, recovery codes, recovery rules, session binding, step-up), `rbac` (catalog v0, 4 default roles, grant, delay and separation-of-duty rules), `audit` (chain, advisory lock, off-host shipping), DataTable/dialogs/toasts/route gating, the control plane's own deploy and backups, `recover_owner` command | tests: only the listed endpoints are unauthenticated; no `__all__`/unscoped querysets; no grant escalation and no acting on a non-subset user (table-driven tests over role combinations); the last Owner cannot be removed; a revoked or UA-changed session fails; TOTP and recovery codes cannot be replayed; dangerous permissions stay off during the 48 h wait; secrets never in any API response; shipped audit batches verify off-host; one control-plane restore drill | auth subtly wrong; everything sits on it. Mitigation: an external review of the auth code before phase 2 |
| **2 Fleet and policy** | `releases` (webhook, poll, validation), basic `crm.Client` (with `kind`, `stage`, `live_approval`), **`SupportPeriod` with policy and pin**, `fleet.Server` (manual entry, keys, host key pin), registry decision (Q1) + Zot + mirror, release list | a real tag is `available` within 1 min by webhook, and by the poll with the webhook off; a forged signature is rejected and audited; pre-release and no-`release.json` → `not_deployable`; mirrored digests = `release.json`; a client account cannot pull another client's image, and has no usable password after a deploy (tested on the real Zot); the pin/policy check refuses a version above the pin (unit level) | registry ACL wrong → cross-client image access |
| **2.5 Platform prerequisites** (platform repo) | P1 re-test with a lost session, P2 backup heartbeat, P4 hashes in preflight, P5 downgrade guard, P9 dry-run gate | each merged with tests in `scripts/server/tests/run.sh` | platform work blocks phase 3 |
| **3 Engine** | `remote`, `jobs`, `deployments` (pre-checks incl. support policy, staging rule, dry-run, decision-15 approval, run, exit map, verify, reconcile), health polling, alerts, backup freshness, the internal staging server, BREAK_GLASS drills | on the throwaway server, every DEPLOY_SCRIPT exit code maps to the right state (fault injection); a lost session → `unknown` → reconcile re-run, never an automatic retry; a version above the pin is refused end to end; the second-approver rule matches decision 15 in all three `live_approval` modes; down/up alerts open and resolve once; BREAK_GLASS §6 phase-3 tests pass; first panel deploy on the staging server, then Captain English after 2 weeks of dry-runs | the first automated deploy on a live server |
| **4 Business** | pipeline (stages as data, transitions in code), contacts, contracts, subscriptions, manual payments, notes, todos, reminders, timeline | a client goes from lead to support with one timeline; stage names/order editable without code; reminders fire once; `own` scope hides other clients (tests per endpoint) | scope creep into a full CRM |
| **5 Onboarding wizard** | bootstrap (WORKFLOWS.md §4) as a guided flow with its deadline, DNS check, certbot resume, first deploy from `awaiting_first_deploy`, go-live checklist | a fresh VPS reaches `ready` with no password in the control plane, root SSH off at the end, the bootstrap key destroyed; a failed bootstrap is closed at 24 h; each bootstrap call notified the Owners; end state checked against SERVER_CONTRACT §2.1 | lockout or a half-hardened server |
| **6 Fleet operations** | pin management across clients, server-file updates (WORKFLOWS.md §5/§6, P3), release withdrawal | pinned and `stop_updates` clients are listed per release with the reason; a server-file update is recorded and unblocks the deploy | stale server files |
| After: **Teacher Panel** | `portal` API + screens, client users | its own security review | client users seeing other clients' data |

Phase 6 differs from the original brief: deploy-many moved to the Later list after review.

## Later (not scheduled)

- Deploy-many and batches (`DeploymentBatch`, concurrency, stop-on-failure).
- Editable pipeline transitions and their checks (v0: stages are data, transitions are code).
- Per-row DEKs and a re-wrap/rotation job (v0: one KEK per purpose, `key_version` stored).
- KPI dashboard.
- Escalation re-notifications for unacknowledged alerts (v0: one message on open, one on resolve).
- Property-based (hypothesis) tests (v0: table-driven corpora).
- Roles Account manager, Sales, Finance (v0: Owner, Admin, Operator, Viewer).
- Passkeys (WebAuthn); image signatures (P6); SSH certificates instead of per-server authorized keys; per-client deploy windows.
- Separate Postgres roles for `web` and `ssh-worker`, so `web` cannot write `Approval` (narrows T5).
