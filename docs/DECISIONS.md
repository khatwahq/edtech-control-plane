# Decisions

Made by the owner. Not reopened by these docs; reviewers check the design against this list.

1. One product only (the LMS). No Product entity. A second product gets its own control plane.
2. Servers are bought manually (by us, or by the teacher, who gives access once). Hooks for a hosting-provider API
   later; not designed now.
3. **One stack per client**, which flips from `uat` to `live` at launch (`Client.stage`). There is no simultaneous UAT
   and Live on one server. New releases are tested first on **our own staging server** (an internal client).
   *Amended by decision 39:* that testing is our own practice, not a refusal in the deploy path; a customer client
   is deployed to with no staging verification first.
4. A Teacher Panel comes after the foundation. Its API and a separate `client` user type (distinct from staff) are
   designed from the start; its screens are not.
5. Payments are recorded manually. No payment gateway.
6. Releases are detected by a signed GitHub webhook (HMAC verified) plus a daily poll as a safety net.
7. Per-client support policy, set by contract: after support ends either `stop updates` or `keep updating`, with an
   optional pinned version. The control plane refuses to deploy anything newer than the pinned version.
8. Roles are dynamic: an admin creates roles and picks permissions at any time. The permission catalog is fixed in
   code; each permission has a scope (all / own); dangerous ones are flagged. The Owner role cannot be deleted;
   nobody grants a permission they do not hold; every role change is audited. No field-level permissions.
9. Security baseline from day one: httpOnly cookies (no tokens in localStorage), mandatory TOTP, server-side
   revocable sessions, rate limiting, constant-time secret comparison, secrets only from env and encrypted at rest,
   signed webhooks, every queryset scoped to the user, every serializer with explicit fields, full audit log.
10. No VPN for now. Application-level security is the main defense; a VPN or IP allowlist can be added later
    without a redesign.
11. Stack: Django + DRF + Postgres + Celery/Redis; React + TypeScript + Tailwind (shadcn style), one data layer, one
    toast/dialog library. Modular monolith, API first.
12. Notifications: in-app + email; Telegram only for critical alerts (failed deploy, stale backup, server down).
13. One path per client, from sale to support (lead … support), one activity timeline and reminders throughout.
    Pipeline stages are data (a table), not code.
14. Patterns to re-create (written from scratch) and patterns to avoid, as listed in the Phase 0 brief.
15. A live deploy needs a **second approval when the requester has at least one eligible approver**: a holder of
    `deploy.approve` who is not excluded by the 30-day invite/grant rule (SECURITY_AND_PERMISSIONS.md §6.1 rule 11).
    Otherwise the requester deploys alone as `single_holder`, with a written reason and a critical Telegram alert. A
    per-client `always_two` setting blocks instead. An Owner bypass needs a written reason and sends a Telegram alert.
    *Amendment (a), 2026-12-02, approved by Moataz. Original wording, kept as history: "A live deploy needs a second approver only
    when at least two people hold deploy permission for that client; configurable per client. An Owner bypass needs a
    written reason and sends a Telegram alert."*
    *Amendment (b), 2026-12-02, architect-recommended, owner-confirmed:* a per-client `single` setting (no second approval) is
    kept, but only an Owner can set it (its own dangerous permission, `clients.live_approval`, held by the Owner role by
    default). Every change of a client's approval setting takes effect 24 h later and notifies all Owners. Every live deploy
    made under `single` sends a Telegram alert. Whoever removes, deactivates or re-grants a `deploy.approve` holder cannot deploy
    alone (`single_holder` or `single`) for 30 days afterwards (SECURITY_AND_PERMISSIONS.md §6.1 rule 11).
16. **Audit log: a hash chain is enough for now** (Moataz, 2026-12-03). The audit log is an append-only table whose
    rows form an HMAC hash chain; shipping it off the host to an object-lock bucket is **deferred**, to be done before
    the first real use (PHASES.md). Nobody can edit or delete an audit row through the application, not even an
    Owner. Until the bucket exists, the owner stores the chain head off the server (`audit_anchor`,
    SECURITY_AND_PERMISSIONS.md §7), which is what limits a host-level rewrite.
17. **Fleet model; support policy `stop` by default; no credentials in the panel's records** (recorded 2026-12-03,
    phase 2 PR 2a). Clients and servers are data in the `fleet` app: a client has one stack that moves from `uat` to
    `live`, and may have more than one server (a replacement, our staging server as an `internal` client); a server
    belongs to at most one client, or to none (inventory). After a client's support ends, the default policy is `stop`
    (stop updates); `continue` is the other choice, and a pinned release comes with releases (PR 2b/2d). Clients and
    servers are archived, never deleted. **No fleet record holds a credential**: no password, private key, API token,
    SSH key or cloud-provider key; a server's SSH host-key *fingerprint* is public and allowed. A guard fails on any
    model field outside `accounts` whose name suggests a credential. The phase-3 design's encrypted per-server SSH key
    (`ServerCredential`, DATA_MODEL.md) conflicts with "no credentials ever stored in the panel": settled by
    decision 25 (a written exception for the per-server SSH keys) and decision 26 (the features signing key).
