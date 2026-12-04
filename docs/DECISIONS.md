# Decisions

Made by the owner. Not reopened by these docs; reviewers check the design against this list.

1. One product only (the LMS). No Product entity. A second product gets its own control plane.
2. Servers are bought manually (by us, or by the teacher, who gives access once). Hooks for a hosting-provider API
   later; not designed now.
3. **One stack per client**, which flips from `uat` to `live` at launch (`Client.stage`). There is no simultaneous UAT
   and Live on one server. New releases are tested first on **our own staging server** (an internal client).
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
    (`ServerCredential`, DATA_MODEL.md) conflicts with "no credentials ever stored in the panel": open decision
    (PHASES.md, "Open decisions").
18. **Releases: polling first, record only, no release notes** (recorded 2026-12-03, phase 2 PR 2b). The panel learns
    which platform versions exist by polling the GitHub REST API (daily, by command, or on demand with a 60 s
    cooldown). The webhook comes later: it needs a public URL. A release row is a **record only**: nothing trusts it
    for a deployment until the signed `release.json` (platform item P10) exists. Release notes and other free text
    from GitHub are never stored (untrusted text, XSS and size). The first commit seen for a tag is kept for good; a
    later different commit raises an integrity alert instead of overwriting it. The repository and an optional
    read-only token come from the environment at run time; the token is never stored, logged, audited or returned.
    `releases.github` is the only network code in the project (an import-linter contract and a guard test).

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
    design's encrypted per-server SSH key (`ServerCredential`) still conflicts with this rule; that conflict stays an
    open decision (PHASES.md) and this entry does not settle it.
21. **The panel is the whole company's operating system** (owner's decision 28). Every team works in it: navigation is
    grouped (Operations, Business, Admin), and every item and route is shown only to holders of its permission. Hiding
    is for the person's convenience; the server decides every request. Business teams never reach technical functions:
    servers, host keys, releases and, later, deployments have their own permissions, which business roles do not hold.
    Roles are customised by the Owner (decision 8).
22. **No data export of any kind** (owner's decision 29). The panel offers no CSV, Excel or PDF export, no download, no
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

### Decision 8 amendment, confirmed by the owner on 2026-12-02

Staff users may hold any number of roles. Their permissions are the union of those roles, with `all` taking
precedence over `own`. A user with no roles has no permissions. Owner is exclusive and managed on the host.
