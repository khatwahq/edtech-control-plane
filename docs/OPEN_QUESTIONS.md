# Open questions

Ranked by importance (what blocks the most, or costs the most if wrong). Each has options, trade-offs and a
recommendation (**Rec.**). Facts about third-party software come from their official docs, read 2026-12-02;
anything else is marked **unverified**.

## Q1. How do images reach a server? (blocks phase 2–3)

Contract today: deploy.sh pulls only if an image is missing, with `docker login <REGISTRY_HOST> -u <slug>
--password-stdin` and the token read from stdin (platform:DEPLOY_SCRIPT.md, IMAGE_ACCESS.md). GHCR tokens must
never reach a server. The fallback is a human `docker save | ssh | docker load`.

**Option A: our own registry.** Requirement: one account per client that may **pull only** `edtech-backend`,
`edtech-frontend-<slug>`, `edtech-dashboard-<slug>`, nothing else, no push.

| | CNCF Distribution (v3.1.2, released 2026-09-24) | Zot (v2.1.23, released 2026-11-02*) |
| --- | --- | --- |
| Auth modes | `silly`, `htpasswd`, `token`; only one at a time ([config](https://distribution.github.io/distribution/about/configuration/)) | htpasswd, LDAP, bearer (external token server), OIDC, mTLS, API keys mentioned ([authn-authz](https://zotregistry.dev/v2.1.23/articles/authn-authz/)) |
| Per-account, per-repo, pull-only | **htpasswd: no per-repository authorization in the docs** (not found). **token: yes**. The registry enforces the JWT `access` claim (`type: repository`, `name`, `actions: [pull]`), and the **external token server decides** ([jwt spec](https://distribution.github.io/distribution/spec/auth/jwt/)). No token server ships with it (not found in the docs) → we write it | **built in**: `accessControl.repositories` with glob paths, per-user `policies`, actions `read/create/update/delete`, `defaultPolicy`, `anonymousPolicy`; the most specific path wins. Bearer mode also supported: "traditional bearer tokens … carry repository permissions in the JWT `access` claim and bypass `accessControl`" |
| Short-lived credentials | yes, via our token server (we mint them) | htpasswd passwords are static (the file is watched and reloaded); short-lived = bearer mode with our own token server, same as Distribution |
| Config reload | htpasswd "loaded once, at startup" | htpasswd hot-reloaded; whether `accessControl` reloads without a restart is **not found in the docs** |
| Keys we control | `rootcertbundle` or `jwks`, EdDSA allowed | `bearer.cert` |
| Mirroring from GHCR | proxy mode: one upstream, push unsupported, documented for Docker Hub only → do not use; copy with `skopeo copy` by digest instead | built-in sync (on-demand or periodic) that "always preserves upstream digests"; fetching by digest from upstream is **not explicit** in the docs |

\* The year comes from the docs footer: **unverified**.

**Option B: no registry.** Then images must travel over the only allowed door, `edtech-ops`, which accepts
only `deploy <version>`. Ways: (B1) a new dispatcher command `load-images vX.Y.Z`. A fixed root script reads a
size-limited `docker save` stream from stdin, loads it, keeps only the three expected `<REGISTRY_HOST>/<name>:vX.Y.Z`
tags with matching labels, and removes anything else. Then `deploy vX.Y.Z` finds the images locally (P8).
(B2) keep the human fallback for every deploy.
Trade-offs: B1 makes the control plane push about 0.33 GB per server per deploy over SSH (v1.0.0: backend 263 MB +
client images ≈ 64 MB, from `release.json`). It is a second SSH connection per deploy (contract: one) and
another root-run script that parses input. B2 does not scale to 15 clients.

**Rec.: A with Distribution v3 in token mode, plus a ~200-line token server in our `registry` app.** On each deploy,
the control plane mints a one-time password (15 min, the client's three repositories, pull only), sends it on
stdin as today, and deploy.sh's `docker login` exchanges it at `/token` for a 5-min JWT. No platform change is needed.
Mirror with `skopeo copy` by digest, then compare digests. Distribution has the smaller surface, and since we need
our own token server for short-lived credentials anyway, Zot's built-in ACL and sync bring little. Choose Zot
instead only if we accept static per-client passwords (simpler, no token server). Until phase 2 ships, keep the
manual fallback (B2).

## Q2. Approval rule for live deploys

| Option | Pro | Con |
| --- | --- | --- |
| A. a higher permission only (`deploy.live` held by few) | simple, fast | one stolen session = live deploy |
| B. always a second person (`deploy.approve`, ≠ requester) | strong, matches the risk | blocks when one person is on duty |
| C. B + Owner break-glass with a written reason, Telegram alert and weekly review | strong, never stuck | the Owner account becomes more valuable to steal |
| D. any of the above + a per-client deploy window (for example not during exam weeks or class hours) | fewer user-visible outages | needs client calendars |

**Rec.: C now, D as an optional per-client field in phase 6.** UAT deploys: one person with `deploy.uat`. Approval
is bound to the version and the dry-run digest and expires after 30 min.

## Q3. UAT and Live on one server: how do data and domains coexist?

Facts from the platform: one stack per server, `APP_DIR` basename = slug = compose project = DB volume name;
one `/etc/edtech/deploy.conf`; fixed host ports 8000/8080/8081 (`docker-compose.prod.yml`); the API origin is
baked into the frontend images per client folder (`clients/<slug>/build.json`); minimum VPS 4 vCPU / 8 GB for
**one** stack.

| Option | How | Trade-offs |
| --- | --- | --- |
| A. **Sequential** (one stack; `Client.stage` flips `uat → live` at go-live) | UAT runs on the final domains before launch; the teacher builds real content; test accounts are deleted at go-live; afterwards updates are checked on UAT-stage clients first, then live | no platform change; works with all docs today; a live client has no UAT copy of its own |
| B. **Concurrent** two stacks (`<slug>` and `<slug>-uat`) | `uat.<domain>`, `api.uat.<domain>`, `dashboard.uat.<domain>`; separate DB volume, media, `.env`, `client-config.json`; UAT with fewer workers | needs P7 (per-stack deploy.conf, dispatcher `deploy <stack> vX`, configurable ports, a second client folder → 2 more images per release), ~12–16 GB RAM, a second set of certs; UAT data must never be a copy of live personal data without consent |
| C. UAT on a separate shared server | — | contradicts decision 3 |

Also: `Client.stage` (decision 3) and the pipeline's `uat`/`live` stages (decision 13) overlap. This design keeps both
(the pipeline move sets `stage`).

**Rec.: A for the first 6 months; revisit B when a contract asks for a permanent UAT.** Needs the owner's
confirmation, because decision 3 can be read as B.

## Q4. First-install role set

Options: a minimal set (Owner, Admin, Operator, Viewer) or the business set of SECURITY_AND_PERMISSIONS.md §6.3
(Owner, Admin, Operator, Account manager, Sales, Finance, Viewer). Roles are data, so this is only a starting point.
**Rec.: the business set**, with `deploy.approve` given to Owner and Operator only, and `servers.secrets`,
`servers.decommission`, `deploy.many` to Owner only, until there are 2+ Operators.

## Q5. Disaster recovery of the control plane

| Option | RPO / RTO | Trade-offs |
| --- | --- | --- |
| A. encrypted backups every 6 h off-site + restore runbook to a new VPS | 6 h / ~4 h | cheap; a new VPS gets a **new egress IP**, which breaks every server's `from=` pin and fail2ban `ignoreip` |
| B. warm standby (streaming replica on a second VPS) | minutes / < 1 h | double cost, a second host to harden; KEKs needed there too |
| C. A + a provider **reserved/floating IP** that can move to the new VPS | 6 h / ~4 h | depends on the provider offering it (**unverified** per provider) |

During any outage, servers keep running and the platform's manual deploy fallback still works.
**Rec.: C.** Restore drill monthly. KEKs in two offline places. Later, SSH certificates (a CA in the control plane,
`TrustedUserCAKeys` on servers) would make key revocation and IP change cheaper, but that changes the
platform's `authorized_keys` design.

## Q6. Backup freshness signal

Today the control plane cannot see backups (platform:SERVER_CONTRACT.md §10), and a failed backup raises nothing.
Options: (A) signed heartbeat POST from `backup.sh` / `offsite-restic.sh` (P2): push, covers failure and absence,
needs a low-value per-server key on the server; (B) a read-only `backup-status` dispatcher command: no secret on the
server, but it is SSH polling, which the contract forbids; (C) list the restic repository's objects with read-only
storage credentials: off-site only, credentials per bucket in the control plane; (D) manual weekly check.
**Rec.: A**, with D until P2 ships.

## Q7. GitHub credentials

Webhook + release API: a GitHub App (`contents: read`). Pulling **private GHCR images** for the mirror: whether a
GitHub App installation token or a fine-grained PAT can read GHCR packages is **unverified**. **Rec.:** test the App
in phase 2; fall back to a classic PAT with only `read:packages` from a bot account, in the worker's env only,
rotated every 90 days.

## Q8. deploy.sh and a dropped SSH connection (P1)

From reading `scripts/server/deploy.sh`: output goes to stdout, and HUP/INT/TERM exit 130. A disconnect between `switch` and
`verify` might leave the new version running unverified with no rollback. **Unverified, not tested.** **Rec.:**
the platform adds a test that kills the client mid-switch, then fixes it (ignore SIGPIPE/HUP after
preflight, or detach). This must be done before phase 3's first live deploy.

## Q9. Image signing

A compromised control plane or registry could serve a malicious image with the right labels. **Rec.:** cosign
signatures in platform CI, verified by deploy.sh with a key pinned in `deploy.conf` (P6), after P5 (downgrade guard). Phase 6.

## Q10. Bootstrap without a password in any tool

SERVER_CONTRACT §2.1 plans "the owner enters the provider's root password once in the control plane's UI". This
prompt forbids pasting a password into any tool. **Rec.:** WORKFLOWS.md §4. The owner types passwords only into the
server's own prompt and rotates the root password first. The control plane uses a one-time bootstrap **key**,
turns root SSH off as one of the last steps, and destroys the key. The contract text needs updating (platform side).

## Q11. Bringing Captain English under the control plane

Captain has no `edtech-ops`, no `HEALTH_TOKEN` (last recorded unset), `/root/backups`, no swap, no off-site backup
(platform:SERVER_CONTRACT.md §11). **Rec.:** in phase 3, a manual tmux session: install edtech-ops with the new
per-server key, set `HEALTH_TOKEN` (one restart), configure restic; then dry-runs only for 2 weeks before the
first real deploy from the panel.

## Q12. Passkeys (WebAuthn)

Phishing-resistant, better than TOTP. **Rec.:** TOTP now (decision 9), add passkeys as an option after phase 3, and
then require them for dangerous permissions.

## Q13. Hosting, email, Telegram

Provider and region for the control-plane VPS, an email sender (SMTP), and a Telegram bot. No signup has been made.
**Rec.:** a provider with a reserved IP (Q5) and a different provider or region for the off-site backups. The owner decides.

## Q14. Audit and personal-data retention

3 years is a placeholder. Egyptian law requirements are **unverified**. **Rec.:** ask a lawyer before phase 4
(contacts and payments are personal data).