18. **Releases: polling first, record only, no release notes** (recorded 2026-12-03, phase 2 PR 2b). The panel learns
    which platform versions exist by polling the GitHub REST API (daily, by command, or on demand with a 60 s
    cooldown). The webhook comes later: it needs a public URL. A release row is a **record only**: nothing trusts it
    for a deployment until the signed `release.json` (platform item P10) exists. Release notes and other free text
    from GitHub are never stored (untrusted text, XSS and size). The first commit seen for a tag is kept for good; a
    later different commit raises an integrity alert instead of overwriting it. The repository and an optional
    read-only token come from the environment at run time; the token is never stored, logged, audited or returned.
    **Outbound connections** (amended by Moataz, 2026-12-06; this replaces "`releases.github` is the only network
    code"): "The panel makes outbound network connections only to: the GitHub API, the Telegram Bot API, the configured
    email (SMTP) server, and the registered client servers (HTTPS health probes to the address on the server's record,
    HTTPS only, no redirects followed, no credentials sent; SSH as decision 25). Internal services of the deployment
    (database, cache) are not outbound. Any new destination needs a new written decision." An import-linter contract
    and a guard test name the modules allowed to open a connection. **Extended by decision 34** (the `worker`'s
    mirror only: `ghcr.io` and its redirect hosts).

Entries 19 to 23 were recorded on 2026-12-04 (phase 2 PR 2d). The owner made them earlier and numbers them in their
own list; that number is given in brackets. References in the code and docs use the numbers of this file.

19. **Merge triage** (owner's decision 21). A review blocks a merge only for: privilege escalation; an authentication
    bypass; a credential, token, step-up proof, sign-in or invitation link, or other secret stored or leaked (in the
    repository, an image, logs, the audit log, an API answer, a URL or browser storage); or data loss, including a stale
    write that silently overwrites someone else's change. Anything else (documentation broader than the code, UX, test
    quality) is a note, written into PHASES.md, and does not block. Each PR gets one independent, read-only review (the
    writer is not the reviewer) and at most one narrow re-verify of the fixes; there is no third round. A commit made
    after the last review is named in the PR's report. Staff identity in the audit log (email, address) is by design.
20. **Fleet rules; no credentials ever in the panel** (owner's decision 25; it extends decision 17). A client may have
    several servers and a server belongs to at most one client. A live, active client's server cannot be taken off it,
    decommissioned or archived until the client is suspended or archived. A server's status moves forward only. After
    `planned`, a server's address and SSH host-key fingerprint change only with the dangerous `servers.set_host_key` and
    a fresh step-up each time. Client contacts are personal data: never in the audit log, a URL, browser storage or
    logs, and gone from the browser on sign-out. The panel stores no credential of any kind (decision 17's guard). The
    design's encrypted per-server SSH key (`ServerCredential`) conflicted with this rule; decisions 25 and 26 are the
    owner's written exceptions to it.
21. **The panel is the whole company's operating system** (owner's decision 28). Every team works in it: navigation is
    grouped (Operations, Business, Admin), and every item and route is shown only to holders of its permission. Hiding
    is for the person's convenience; the server decides every request. Business teams never reach technical functions:
    servers, host keys, releases and, later, deployments have their own permissions, which business roles do not hold.
    Roles are customised by the Owner (decision 8).
22. **No data export of any kind** (owner's decision 29). *Replaced by decision 56: export is allowed, through the server
    only, and the frontend's one download is the server's file (`frontend/src/lib/exportFile.ts`, named in the guard). The
    text below holds for everything else.* The panel offers no CSV, Excel or PDF export, no download, no
    "copy all", no file built in the browser and no print used as an export. A guard test fails on such code in the
    frontend. The recovery codes' "download once" was removed under this rule (PR 2c); they are written down by hand.
    An exception needs the owner's written decision and a named exception in the guard.
23. **Update eligibility is computed at request time** (owner's decision 19). Whether a client may receive updates is
    computed on every read from its status, support policy, `support_until` and today's date: no background job writes
    it, so it is never stale. Display only until Phase 3 enforces it (DATA_MODEL.md, "Clients and servers linked to
    releases").
24. **The control plane uses the Deal CRM design system with the Khatwa logo palette (#4F46E5 / #111827 / #A5B4FC /
    #F5F5FF); remaining contrast pins are accepted.** (Moataz, 2026-12-04.) The colours are theme tokens declared once
    in `frontend/src/index.css`; everything else is the CRM's. The remaining pins are C1 to C4 in BRAND.md.
25. **Server access: SSH push, one key per server** (Moataz, 2026-12-05; the owner's open decision 27). The panel
    reaches a client server only as `ssh edtech-ops@<server>`, with one Ed25519 key per server. The key runs only the
    platform's dispatcher (a forced command) and its fixed commands, `deploy vX.Y.Z [--dry-run]`, `features install`
    and `report-token install` (the last added by Moataz on 2026-12-06: it delivers and rotates the server's report
    token on stdin, decision 33, design/observability.md §5.1); never a shell. **Also allowed, by the owner on
    2026-12-22: `agent enable`** (turns monitoring on, design/monitoring-agent.md §3; not built yet). Host keys are pinned. **A written
    exception to decisions 17 and 20**: the
    panel holds the per-server SSH private keys (`ServerCredential`), encrypted in the vault with `SSH_KEK`, which
    only the ssh-worker holds; the credential guard gets one named exception for them. A pull agent was considered and
    not chosen: SSH push is simpler, and operations on the server stay easy (design/phase-3.md §2).
26. **The features signing key lives in the panel** (Moataz, 2026-12-05). It is encrypted in the vault with its own
    KEK and used only by a `signer` background worker. Every signing needs a step-up and is audited; renewals of an
    unchanged file are signed by the system. **Accepted risk**: code running in `web` can produce any flags file for
    any client (SECURITY_AND_PERMISSIONS.md §1, T5). This is a written exception to decisions 17 and 20 for this key.
27. **Who may change features** (Moataz, 2026-12-05): anyone holding the features permission (`features.manage`),
    whatever their role. No fixed role and no second approver; step-up and audit every time. Feature packaging is a
    business function, so this is not technical access under decision 21.
28. **Flags-file lifetime** (Moataz, 2026-12-05): files last 30 days and renew automatically with 10 days left; a
    Telegram alert at 10 and at 3 days left if renewal has not succeeded. **A suspension fails closed**: it stays in
    force if the file expires, is deleted, or is replaced by an older or junk file (the platform's changes:
    design/phase-3.md §4.3).
29. **A suspended platform** (Moataz, 2026-12-05): students see a "service temporarily suspended" page and no
    content; staff can sign in read-only, with a clear banner that the platform is suspended and how to contact
    Khatwa; no new payments; no data is deleted.
30. **Every platform module behind flags; packages** (Moataz, 2026-12-05). Courses, videos, exams/quizzes, the
    question bank, student registration, orders/payments, reports and every add-on move behind feature flags (the full
    list from a platform inventory), so Khatwa sells packages per teacher and controls them per client from the panel.
    Packages are named feature sets the panel applies to a client, then signs. Because an expired, missing or invalid
    file then turns the whole platform off: renewal and its alerts are critical; deploy.sh refuses a deploy, before
    changing anything, when the file is missing, invalid or has under 10 days left; a new server gets its signed file
    before the platform first starts; the panel shows each client's package and the file's days left.
31. **Phase 3 order and scope** (Moataz, 2026-12-05): design/phase-3.md §7, with SSH push and decision 30; the
    platform prerequisites include the module inventory and gating and the deploy.sh guard. Panel PRs that need no
    server start after the design merges. The item-code readings of design/phase-3.md §0 are confirmed; X1 is dropped.
32. **Phase 3 confirmations** (Moataz, 2026-12-05). (A) Feature packaging, choosing a client's package, is a business
    function: this is how decision 27 ("any role with the permission") fits decision 21. (B) `features.manage` and
    `clients.suspend` are dangerous permissions: granting either to a person takes effect after 24 h, like the other
    dangerous permissions; a one-time wait per grant, not per action. (C) The Admin role holds `clients.suspend`
    through "all `clients.*` except `clients.live_approval`", and that is intended.
33. **Fleet observability** (Moataz, 2026-12-06): design/observability.md. (1) Each server **pushes** an aggregate
    report to the panel (`/hooks/report/`) with its own token, which can only report for that server and is stored
    hashed; the panel never reads a server with a credential. The external HTTPS probe stays, to an IP address only.
    Decision 18 is unchanged (the push is inbound). (2) Backup results come through the agent's report; the separate
    signed backup heartbeat (P2's `/hooks/backup/`) is dropped. (3) Business numbers, counts and sums only, never a
    per-person row: total students, active students 7 d / 30 d, new registrations per day, orders per day (count and
    amount), watch hours, exam attempts, interactive answers, daily actions. (4) New permissions: `monitoring.limits`
    (alert thresholds, not Owner-only), `servers.costs` (server cost), `clients.business_metrics` (business numbers,
    on a client page, so decision 21's split holds). (5) Retention: raw 48 h, hourly 13 months, daily for the life of
    the client. (6) The detailed health check with `X-Health-Token` is retired with its token; stored `HEALTH_TOKEN`
    values are deleted.
34. **The image registry, Q1** (Moataz, 2026-12-08): [design/registry.md](design/registry.md) is approved as
    recommended. (D1) Zot runs on the panel's own VPS, in `deploy/compose.prod.yml`, with no extra server. (D2) Host name
    `registry.panel.khatwahq.com`, its own Caddy site block and certificate, never behind the panel's IP allowlist.
    (D3) Per-deploy pull password; the static per-client fallback only if check V1 fails. (D4) Retention: the last 5
    tags per repository plus every tag a client's pin or current version still needs. (D5) Image integrity: option B
    (P10), before the first live client. (D6) **New outbound destinations for the `worker` only**: `ghcr.io`, the host
    GHCR redirects image layers to, and the host a release-asset download redirects to; check V8 names the exact
    hosts, which the registry PR records here, together with the import-linter contract and guard test that allow
    them, before the worker connects to any of them. This extends decision 18 for the mirror only.
    Nothing in the registry touches a client server. Q1 is closed.
    **V8, recorded by the registry PR** (from GitHub's docs, unverified until the mirror PR; no request was sent to
    `ghcr.io`): GHCR's image layers are served from `pkg-containers.githubusercontent.com` (with `ghcr.io` itself), and
    a release-asset download redirects to `release-assets.githubusercontent.com` (GitHub's list of hosts a self-hosted
    runner needs, "Needed for downloading or publishing packages or containers to GitHub Packages" and "Needed for
    downloading release assets": docs.github.com/en/actions/reference/runners/self-hosted-runners). A release-asset
    download from github.com was seen redirecting to that host on 2026-12-08. The import-linter contract and the guard
    test that allow the three hosts for the `worker` come with the mirror PR, the first code that connects to them.
35. **The client lock is one epic** (Moataz, 2026-12-08), done in this order: (P1) PR 3h, delivery of signed features
    files to the servers, using the panel's server-side signer (its design note is PR #50) and the 3e SSH channel;
    (P2) the platform's suspended mode, built by the platform; (MAIN) PR 3i, "suspend client" in the panel, wiring P1
    and P2. With the delivered file comes each client's Support WhatsApp group link, so the platform's staff
    dashboard can show "contact Khatwa Support" in its alert. The panel's order of work (Supervisor, 10:45): the registry PR, the
    signer design note (the owner delegated its review to the Supervisor), the WhatsApp link, the mirror PR, then 3h.
36. **The panel's server-side signer** (Moataz's principle, 2026-12-08; approved by the Supervisor under the owner's
    delegation, 2026-12-08, 13:35): [design/signer.md](design/signer.md), with S1–S5 as recommended. Signing never
    depends on the owner's computer: the key is born and stays in the panel's `signer`, encrypted with `SIGN_KEK`, and
    the interim signer of phase-3.md §3.1 is withdrawn. (S1) A new dangerous permission `features.sign`, separate from
    `features.manage`, with a TOTP step-up per signing; it amends decision 27 and joins decision 32(B)'s 24 h grant
    wait. (S2) Removals, suspend or un-suspend, and key rotations wait a 1 h hold, timed by the signer, with every Owner
    notified; any Owner may cancel; there is no early release. (S3) The owner generates the key on the panel's own
    server after it is live, and copies `SIGN_KEK` offline before the first signing. (S4) The platform is asked for
    P-ROT, a signed rotation file, which replaces phase-3.md §3.2's key-id proposal; the owner's existing key signs one
    rotation per server as its last act and is then destroyed, never imported. (S5) No pre-3h path is built unless 3h
    is late for the release that gates all modules. Order: PR 3d-2 (the signer) before 3h.
37. **Contabo is the default provider for client servers; the panel stays provider-agnostic** (owner, 2026-12-08).
    New client servers are Contabo VPS or VDS plans by default, and later possibly other Contabo products. Nothing in
    the panel depends on the provider. A server record keeps the provider, region, size and renewal date as data; a
    separate plan field is a later addition if wanted. The panel reaches servers only over SSH (decision 25) and the
    HTTPS health probe (decision 18), and servers push their reports (decision 33). **Risk accepted: one vendor.** An
    account suspension, billing problem or regional outage at Contabo could reach every client at once. So:
    (a) **the off-site backup target must not be at Contabo** (ARCHITECTURE.md §9 and the RUNBOOK's off-site steps now
    say another provider, never Contabo);
    (b) **staff get a Contabo sub-user** (Contabo's User Management) with only what their role needs, **never the
    owner's login**; the owner's account keeps 2FA and is used for billing only;
    (c) a Contabo API integration (read plan, renewal and status; snapshots; provisioning later) is a later item
    (PHASES.md "Later"), with its own design note first. It is the provider-API hook of decision 2 (`provider_ref`).
    It would be a new outbound destination (decision 18) and a new credential, decided then.
38. **The panel's own backups are deferred until the off-site target is chosen: an accepted risk** (owner,
    2026-12-08). The panel goes live without a backup that survives the loss of its server: the database, and with it
    the signer's encrypted key, has no automated off-site copy until the target is chosen, and by decision 37(a) that
    target must not be at Contabo. A dump on the panel's own server (`update.sh` takes one before every update) is not
    such a backup. The weekly copy by hand of RUNBOOK step 16 stays and is not optional: it limits a loss to about a
    week. **What is at risk**: the panel's database, which holds the audit log, the clients, the servers with their
    pinned host keys, the deployments, and every key encrypted under the KEKs (the per-server SSH keys under
    `SSH_KEK`, the features signing key under `SIGN_KEK`, the TOTP secrets under `DATA_KEK`). **What a loss means** (with no recent hand copy; with
    one, only the time since it): the audit history is gone and cannot be rebuilt; every client and server is entered again; every server's host
    key is pinned again and its `edtech-ops` key replaced as root (BREAK_GLASS.md §5); the features signing key is
    gone, so every server is given a new trusted key by the revocation path (design/signer.md §6.3) and every client
    is re-signed. The audit anchor kept off the server (RUNBOOK step 15) still proves which history was lost, but
    cannot rebuild it. The client servers keep running meanwhile: nothing on them needs the panel to be up, but their
    pushed reports and backup results (decision 33) are dropped while the panel is down. **Mitigation
    until then**: the KEKs (`DATA_KEK` ring, `SSH_KEK`, `SIGN_KEK`) are kept in the password manager (Bitwarden), as RUNBOOK step 10 asks (`SIGN_KEK` in two offline places), so a
    rebuilt panel gets the same keys; and each client server keeps its own installed features file, valid until it
    expires (30 days from signing, decision 28), so no platform turns off while the panel is rebuilt. **It ends** when the off-site target is chosen
    (recorded as its own entry: a new outbound destination, decision 18), set up (RUNBOOK step 16, "Off-site copy"),
    and the first backup is restored in a test (`offsite-drill.sh`, with the result in the deploy log).
39. **No staging gate for customer deploys** (owner, through the Supervisor, 2026-12-09). A client with a VPS has a
    signed contract and is deployed to directly. An image with a new release tag is ready to deploy. Testing a new
    release on an internal client is our own practice, not a refusal in the deploy path: the pre-checks no longer
    raise `release_not_staging_verified`, and the deploy screen lists every release that passes the other checks.
    The 2 weeks of dry-runs before the first panel deploy are dropped. This amends decision 3 (its last sentence).
40. **The second UAT client's launch inputs** (owner, through the Supervisor, 2026-12-09). The second UAT client
    (named in the private notes) has its VPS, brand and colours ready. Its domain is not chosen yet; that blocks only
    its `apiOrigin`.
41. **Commission and finance settings** (owner, through the Supervisor, 2026-12-09; answers FQ1, FQ2, FQ7 and FQ8 in
    direction). The commission model is chosen per client, with a default in the panel's Settings, editable per
    contract. No numbers are hard-coded. A tiered revenue share by the client's student-count band is supported; the
    owner's example default is 1–10K students 10%, 10K–50K 8%, 50K–100K 5%, and 100K+ negotiated per contract. FQ1's
    other models (flat; minimum-or-percent) stay selectable per contract. The payment terms (default 14 days) and the
    overdue-proposal days (default 30) live in Settings and are editable. The finance permissions are normal grantable
    permissions (FQ8 (1)). FQ3, FQ4, FQ6, FQ9, FQ10 and FQ11 follow the finance design note's recommendations.
42. **Tax and invoices** (owner, through the Supervisor, 2026-12-09, 10:50; FQ5 changed). Khatwa is not
    tax-registered yet, so invoices carry **no tax line** and **are issued**. Numbering is `INV-<year>-0001`,
    gapless; a void keeps its number. Delivery is in the email body, with no PDF (FQ6 (1)). If the accountant later
    says otherwise, issuing is switched off.
43. **CRM** (owner, through the Supervisor, 2026-12-09). Stages are editable (CQ1 (1), as in the Deal CRM).
    Reminders are in-app (My follow-ups). The digest channel (email or Telegram) is still open, so there is no digest
    yet. The other CQs follow the CRM design note's recommendations.
44. **Conflicting monthly reports** (owner, through the Supervisor, 2026-12-09; FQ12). A "Resolve conflict" screen
    shows both versions side by side. A person with `finance.manage` picks the correct one, with a step-up, and the
    choice is audited. Nothing closes a conflict automatically.
45. **Payment duplicate checks** (decided by the Supervisor under the owner's delegation, 2026-12-09; FQ13). A
    payment warns on a duplicate by kind plus reference, with references compared ignoring case and spaces. Refunds
    match on kind, not on amount.
46. **The panel's first server is run as our own** (owner, through the Supervisor, 2026-12-09, 13:39). The panel went
    live on a temporary host that also serves other sites (proxy mode, deploy/RUNBOOK-shared-server.md). The
    restrictions first recommended while it lives there are lifted: it may sign features files, register production
    client servers and hold real CRM contacts. The risks stay accepted, not removed: anyone with root or the docker
    group on that host can read `deploy/.env` (the KEKs) and the database, and the kernel, Docker daemon and nginx are
    shared with the other sites. One gate is NOT lifted: in proxy mode any local process on that host can send its own
    `X-Forwarded-For` (SECURITY_AND_PERMISSIONS.md, "Shared server"), which gets around the login lockout, the per-IP
    throttles and `PANEL_ALLOWED_IPS`. The fix recorded under "Before first real use" in PHASES.md (a secret header from
    host nginx that the edge requires, or a unix socket only nginx can open) stays required before any real use: real
    CRM contacts, a production client server, or a features file signed for a client. After the move to the panel's own
    server, rotating DATA_KEK and SSH_KEK, replacing the panel's SSH key on every server it reached (BREAK_GLASS.md §4,
    §5) and a new SIGN_KEK stay recommended.
47. **The panel writes to the platform repository for a client's brand edit, and only that** (owner, 2026-12-16 17:11,
    through the Supervisor; W-2). An edit of an EXISTING client's brand is pushed by the panel's bot as ONE commit on a
    new branch `panel/brand-<slug>-<n>` of the platform repository (never a fork, never a force push), opened as a pull
    request and merged by the panel only when the platform's guard `client-onboard-guard/head` (platform #220) passed
    it, posted by `github-actions[bot]`, for this PR, on a base equal to main's tip read right before the merge, with
    every other check green; merged with the head sha the status is on, squash or merge commit, never rebase. Anything
    else leaves the PR open for a person. This widens decision 18 (record only) for this one flow: the GitHub client
    is still `releases.github` (the one GitHub module), with its own token (`BRAND_EDIT_GITHUB_TOKEN`, created and held
    by the owner, never stored); the flow itself (`onboarding.brand_edits`) has no network code. Off unless
    `CLIENT_BRAND_EDIT` is set.
48. **Trusted devices: "Keep me signed in on this device for 30 days"** (the owner's decision, 2026-12-17, via the
    Supervisor). On a device the person chose to trust after a password and a code, a valid device cookie re-creates a
    normal session with no password and no code, for up to 30 days from the trust moment (not extended by use). There is
    NO step-up grace window: every dangerous action still asks the code every time. The revoke list stays (the person:
    one or all; an admin with `users.manage`: all of a user's), signing out forgets the device, and untrusted sessions
    are unchanged (idle 30 min, absolute 12 h, the lockouts). SECURITY_AND_PERMISSIONS.md §5.1a, §5.1b.
    Amended 2026-12-22 (the owner, via the Supervisor): the trusted device stays 30 days; the idle timeout goes from
    30 to 60 minutes and the absolute timeout from 12 to 14 hours. These two apply to every session, trusted or not.
49. **Contabo API, read only** (the owner's decision of 2026-12-18; built 2026-12-22). The panel reads the state and
    specifications of the Contabo instances that carry one configured tag (`CONTABO_TAG`), and links them to its
    servers on reading. A new outbound destination (decision 18): `auth.contabo.com` (the OAuth2 password grant, the
    only POST) and `api.contabo.com` (GET of the tags, one tag's assignments and the instances by id), both HTTPS, from
    `monitoring.contabo` only (import-linter contracts and guard tests; no redirect, no retry, fixed-code errors). No
    create, order, cancel, upgrade, reinstall, start, stop or secrets call exists. The four credentials and the tag come
    from the environment of the `worker` alone, typed by the owner; `web` never holds them and reads a snapshot. They
    must belong to a **separate API user with a read-only custom role** (deploy/RUNBOOK.md): the code cannot check the
    role, so this is assumed. Reads are every 15 minutes (a person may ask sooner, never within 5 minutes; a 429 pauses
    at least an hour): Contabo documents no rate limit. Contabo reports no live CPU, memory or disk use; the panel shows
    only what its own agent reports. Putting a setup key on a server needs a reinstall and is a later decision.
50. **Cloudflare in front of client domains, from the panel** (owner, R25, 2026-12-22). A new outbound destination
    (decision 18): `api.cloudflare.com` only, from `cloudflare.api`, in the default `worker` only, with a scoped API
    token from the environment (`CLOUDFLARE_API_TOKEN`; permissions in `deploy/env.example`). The token is never stored,
    logged, audited or returned. The import-linter contract and the guard test name the module. The panel adds or finds
    the client's zone, shows its two nameservers, writes the DNS records of the four names, sets SSL Full (strict) and
    one cache rule that keeps the API and signed-in pages out of the cache. **It never deletes** a zone, record or rule
    (the client has no delete method). A record it did not create is changed only with a confirmation naming that
    record as it is; where only a delete would help, a person does it. **Proxying fails closed** until the server is
    known to take the visitor's address from `CF-Connecting-IP`, trusting only Cloudflare's ranges: a minimum release
    (`CLOUDFLARE_MIN_RELEASE`), the version the server's agent reports, and an Owner's confirmation for that server,
    because a deploy does not update host nginx. The panel's own host is never proxied and never gains `real_ip`
    directives. Permission `clients.domain.manage` (dangerous, no role default); every write takes a step-up. The API
    host is proxied only when asked: Cloudflare caps a request body at 100 MB on the Free and Pro plans and lecture
    videos are uploaded through the API in one request. Off unless `CLOUDFLARE_ACCOUNT_ID` and
    `CLOUDFLARE_PANEL_ADDRESSES` are set. Once a day the worker re-reads each active zone and its four names (GET
    only, the same token and permissions); "check" reads them on request. The wizard's domain step uses that reading.
    **Test connection** (Settings, Owners only): `web` queues a request, the worker verifies the token and reads one
    zone and its DNS records (GET only), and a fixed code and the time are stored. It proves reading, not writing. The
    token stays in the worker's environment: the page can only say that it is set on the host.
51. **The panel keeps a sealed env backup vault, ciphertext only** (owner, 2026-12-22; R27). A client server's env
    backup is stored in the panel's database as an ASCII-armored age file sealed to the company recovery key, append-only
    (versions with sha256, size, date, uploader), with recorded restore drills. The recovery PRIVATE key never enters the
    panel, which decrypts nothing: it holds only the PUBLIC key (`ENV_BACKUP_RECIPIENT`), to refuse a file that is not
    labelled for it. No new outbound destination. **Condition: the panel's database must be copied off the panel host**
    (decision 38 is still open): until then, losing the panel host loses every recovery copy with it, and the vault is
    not a safe copy. Not the `vault` app (the panel's own secret fields under a KEK). Sealing a new server's env
    automatically at Prepare needs a platform server-side script and is not built.
    SECURITY_AND_PERMISSIONS.md §6.2zd.
52. **The panel manages the AI Speaking Reviewer through its admin API** (the owner's AI decisions of 2026-12-22,
    through the Supervisor). The service is a separate product on its own server and keeps its own data; the panel keeps
    only which client a tenant belongs to. One new outbound destination: the service's HTTPS address
    (`AI_REVIEWER_BASE_URL`), reached only by `aireviewer.client` (decision 18; an import-linter contract and the
    network guard), with no redirects and no retry. Only `web` holds `AI_REVIEWER_ADMIN_KEY`: a new client key is
    shown once by the service, so `web` hands it to the person who asked in that one answer (`Cache-Control: no-store`)
    and it is never stored, queued, logged or audited. Writes need `aireviewer.manage` or `aireviewer.keys` (both
    dangerous) and a fresh step-up. Money is whole numbers with a currency. Off unless both values are set.
    Added 2026-12-24: the panel also keeps a usage history per client and cycle (`AiUsageMonth`), because the service
    answers for the current cycle only. It is recorded when a report is opened and by an hourly host cron that runs in
    `web` (so the key stays out of the workers), and is never updated or deleted (database triggers).
53. **Panel self-update, first part: a root dispatcher that only previews** (owner, 2026-12-22: panel self-update
    approved, with a second Owner's approval of every run). The panel will leave one-line requests in a folder of its
    server; a root systemd path unit hands them to a fixed, hand-installed dispatcher (`deploy/host/`) that makes its
    own checks and runs only `deploy/scripts/update.sh`. This version does `preview` (`--dry-run`) and refuses `run`.
    Off: nothing installs it, no container mounts the folders, and the panel has no code for it. Two checks are
    stricter than "on main and not older": the commit must be on main's first-parent chain and must contain the
    running commit. Only the worker may ever write requests (its own uid, 10871), never `web`. The second Owner's
    approval guards against mistakes and one stolen session, not against a compromised panel: the host cannot check
    it. design/panel-self-update.md.
    As built, the panel's side (2026-12-22, through the Supervisor; still off, `PANEL_SELF_UPDATE`): Owners only; a
    second Owner approves, **or an Owner goes alone with a written reason** and a critical alert, as for a live deploy
    (decision 55). The default worker alone gets uid 10871 and the folders, and only while the switch is on
    (`deploy/compose.selfupdate.yml`). The dispatcher takes only a commit the owner has signed (`unsigned_release`):
    the client releases' Ed25519 key under its own namespace, the public key pinned on the host. A separate panel key
    and a deny-list wait for the owner. design/panel-release-signing.md.
54. **A provisioned server reports, and a verified deploy makes it `ready`** (the owner's decision of 2026-12-22:
    everything automatic). (a) The ingest accepts the live report of a `provisioned` server (before: `ready` and
    `maintenance` only, so a freshly prepared server's first deploy could never be verified). Same token, source address
    and limits; the monthly report and the business numbers still need a server in service. (b) The deploy engine moves
    a `provisioned` server to `ready` when a deployment to it is `verified`; no person's action, audited as the system.
    What follows from `ready` follows as after a hand edit: the outside probe and its alerts, maintenance, the monthly
    report, and the business-source rule. Accepted: before `ready`, "verified" is the server's own word (token and
    source address), with no outside probe. SECURITY_AND_PERMISSIONS.md §6.2g.
55. **Deploys to a live client** (first-live gate; SECURITY_AND_PERMISSIONS.md §4.4 and §6.1 rule 11; PHASES.md,
    "Gate: first live client"). A live deploy needs all of: (a) the client's go-live record (`Client.went_live_at`), which
    only the audited `uat → live` transition writes (`clients.go_live`; until it ran, a live deploy is refused,
    `live_gate_closed`); (b) release proof twice: the panel verified the signed `release.json` with the
    pinned key, and the server's own dry-run says `release_signature: verified` (option B, P10 with P5); (c) rule 11's
    approval, checked at confirm, approve and again in the ssh-worker. Where the design left room, or where less code
    could be made stricter: every client behaves as `auto` (no `single` mode, `clients.live_approval` unused);
    `single_holder` is for an Owner only (so no non-Owner ever deploys to live alone, which is what the approver-removal
    bar was for; its bar and notices are not built); the approver's own session must still be live when the run starts;
    the approval names the dry-run's digest; a reconcile re-run needs the server's proof too (no new approval, as
    designed, but only of a deployment that itself had a live approval: one started in UAT is refused,
    `reconcile_needs_live_deploy`). The transition needs the UAT sign-off and, on every server in service, a verified
    run of the installed, signed release that the server checked; no unfinished or unclear deployment; and a recent
    off-site backup, which is **a checklist item an Owner may override with a written reason** (owner, 2026-12-22:
    off-site backup is deferred), audited and kept as a warning on the client. **Decision 39 stands:** no release has to be verified on an internal client first. The "UAT" of
    `uat → live` is the client's own stage and sign-off, and the PHASES.md gate's refusal tests are a one-off acceptance
    of the platform's deploy.sh, not a per-release staging step.
56. **Data export is allowed** (the owner's decision; replaces decision 22). CSV first (Excel later). A separate
    permission per type of data (`finance.export`, `clients.export`, more with their datasets), and **every export is
    written to the audit log**. As built, with the strictest defaults while the owner's questions are open: the export
    permissions are dangerous and held by Owners only at install; a fresh step-up for every file; an export permission
    widens nothing the person may already read (the page's read permissions, scope and hidden amounts apply); contact
    phones and emails are always masked; at most 10,000 rows a file, refused above that and never cut short; a text
    cell that starts like a formula is escaped; refused attempts are audited too; no file is kept on the server. No
    export button yet (screens need the owner's approval). SECURITY_AND_PERMISSIONS.md §6.2zh.
    Added 2026-12-24: expenses, their allocations and vendors, under `finance.export` with `finance.expenses.view`.
    Allocations are a separate file, so that no expense's amount is counted twice.
    Added 2026-12-27: Excel, headings in Arabic or English, and every tab of the Finance page (contracts, invoices,
    payments, revenue share, profit and loss).
    Added 2026-12-25 (owner: record every number, with an export): clients' daily activity, under its own `activity.export`
    with `clients.business_metrics`. Counts only.
    Added 2026-12-30: the leads list, under its own `crm.export` with `crm.view` or `crm.manage`. Phones stay masked, for
    everybody; the audit names the filters and never their values. The feed of every action on the leads is a file under
    the same permissions and rules.
57. **The Khatwa AI management screen** (the owner's priority of 2026-12-24; extends decision 52). The service still holds
    minutes, packs, requests and usage. The panel adds, append-only (a change is a new row, so an earlier month keeps
    the value of its day): what a client pays a month (`AiPlan`), the service's own server cost and the GPU break-even
    (`AiSettings`), and a monthly budget per provider (`AiProviderBudget`; passing it warns and never stops). Money is
    in micro US dollars and never converted. A cost the service cannot split by provider is shown as unknown, never
    guessed. **No provider key ever reaches the panel:** it shows "configured" and at most the last four characters,
    and an answer with more than four is refused. An approval carries the person's opaque id and the cycle it was read
    in, so minutes never land in a month nobody looked at.
    As built, the Clients tab (`aireviewer/clients_tab.py`): **who sees a price.** What a client pays (plan, pack) is
    shown to `aireviewer.costs` and to `aireviewer.manage`, because whoever edits a price must see it; to anyone else
    it is null. What the usage costs us stays with `aireviewer.costs` alone. A new plan sets the client's minutes on the
    service first and is recorded only after the service said yes; a lost answer records nothing and says the outcome is
    unknown. A plan that starts before the one in force corrects an earlier month and leaves today's minutes. Approving
    a priced request does not reach an invoice yet (`clients_tab.add_to_next_invoice` is the hook).
    As built, the Money tab (`aireviewer/money.py`): plan revenue and the server's cost accrue by day, rounded once
    per calendar month; the server's cost is split by minutes used, in whole parts that add up. A total adds what is
    known and names what is missing (`incomplete`); while a client has no recorded plan, the total profit and margin are unknown,
    because its costs are in and its fee is not. Usage of a tenant linked to no client is a cost without a payer: it is
    in the totals and leaves them known. The server's cost is unknown for a period with any day before it was typed,
    and can be typed from an earlier day. The Azure figure is the service's estimate by hour of audio, not Azure's
    invoice; a cost from before the service kept the parts is in the total with no provider named, and the connection
    test's own cost is not in the report.
    **An approved request is invoiced, never charged by itself:** its price, as the client saw it, becomes one service
    charge in finance (`finance.services.record_charge`, all that `aireviewer` uses of finance), and a person reviews and issues
    the invoice. The service and the panel cannot commit together, so the charge follows the approval; one that failed
    shows as `missing` on the request and approving again adds it, once, with a new step-up. The request also says when the charge waits for a contract
    (`waiting_contract`: no invoice can be made yet) and when finance cancelled it (`reversed`).
    As built, the Providers tab (`aireviewer/providers.py`): the panel compares each provider's cost of the calendar
    month (Cairo) with its budget after each read of the providers and in the hourly usage command, both in `web` (the
    admin key stays out of the workers). Passing it raises one warning to the Owners per provider and month, without
    amounts; it clears when the budget is raised above the cost or removed, or the month ends, and is not raised again
    that month. When part of the cost cannot be split, the known part alone may raise it; otherwise nothing is raised or
    cleared.
    **Wallets of the prepaid providers** (owner, 2026-12-25; `aireviewer/wallets.py`, append-only `AiWalletEntry`): what
    is left at Anthropic, DeepSeek and OpenAI and how many days it lasts, so that money is topped up little by little. A top-up
    is recorded by hand as one expense of the Khatwa AI service and one entry, together; reversing the expense takes it
    back. A reconcile keeps the balance the provider's page shows, its difference from ours, and the service's lifetime
    total read in the same request. Remaining = that balance + later top-ups - the growth of the total, so no clock is
    compared. It is unknown, never guessed, when more was spent than topped up before any reconcile, or once the total
    was seen to go down (a restored service database): the panel records that as an entry of its own, and only a new
    reconcile ends it. A fall between two readings that has grown back by the next one is not seen. Days left use the
    average of the last seven days. Owners get one alert per provider: below 7 days a warning, below 3 critical, and a warning of its own
    while only a reconcile can say what is left; the first ends
    with a top-up or reconcile that brings 7 days or more, or from 10 days on, so it does not come and go with the hours
    of a day. A reading is used for a minute; a reconcile always asks anew. Azure is billed after use: no wallet, and a warning above 80% of its budget. The
    spend is the service's own estimate at list prices, so a reconcile normally shows a difference. **Two profits, two
    questions:** the profit and loss counts recorded expenses, so a top-up counts when it is paid; the Money tab counts
    what was used. Neither adds the two.
    **Azure's free tier** (owner, 2026-12-25; `aireviewer/free_tier.py`): the Providers tab shows the tier in use and
    how much of the month's free audio is used, counted against the service's guard, which is below Microsoft's
    allowance; the month is a UTC one. Owners get a warning from 80%
    on; a critical alert when Azure has taken no recording for ten minutes, whatever the reason; a warning when the free
    key is refused (with `auto` everything is then paid); and one after five "too many requests" answers in 24 hours.
    The tier itself is one of the service's own settings (below).
    **The service's own settings** (`aireviewer/service_settings.py`; contract: the service's main at
    7e2298b45337e24660f88089488e6ef2fff6d60b, to ship as its v1.2.0): the panel reads them, changes them and shows their
    history; the service keeps both. A change names the version it was made on, and is all or nothing. The service marks
    the settings that are for Owners alone and does not check who the person is, so the refusal is the panel's: it
    reads the mark in the same request and refuses a setting it cannot read. The service gets the person's opaque id,
    and the audit log the names of the settings, never a value. The panel shows only settings it knows by name, because a new one could be a price;
    `incomplete` says that something was left out. An older service without them is `supported: false`, not an error.
    **Prosody** (intonation and rhythm, scored too) is a choice per client, off by default, changed with
    `aireviewer.manage` and a step-up (owner, 2026-12-24: options, not fixed rules). The service keeps the switch and
    charges the higher rate in its own ledger, so the panel's cost already has it. The extra cost shown is the
    service's figure, and a service that does not know the option is refused, never shown as saved.
    The standard plan and the default pack are settings (the owner's rule: nothing is fixed in code; $400 for 20,000
    minutes and $30 for 1,000 count only until a settings row says otherwise). A change is a new `AiSettings` row from
    a day not after today; a null in a row means "not said here", so the value before it still counts. A plan of kind
    `standard` copies the standard of its own first day into its row. **A standard client's price and minutes
    therefore change only when someone records a new plan for it**, never by a change of the settings;
    `is_current_standard` false marks a client on an older standard. The default pack only prefills a new pack.

### Decision 8 amendment, confirmed by the owner on 2026-12-02

Staff users may hold any number of roles. Their permissions are the union of those roles, with `all` taking
precedence over `own`. A user with no roles has no permissions. Owner is exclusive and managed on the host.
