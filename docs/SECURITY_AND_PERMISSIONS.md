# Security and permissions

The control plane can start a deploy on every teacher server, so its compromise is the worst event for the business.
Design rule: **a single bug or a single stolen credential must not reach every server.** Decisions:
[DECISIONS.md](DECISIONS.md).

## 1. Threat model

Assets, most valuable first: the per-server SSH keys, the registry mirror (push) account, staff sessions with deploy
rights, the per-server report tokens (stored as hashes, decision 33), client personal data, the audit log.

| # | Threat | Impact | Mitigation |
| --- | --- | --- | --- |
| T1 | Internet attacker on the panel | deploy, data theft | mandatory TOTP; argon2id; per-IP and per-(account, address) limits; address lockout (max 15 min) and per-link failure budget; server-side sessions; email on full sign-in; `cp.<domain>` can later go behind a VPN/allowlist |
| T2 | Phished password | as T1 | a password alone is useless (TOTP); step-up for dangerous actions |
| T3 | Phished TOTP (real-time proxy) | session theft | session key rotated at login and step-up; `SameSite=Strict`; TOTP replay blocked; session bound to IP prefix + user agent (§5.4); new-session email with UTC time, network and user agent; passkeys later |
| T4 | Malicious or careless insider | wrong deploy, data leak | least privilege; no grant escalation; separation of duties (§6.1); 24 h delay on dangerous grants. Live deploy: a second approver **when at least one eligible approver exists** (decision 15, configurable per client; eligibility in §6.1 rule 11). Otherwise the requester deploys alone as `single_holder`, with a written reason and a Telegram alert. An Owner may skip an available approver only as a bypass, with a written reason and a Telegram alert. `single` mode is set only by an Owner, 24 h after the change, and each deploy under it sends a Telegram alert. Removing, deactivating or re-granting an approver alerts all Owners at once and bars the actor from deploying alone for 30 days. **Accepted by design:** in a 2-person team, a stolen account invited in the last 30 days can deploy to a live client alone, with a written reason and a Telegram alert, because its only possible approver is the person who invited it. Every action is audited and shipped off the host |
| T5 | Code execution in `web` only | read/write the DB; act as any user; deploy any **genuine** release to any server | `web` holds no SSH key, no SSH_KEK, no registry credential, no GitHub credential, no signing key. **But** with DB write it can forge a deploy request and approval, which the ssh-worker will run (ARCHITECTURE.md §3, "plain statement"). It reads what `DATA_KEK` protects (TOTP seeds); report tokens are stored only as hashes, and no `HEALTH_TOKEN` or heartbeat key exists (decision 33). Without the mirror rules of §4.3 it could also write a `Release` row pointing at a foreign image and let the worker mirror it, so **an arbitrary image** would reach every server. The mirror rules close that path: the worker re-fetches `release.json` from GitHub itself and accepts only the platform's own GHCR refs. It cannot steal SSH keys or the features signing key. **Accepted risk (decision 26):** the `signer` re-checks database rows that `web` can write (requester, grants, step-up time, package, client state), so `web` can make it sign **any flags file for any client**: switch packages on or off, suspend or un-suspend, or turn a client's whole platform off (decision 30). The server's installer still refuses anything not signed by that key (design/phase-3.md §3.6). **Narrowed by decision 36** ([design/signer.md](design/signer.md) §5, §7; as built in PR 3d-2, §6.2l): a file that removes a module, suspends or un-suspends, and a key rotation (P-ROT, §6.2l) wait a 1 h hold that the `signer` starts from its own clock and seals with a MAC under `SIGN_KEK`, so a hold start written by `web` is never accepted and there is no early release; every Owner is told (in-app, email, critical Telegram) by `worker`, which `web` does not control; any Owner can cancel. **Accepted:** a file that only adds modules signs at once |
| T6 | Code execution in `worker` (or the whole host) | **an arbitrary image deployed to every server**; with the host, also SSH key and features signing key theft (with the signing key, any flags file for any client; accepted, decision 26) | The worker holds the mirror (push) account and DB write. It can push any image under a release tag, with whatever labels deploy.sh expects, and queue deploys of it. **deploy.sh checks labels only**, so that image runs on every server it reaches, with the client's database and media. Closed only by the image-integrity gate (§4.4, P6 or P10), required **before the first live client**. Until then it is limited by: immutable tags (§4.3), per-server keys + `from=` pin (§4.2), edtech-ops running only `deploy vX.Y.Z` and `features install` (no shell), the shipped audit log, fleet key revocation ([BREAK_GLASS.md](BREAK_GLASS.md) §4). **The signer (decision 36; design/signer.md §7):** `worker` alone cannot sign (no `SIGN_KEK`) or skip a hold, but it can drop or delay the hold notices, so a removal asked with a stolen `features.sign` session may go unnoticed for its hour (accepted until the notices also come from a second path; the held requests are listed by the API for the later screens). The `signer` container or the host can sign anything, including a rotation to its own key (P-ROT is built on the panel: §6.2l), which outlives a rebuild of the panel until an Owner fixes each server as root: the largest risk, by design (K1) |
| — | **Summary** | **T5 and T6 are different** | `web` alone (T5): any genuine mirrored release to any server, and any validly signed flags file for any client (accepted, decision 26); nothing else. `worker` or host (T6): an **arbitrary** image to every server, until the integrity gate ships. What holds in both: the server runs only deploy.sh; deploy.sh's migration gate, health check and automatic rollback; the shipped audit log; break-glass |
| T7 | Compromised client server attacks the control plane | lateral movement | the only credentials on a server are: during a deploy, the pull password for its own three repositories (revoked at the end, §4.3); and the server's report token (decision 33), which can only post aggregate reports for that server, and only from that server's registered address (design/observability.md §5). No path from a server to the panel beyond the ingest endpoint, bounded by observability.md §5 |
| T8 | Forged webhook / malicious release | untrusted code | HMAC before parsing; `release.json` re-fetched from the API; stable releases only; digests; a human picks the version |
| T9 | Compromised GitHub / CI | a "valid" malicious release | platform branch protection; UAT, then live with approval (a test on our own internal client first is our practice, not a deploy-path gate: decision 39). The image-integrity gate (§4.4) does **not** help here: under option B, whoever controls GitHub Actions (or the signing environment's reviewers) signs any `release.json`, and deploy.sh accepts it. Narrowed only by the signing environment's required reviewers (PHASES.md gate) |
| T10 | Secrets in logs, errors, backups | key exposure | write-only secret fields; a log redaction filter; backups hold ciphertext only; KEKs stored separately |
| T11 | Lost control plane | no deploys or monitoring | servers keep running; [BREAK_GLASS.md](BREAK_GLASS.md); restore (OPEN_QUESTIONS.md Q2) |

## 2. Web security baseline (decision 9)

- Cookies `__Host-cp_session` (staff), later `__Host-portal_session` (client users): `httpOnly`, `Secure`,
  `SameSite=Strict`. CSRF cookie + `X-CSRFToken`. No token in `localStorage`.
- No CORS: the SPA and `/api/` share one origin.
- CSP `default-src 'self'`, HSTS (two steps as platform:SERVER_CONTRACT.md §5.3), `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`.
  As built in phase 1 PR 3c, the SPA image sends `default-src 'self'`, `script-src 'self'` (no inline script, no
  `eval`), `style-src 'self'` plus one per-response nonce and two hashes for the two libraries that insert `<style>`
  elements (never `'unsafe-inline'`), `img-src`/`font-src`/`connect-src 'self'`, `object-src 'none'`,
  `base-uri`/`form-action 'self'`, `frame-ancestors 'none'`, with `nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: same-origin`, a `Permissions-Policy` that denies the features listed in
  `frontend/nginx/security-headers.conf` (any feature not listed keeps its browser default, so the list is reviewed when
  a browser adds a feature) and COOP/CORP `same-origin` (DEVELOPMENT.md, "SPA security headers and CSP"). HSTS is set by the edge, which terminates TLS, not by the SPA image.
- **Edge** (`deploy/edge/Caddyfile`, `deploy/compose.prod.yml`, added before the first deployment). Caddy, pinned by
  digest and running as an unprivileged user with every capability dropped, is the only container that publishes ports:
  80 and 443, TCP, IPv4 (the panel's DNS has an A record and no AAAA). It gets the certificate for `PANEL_DOMAIN`
  automatically, redirects HTTP to HTTPS (308), refuses request bodies above 1 MB (413; 6 MB on an expense's receipt upload), and routes `/api/*` to
  gunicorn and everything else to the SPA image. Its admin API is off; it speaks HTTP/1.1 and HTTP/2 only (no QUIC, so
  no UDP port).
  - **What is exposed**: ports 80 and 443 of the edge, and SSH (ufw allows 22, 80, 443 and denies the rest; fail2ban
    bans an address after 5 failed SSH logins, with no `ignoreip` exemption). PostgreSQL and Redis live only on the
    internal `data` network: no published port and no route to the internet. gunicorn and the SPA publish nothing and
    are reached only through the edge. Docker opens published ports past ufw, which is why nothing else is published.
    Root on the host can still reach the containers' private addresses, as with any Docker host. Docker 28 or later
    (RUNBOOK step 4) also drops packets from other hosts aimed at unpublished container ports.
  - **HSTS**: the edge adds `Strict-Transport-Security: max-age=<DJANGO_HSTS_SECONDS>` only to responses that carry none,
    so on `/api/` Django's own header (prod.py, the same variable) stays authoritative and the two never disagree. The
    value starts at 300 s (first step: a TLS mistake in the first days locks browsers out for 5 minutes at most) and is
    raised to 31536000 s (one year) after a week of working HTTPS (RUNBOOK step 17). `includeSubDomains` is off (other
    hosts under the parent domain are not ours to force) and **preload is not enabled**: a preload entry is hard to
    undo and would bind every subdomain.
  - **Headers**: the edge adds no other security header and changes none. The SPA image's CSP, Permissions-Policy, COOP,
    CORP and the rest pass through unchanged (`verify-spa.mjs --url https://<domain>/ --edge` checks them through the
    edge, plus HSTS); Django's headers on `/api/` stay Django's. The edge removes its `Server` header.
  - **Client address**: the edge trusts no proxy, so an incoming `X-Forwarded-For` is replaced by the TCP peer address;
    Django counts exactly one proxy (`NUM_PROXIES = 1`), so throttles and lockouts see the real address.
  - **IP allowlist** (decision 10, first step): `PANEL_ALLOWED_IPS`, space-separated addresses or CIDR ranges. Empty =
    off (everyone reaches the login page). When set, any other peer address gets a plain 403 before anything is proxied;
    a forged `X-Forwarded-For` does not help, since the check uses the TCP peer. SSH is not affected. A VPN can replace
    it later.
  - **Containers**: every service runs as a non-root user (edge 10001, SPA 101, backend/worker/beat `app`, postgres 70,
    redis 999) with `no-new-privileges`, all capabilities dropped, a read-only root filesystem where the image allows
    (all but postgres), memory and CPU limits and rotated logs (5 × 10 MB per container).
  - **Database roles**: the owner (the image's bootstrap superuser, `POSTGRES_USER`) owns every table and is used only
    by the one-shot `migrate` service and by backups and restores inside the postgres container. backend, worker and
    beat connect as `POSTGRES_APP_USER` (`deploy/postgres/10-app-role.sh`): SELECT, INSERT, UPDATE and DELETE on
    tables, sequences, nothing else. It owns nothing, so it cannot disable or drop the audit triggers or TRUNCATE (§7,
    "No edit, no delete"); the owner's password is not in those containers' environment.
  - **Secrets**: `deploy/scripts/generate-secrets.sh` creates `deploy/.env` (mode 0600) on the server, refuses to
    overwrite one, and prints names only; each service gets only the variables compose lists for it. The RUNBOOK copies
    the file to the owner's password manager without printing it. `.env` files are excluded from every image's build
    context. The key ring is not in the database backups and is kept offline (RESTORE.md).
- **Shared server** (proxy mode: `deploy/compose.proxy.yml` on top of `deploy/compose.prod.yml`,
  `deploy/RUNBOOK-shared-server.md`). On a server whose own nginx already owns ports 80 and 443, the panel's edge binds
  neither and manages no certificate: it serves plain HTTP on `127.0.0.1:${PANEL_LOCAL_PORT:-8090}` only
  (`deploy/edge/Caddyfile.proxy`), and host nginx terminates TLS with certbot's certificate for `PANEL_DOMAIN` alone
  (`deploy/nginx/panel.conf.template`: one new site file plus its symlink; no other site is edited). Everything listed
  above under "Edge" holds, except where this list says otherwise. The panel runs as its own compose project
  (`control-plane-panel`) with its own named networks and volumes; postgres and redis still publish nothing.
  - **The proxy chain**: `client --HTTPS--> host nginx --HTTP, loopback--> Caddy --> gunicorn / SPA`. Two proxies.
  - **Client address**: each hop writes the address it saw itself, and each hop believes only the hop before it.
    1. host nginx **replaces** `X-Forwarded-For` (and `X-Real-IP`) with `$remote_addr`, the client's TCP address, and
       sets `X-Forwarded-Proto` to its own scheme. Whatever the client sent in those headers is dropped here. It also
       sets the **hop secret** `X-Panel-Proxy-Secret: <PANEL_PROXY_SECRET>` (replacing any client value), from a site
       file only root can read.
    1a. **The hop check** (`deploy/edge/Caddyfile.proxy`, first in the site's one `route`): Caddy refuses with
       `421 Misdirected Request` every request whose `X-Panel-Proxy-Secret` is not exactly `PANEL_PROXY_SECRET`,
       before the allowlist, any forwarded header or any upstream is looked at, on every host it serves (panel, hooks,
       registry). It never falls back to the TCP peer instead: every caller of the loopback port arrives from the same
       gateway, so they would all share one address. It then removes the header, so Django, Zot and their logs never
       see it. A secret shorter than 32 characters (or empty) matches nothing, so a missing secret refuses every
       request; `check-env.sh` (and so `update.sh`) refuses proxy mode without a good one (32 to 256 of
       `[A-Za-z0-9_-]`, at least 10 different characters; `deploy/scripts/add-proxy-secret.sh` makes 64 hex). Caddy's
       `header` matcher compares with an ordinary string comparison, not a constant-time one. Accepted: the listener
       is loopback-only, Go compares strings in machine words (no per-character early exit to time), and one HTTP
       request's jitter (tens of microseconds) dwarfs any difference; a caller that could measure it is a process on
       the host, and root there can read the secret anyway. Standalone mode is unchanged: its edge has no hop check
       and trusts no proxy.
    2. Caddy trusts exactly one peer (`trusted_proxies static <PANEL_WEB_GATEWAY>/32`, `trusted_proxies_strict`): the
       host side of its published port. A connection from the host's 127.0.0.1 reaches the container from the gateway
       of the panel's `web` network (Docker's port forwarder), never from 127.0.0.1 itself, so that gateway, pinned
       by the fixed subnet `PANEL_WEB_SUBNET` (default `172.30.247.0/24`, gateway `.1`), is the container-side name of
       "127.0.0.1 on the host". From that peer Caddy keeps nginx's `X-Forwarded-For` and `X-Forwarded-Proto` and
       appends the peer: `X-Forwarded-For: <client>, <gateway>`. From any other peer (another container that could
       reach it) it replaces both headers with what it saw itself, so such a peer can claim neither an address nor
       HTTPS (Django then redirects it to HTTPS before any view runs).
    3. Django counts two proxies (`DJANGO_NUM_PROXIES=2`, set by the proxy file; prod.py accepts only 1 or 2) and
       reads the second entry from the right: the one nginx wrote. Throttles, the login lockout, the audit `ip` and
       Caddy's allowlist all see the client's real address.
  - **IP spoofing**: a client-sent `X-Forwarded-For` never reaches the position Django reads, because nginx replaces the
    header rather than appending to it. With one proxy count (the standalone setting) behind nginx, Django would read
    the gateway and lock every visitor together; with two counts but an nginx that *appended*, a client could pick its
    address. Both are covered: `backend/tests/accounts/test_network_lockout.py` (the two-proxy chain, a forged entry,
    two clients) and `deploy/smoke/smoke-proxy.sh`, which runs the real site file in an nginx container in front of the
    real proxy-mode stack and checks the published ports (127.0.0.1:PORT only), the headers, two simulated clients with
    forged headers counted on their own addresses, an untrusted peer refused, and a host process without the hop secret
    refused.
  - **Local processes cannot forge the client address any more** (closed by the hop check, 1a). Before it, anything
    that could open `127.0.0.1:PANEL_LOCAL_PORT` on the host (any process of any user, a `network_mode: host`
    container, an SSRF in another site) arrived from the gateway, was believed, and so could send its own
    `X-Forwarded-For` / `X-Forwarded-Proto` and get around the login lockout, the per-IP throttles and the
    `PANEL_ALLOWED_IPS` allowlist. Now such a caller gets 421 unless it knows `PANEL_PROXY_SECRET`, which lives only in
    `deploy/.env` (mode 0600) and the root-only nginx site files: what remains is root on the host, which can read
    `deploy/.env` and the database anyway (decision 46). Containers of the other systems sit on other Docker networks,
    which Docker isolates from the panel's; a container on the panel's own `web` network is an untrusted peer (its
    forwarded headers are replaced even with the secret). Tested by `deploy/smoke/smoke-edge-proxy.sh` (CI job
    "edge (proxy mode hop check)": the real edge image; no secret, an empty, wrong, longer, shorter or wildcard one on
    each host refused; the right one believed and removed before the upstream; an edge started without a good secret
    refusing everything), `deploy/smoke/smoke-proxy.sh` steps 6 and 7 (the whole chain: a peer and a host process
    without the secret refused and never counted by the lockout) and `backend/tests/test_proxy_hop_secret.py`.
  - **HSTS and headers**: set once, as on a standalone server. nginx adds no security header (and certbot is run without
    `--hsts`); Caddy adds HSTS only when nginx said the client used HTTPS (`X-Forwarded-Proto: https` from the trusted
    peer) and the response carries none; Django and the SPA image set the rest. `X-Forwarded-Proto: https` from nginx is
    what makes Django treat the request as secure (`SECURE_PROXY_SSL_HEADER`), so the HTTP-to-HTTPS redirect, secure
    cookies and CSRF checks work as on a standalone server. nginx sends `Server: nginx` without a version.
  - **What is exposed**: nothing new. The server's ports 80 and 443 already belong to nginx; the panel adds one server
    block for its own hostname and a loopback port.
- Rate limits: login 5/min per IP, 10/hour per (account, network); TOTP and recovery code 5/min per session; webhooks 60/min.
  Added in phase 1 PR 2: step-up 5/min per session; password-reset and enrolment links 5/min per IP, reset requests
  3/hour per account. Account keys are a digest of the normalized email, for unknown emails too.
- Secret comparison with `hmac.compare_digest` only (a grep test fails on `==` near token/secret/signature/password).
- Every queryset from `Model.objects.for_user(user)`; every serializer has explicit `fields` (lint tests).
- Redirects: only relative paths starting with `/` and not `//`.
- Unauthenticated endpoints, the complete list (amended in phase 1 PR 2, owner-confirmed 2026-12-02): login (password
  step), TOTP verify (including a recovery code), TOTP enrolment (needs the enrolment session from the password step at
  first sign-in, or from an enrolment link), the CSRF cookie, the password-reset link (request and confirm), the
  enrolment link (also how an invitation is accepted, phase 1 PR 3d), `/hooks/github/` (HMAC), `/hooks/report/` (per-server report token, stored hashed; decision 33), `/hooks/monthly/` (the same token and source rule, then an Ed25519 signature by the server's trusted report key; design/finance.md §2, PR F2), `/hooks/sales/` (as `/hooks/monthly/`; off by default, §6.2zf), `/hooks/sales-totals/` (the same; §6.2zg), the control plane's own health
  (`{"status":"ok"}`). The registry has its own auth (§4.3). Each one is on the endpoint guard's allowlist with its
  reason (`backend/tests/guards/runtime_checks.py`); the guard also fails on any other route whose permissions are not
  the standard deny-by-default set. Links are single-use and short-lived, compared in constant time, rate-limited,
  and answer the same way whatever the account.

## 3. Secret storage

v0: AES-256-GCM via `cryptography` with **one KEK per purpose**, each read from env: `DATA_KEK` (TOTP seeds) in `web`/`worker`, `SSH_KEK` (SSH private keys) in `ssh-worker` only, and, from
phase 3 PR 3d, `SIGN_KEK` (the features signing key, decision 26) in the `signer` container only. Each value
stores `key_version`, `nonce`, `ciphertext`, `fingerprint`; AAD = `table|row id|field|key_version`, so ciphertext
cannot be moved between rows. Under `SSH_KEK` the AAD starts with `ssh|`, so a value cannot move between the two
KEKs either; `web`, `worker` and `beat` start without `SSH_KEK` and refuse to encrypt or decrypt an SSH key; the
ssh-worker starts without `DATA_KEK`, and production refuses a process that holds both, or a dev-placeholder
`SSH_KEK` (`check-env.sh` refuses an `SSH_KEK` equal to `DATA_KEK`). As built in PR 3d-2 (decision 36), the features signing key is
encrypted by `features.signer` itself (AES-256-GCM under `SIGN_KEK`, AAD `features_signingkey|<row id>|features-signing-key`),
which is the one module that reads `SIGN_KEK`; the signer starts without `DATA_KEK`, and `check-env.sh` refuses a
`SIGN_KEK` equal to `DATA_KEK` or `SSH_KEK`.
Peppers (recovery codes, link tokens, session secrets) and the fingerprint key are
derived from `DATA_KEK` with HKDF-SHA256, one per purpose (`vault.services`). KEKs are generated at install and kept offline in two places, never in git or in the
backup. The API exposes only `fingerprint` and dates. There is no endpoint that returns plaintext. Destroying =
overwrite the ciphertext and set `destroyed_at`. Per-row DEKs and a re-wrap rotation job are in the Later list.
`key_version` is stored now, so they can be added without a migration of meaning.

**Rotating DATA_KEK.** Generate a new 32-byte key. Increase `DATA_KEK_ID` by one, set `DATA_KEK` to the new key,
and add the previous `id:key` to `DATA_KEK_RETIRED` on every web and worker process. Retired keys verify old
digests and decrypt old ciphertext. Remove one only after all its sessions and links expire or are replaced,
its recovery codes are replaced, and its TOTP seeds are re-enrolled or re-wrapped. Automated re-wrap is a Later job.

**The panel's own backups: what leaves the server (deploy/scripts/offsite.sh, RUNBOOK step 16).** Off by default; the
storage target is a placeholder until the owner chooses one.

| | Where it is kept | Why |
| --- | --- | --- |
| the database dumps (`control-plane-*.dump`: vault ciphertext, password hashes, digests, the audit log) | on the server (14 days) and, once configured, off-site in a restic repository on an S3-compatible bucket | restic encrypts them on the server before upload (AES-256, keyed from the restic password). The ciphertext inside them needs the KEKs, which are not there |
| `deploy/.env` (`DATA_KEK`, its ring, `SSH_KEK`, the database and Django secrets) | on the server and **offline only** (the owner's password manager, RUNBOOK step 10). **Never off-site** | with it, a dump decrypts TOTP seeds and SSH keys and verifies the audit chain. Kept apart, a leak of one side alone opens nothing |
| the restic password (`/etc/restic/panel.password`) | on the server (root, 600) and offline in its **own** note, not with `deploy/.env` | without it the off-site copies cannot be read, by anyone |
| the bucket key (in `/etc/restic/panel.env`) | on the server (root, 600; the scripts refuse group or other access) and offline with the restic password | scoped to the one bucket path. Never printed by the scripts: their own output names neither the key nor the repository address. restic's own messages (for example `restic init`, or a "no repository at" error) do name the repository address, never a key or the password, and go to the cron log |

So a stolen bucket gives restic ciphertext; a stolen bucket plus the restic password gives dumps whose secrets are still
encrypted under the KEKs; only all three together (bucket and key, restic password, offline `deploy/.env`) restore the
panel. `offsite.sh` names only `control-plane-*.dump` files to restic, never a folder, so nothing else on the server
(`deploy/.env` included) can enter a snapshot. The restore drill (`offsite-drill.sh`) only reads the repository and
writes only to a throwaway database it creates and drops. Accepted for now: the server holds the bucket key and the
restic password, so an attacker who is root on the panel's server can read and delete the off-site copies (a bucket
with object lock or an append-only key would prevent the deletion; PHASES.md).

## 4. Server access

### 4.1 SSH keys (one key per server)

- Ed25519, generated **in the ssh-worker** (`manage.py ssh_key generate|rotate|destroy|show`, run there: the command
  refuses to run without `SSH_KEK`), encrypted at once; the public key and its fingerprint are shown. The private key
  is never logged, printed, returned by the API, put in an audit event or an alert (tests capture the logs). Every
  generation, rotation and destruction writes `server.ssh_key_generated`, `server.ssh_key_rotated` or
  `server.ssh_key_destroyed` (public fingerprints only).
- A separate one-time **bootstrap key** per server, for root during bootstrap only (WORKFLOWS.md §4). It has a **24 h deadline
  from the moment it is issued**, in every state; at the end of the bootstrap or at the deadline it is destroyed (WORKFLOWS.md §4).
  The key runs only `bash /root/edtech-bootstrap/bootstrap.sh <run|harden|close> <slug> <domain>`. After a
  successful `harden` or `close`, the ssh-worker checks that root now refuses the key and destroys it; the beat task
  `fleet.tasks.destroy_expired_bootstrap_keys` (every 5 minutes) destroys any bootstrap key past its deadline. Every
  bootstrap call writes `remote.bootstrap_run` and notifies all Owners, whatever the result.
- Destroying a key overwrites its row's nonce and ciphertext. Copies made before that remain: old row versions in
  PostgreSQL until vacuum, the WAL, and every database backup taken while the key was live. They hold only the
  ciphertext, which needs `SSH_KEK` (never in the backup), so the protection of a destroyed key in a backup is
  `SSH_KEK` itself; a suspected `SSH_KEK` leak means replacing every server's key (rotation, BREAK_GLASS.md §5).
- Host key pinned at first contact, and confirmed by the Owners: the first address and pin are entered like any later
  change (below), with `servers.set_host_key` and a fresh step-up, never by `servers.manage` (in any status, at
  creation too). A mismatch fails closed with a critical alert (`server.host_key_mismatch`, one per server, reason
  and presented key: another presented key is a new alert), before authentication. The ssh-worker re-reads the
  address and the pin at connect time.
- **The 1-hour hold** (design/phase-3.md §2.1). Every setting or change of the address or host key
  (`servers.set_host_key`, step-up each time) notifies every Owner. **A server that was never prepared or deployed**
  (status `planned`, no installed release; no status leads back to `planned`) takes it at once: nothing of ours is on it
  (owner, 17 Dec 2026), and only Prepare may connect to it. Marking it as set up by hand, without Prepare, starts the hold at
  that moment. For every other server it starts a 1-hour hold, during which the
  ssh-worker refuses every connection to that server (`host_hold`). The values before the change are kept. A change
  during a hold keeps those values and restarts the hour (A → B → C: still revertible to A, the hold ends an hour
  after C). Setting a value back is a change like any other (A → B → A starts a new hold). Only an Owner can end a hold
  early, by reverting (`POST /api/servers/<id>/host-key/revert/`, `servers.set_host_key` + Owner + step-up): the kept
  values come back at once and the hold ends. Every change and revert writes `server.host_key_set`.
- Rotation: yearly, on the departure of anyone with dangerous rights, or on suspicion. Needs root
  (edtech-ops cannot change its own key): [BREAK_GLASS.md](BREAK_GLASS.md) §5. The old key is destroyed after the new
  one passes a dry-run (the ssh-worker does this on the first successful dry-run with the new key).

### 4.2 The pinned IP (`from=`)

`authorized_keys`: `restrict,command="…/edtech-ops-dispatch",from="<cp egress IP>" ssh-ed25519 …` (written by
`edtech-ops-setup.sh --from`).

- **Protects against:** a copied private key used from any other address (a leaked backup, a stolen laptop).
- **Does not protect against:** an attacker on the control-plane host, or anyone who takes over that IP at the
  provider. It does not filter port 22: SSH stays open to the world under `ufw limit`. It does not change the `deploy`
  user's password login.
- The control plane IP is **not** in fail2ban `ignoreip`. One connection per deploy never trips `ufw limit` or fail2ban,
  and a compromised control plane must be banned like anyone else if it tries the `deploy` password.

### 4.3 Registry accounts (Zot, recommended; decided in phase 2: OPEN_QUESTIONS.md Q1)

Images live under the namespace `edtech/` (`REGISTRY_HOST=registry.<cp-domain>/edtech`, platform:SERVER_CONTRACT.md §5.2).

| Account | Zot `accessControl` | Where its password lives |
| --- | --- | --- |
| `<slug>` (one per client) | `read` on `edtech/edtech-backend`, `edtech/edtech-frontend-<slug>`, `edtech/edtech-dashboard-<slug>`; nothing else | not stored between deploys (below) |
| `mirror` | `read`, `create` on `edtech/**`; no `update`, no `delete` (a pushed tag cannot be overwritten; that Zot's `update` is what allows a tag overwrite is **unverified**, test in phase 2) | `worker` env only |
| anyone else | `defaultPolicy: []`, `anonymousPolicy: []` | — |

Pull password lifecycle (per deploy):

1. At the start of `deploy.run`, the ssh-worker generates a random password, writes its bcrypt hash for `<slug>` into Zot's
   htpasswd file (Zot watches the file and reloads it, per its docs), and checks a login to `/v2/` with it.
2. It sends the password on stdin. deploy.sh logs in once and may pull all three images over a long backup step and
   several repositories. The password stays valid for the **whole deploy**, up to the 25 min job limit, and allows any
   number of pulls.
3. At the end of the run, whatever the result (`unknown` included), the ssh-worker replaces the hash with the hash of a
   discarded random value. Between deploys the account has **no usable password**.
4. Offboarding: the account and its `accessControl` entry are removed.

**Mirror rules** (`release.mirror`, worker). The `Release` row can be written by `web`, so the mirror job does not trust it:

1. It takes only the tag from the row, then re-fetches the GitHub release and its `release.json` asset itself, with the GitHub
   App credential (worker env). It works only from that copy. If its sha256 differs from `Release.release_json_sha256` → stop,
   critical alert.
2. Every `ref` must be `ghcr.io/<platform owner>/<repo>@sha256:<64 hex>`. `<platform owner>` comes from the worker's env, not the
   DB. `<repo>` must be `edtech-backend`, or `edtech-frontend-<slug>` / `edtech-dashboard-<slug>` for a slug listed in that
   `release.json` that matches an existing `Client`. Anything else → refused, critical alert.
3. Copy by digest to `registry.<cp-domain>/edtech/<repo>:<tag>`, read the digest back and compare. A tag that already exists with
   another digest is refused (immutable tags), critical alert.

These rules stop T5. They do not stop T6: a compromised worker holds the mirror account and can push directly.

**As built in the registry PR (decision 34; design/registry.md §4 has the check results).**

- **Reserved slugs.** A client's slug is its registry account, so the service account names are never a client slug:
  `mirror`, `admin`, `administrator`, `anonymous`, `root`, `zot`, `registry`, `edtech` (`fleet.validators.RESERVED_SLUGS`).
  Client creation refuses them (the serializer and `fleet.services.create_client`, 400), and the registry writer
  refuses them whatever the database holds: it never sets, revokes or removes their htpasswd lines, and never gives
  them an access rule. A server label is not an account and may use any slug.
- **The writer.** Only the ssh-worker writes htpasswd and Zot's generated `config.json` (`remote.registry`, one file
  lock, atomic replace). The password is 256 random bits, bcrypt cost 6 (Zot pays the cost on every request; the cost
  adds nothing against guessing a random secret), returned in memory to the caller only, and revoked at the end of the
  deploy or by the sweep after 25 min (design/phase-3.md §5.2). Zot reloads both files without a restart (V1, V2).
- **The grant and its limit.** Zot reads one htpasswd file only (V7 fails), so the `mirror` hash is in the file the
  ssh-worker writes; and since the ssh-worker writes Zot's whole configuration, it could also change the access rules.
  A compromised ssh-worker can therefore push (T6), as a compromised worker can. P10 (§4.4) limits the damage: a pushed
  image is in no signed `release.json`. Unchanged: `web` holds no registry credential.
- **Sessions.** Zot gives a session cookie to a request with its UI header, and that cookie outlives a revoked
  password (V4b). The edge drops that header and every cookie on the registry host, so every request reaching Zot
  carries its password and is checked against the current htpasswd; the UI, search and API keys are off.
- **Exposure.** `REGISTRY_DOMAIN` has its own certificate and no IP allowlist; only `/v2/` is served, bodies above 1 MB
  are refused (pulls only: the mirror pushes on the internal network). Stock Caddy has no rate limiter, so Zot applies
  one (20 requests a second over all clients) and its container is capped at half a CPU; on a shared server host nginx
  also limits per address (`deploy/nginx/registry.conf.template`).

**As built in the mirror PR (decision 34; `releases.mirror`, `releases.mirroring`).**

- **Who holds which credential.**

  | Credential | Held by | Never in |
  | --- | --- | --- |
  | `REGISTRY_MIRROR_PASSWORD` (the `mirror` account) | `worker` env (`PANEL_SERVICE=worker`) | `web`, `beat`, `migrate`, the ssh-worker: production settings refuse it there |
  | `GHCR_USERNAME`, `GHCR_TOKEN` (read-only packages; optional, empty = anonymous reads of public packages) | `worker` env | the same |
  | `REGISTRY_MIRROR_HTPASSWD_HASH` (the bcrypt hash of the mirror password) | ssh-worker env | every other service (refused) |
  | `RELEASES_GITHUB_TOKEN` (read-only; the release poll and the mirror's re-fetch) | `web`, `worker`, `beat` (as before) | the ssh-worker |

  `deploy/scripts/generate-secrets.sh` makes the mirror password and its hash together (cost 6, like the per-deploy
  passwords: the password is 256 random bits); `add-mirror-secret.sh` adds them to an existing env file. The GHCR token
  is entered by the Owner. **Q4's recommendation** (unverified which works): a fine-grained token or a GitHub App, if
  it can read the platform's private GHCR packages; otherwise a classic token with only `read:packages`; in the
  worker's env only, rotated every 90 days (deploy/RUNBOOK.md, "The GHCR mirror").
- **The mirror's hash in htpasswd.** The ssh-worker keeps the `mirror` line equal to `REGISTRY_MIRROR_HTPASSWD_HASH`
  when it starts and on every sync (`remote.registry.sync_access`), so after a rebuild or a restore the mirror logs in
  again without anyone typing a password. A hash is not the password: the ssh-worker gains no push right from it (it
  could already replace the line, above).
- **The rules, as enforced.** (1) Only the tag is read from the `Release` row; the release, its `release.json` asset
  and its `release.json.sig` (P10; none for an unsigned release) are fetched from ONE asset listing on
  `api.github.com` with the read-only token, each download following one redirect, to
  `release-assets.githubusercontent.com` only, without the token, at most 1 MiB and 16 KiB (deploy.sh's bounds) and
  exactly the listing's size. The pair is stored byte for byte with the file's sha256 (`Release.release_json`,
  `release_json_sig`, `release_json_sha256`), written by the mirror job only, and sent to deploy.sh on stdin
  (`remote.services`). With the release key pinned (`RELEASE_SIGNERS`, worker env, public), the signature must
  verify (SSHSIG, `edtech-release-v1`, `releases.release_signature`) before anything is stored; a pair that does not
  is fetched once more (the platform uploads release.json, then the .sig), then the run fails
  (`release_signature_mismatch`, warning; a `.sig` gone from a release that had one fails the same way); on the 3rd
  consecutive failing run of the same release, the critical integrity alert `release_signature_persistently_invalid`
  (only a run whose pair verified resets the count). Without the key the pair is stored `signature_unverified`. A later
  different file is refused, except the platform's build-client change agreed with the platform: the new pair
  verifies with the pinned key, and compared as parsed JSON exactly one client was added or replaced, everything else
  equal and `skipped_clients` only losing that client. An added client, or a replaced one the panel never mirrored for
  that release, is stored at once (audited `releases.release_json_changed`; a replaced one also opens a warning). A
  replaced client the panel DID mirror is a **rebuild** (GAP 8b): the version tag stays immutable; the client's recorded
  images must sit under their tag (only checked, never copied: absent `rebuild_base_missing`, another digest
  `tag_exists`, a record that is not the stored pair's `rebuild_base_unrecorded`, all critical); its new images are
  copied under the derived tag `<version>-r<N>` after every other image (N past any `-r<N>` Zot already holds with
  other images, an orphan of a run that died before recording its row, never overwritten; one holding these very
  images is reused); the release keeps its pair and image rows (so
  every deploy still sends the old pair and servers keep the old digests), and the new verified pair is kept on a
  pending `ReleaseRebuild` (audited `releases.client_rebuild_mirrored`, a warning to the Owners
  `release.client_rebuild_pending`). A newer file supersedes it (`releases.client_rebuild_superseded`). **An Owner
  accepts it** (`POST /api/releases/<id>/rebuilds/<rebuild>/accept/`, step-up `releases.accept_rebuild`, with its
  `version`; audited `releases.client_rebuild_accepted`; never automatic): refused when superseded or accepted, when the
  release's pair is no longer the one it replaced (`release_changed`), when its pair does not verify now with the
  pinned key or is no longer that one-client change (`not_verified`), during a mirror run or an active deploy job of
  that client for the release. Accepting makes it the release's pair and that client's `ReleaseImage` digests: deploys
  then send the new pair, which differs from the old one only in that client's entry, and its servers pull the new
  digests (kept under the derived tag, which the registry's retention keeps by name). The same file with a new signature is accepted only if
  it verifies (`releases.release_json_resigned`). (2) Every
  `ref` must be `ghcr.io/<owner of RELEASES_GITHUB_REPO>/<repo>@sha256:<64 hex>` with the entry's `digest` equal to
  it, and `<repo>` must be `edtech-backend` or the frontend or dashboard of the client it is listed under; a client of
  `release.json` that is not one of the panel's clients (archived, unknown or a reserved name) is not copied at all. (3)
  `skopeo copy --all --preserve-digests` by digest to `edtech/<repo>:<tag>` on `http://zot:5000`; a tag that exists
  with the same digest is left alone, with another digest refused (critical; a client's images after an accepted
  rebuild are expected under its derived tag); after a copy the digest is read back (sha256 of the
  manifest's bytes) and compared. skopeo runs with the panel's signature policy (sources from `ghcr.io` only; the
  digest is the integrity check here, the signature is P10's) and the panel's `registries.conf` (no mirror or alias).
- **Refusals and alerts.** A rule's refusal (`foreign_ref`, `digest_disagrees`, `tag_exists`, `digest_mismatch`,
  `release_json_changed`, `release_signature_changed`, `rebuild_base_missing`, `rebuild_base_unrecorded`,
  `rebuild_tag_invalid` (a rebuild of a release whose tag is not `vX.Y.Z`), an invalid or other-version `release.json`)
  opens a **critical** alert and records
  `release.mirror_refused` (`integrity: true`); a failure (network, configuration, a copy Zot refused) a **warning**
  alert, the same event with `integrity: false`, and no automatic retry. Success records `release.mirrored` with the
  tag, repositories and digests, and `ReleaseImage` rows. No detail, log line, task argument or result carries a
  credential (tests/releases/test_mirror.py).
- **Who triggers it.** A holder of `releases.manage` (`POST /api/releases/<id>/mirror/`, audited
  `release.mirror_requested`; a withdrawn release is refused), or an Owner on the host (`mirror_release <tag>`,
  `mirror_needed`, run in the `worker` container). Nothing mirrors automatically on poll.

Fallback if the reload proves unreliable in phase 2 (timing is **unverified**): a static password per account, rotated
every 90 days, encrypted with `SSH_KEK`, sent at deploy time, revoked on offboarding. Adding or removing a client
changes `accessControl`. Whether that needs a Zot restart is not in Zot's docs: **unverified**.

### 4.4 Image-integrity gate (before the first live client)

deploy.sh checks the image labels (version, client, API origin). Anyone who builds an image can set those labels. So anyone who
can push to Zot (T6) can get any image deployed. The fix must be checked **on the server**, against something the control plane
cannot forge.

| Option | How | Stops T6? | Cost |
| --- | --- | --- | --- |
| A. P6 image signatures | platform CI signs each image (cosign); deploy.sh verifies against a public key pinned on the server at bootstrap | yes | cosign on every server; offline verification details **unverified** |
| B. P10 signed `release.json` | platform CI signs `release.json` (`ssh-keygen -Y sign` with one fixed namespace, already on Ubuntu); the control plane passes the signed file on stdin; deploy.sh verifies it with a pinned public key, checks that the signed version **equals the version it was asked to deploy** and that its own slug is listed, and pulls and checks **by the digests it lists**, refusing anything else | yes (not T9) | one CI step; the stdin protocol gains a second item (platform change); needs P5 |
| C. immutable tags + digests sent by the control plane | Zot refuses tag overwrites; the control plane sends the expected digests | **no**: a compromised worker sends its own digests | defense in depth only (immutable tags are in §4.3 anyway) |

**Rec.: B** (one key, one check, no new tool on the servers); A if the platform adopts cosign for other reasons. **Phase 2 decides
A or B** (PHASES.md). The signing key lives in platform CI only, never on the control plane.

What B does and does not stop:

- A compromised `web` or `worker` cannot forge a signature. It **can replay** any older, genuinely signed `release.json`, so
  deploy.sh must refuse a signed file whose version differs from the requested `vX.Y.Z` or that does not list its own slug, and
  the **P5 downgrade guard ships together with B**. Otherwise an attacker can roll a server back to an old release that has
  known holes.
- It does **not** protect against a compromised GitHub or Actions (T9): the signer signs whatever the workflow gives it.
- Before the gate opens (PHASES.md, "Gate: first live client"), these must be written down and tested: key storage (an Actions
  **environment** secret whose environment has required reviewers) and who can trigger a signing; the fixed `ssh-keygen -Y`
  namespace; how the pinned public key is rotated and revoked on every server (as root, [BREAK_GLASS.md](BREAK_GLASS.md) §5).

**Gate:** it applies when a client's
stage **becomes** `live`. Until the chosen option is merged in the platform repo and tested end to end, the go-live transition
is refused, and the control plane deploys to no client with `Client.stage = live`. It does not apply while a client is `uat`:
the internal staging server, and the first client, which is a UAT client with demo data and no real students (phase 3).

**As built (decision 55).** A live deploy passes only with the go-live record (`Client.went_live_at`), a release whose
signed pair the panel verified (`release_not_signed`), the server's own `release_signature: verified` on the dry-run's
preflight line (`server_release_unverified`) and rule 11 (`second_person` through
`POST /api/deployments/<id>/approve/` with step-up `deploy.approve`, or an Owner alone with a reason:
`single_holder`, `owner_bypass`, a critical alert). A reconcile needs no new approval, so for a live client the
deployment it re-runs must have had a live one: one that started while the client was UAT is refused
(`reconcile_needs_live_deploy`) at the request, the confirmation, the run and in the ssh-worker.

**As built, the transition** (`deployments.golive`, `POST /api/clients/<id>/go-live/`): `clients.go_live` (dangerous,
scope `all`; `own` waits for a meaning of "own") with client and server readers, step-up `clients.go_live`, the client's
slug typed, the UAT sign-off (its date and a note saying who signed and how). Checks: the client is active; no
deployment of it is unfinished, `unknown` or `needs_human`; it has a server in service; on **every** such server the
last run is `verified`, of the installed release, with a panel-verified signed `release.json`, and the server itself
said it checked it (the gate); every such server has an ok off-site backup of the last 26 hours. The backup is a
checklist item, not a hard block (owner, 2026-12-22): an Owner may override it with a written reason, which is kept on
the go-live record (never in the audit log) and marks the client `offsite_backup_waived`, a warning that stays.
**No demo data is deleted before every server proved it can finish**: each server in service must have answered the
read-only `set-stage check` with `ready` in the last 24 hours (asked by `POST .../go-live/check/`, `clients.go_live`, no
step-up), and the go-live job asks every server again, and does its dry run, before the first deletion on any of them. After the deletion each server is asked
for a second dry run: only `nothing` counts (`demo_data_left` otherwise), it is audited (`client.demo_purge_verified`),
and no server is told `set-stage live` before every server said it. Each of these tasks, when it starts, also compares
the client's servers in service with those the run began with, and does nothing when one came or went
(`servers_changed`). No answer, an old one or
any other answer counts as no (`golive_scripts_too_old`), and nobody can override it. When the answer to a deletion is
lost, the server's row says `may_have_removed` and the audit log has `client.demo_purge_unconfirmed`;
`demo_data_removed` (yes, maybe, no) answers for every attempt so far, not the latest alone. Each server also has
`applied` and `marked_live` (yes, maybe, no): the newest thing an attempt, or a check that a person asked for, learned of
the server's stage, because one server can be Live already when the next one refuses. The client is then still in UAT,
and the critical alert `clients.golive_partial` names those servers. It is looked at every minute outside a run: it is
replaced when it would name others, and closes when a go-live ends well, when no server in service is or may be Live, or
when the client is archived. It writes `GoLive`, `stage`, `went_live_at`, audits `client.went_live` and emails every Owner. The `GoLive` row is
append-only in the database too (`UPDATE`, `DELETE` and `TRUNCATE` raise; deployments migration 0014). A guard test
fails on any other writer. No second person is asked for the transition itself; every live deploy after it needs rule 11.

**A go-live done by hand** (`POST /api/clients/<id>/go-live/record/`, `golive.record_by_hand`) is written down
afterwards; nothing runs on a server. An Owner only, with step-up `clients.go_live`, the slug typed, the real day, the
UAT sign-off, a written reason and the statement that the demo data was removed (the panel cannot see that). The gate's
proof (a verified deployment) cannot be asked for, so each server in service must itself have answered `set-stage check`
with `live` in the last 24 hours (`golive_server_not_live` otherwise; nobody can override it). The `GoLive` row says
`by_hand`, its proof names those answers, the audit event is `client.golive_recorded`, and every Owner is emailed. Every
later deploy to the client is a live deploy with all its checks.

**The contact details and payment numbers of a client's site** (`deployments.site_settings`) are read from each of its
servers with `client-config show` over the edtech-ops forced command; nothing changes there.
`GET /api/clients/<id>/site-settings/` answers every client reader with the contacts, and with the payment numbers only
for `clients.payment_edit`; `POST .../refresh/` reads again and needs `clients.contact_edit` or `clients.payment_edit`
(both dangerous, scope `all`), no step-up. One read per server at a time; it neither waits for a deployment nor holds one
up. The values stand in the database and in the API's answer only: never in a log line, an audit entry, an alert or a
task argument. The request is the audit event `client.site_settings_read`, with the server ids.

**Changing them** (`deployments.site_changes`, `POST /api/clients/<id>/site-settings/`) uses `client-config set`; the
site's backend restarts. Each block needs its own permission, every request a fresh step-up (`clients.site_settings`),
and a new InstaPay or wallet value is typed twice. The ssh-worker checks everything again, reads the server, and stops
with the site untouched when a changed value is no longer what the person saw, or when students are in a timed exam and
the person did not accept that. What was not changed goes back exactly as it was read. A server with a cut-off change is
asked alone, with both permissions, and every value must still be the one on the screen. No clear answer is `unclear`:
never taken for done or for not done; the panel reads the server again and that decides. Old
values count as "not changed" only half an hour later, because the server may still be at it; until then no other change
of that server is taken. Every Owner is emailed when a
payment value changed, and at once when that is not known. Audit events (`client.site_settings_change_requested`,
`server.site_settings_finished`) and mails hold field names and the last three characters of an InstaPay or wallet value;
the values stand in the job only until it is settled. The alert `server.site_settings_unsure` is critical when the
server could not go back to the old values. No second person is asked.

**Going live is a dangerous action**, so the gate cannot be skipped by editing a field: `Client.stage` is read-only in every
serializer. Only two transitions write it (DATA_MODEL.md §2.1): `deploy → uat` sets it from null to `uat` after the first verified
deployment, and `uat → live` is the **only writer of `live`**. Nothing sets it back from `live`: a first deploy on a replacement
server leaves it `live` and counts as a live deploy (rule 11). That transition needs `clients.go_live`
(dangerous) + step-up + a typed confirmation, checks the gate, the UAT sign-off and the off-site backup, and writes
`AuditEvent(action=client.went_live)` with the gate result; all Owners are notified. A test fails if any code path other than
the transition writes `stage`.

## 5. Sessions and 2FA

### 5.1 Login and step-up

Email + password → a `mfa_pending` session (TOTP endpoints only, 5 min) → TOTP → full session. The session key
rotates at each step. TOTP is mandatory for every staff user (RFC 6238, 6 digits, 30 s, ±1 step, replay blocked by
`last_totp_step`); enrolment comes before any other endpoint. Idle timeout 60 min, absolute 14 h, every request checks `revoked_at`.
Dangerous permissions need a step-up (a fresh TOTP) and a typed confirmation. All of a user's sessions are
revoked on password change, TOTP reset, deactivation, or removal of a dangerous permission.

Implemented in phase 1 PR 2 (amended, owner-confirmed 2026-12-02):

- **Sessions** are `UserSession` rows (no Django session framework). The `__Host-cp_session` cookie holds
  `<session id>.<secret>`; only an HMAC of the secret is stored and compared in constant time. A sign-in revokes any
  session the browser presented (fixation). Logout and revocation set `revoked_at`; the user lists and revokes their
  own sessions. A user with a pending sign-in is anonymous to every other endpoint.
- **Same answer for every failure**: unknown email, wrong password, locked, deactivated, and "TOTP was reset, use the
  link" all give `400 invalid_credentials` after exactly one password-hash computation.
- **Lockout** applies to one account and one address: the exact IPv4 address, or the IPv6 /64. Five consecutive
  failures lock that pair for one minute. Each failure after expiry doubles the lock, up to **15 minutes**. Attempts
  during the lock leave it unchanged. Five wrong codes end a pending sign-in. No request ever waits or sleeps: there is
  no cross-network delay, so failures can never tie up a server worker. The per-IP limits and the per-(account,
  address) login limit stay. Full sign-in clears the signing address.
- **What a third party can still do.** Anyone on the **same public address** as the user (the same office NAT, VPN exit
  or carrier-grade NAT) can lock that address for that account for up to 15 minutes at a time, and keep renewing it.
  Every other address still signs in, and host recovery (`recover_owner`) always works. The real mitigation is to
  expose the panel only over the VPN, so no stranger shares the address; until then this is accepted.
- **Links have their own budget.** Each reset or enrolment link allows **5 credential checks** (code, password or
  email), whatever the network, so 5 failures burn it. Every check, on every path, is preceded by ONE conditional
  update that takes an attempt and requires the link unused, not expired and under the budget; while any address of
  the account is locked, that same statement also spends the link. So no interleaving of requests gets a sixth check.
  A successful check then marks the link used with one conditional update (unused and not expired at that moment).
  A password that fails the password policy uses no attempt.
- **Reset answers the password policy before the TOTP check.** A reset with a too-weak new password gets the policy
  messages before its TOTP code is checked, and without using an attempt. This is accepted: link tokens carry 256
  random bits and are unguessable, so the answer only tells someone who already holds a valid token that it is valid,
  and the policy messages are public.
- **Rollout note.** Locks were keyed on IPv4 /24 before this change. Old /24 lock rows no longer match sign-ins (now
  keyed on the exact address), but until they expire (one hour at most) they still count as "an address is locked",
  so a valid link presented in that hour is spent before its credentials are checked. No installation exists yet, so
  no data migration clears them. Redeeming a link is not subject to the account login limit (only the per-IP link limit), so a locked-out
  user can still use a valid link. If any address is locked, a valid link is spent before credentials are checked.
  Otherwise a wrong code, password or enrolment email counts against the link and the address. This includes a wrong
  email with the right password. Successful redemption, enrolment confirmation, Owner TOTP reset and host recovery
  clear every address lock.
- **Password changes and sign-ins do not interleave, and no lock is held across a hash.** A sign-in (and an
  enrolment redemption) reads the stored hash without a lock and verifies the password outside any transaction. A
  short transaction then locks the account row, re-reads the stored hash and compares it with the one just verified:
  if a reset changed it in between, the sign-in fails; otherwise the session is created in that same transaction. A
  reset hashes the new password first, then locks the row only to write it and revoke the sessions. The row lock is
  held for milliseconds, so concurrent sign-ins for one account never queue workers behind a password hash.
- **Step-up proof** is bound to **one purpose**, used **once**, and valid at most **5 min** (`UserSession.step_up_at`,
  `step_up_purpose`); the endpoint answers `403 step_up_required` with that `purpose` until then. The session key
  rotates at each step-up. Only an unsafe method served by the view spends the proof. Every session write is a
  conditional update of the fields that operation owns, on a session that is not revoked, so a stale copy can never
  write a spent proof back or undo a revocation. A harmless test endpoint (`POST /api/auth/step-up/test/`) proves the flow.
- **Enrolment** sessions live 15 min. The seed being enrolled is stored encrypted on the session and moves to the user
  only on confirmation, so an abandoned enrolment never replaces a working authenticator. Confirmation issues new
  recovery codes and revokes every other session.

### 5.1a Step-up is unchanged: no grace window (owner decision, 2026-12-17)

Every dangerous action in `accounts.services.STEP_UP_PURPOSES` asks a fresh code every time, as before: one proof, one
purpose, used once, valid 5 minutes. There is no grace window, and a trusted device (§5.1b) changes nothing here.

### 5.1b Trusted devices: "Keep me signed in on this device for 30 days" (decision 48)

After a password and a TOTP the person may tick "Keep me signed in on this device for 30 days". The server stores a
`TrustedDevice` (user, random id, a keyed digest of a high-entropy secret, never the secret; created, last used, expires,
a coarse label (browser and system from the User-Agent), the first and last IP, the person's `roles_version` when it was
trusted, its browser family (browser and system, as the label), the network where a code was last typed on it, and the
day and network of its last new-sign-in notice). The browser keeps
`<user id>.<device id>.<secret>` in the `__Host-cp_device` cookie: Secure, HttpOnly, SameSite=Strict, Path=/, no Domain,
`Max-Age` = `TRUSTED_DEVICE_DAYS`. No browser storage holds it.

**The exact rule.** When a request to `/api/` has no live session (the browser was closed, or the session idled out or
reached its 14 h), the middleware calls `resume_from_device`. A fresh **normal** full session (idle 60 min, absolute
14 h, as any other) is made with no password and no code only if ALL hold, checked inside one transaction on the account
row and the device row as they are now, both locked: the account is active and enrolled (no enrolment link pending); the
cookie names a device of THAT account and its secret matches (constant time, `vault.verify_digest`); the device is not
revoked and is within `TRUSTED_DEVICE_DAYS` (30) of the moment it was trusted (use never extends it); the person's role
set (`roles_version`) is the one it was trusted with, otherwise the device is revoked (`roles_changed`); the browser
family of the request is the one it was trusted from (the session's User-Agent binding, kept for the device), otherwise
the device is revoked (`ua_changed`); and the address is not locked out (refused, but the cookie is kept). Anything else
fails closed: no session, and the cookie is cleared.
- **Throttle.** An address with 10 failed re-creations in a minute is refused before any account row is locked (the
  cookie is kept); a cookie whose secret does not match counts as a sign-in failure of that account (the lockout).
Signing in by hand still asks the password and the code.

- **Every re-creation** is audited (`auth.signed_in`, `via: trusted_device`, with the device id) and sends the
  new-sign-in notice at most once a day (Africa/Cairo) per device, plus once a day for a network other than the
  device's own; the notice says it was a trusted device and how to
  revoke it.
- **Network.** A re-created session on another network (IPv4 /24, IPv6 /48) than the one where a code was last typed on
  the device starts with the `session.ip_changed` step-up pending: reads continue, the first write asks the code. A
  successful step-up on a device's session records its network on the device. A live session that moves network is
  handled exactly as before.
- **Step-up** is untouched: every dangerous action asks the code every time (§5.1a).
- **Sign out** signs this session out AND forgets this device (the row revoked with `logout`, the cookie cleared).
- **Revoking.** My account lists the live devices (last use, expiry) with Revoke and Revoke all; a person with
  `users.manage` (and rule 9) revokes every device of another user: `POST /api/users/<id>/revoke-devices/`. A password
  change, a TOTP reset, a new TOTP enrolment, a deactivation, a re-invitation, the use of a recovery code and the
  removal of a dangerous permission (by a role edit or a role change; `dangerous_permission_removed`) revoke ALL of the
  user's devices. **Revoking a device ends every session signed in on it** (`UserSession.device`), at once, and
  signing out a session that was signed in on a device (Sessions list) forgets that device too (`session_revoked`).
- At most 10 live devices per user; trusting an 11th retires the one used least recently (reason `limit`).
- **Audit** (no secret, no cookie): `auth.device_trusted`, `auth.device_revoked`, `auth.devices_revoked`,
  `auth.session_revoked` (`device_revoked`), `auth.signed_in` (`via: trusted_device`).
- **Lock order.** The account row first (every revocation takes it, and the re-creation holds it, so they are
  serialized: a revocation that commits first refuses the re-creation, and one that comes during it waits and then ends
  the session it made), then the device's sessions, then the `TrustedDevice` rows, the last credential table.
- **Threat accepted by the owner.** Someone with the person's unlocked browser profile has up to 30 days of normal
  access until the device is revoked. Mitigations: revoke from any other session, the admin revoke, the step-up on every
  dangerous action, the network step-up, the role-change revocation and the new-sign-in notice.

### 5.2 Recovery codes

- 10 codes at TOTP enrolment, each 10 characters from a 32-symbol alphabet (50 bits), shown once, written down or copied by hand (no download: the panel offers no export of any kind, since PR 2c).
  Stored as HMAC-SHA256 with a server pepper (`DATA_KEK`-derived). Single use.
- A recovery code replaces TOTP for one login only. That session must enrol a new TOTP before anything else. Then all other
  sessions are revoked, the unused codes are replaced, **dangerous permissions are suspended for 24 h**, and the user
  (email) and all Owners (in-app + email) are notified.
- Regenerating codes needs a step-up and invalidates the old set.
- Phase 1 PR 2: the suspension and the notices happen when the code is **used** (so a stolen code alerts at once);
  revoking the other sessions and replacing the unused codes happen when the new TOTP is enrolled, as above. Codes are
  shown as `XXXXX-XXXXX`; input is case-insensitive and ignores spaces and dashes.

### 5.3 Account recovery

| Case | Procedure |
| --- | --- |
| lost password, has TOTP | email reset link (single use, 30 min) **and** a TOTP code |
| lost TOTP, has a recovery code | §5.2 |
| lost TOTP **and** codes | an Owner verifies the person out of band (call with video, or in person), then resets the TOTP with step-up and a written reason. The user gets a single-use enrolment link (30 min). **Dangerous permissions return only after a wait of 48 h** (configurable 24–72 h), and the user can see the countdown. The user and all other Owners are notified at the reset and again when the permissions return; any Owner can cancel during the wait. An Owner's own TOTP can only be reset by another Owner |
| the **last Owner** lost both factors | host-side procedure below |

Phase 1 PR 2 details:

- An **enrolment link** works only with the account's email and password, and is single-use. A wrong email with the right password counts
  toward the network lock. If any network is already locked, the attempt spends the link first. After a TOTP reset, the
  password alone never enrols a new authenticator (`StaffUser.enrolment_link_required`).
- Links carry their token in the URL **fragment**, which no server log or Referer header sees.
- "Owner" is the Owner role (phase 1 PR 3 replaced the temporary `StaffUser.is_owner` flag with it and a migration). It is
  assigned only by `create_owner` and removed only by `remove_owner` (host commands); no API assigns or removes it, and no
  serializer can write `Role.is_system` (guard tests).
- Phase 1 PR 3: any Owner can **end** another user's waiting period (`POST /api/users/<id>/cancel-wait/`: Owner role,
  step-up `users.cancel_wait`, a written reason; never one's own); the dangerous permissions return at once, the user and
  all Owners are emailed, and it is audited (`users.dangerous_wait_cancelled`). When a wait ends by itself (after a
  recovery code, a TOTP reset or `recover_owner`), beat sends the user and the Owners a notice once
  (`users.dangerous_permissions_returned`). The countdown is visible (`/api/me/` `dangerous_suspended_until`).
- **First Owner**: on the host, `python manage.py create_owner --email <email> --name <name>`
  prompts for the password twice (never an argument), creates the Owner and refuses when an active Owner exists. It prints a single-use enrolment link on the host terminal only.
  Open it and enter the email and password to enrol TOTP. Promote additional active staff with enrolled TOTP using `python manage.py make_owner --email <email>`.
  Promotion replaces all roles with Owner, records the change and notifies Owners after commit.
- **Removing an Owner** (phase 1 PR 3): on the host, `python manage.py remove_owner --email <email> (--role <name> |
  --no-role)`. It locks every Owner row and refuses when no other active Owner would remain; Telegram + Owner notice.

**Last-Owner recovery (host side).** Only when no other active Owner with TOTP exists; the command refuses otherwise.

1. From a machine that has the `deploy` key of the control-plane VPS: `ssh deploy@cp`, `tmux new -s recover`,
   `sudo -i` (deploy's password, typed by the owner).
2. `cd /opt/control-plane && docker compose -f deploy/compose.prod.yml exec backend python manage.py recover_owner --email <owner email> [--reset-password]`
   (on a shared server, `PANEL_MODE=proxy`: `-f deploy/compose.prod.yml -f deploy/compose.proxy.yml`).
3. The command: checks the user holds the Owner role; revokes all their sessions; clears TOTP and recovery codes; prints a
   single-use enrolment link (and with `--reset-password` a password link), valid 30 min, to the terminal only; suspends dangerous
   permissions for 48 h; writes `AuditEvent(actor_type=host, action=owner.recovered_on_host)`; sends Telegram + email
   (neither carries a link). The password link needs no TOTP (the TOTP was just cleared on the host); the emailed reset
   link always needs one.
4. The owner opens the link, sets the password if needed, enrols TOTP, stores the new recovery codes.
5. Record it in the control plane's ops log; `exit`, `tmux kill-session -t recover`.

### 5.4 Session binding (cheap)

At login the session stores `ua_hash` (sha256 of the User-Agent) and `ip_prefix` (IPv4 /24, IPv6 /48). On each request: a
different `ua_hash` → revoke the session. A different `ip_prefix` → reads continue, the next write asks for a TOTP step-up,
and the new prefix is stored. This is not device-bound cryptography; passkeys are in the Later list.

### 5.5 Client users (Teacher Panel, later)

The same mechanisms with a separate table, cookie and URL prefix; every query is scoped to `request.user.client_id`.

## 6. Permissions

### 6.1 Rules

Decision 8:

1. The catalog is code (`rbac/catalog.py`). Roles are data, edited at any time by `roles.manage`.
2. Scopes: `all` or `own`. `own` = clients where the user is `account_manager` or an assignee. For objects without a client: created by the user.
3. **No escalation**: you can put a permission into a role, or give a role to a user, only if you hold that permission at
   the same or wider scope.
4. Nobody edits roles they hold, or changes their own role assignments.
5. The Owner role holds everything; it cannot be deleted, renamed or edited; the last active Owner cannot be removed or deactivated.
6. A net gain of dangerous access requires step-up, a notice to all Owners and a 24-hour wait. An Owner can
   make the grant immediate with a written reason and a critical Telegram alert. For a shared role edit,
   compare each holder's effective permissions. Revoke sessions only when the holder loses dangerous access.
7. Every change of a role, its permissions or a user's roles writes an `AuditEvent` with before/after: `role.created`,
   `role.deleted`, `role.permission_added` (with `added_by`, `effective_at`), `role.permission_removed`, `user.role_granted`
   (with `assigned_by`, `effective_at`), `user.role_revoked`, `grant.made_immediate` (with the reason), and
   `grant.became_effective` (written by beat when a delay ends); for rule 11, `client.live_approval_requested`,
   `client.live_approval_effective`, `client.live_approval_cancelled` and `approver.action` (with the target user and the action).
8. No field-level permissions.

Added after review:

9. **Acting on users**: you may reset TOTP, change the roles of, deactivate, or revoke the sessions of a user only if that user's
   permissions (with scopes) are a **subset of yours**. The user's permissions here include pending ones (a `UserRole` or
   `RolePermission` still in its 24 h delay), so you cannot act on someone about to receive more than you hold. Only Owners act on
   Owners.
10. **Assignment is a grant**: making a user `account_manager` or an assignee of a client extends their `own`-scoped permissions
    to that client. It passes rule 3: the actor needs `clients.edit` on the client and must hold, at a scope that covers that
    client, every `own`-scoped permission the user holds.
11. **Live approval** (decision 15). For a live deployment requested by R:
    - **Eligible approver**: a user A ≠ R who is active, TOTP-enrolled, not suspended, holds an effective `deploy.approve`,
      and has no **recent link** with R.
    - **Recent link**, within `APPROVAL_INDEPENDENCE_DAYS` (default **30**, configurable 7–90 with `settings.manage`, step-up;
      the change is audited and notifies all Owners): A invited or created R; or R invited or created A; or R made the grant that
      gave A `deploy.approve` (a `UserRole` with `assigned_by = R`, or a `RolePermission` on A's role with `added_by = R`). The
      window for a pair starts at the **later** of the invite (`invited_at`) and the `effective_at` of that grant, whichever of
      them exist. After it, the link no longer excludes anyone.
    - **A live deploy** is any deploy to a client with `stage = live`, including a first deploy on a **replacement server** of such a
      client: it needs `deploy.live` and this rule, never `not_required` by being a first deploy.
    - **What happens** (`Client.live_approval`; the result is stored in `Deployment.approval_rule`):

      | Mode | at least one eligible approver | no eligible approver |
      | --- | --- | --- |
      | `auto` | a second approver is required: `second_person` | R deploys alone: `single_holder`, with a written reason and a Telegram alert |
      | `always_two` | required: `second_person` | blocked; only an Owner bypass |
      | `single` | not required: `single_mode`, Telegram alert | `single_mode`, Telegram alert |

    - **Setting `live_approval`** (decision 15 amendment (b)) needs `clients.live_approval` (dangerous, Owner-only at install; not
      part of `support_policy.manage`) + step-up. Every change, in any direction, is stored as pending, notifies all Owners at
      once, and takes effect **24 h** later (`Client.live_approval_pending`, `live_approval_effective_at`); any Owner can cancel it
      during the wait. A new client starts at `auto`.
    - **Approver-removal bar.** An *approver action* is: removing `deploy.approve` from a user who holds it (effective or pending),
      by revoking a `UserRole` or removing the `RolePermission` from their role; deactivating such a user; or revoking and granting
      again such a user's role. Each one notifies all Owners **immediately** (in-app, email, Telegram) and sets
      `StaffUser.last_approver_action_at` on the actor. For `APPROVAL_INDEPENDENCE_DAYS` (30) after that, the actor gets neither
      `single_holder` nor `single_mode`: their live deploy needs an eligible approver (`second_person`), and if none exists the only
      way is an Owner bypass (written reason + Telegram), so a barred non-Owner must ask an Owner to deploy.
    - **Owner bypass**: an Owner who is the requester may skip a required approval (an approver exists but is not available, or none is eligible
      while the Owner is under the approver-removal bar),
      with a written reason and a Telegram alert: `owner_bypass`. A non-Owner waits for an approver, or asks an Owner.
    - `not_required` is the value for uat and internal-client deploys, for first deploys of a client that is not `live`, and for
      reconcile re-runs (WORKFLOWS.md §2.3, §2.4). It is never the value for a live deploy.
    - Eligibility and the approver-removal bar are computed at request time, again when the approver approves, and again in the
      ssh-worker before the run.
    - This is decision 15 with amendments (a) and (b) of 2026-12-02 (DECISIONS.md). Counting holders, as the original wording did,
      locked a two-person team out, because the Owner always invited the other person (review of `9e88c34`).

    Worked cases (live client, `auto`, window 30 days; O = Owner; everyone holds `deploy.live` and `deploy.approve`; no
    approver-removal bar; days count from the later of the invite and the invited person's role `effective_at`, as above):

    | Team | Requester | Days 1–30 | After day 30 |
    | --- | --- | --- | --- |
    | 1 person: O | O | no eligible approver → `single_holder`, reason + Telegram | same |
    | 2 people: O invited P | P | O is linked (invited P, granted the role) → none eligible → `single_holder`, reason + Telegram | O eligible → `second_person`; O away → P waits |
    | 2 people | O | P is linked → `single_holder`, reason + Telegram | P eligible → `second_person`; P away → `owner_bypass`, reason + Telegram |
    | 3 people: O invited P and Q | P | O linked, Q eligible → `second_person` (Q) | O or Q approves |
    | 3 people | O | P and Q linked → `single_holder`, reason + Telegram | P or Q approves; or `owner_bypass` |

### 6.1a As built in phase 1 PR 3

- **Catalog** (`rbac/catalog.py`): only phase-1 keys are registered: `users.view`, `users.manage` (dangerous),
  `roles.manage` (dangerous), `sessions.revoke_any` (dangerous, reserved: no endpoint yet), `audit.view` (not dangerous; scopes
  `all` and `own`, own = the events the user did; used by `GET /api/audit/` since PR 4). A later app adds its own keys in `<app>/permission_catalog.py` (no import of rbac); the catalog is
  frozen after startup. A guard fails on a key used in code that is not registered, and on a key neither used nor reserved.
  "none" is not a stored scope: it is not holding the permission.
- **Catalog changes**. Stored scopes grant at most what the catalog permits. An unknown key grants nothing and
  database check `rbac.E002` requires restoring the key or deleting its rows in a data migration. Each stored
  grant records whether the key was dangerous when written. If a key becomes dangerous, affected grants stop
  working and `rbac.E003` identifies them. A data migration must set the snapshot to true, set `effective_at`
  to migration time plus `GRANT_DELAY_HOURS`, clear retained access for these grants, reset the effective-event
  marker and record the grant events.
- **Reading roles** needs `roles.manage`, `users.view` or `users.manage` (the catalog has no `roles.view`; whoever assigns
  roles must see them). Reading staff users needs `users.view` or `users.manage`. The staff API shows a recovery
  countdown to an effective `users.manage` holder or an unsuspended Owner. Everyone can see their own countdown on `/api/me/`.
- **Rule 3, edits and deletes**: changing or deleting a role also needs every permission it holds now, at its scope (you
  cannot strip what you could not grant). A role in use cannot be deleted (409).
- `PUT /api/users/<id>/roles/` sets the full list of role IDs (an empty list clears it). Owner is exclusive.
  Only host commands change Owner membership. `users.view` may see who holds Owner.
  The actor must hold every added and removed role's permissions at the required scope.
  Authorization and `/api/me/` use the union of all roles, taking the widest effective scope per key.
- **Concurrent whole-list writes** (phase 1 PR 3g): a role edit (`PATCH /api/roles/<id>/`) and a role assignment
  (`PUT /api/users/<id>/roles/`) replace a whole list, so each names in its body the `version` it was made on (the
  role's `version`, the user's `roles_version`, both returned by the reads). The service compares it inside its
  transaction, on the row it already holds locked (the edited role after the Owner-role lock; the target's account
  row), after the actor's permissions are recomputed and after every authorization check (`roles.manage` or
  `users.manage`, own role, the subset rule, rule 3), and before any other check, the step-up or any write. Missing:
  428 `version_required`. Stale: 409 `stale_version` with the current version and state; nothing changes, and the
  step-up proof is not spent. An actor who may not act gets the same refusal whatever version they send, so the
  comparison reveals nothing about a role or user they may not change. A step-up retry replays the original request,
  version included, so a change made while the code was being typed refuses it. Only a write that changes something
  raises the version, by one, in the same transaction; a refused or no-op write leaves it. The two versions are
  independent: editing a role does not make its holders' open assignments stale. A reinvitation and the host Owner
  commands also replace a user's role set and raise `roles_version`.
- Adding a dangerous permission to a role requires step-up. Assignment requires step-up only on a net gain.
  Overlapping effective grants keep access and sessions. Widening a dangerous role permission in place is refused.
- Cancelling a recovery waiting period ends it early. Dangerous permissions return immediately.
  The affected user and all Owners receive notice. Grant and suspension timestamps are checked on every request.
- **Removal**: immediate. Every user who loses a dangerous permission (removed from their role, narrowed, or by a change
  of role) has all sessions revoked (`dangerous_permission_removed`).
- **Rule 9**: applies to role assignment and to the Owner's TOTP reset and wait cancel. Pending and suspended permissions
  of the target count. A suspended Owner cannot exercise Owner authority, including reset, wait cancellation and
  immediate grants. They retain Owner protection and remain eligible for last-Owner recovery.
- **Not built in PR 3**: invitations and user deactivation (both added in PR 3d, below), the rule-11 approver-removal bar
  (`deploy.approve` arrives with phase 3), and the four default roles beyond Owner (Admin, Operator and Viewer are made
  almost only of phase-2+ permissions; an Owner creates roles).

### 6.1b As built in phase 1 PR 3d (invitations and deactivation; `rbac/staff.py`)

- **No Invitation model.** An invited person is a `StaffUser` that is active with `activated_at` null: no usable password,
  no TOTP, `enrolment_link_required`. Status for the Staff page: `invited`, `active` or `inactive`. An invited account
  holds **nothing usable** whatever its roles (`permissions_of` gives nothing before activation; beat records no grant
  for it) and never signs in with a password (no failure is counted for it, so nobody can lock its address and burn
  its link from outside).
- **Invite** (`POST /api/users/`: email, optional name, role ids; `users.manage`). The actor holds every permission of
  every role at its scope (rule 3); never the Owner role; a role with a dangerous permission needs a fresh step-up
  `users.invite` (spent last, inside the transaction). An existing address, whatever its state, is `409 email_taken`
  for the inviter (who may list every user anyway); two concurrent invitations of one address make one account.
- **The link** is the enrolment link (keyed digest, 30 min, single use, 5 attempts). It is created in the invitation's
  transaction and emailed only **after the commit**, from that request (no task argument, no response, no log or audit
  carries it). The email has a fixed subject and plain-text body; no name or other request text is put in it. It is sent
  by the request itself after the commit, so a slow mail server delays that response by up to `EMAIL_TIMEOUT` (10 s).
  Invitations, resends and re-invitations are limited to **10 per hour per actor** (`invitation_actor`).
- **Accepting**: `POST /api/auth/enrolment-link/` with the token, the invited address and `new_password` (an enrolment
  link after a TOTP reset still takes `password`; each kind of link refuses the other form). The password rules that do
  not read the account (length, common, numeric) are answered first without an attempt; one conditional update
  reserves an attempt before anything that depends on the account: the address check, and only once it succeeds the
  rule that reads the account (similarity to the address). The password is hashed with no lock held; then the account
  row is locked and must still be the same invitation. The result is an enrolment session.
- **Activation** is the confirmation of that first TOTP enrolment, under the account row lock. Every dangerous
  permission of the account's roles starts its 24 h wait **then** (rule 6), whatever was set at invitation time, and all
  Owners are notified then. An Owner cannot make an invited account's grant immediate (`not_activated`).
- **Resend** (`POST /api/users/<id>/resend-invitation/`) burns every unspent link, revokes every session (an enrolment
  started with the old link included) and makes a password chosen with the old link unusable, then emails a new link.
  **Cancel** (`POST /api/users/<id>/cancel-invitation/`) closes the never-activated account like a deactivation.
- **Deactivate** (`POST /api/users/<id>/deactivate/`): `users.manage` and a fresh step-up `users.deactivate`; never
  oneself; never an Owner (host commands only); rule 9 with pending and suspended permissions; an invited account is
  cancelled instead. In ONE transaction, under the account row lock: inactive (one conditional update), every session
  revoked, every step-up proof and pending TOTP seed cleared, every unspent link burnt, recovery codes and address locks
  deleted, the pending "permissions are back" notice dropped. All Owners are told when the account held a dangerous
  permission (pending and suspended included). Role changes on an inactive account are refused (`user_inactive`).
- **Reactivation is a re-invitation** (`POST /api/users/<id>/reinvite/`, role ids): rule 9 on the old roles and rule 3
  on both old and new roles (as `set_roles`), step-up `users.reinvite` for a dangerous role, never an Owner. The account
  returns to `invited` with every credential wiped (password unusable, TOTP seed cleared, recovery codes, links,
  sessions, waits and locks gone), `invited_by`/`invited_at` set anew, exactly the chosen roles, and a new link.
- **Lock order** (docs/DEVELOPMENT.md, "Lock order and credential writers"): account rows (actor and targets, by
  ascending id), rbac rows, session rows (by ascending id), then links, recovery codes and address locks. Every role and
  lifecycle operation re-reads its actor under that lock (active, permissions recomputed) and confirms the request's
  session live; every credential writer locks the account row and checks its status before writing, so a deactivation
  that commits between a request's admission and its write leaves no code, link or seed behind.
- Every action is audited (`users.invited`, `users.invitation_resent`, `users.invitation_cancelled`, `users.activated`,
  `users.deactivated`, `users.reinvited`, plus `user.role_granted`/`user.role_revoked`); no payload carries a link,
  token or code.

### 6.2 Catalog v0

| Permission | Scopes | Dangerous |
| --- | --- | --- |
| `clients.view` / `clients.edit` / `clients.move_pipeline` | all, own | |
| `clients.create` / `clients.archive` | all | |
| `clients.go_live` (uat → live) | all, own | **yes** |
| `clients.contact_edit`, `clients.payment_edit` (a site's contacts; its payment numbers) | all | **yes** |
| `contacts.view` / `contacts.edit`, `notes.view` / `notes.create`, `todos.manage` | all, own | |
| `finance.view` (a client's contract, plan and commission terms, and its payments (F4); invoices later; never its sales without `clients.business_metrics`) | all | |
| `finance.manage` (contracts, versions, commission terms; the finance Settings, invoice drafts, adjustments, issue, void, credit notes (F5a); later rates) | all | **yes** |
| `finance.record_payment` (record a payment or a refund, or reverse one; reads payments back) | all | |
| `finance.revenue` (the revenue dashboard, with `clients.business_metrics`; cost and margin also need `servers.costs`; PR F8) | all | |
| `finance.expenses.view` (the company's expenses, their reports and vendors) | all | |
| `finance.expenses.manage` (record and reverse expenses; vendors, expense categories; step-up `finance.expenses`; §6.2ze) | all | **yes** |
| `finance.partners.view` (the partners, their default shares, contributions, loans and balances) | all | |
| `finance.partners.manage` (partners and shares; record and reverse contributions, loans and repayments; step-up `finance.partners`; §6.2zi) | all | **yes** |
| `support_policy.manage` (after_end, pin) | all | **yes** (it gates deploys) |
| `clients.live_approval` (`auto`/`always_two`/`single`; delayed 24 h, rule 11) | all | **yes** |
| `env_backups.view`, `env_backups.upload`, `env_backups.drill` (sealed env recovery copies; §6.2zd) | all | |
| `env_backups.download` (download a sealed env copy; §6.2zd) | all | **yes** |
| `clients.suspend` (suspend or un-suspend; signs a features file; as built §6.2o) | all | **yes** |
| `clients.brand.edit` (W-2: edit an EXISTING client's brand from its current one on the platform; the panel's bot pushes one commit and merges it once the platform's guard and checks pass; step-up `clients.brand_edit` on every confirm; no role default, an Owner assigns it; off unless `CLIENT_BRAND_EDIT`) | all | **yes** |
| `clients.domain.manage` (decision 50: put a client's domain on Cloudflare; step-up `clients.domain_manage` on every write; the server's real-IP confirmation is Owner only; no role default; off unless `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_PANEL_ADDRESSES`) | all | **yes** |
| `clients.onboard` (the onboarding wizard, W-1: start one per client, fill the Brand step, download the brand files; drafts only; no role default, an Owner assigns it; the "Create brand request" switch stays off until the owner makes a GitHub token; its per-step checks say only whether a record exists, and say `hidden` for the contract without `finance.view`/`finance.manage` and for the first payment without `finance.view`/`finance.record_payment`; its panel setup checks say only that a setting or a usable release is there and whether the last Contabo read worked, never a value; the Prepare step answers `hidden` to anyone but an Owner; the server setup step answers from the provider snapshot only with `servers.provider`; the first deploy step answers `hidden` without the client's deploy permission; the domain step reads the zone and records only with `clients.view`/`clients.domain.manage`; the optional video step (§6.2zn) answers `hidden` without `video.view`; the steps' progress comes from these same checks each time, never stored, so a step a person may not know about is shown as not checked, never as done; only the step the person left at is stored, audited as `onboarding.step_kept`) | all | |
| `clients.business_metrics` (a client's business page, decision 33; as built `all` only, §6.2i) | all, own | |
| `pipeline.configure` (stage names, order, SLA) | all | |
| `servers.view` | all, own | |
| `servers.manage` (metadata, maintenance, downloading the server-file bundle) | all | |
| `servers.bootstrap` | all | **yes** |
| `servers.secrets` (rotate/destroy keys; issue, rotate and revoke report tokens) | all | **yes** |
| `servers.decommission` | all | **yes** |
| `releases.view` / `releases.sync` | all | |
| `releases.withdraw` | all | **yes** |
| `deploy.uat` / `deploy.live` | all, own | **yes** |
| `deploy.approve` | all | **yes** |
| `alerts.view` / `alerts.ack` | all, own | |
| `audit.view` | all, own (own: the events the user did) | |
| `users.view` | all | |
| `users.manage` (invite, deactivate, reset TOTP, assign roles) | all | **yes** |
| `roles.manage`, `sessions.revoke_any`, `settings.manage` | all | **yes** |
| `portal_users.manage` | all, own | **yes** |
| `features.manage` (packages and a client's chosen package, record only; as built §6.2j) | all | **yes** |
| `features.sign` (ask the signer to sign a client's chosen set; decision 36, as built §6.2l) | all | **yes** |
| `aireviewer.view` (decision 52: clients' AI Speaking Reviewer plan, usage, key list, extra-minute requests; the AI service's own runtime settings and their history, without its prices) | all | |
| `aireviewer.manage` (set a client up, minutes, cycle day, suspend, plans and packs with their prices, approve or reject extra minutes, the Money tab's server cost and GPU break-even, the standard plan and the default pack, a provider's monthly budget, reconcile a provider's balance, the AI service's own runtime settings (`service-settings/`; one the service marks `owner_only` is changed by an Owner alone, checked by the panel on the service's current answer and refused when it cannot tell); step-up `aireviewer.tenant` / `aireviewer.extra` on every write; test a provider's connection, no step-up, one a minute per provider; record a provider's top-up, which also needs `finance.expenses.manage` and its step-up `finance.expenses`, because it is an expense) | all | **yes** |
| `aireviewer.keys` (issue and revoke a client's key, shown once; step-up `aireviewer.key`) | all | **yes** |
| `aireviewer.costs` (what a client's usage and each provider cost us, the providers' budgets, wallets and top-ups, and what the client pays; without it no cost or budget is returned, a price (the service's own rates too) only to `aireviewer.manage`, and the Money tab answers 403) | all | |
| `video.view` (clients' video libraries and plans, without prices; as built §6.2zn) | all | |
| `video.manage` (link, unlink, create or set up a client's video library, set its plan, whose price it sees; step-up `video.client`) | all | **yes** |
| `video.costs` (what the video service costs us, and what each client pays; our selling prices; a new cost or selling price list also needs an Owner and the step-up `video.rates`) | all | |

The four `finance.*` rows replace v0's planned `contracts.*`, `subscriptions.*` and `payments.*` rows, which were
never registered in code (design/finance.md §7.1; as built §6.2p).

**Built in PR 3f (the deploy engine).** `deploy.uat`, `deploy.live` and `deploy.approve` are registered, dangerous,
with the scope `all` only (`own` waits for a meaning of "own" for deployments). Requesting needs the stage's
permission, a client reader and a server reader, a written reason and a step-up (`deploy.request`); confirming needs
the same person, the client's slug typed and a step-up (`deploy.confirm`); a reconcile re-run needs a step-up
(`deploy.reconcile`). A deploy to a `live` client follows decision 55 (§4.4, "As built"); it is refused
(`live_gate_closed`) without the go-live record, which only the `uat → live` transition writes. The
ssh-worker re-checks the person, the permission, every pre-check and that the session the person confirmed and asked
for the run in is still live (not revoked, within its absolute and idle timeouts; `requester_session_ended`) before
it connects. The per-deploy registry pull password exists only in the ssh-worker task's memory: never a task argument
or result, a log line, a row, an API answer or an exception text, even when the server echoes it back
(tests/deployments/test_leak.py); its revoke is confirmed and recorded as `deployment.pull_password_revoked`, and a
revoke that is not confirmed, or a run that ended with no result, opens a critical alert that only a later confirmed
revoke of the client's account resolves. No API answer carries
deploy.sh's output: only the parsed step names, statuses and exit codes.

### 6.2a As built in phase 2 PR 2a (fleet: clients and servers, data only)

The catalog v0 above is the design. PR 2a registers five keys in `fleet/permission_catalog.py` (discovered by rbac at
startup; no migration, because no grant of a new key can exist yet), all with scope `all` only (a client or server has
no owner field yet):

| Permission | Allows | Dangerous |
| --- | --- | --- |
| `clients.view` | list and read clients and their contacts (`GET /api/clients/`, `/api/clients/<id>/`) | |
| `clients.manage` | also create and edit clients, archive and restore them, add, edit and remove contacts | |
| `servers.view` | list and read servers | |
| `servers.manage` | also create and edit servers, move their status forward, assign them to a client or take them off, archive and restore them; the address and host-key fingerprint **only while the server is `planned`** | |
| `servers.set_host_key` | change a server's address or SSH host-key fingerprint once it has left `planned` (`POST /api/servers/<id>/host-key/`), with a fresh step-up (`servers.set_host_key`) each time | **yes** |

**Why `servers.set_host_key` is dangerous.** The address and the pinned host-key fingerprint will decide where
deployments connect and which host is trusted to be the client's server. Whoever can change both can point a later
deploy at a machine they control. So it follows the dangerous rules: granting it needs the granter's step-up and waits
24 h for the holder (rule 6), all Owners are told, losing it ends the holder's sessions, and each use needs a fresh
step-up. `servers.manage` alone cannot change either field after `planned` (403 `host_key_permission_required`), and
`servers.set_host_key` alone edits nothing else.

The catalog v0's `clients.edit`/`create`/`archive`, `contacts.*` and `servers.decommission` are covered for now by
`clients.manage` and `servers.manage` (decommissioning is a status change); `clients.go_live` (uat -> live) is built
since as the one writer of `stage = live` (§4.4, "As built, the transition"). A client's contacts are personal data: they are shown with the client's permissions
and never written to the audit log, which keeps only ids and the names of changed fields.

### 6.2b As built in phase 2 PR 2b (releases: polling, record only)

PR 2b registers two keys in `releases/permission_catalog.py`, scope `all`, not dangerous:

| Permission | Allows |
| --- | --- |
| `releases.view` | list and read releases and the poll state (`GET /api/releases/`, `/api/releases/<id>/`, `/api/releases/poll/`), and a release's client rebuilds (`GET /api/releases/<id>/rebuilds/`, GAP 8b; accepting one is an Owner's, §4.3) |
| `releases.manage` | also start a poll now (`POST /api/releases/poll/`, at most once per 60 s across every caller), withdraw and restore a release (with its `version`); since the mirror PR, ask the worker to mirror a release's images into the registry (`POST /api/releases/<id>/mirror/`, 202; §4.3) |

A release also says whether it is `ready` to deploy (`not_ready_reason` when it is not): the release part of the deploy
pre-checks (`releases.readiness`, one rule for both), at its strictest, as for a live client. `clients_count` (the
clients with a server in service that runs it) needs a server permission as well; without one the key is left out.

The design's `releases.sync` is `releases.manage` here, and `releases.withdraw` (dangerous in the design, because a
withdrawal will stop deployments) is also `releases.manage` for now: a release gates nothing yet. When deployments
read releases, withdrawal gets its own dangerous key (PHASES.md).

**Record only until the signed `release.json`.** A tag on GitHub says that a version exists, not that its images are
the ones the platform built: anyone who can push a tag can make one. So nothing deploys from these rows. The signed
`release.json` (platform item P10, the gate before the first live client, §4.4) is what deployments will trust.

**Why a moved tag is an alert.** A tag that later points at another commit means history was rewritten or the
repository was tampered with: the same version name now stands for different code. The panel keeps the first commit
it saw, sets `integrity_alert`, and records `release.tag_moved` once; it never overwrites the commit.

**The token.** `RELEASES_GITHUB_TOKEN` (optional, read-only) is read from the environment when a poll runs and only
goes into the Authorization header of requests to `api.github.com`. It is never stored, logged, audited, returned by
the API or put into an error (a test with a sentinel token searches the logs, every database table, every response
and every error text). A token that is not ASCII letters, digits and underscores (a newline above all) is refused as
`not_configured` before any connection, because the HTTP library's own header check would quote it in its error. A
poll's result changes the poll state only if no newer poll has started since. The poll talks to one fixed host over verified TLS, follows no redirect, reads at most 1 MiB
per response and 5 pages per list, and makes one attempt per poll; failures are fixed codes, never response text.

### 6.2c The fleet and releases pages (phase 2 PR 2c): what the UI hides, what the server enforces

The pages only shape what a person sees; every rule is the server's, checked on every request.

| The UI | The server |
| --- | --- |
| shows Clients, Servers and Releases in the sidebar (Operations) and opens their routes only with a reader permission (`clients.view`/`manage`; `servers.view`/`manage`/`set_host_key`; `releases.view`/`manage`); a direct URL without one shows "no access" and requests nothing | refuses every read without a reader permission (403) and scopes every queryset with `for_user` |
| shows create, edit, archive, restore, contact and assignment controls only with `clients.manage` or `servers.manage`, "Check now" and withdraw/restore only with `releases.manage` | refuses each write without its permission, whatever the UI showed |
| offers only the next server statuses, disables decommissioning and warns about unassigning while the client is live and active | refuses a backward status move (400) and taking a live client's server away (409 `client_live`) |
| puts the address and fingerprint in the server form only while `planned` (with `servers.manage`), and otherwise shows them read only or behind "Change address or host key" (with `servers.set_host_key`) | refuses a host change after `planned` without `servers.set_host_key` (403 `host_key_permission_required`) and asks a fresh step-up for every host-key change (403 `step_up_required`, purpose `servers.set_host_key`, single use) |
| sends the version the person saw and replays their edits on a 409 | refuses a missing version (428) and a stale one (409 `stale_version` with the current state): no write silently replaces another |
| disables "Check now" for the 429's `retry_after` | enforces the 60 s cooldown for every caller |
| keeps contacts out of the URL, storage and console; empties its cache when the login page opens, which every sign-out, 401 and other-tab sign-out leads to; asks `/api/me/` again when a tab regains focus (and every 60 s in a browser without `BroadcastChannel`); keeps Redux DevTools off in every build | sends contacts only to holders of a client permission, never writes them to the audit log, and answers 401 to every request of an ended session |
| sends, with a confirmation or an assignment, the version on screen when the person decided | refuses it with 409 if the record changed meanwhile |
| (PR 2d) shows the release picker for a pin only with `clients.manage` and a release reader, lists only releases that are neither withdrawn nor alerted, and shows an existing pin read-only otherwise | refuses a pin without `clients.manage` (403), answers 404 to a pin set without a release reader, and refuses a bad release (400) whatever the picker listed |
| (PR 2d) reads client names from `/api/clients/choices/` and `client_name`, never the full client list, on the server pages | gives server readers five client fields and the name on a server, nothing more |
| offers no export control yet (a guard test fails on export code) | exports only through `POST /api/exports/` (decision 56, §6.2zh) |

The step-up proof lives on the server only. The authenticator code typed in the step-up dialog goes to
`/api/auth/step-up/` in the request body and nowhere else: not into the URL, browser storage or the API cache's state.

### 6.2e As built in phase 3 PR 3a (alerts and their channels)

`notifications/permission_catalog.py` registers two keys, scope `all` only (an alert has no owner field), neither
dangerous: reading an alert changes nothing, and acknowledging one records who has seen it and silences nothing.

| Action | Who | Server checks |
| --- | --- | --- |
| list and read alerts, with the delivery state of their messages (`GET /api/alerts/`, `/api/alerts/<id>/`) | `alerts.view` or `alerts.ack` | — |
| acknowledge an alert (`POST /api/alerts/<id>/acknowledge/`) | `alerts.ack` | the alert's version (428/409 `stale_version`); not resolved (409 `alert_resolved`); not already acknowledged (409 `already_acknowledged`); the actor's permission again after the lock |
| the inbox (`GET /api/inbox/`, `/api/inbox/count/`, `/api/inbox/<id>/`) | every signed-in staff user, for the alerts their permissions show them **now** (the same rule as the list above, audiences included), and the news that work finished well (`notifications.services.tell`: the alert readers; never emailed or sent, audited as `notification.told`); empty without any | the typed fields and `subject_name` each need the reader's own permission on that object (servers, clients, finance, expenses) and are null without it; an invoice total that would reveal the commission also needs `clients.business_metrics` |
| mark an inbox item read, done, or not done (`POST /api/inbox/<id>/read/`, `/done/`, `/restore/`), or all read (`/api/inbox/read-all/`) | the person themselves, for items they may see now (404 otherwise) | the item's `revision` (428/409 `stale_version` with the item as it is); for all, the `items` the list showed, each `{id, revision}`: one that escalated meanwhile or was not shown stays unread. Personal state only: it changes no alert and no record of the business, so it needs no step-up and writes no audit event |
| receive alert emails | every active, activated holder of `alerts.view` or `alerts.ack` | checked again when each email is sent: a deactivated user or one who lost both keys is skipped (`cancelled`) |

No route opens, resolves or deletes an alert: the code that watches a condition does. Locks: the actor's row (step 1),
the alert (step 2d), the session, then the audit event. Audit: `alert.opened`, `alert.escalated`, `alert.resolved`
(actor `system`), `alert.acknowledged` (the actor; a 403 or a stale version is recorded as refused), `notification.failed`,
`audit.anchor_queued`, `notification.test_queued` (the host command `send_test_messages`, actor `host`, the channels
only); each carries the kind, severity and subject, or the channel and a fixed error code, never a text,
a body, an address or the Telegram token.

**The Telegram token** (`TELEGRAM_BOT_TOKEN`) and chat (`TELEGRAM_CHAT_ID`) come from the environment only, with no
default; production refuses to start without well-formed values (`config/settings/prod.py`, and `check-env.sh` before
it). `notifications.telegram` reads them when it sends; the token travels in the request path to `api.telegram.org`
only, as Telegram's API requires, and is never stored, logged, audited, returned or put in an error.

### 6.2f As built in observability O1 (inventory, the outside probe, maintenance)

`fleet/permission_catalog.py` gains one key, scope `all`, not dangerous:

| Permission | Allows | Dangerous |
| --- | --- | --- |
| `servers.costs` | see a server's cost fields and set or clear them (`POST /api/servers/<id>/cost/`); the server itself is found through the holder's server reader permission, so `servers.costs` alone reads no server | |

| Action | Who | Server checks |
| --- | --- | --- |
| set a client's domain | `clients.manage` | the client's version; a domain another client has (409 `domain_taken`) |
| set a server's provider reference and plan | `servers.manage` | the server's version |
| set or clear a server's cost | `servers.costs` (and a server reader to find it) | the server's version; all three fields or none |
| start maintenance (`POST /api/servers/<id>/maintenance/start/`) | `servers.manage`; an Owner when the last window ended less than an hour ago (403 `owner_required`) | the server's version; `ready` only (409 `not_ready`); a reason; an end 5 minutes to 24 h away |
| end maintenance (`POST /api/servers/<id>/maintenance/end/`) | `servers.manage` | the server's version; in maintenance (409 `not_in_maintenance`) |

Audit: `servers.cost_updated` (field names only, never an amount), `servers.maintenance_started` (window id, planned
end, whether it was an Owner re-entry), `servers.maintenance_ended` (window id, and `expired` true with actor `system`
when the planned end passed). The reason is kept on the window, not in the audit log.

**What maintenance mutes.** Only the down, TLS expiry, TLS names and renewal alerts of that server, and only while it is
in maintenance inside an open window whose planned end has not passed (so muting ends at the planned end even if the
expiry sweep does not run): they are not opened, and an alert already open stays open and still resolves when the condition clears.
The 48 h-in-7-days warning is never muted. Muting ends with the window: alerts are evaluated from stored state on every
cycle, so a condition still true alerts within a minute of the end. Nothing else is muted (later rules: features, image
digest and backup are never muted).

**The outside probe** (`monitoring.probes`, decision 18): HTTPS GET to the IP on the server's record, port 443, with the
client's domain as the TLS name (SNI) and `Host`; the certificate is verified for that name (the system CA store, TLS
1.2 at least); no redirect is followed (a 3xx is a failure); no credential, cookie or token is sent; 10 s for the
whole request, enforced by a watchdog that shuts the connection down at the deadline (a peer that trickles bytes cannot
stretch it), and a 45 s budget per cycle so one slow server never holds the others' alerts; every 60 s from beat; the body is read up to 4 KiB. A target that is not a public IP literal (loopback,
private, link-local, documentation ranges, …) or has no valid domain is never contacted. A guard (`scan_probe_targets`)
keeps name resolution, URL-level clients, weakened verification and credential headers out of the module.

### 6.2g As built in observability O2 (the agent's reports: ingest, tokens, summaries)

`monitoring/permission_catalog.py` adds `servers.secrets` (catalog v0, §6.2), scope `all`, **dangerous**, with the
rules of `servers.set_host_key`: a grant needs the granter's step-up and waits 24 h, losing it ends the holder's
sessions, and every use needs a fresh step-up (purpose `servers.secrets`, single use). It also needs a server reader
permission to find the server.

| Action | Who | Server checks |
| --- | --- | --- |
| list a server's report tokens (`GET /api/servers/<id>/report-tokens/`) | a server reader | key ids, dates and how each ended; never a token or its hash |
| issue (`POST …/report-tokens/issue/`) | `servers.secrets` **and an Owner** (403 `token_owner_required`) until O2b delivers tokens over SSH | provisioned, ready or maintenance and not archived (409 `not_in_service`); no live token (409 `token_exists`); a fresh step-up |
| rotate (`POST …/report-tokens/rotate/`) | the same | one live token (409 `no_token`); no rotation waiting (409 `rotation_pending`); a fresh step-up |
| revoke (`POST …/report-tokens/revoke/`) | `servers.secrets` (no Owner needed, so a suspected compromise is cut by any holder) | a live token (409 `no_token`); a fresh step-up; every live token of the server ends at once |

Issue and rotate answer the new token **once** (`Cache-Control: no-store`); the page shows it in a dialog and drops it
when the dialog closes. The panel keeps the 12-character public key id and `SHA-256` of the 32-byte random secret, never
the token. Audit: `report_token.issued` (`public_id`), `report_token.rotated` (`public_id`, `replaces`),
`report_token.revoked` (`public_ids`, `reason`: `revoked` by a person; `rotated`, `unconfirmed` or `retired` by the
system).

**The ingest endpoint** (`POST /hooks/report/`, on the `HOOKS_DOMAIN` host only, with no IP allowlist): the token
checked before the body (constant time on the hash); `401` with no body on failure; failures counted per address only
for requests without a valid token (20 in 10 minutes block that address for an hour), a valid token never blocked; a
report from any address but the server's registered IP refused (`403 wrong_source`) with a critical alert; 64 KB at the
edge and again in Django, `application/json` only, no compression; one live report per server per 50 s, and 600 requests a
minute in total for requests without a valid token only, in Django; a strict schema refusing with one code; `seq`, stream, skew and late rules
(design/observability.md §5). Nothing of a request is logged; the answer is `204` with no body or `{"code": ...}`.

**A `provisioned` server (decision 54).** The live report is accepted from it under every rule above, so its first
deploy can be verified; the monthly report is not. Its business numbers are not kept. No report changes a server's
status. The deploy engine does, as the system (audit `servers.ready_after_deploy`): only from `provisioned` to `ready`,
only for a server with a `verified` deployment settled in the last hour, not archived, with an address, still the
deployment's client's, and that client not archived. `verified` here rests on the server's own report (the outside
probe starts at `ready`): the token and the source address are what stand behind it, so whoever holds root on the
server can claim the version.

### 6.2h As built in observability O3 (alert rules and their limits)

`monitoring/permission_catalog.py` adds `monitoring.limits` (catalog v0, §6.2), scope `all`, not dangerous: it moves
a limit inside fixed bounds, it can never remove one or silence a rule (design/observability.md §6.3).

| Action | Who | Server checks |
| --- | --- | --- |
| read the fleet values (`GET /api/monitoring/limits/`) | `monitoring.limits` or a server reader | — |
| set a fleet value (`POST /api/monitoring/limits/<key>/`) | `monitoring.limits` | a known (400 `unknown_rule`), editable rule (409 `rule_fixed`); the row's version (409 `version_required`, `stale_version`); every value inside its bounds (400 `out_of_bounds`), warning before critical (400 `warning_after_critical`) |
| read a server's limits, rule states and drift (`GET /api/servers/<id>/limits/`) | a server reader | — |
| set or remove a server's override (`POST …/limits/<key>/`, `…/<key>/clear/`) | `monitoring.limits` **and** a server reader (to find the server) | the same; removing needs an override (409 `no_override`) |

Audit: `alert_rule.updated` and `alert_rule.cleared` (rule, `server_id` or null for the fleet, and the warning,
critical and sustained values before and after, as text). Refusals are audited by the same actions. A failed backup
is never muted; the probe-down, agent-silent, TLS, renewal, backup and public-port rules have no editable limits.

### 6.2i As built in observability O5 (business numbers)

`fleet/permission_catalog.py` adds `clients.business_metrics`, scope **`all` only** (the `own` scope waits for a
client's account-manager field, like the other client and server permissions: PHASES.md), not dangerous: it reads
counts and sums, it changes nothing.

| Action | Who | Server checks |
| --- | --- | --- |
| list the clients with a business page (`GET /api/business/clients/`: id, name, status, last day) | `clients.business_metrics` | — |
| read a client's business numbers (`GET /api/clients/<id>/business/`: the latest day, 30 days, 12 months) | `clients.business_metrics` **only**: a server or client permission neither grants nor is needed (decision 21) | 403 without it, 404 for an unknown client |
| change a client's business source (`POST /api/clients/<id>/business-source/`) | `servers.manage` (finds the client through the client choices server writers already read) | the client's version (428 `version_required`, 409 `stale_version`); not archived (409 `archived`); a server of this client (404 `server_not_found`), not archived or decommissioned (409 `server_retired`) |

- **Business values never reach a server reader.** The ingest keeps them out of `ReportSample` and
  `ServerHealth.current`; they go only to `BusinessDay`, whose queryset lists with `clients.business_metrics` only.
  A server answer carries only whether the server is its client's business source (`business_source`) and the client's
  version, never a number. Tests read every `servers.view` answer for business values.
- **The "no business source" warning is a flag.** A client answer (client readers) carries `business_source_missing`
  and the business answer carries `source_missing`: true when the client (not archived) has no source and two or
  more servers in service (`ready` or `maintenance`). Neither carries a number.
- **Audit:** `client.business_source_changed` with `server_id`, `previous_server_id` and `automatic` (flat values).
  An automatic change is recorded with actor `system`: the rule of design/observability.md §7.3 run by a server edit,
  a maintenance action, the expiry sweep or the business-source sweep. A refusal (403, 409 `stale_version`) is
  recorded as refused.
- **The UI** shows the Business nav group's "Business" page and the link from a client's sheet only to holders of
  `clients.business_metrics`, and the "Count business numbers from this server" action only with `servers.manage`.
  Nothing on the business pages downloads, copies or exports (decision 22).
- **If `clients.business_metrics` ever becomes client-scoped:** the sales events list (`SalesEventListView`, PR #179,
  §6.2zf) shows amounts to anybody who holds the permission at all; it does not check it for the client asked for. That
  is right only while the scope is `all`.

### 6.2j As built in phase 3 PR 3d, the package part (packages, record only, no signing)

`features/permission_catalog.py` adds `features.manage` (design/phase-3.md §3.3, decision 27), scope **`all` only**,
**dangerous** (decision 32 B): a grant needs the granter's step-up and takes effect 24 h later, losing it ends the
holder's sessions, and every write needs a fresh step-up (purpose `features.manage`, single use, spent only on a change
that would happen). Any role may hold it; no role holds it at install except the Owner (who holds everything).

| Action | Who | Server checks |
| --- | --- | --- |
| read the catalog and the packages (`GET /api/features/catalog/`, `/api/features/packages/`, `/api/features/packages/<id>/`) | `features.manage` | a feature's `group` (and `groups`, their labels) is for display only: never in a package or a signed file; the clients on an older version are listed only to a holder who also reads clients (`clients.view`/`manage`) |
| create a package (`POST /api/features/packages/`) | `features.manage` + step-up | only catalog keys, released, never a control switch (`suspended_mode`), requirements in the set, core keys included, not empty (400 with a fixed code); a unique name (409 `name_taken`) |
| edit, archive, restore (`PATCH …/<id>/`, `POST …/archive/`, `…/restore/`) | `features.manage` + step-up | the package's version (428 `version_required`, 409 `stale_version`); an archived package is not edited (409 `archived`); a package a client is meant to have is not archived (409 `package_in_use`) |
| read or choose a client's package (`GET`/`POST /api/clients/<id>/package/`), re-apply the current version (`POST …/package/reapply/`) | `features.manage` **and** a client reader, + step-up to write | the answer says whether the client's servers in service run the chosen set, from what each one confirmed (`delivery`: `nothing`, `other_set`, `partly` or `current`; `delivered` is true for `current` only; `servers`: how many are in service and how many have the set; `features.delivered`); a written reason; the choice's version (0 for the first); not an archived client (409 `archived`) or package (409 `package_archived`); re-apply only from an older version (409 `not_outdated`, `no_package`); a set that turns on a feature whose screens are not on at the client (409 `screens_not_on`; the message names the screens, never a server) |

- **Record only.** None of these routes signs, writes or sends a features file, and nothing reaches a server: the
  chosen package is what the client is *meant* to have. Signing and delivery are requests of their own (`features.sign`;
  the signer, then `deployments.delivery`), and the answer says whether the client's servers run the chosen set. An
  import-linter contract keeps `features` away from
  `remote`, `vault`, `monitoring`, `notifications`, crypto and network modules.
- **Editing a package re-signs nobody and changes no client's chosen set** (§3.4): the package lists the clients on
  an older version, and each is re-applied by hand, with a reason and a step-up.
- **Audit:** `features.package_created` / `package_changed` / `package_archived` / `package_restored` (the version,
  the changed field names, the key lists before and after) and `features.client_package_set` (package id and version,
  custom or not, the key lists before and after, `reapplied`, `reason_given`, `delivered: false`). Never a package's
  name or description or a reason's text. A refusal (403, 409 `stale_version`) is recorded as refused.
- **The UI** shows the Packages page and the client sheet's Package tab only to holders of `features.manage` (the tab
  also needs a client reader, as the sheet does). Nothing on them downloads, copies or exports (decision 22).

### 6.2k A client's support WhatsApp group link (stored only)

No new permission. `fleet.Client.support_whatsapp_url` (null = not set) is the client's support group invite link,
delivered with the lock epic (3h) so the client's staff dashboard can show "contact Khatwa Support".
**The link is a join credential for the support group: anyone who has it can join.**

| Action | Who | Server checks |
| --- | --- | --- |
| read it (`GET /api/clients/<id>/`, the detail only; never the list or `/choices/`) | `clients.view` or `clients.manage` (whoever reads the client record) | the client found through `for_user` |
| set or clear it (`POST /api/clients/`, `PATCH /api/clients/<id>/`, the client's existing update path) | `clients.manage`; no step-up (client updates need none) | the client's version (428 `version_required`, 409 `stale_version`); the form: scheme exactly `https`, host exactly `chat.whatsapp.com`, no user, port, query or fragment, one invite code of 20 to 24 letters and digits as the whole path, at most 64 characters, trimmed; empty or null clears it (400 `invalid` on the field otherwise; the error never repeats the value) |

- **Audit:** `clients.created` / `clients.updated` list the field name and add `support_whatsapp: "set"` or
  `"cleared"`. The link itself is never in the audit log, a log line, an error message or a Celery argument.
- **It goes to the client's servers only inside the signed features file**: the signer adds it as the top-level
  payload field `support_whatsapp_url` when it is set and passes the same rule at signing time, and omits the field
  otherwise (never `""` or null); a stored value that fails the rule is left out, and `features.file_signed` records
  `support_whatsapp: "omitted_invalid"` (else `"included"` or `"not_set"`) and `support_whatsapp_changed` (whether
  that differs from the client's previous signed file: presence, then equality), never the link. A link edited
  during a hold never restarts it or moves its end (an editor must not be able to postpone an Owner's suspension):
  every Owner gets a notice, `features.hold_link_changed` ("support link changed", never the link), and the file is
  signed at the original end with the link as it is then. Its own MAC under SIGN_KEK
  (`SigningRequest.hold_link_seal`) decides when to tell; any other change restarts the hold as before. The Features file screen
  says only "Support link: included" or "not included". No task argument carries it and nothing calls WhatsApp. The
  panel shows it as selectable text, never as a link it would open, and the CSP is unchanged.

### 6.2l As built in phase 3 PR 3d-2 (the features signer, backend; decision 36)

[design/signer.md](design/signer.md). `features/permission_catalog.py` adds **`features.sign`** (S1), scope **`all`
only**, **dangerous** (the 24 h grant wait, decision 32 B; losing it ends the holder's sessions), separate from
`features.manage`, so one person can prepare packages and another sign them. Owners hold it through the system role.
Two step-up purposes: **`features.sign`** (each signing request) and **`features.hold_cancel`** (an Owner cancelling a
request); a third since 17 Dec, **`features.suspend_approve`** (a second Owner approving a held suspend now). No screen in that PR: the sign action, the held requests and cancel came with the screens PR (§6.2m).

| Action | Who | Server checks |
| --- | --- | --- |
| ask for a signing (`POST /api/clients/<id>/features/sign/`) | `features.sign` **and** a client reader, + step-up `features.sign` | the client's chosen package exists and its version is named (428 `version_required`, 409 `stale_version`, 409 `no_chosen_package`); a written reason; not an archived client (409); the set still valid against the catalog (400). Writes a `SigningRequest` with the step-up's time and session, queues `features.sign(<id>)` on the `sign` queue (the id only), answers 202 |
| cancel a request that waits or is held (`POST /api/features/requests/<id>/cancel/`) | **Owner** + step-up `features.hold_cancel` | not decided yet (409 `not_cancellable`); takes the client's lock first, as the signer does, so a cancel and a signing never cross. A cancelled suspend or un-suspend is told to every Owner (in-app, email and Telegram: the client, who cancelled, when; never a reason; owner, 17 Dec 12:29) |
| approve a held suspend now (`POST /api/clients/<id>/suspend/approve/`, body `{request, reason?}`; owner, 17 Dec) | **Owner** with `clients.suspend` and a client reader, **not the requester**, + step-up `features.suspend_approve` | 403 `owner_required`, `self_approval` (ids, never emails); 409 `not_approvable` unless the named request is the client's suspend in its hold, 409 `already_approved` once per hold. Takes the client's lock first (as the signer and a cancel do). Records the approver, the time, the step-up's time and a copy of the hold's seal on the request; audits `features.suspend_approved`; tells every Owner; queues the signer. **The signer re-checks it all** (design/signer.md §5) before signing early |
| read requests and files (`GET /api/clients/<id>/features/requests/`, `…/files/`, `/api/features/requests/<id>/`) | `features.manage` or `features.sign`, **and** a client reader | never a file's bytes (decision 22) |
| generate, show, retire a key; add the owner's old public key verify-only (`features_key`) | Owner host command, in the `signer` container | never an API. Prints public keys and fingerprints only |
| put clients on hold (`features_hold --all` after a restore, or one slug) | Owner host command | no release yet (it needs 3h's health read) |
| request a key rotation (`features_key rotate --client <slug>` or `--all`; P-ROT) | Owner host command, in the `signer` container | never an API. A `next` key exists; the client is known, not archived, has an installed panel file and no request waiting (pending or held); `--all` is all or nothing. Each request is held 1 h by the signer like any risky change |

- **The signer re-checks everything** under the client's row lock (design/phase-3.md §3.5, `features.signer`): the
  requester is active, enrolled and holds `features.sign` **now**; the step-up was fresh **when the request was made**
  (within 5 min before it, on the requester's own session); every key is in the catalog and released; the client is
  not archived and not on hold (except a suspend or un-suspend); `suspended_mode` follows `Client.status` only (a
  mismatch is refused with a critical alert); a pending file (signed, not confirmed) blocks package changes and
  renewals; the envelope is at most 65 536 bytes. Refusal codes are stable (`requester_lacks_permission`,
  `step_up_not_fresh`, `file_pending`, `suspended_mode_mismatch`, …).
- **A feature that needs screens** (`features.screens`: `ai_speaking` needs the new student and staff screens) is
  refused with `screens_not_on` when it is being turned on for a client whose servers do not all report them on
  (design/observability.md §5.3): on choosing or re-applying a package, a custom set, asking for a file and a move from
  the Mac key, and again by the signer just before it signs. "Already has it" means the newest file a server of the
  client **may hold** (`features.models.held_file`): one that can still be delivered, or that a server in service took
  or may have taken. A file every server refused, that expired undelivered, or that only servers out of service
  confirmed does not count (a replacement server starts without it); one that expired after some servers took it does. A renewal or key rotation is never refused by the rule, nor
  a suspend or un-suspend of **any** client: that keeps the client's latest intent and re-signs what the client
  has, as a renewal does. It leaves out only a feature that needs screens, that no server may hold **and** that the
  client's newest confirmed file does not have (`features.models.had_features`), with what requires it, whatever the
  reports say. So for these two kinds the confirmed file counts even while its server is out of service: that server
  may come back and must not lose the feature. A replacement server whose screens are off may then get the feature by
  an un-suspend, as by a renewal; the alert of that server (`features.screens_off`) tells it. Such a file names no
  package (it shows as a custom set), the Owners' notice names what was left out, and the chosen package does not
  change. Turning the feature on afterwards is a normal request.
- **A suspension goes before a waiting request.** While a suspend or un-suspend is undecided, the signer refuses a
  person's `sign` request of that client (`suspension_waiting`), so the suspension signs the set it was recorded and
  told with; web refuses such a request at once (409 `suspension_waiting`), and any
  such request of a suspended client (409 `end_suspension_first`; the status stays after a suspend is cancelled). The signer
  refuses both too, whether or not the client has a file: only a suspend, with its hold, may put `suspended_mode` in a
  client's file. A renewal of a suspended client is signed as before. The notice of an un-suspend names a feature of
  the chosen package that is still left out, so that an Owner can have it asked for. If a feature that needs screens stops being
  held before the suspension is signed (a file fails, a server leaves service), it is left out: the request takes the
  signed set, `features.file_signed` records it and every Owner is told. The other way round nothing is added: a
  feature the request or its hold left out stays out even if a server that holds it comes back. The hold is never
  started again for either.
- **Holds** (S2): risky = removes a key of the base, adds or drops `suspended_mode`, a suspend or un-suspend, or a
  rotation. **Owner, 17 Dec:** an un-suspend is risky but **not held** (signed at once after the same re-checks), and a
  suspend is held `FEATURES_SUSPEND_HOLD_MINUTES` (15; production 15 to 1440) instead of the hour below. The base is the verified installed payload when the server reports one (3h plugs it in), else the newest
  confirmed file, verified again (an `external` verify-only key covers files signed by the owner's old key), else none.
  The hold is `FEATURES_HOLD_MINUTES` (60; production refuses less than 60) from `hold_started_at`, which only the
  signer writes, with a MAC under a key derived from `SIGN_KEK` (`hold_seal`): `web` has no `SIGN_KEK`, so a hold
  start it writes is not accepted and the hold starts again. No early release, except a suspend's: a second Owner's
  approval (above), which the signer accepts only after re-checking, under its locks, that the request is a suspend in
  the exact hold it sealed (the approval names that seal; a new hold clears it), that the approver is an active,
  enrolled Owner holding `clients.suspend` and not the requester, that the approval came within `STEP_UP_SECONDS` of
  the approver's step-up during this hold, and that the append-only audit log holds that step-up (`auth.step_up`,
  purpose `features.suspend_approve`) and the approval (`features.suspend_approved`, this request, this hold's start).
  An approval that fails is dropped with `features.hold_approval_refused` (critical alert) and the hold runs to its
  end. A re-check that fails after the hold refuses.
- **The key** (`features.SigningKey`): Ed25519, born in the signer (`features_key generate`), the 32-byte private key
  encrypted with AES-256-GCM under `SIGN_KEK` (12-byte nonce; AAD `features_signingkey|<row id>|features-signing-key`).
  States `active` (the only one used to sign), `next`, `retired`, `revoked`, `external` (verify-only, no private part).
  It is the second named model exception of the credential guard (tests/guards), after `fleet.ServerCredential`.
- **Where secrets go**: `SIGN_KEK` is read by `features.signer` only (a static guard), and only the `signer` service
  has it (production settings: `PANEL_SERVICE=signer`; every other service refuses it, and the signer refuses
  `DATA_KEK`, the Django secret key, SMTP, Telegram, GitHub, GHCR, the registry's mirror values and `SSH_KEK`).
  `features.signer` is the only module with the Ed25519 API for features files (import-linter and a static guard).
  A leak test checks that the private key and `SIGN_KEK` appear in no output, log, audit entry, outbox row, Celery
  argument or result, exception or database column other than the encrypted one.
- **Audit** (the signer writes `features.SignEvent` rows; `worker` chains them, as for `fleet.SshEvent`):
  `features.sign_requested`, `features.sign_cancelled` and `features.suspend_approved` (web), `features.file_signed`
  (with `approver_id` when a suspend was signed early on an approval), `features.sign_refused` (with the refusal code),
  `features.hold_approval_refused`, `features.hold_started`, `features.client_hold_set`, `features.key_generated`,
  `features.key_retired`, `features.key_external_added`. Ids, versions, key lists, fingerprints and the file's sha256;
  never a signature, a private key, a whole file or a reason's text. The hold notice (the critical alert
  `features.hold`, and the Owners' in-app notice and email) names the client, the change, the requester and the reason.
- **Key rotation (P-ROT, panel side; design/signer.md §6.5).**
  - **The pair.** A `rotation` request is always held 1 h; its seal also covers the old and new key's fingerprints.
    It then produces two artifacts in one signer transaction:
    - the rotation file `edtech-features-rotation/1` (`features.RotationFile`), signed by the **`active`** key;
    - the paired features file (the client's current set), signed by the **`next`** key.
  - **The key door.** `features.signer._unlock` is the one way to a private key:
    - the `next` key opens **only** for that paired file of a rotation request;
    - every other file, the rotation file included, opens only the `active` key;
    - `retired`, `revoked` and `external` keys never open.

    The refusals (`key_not_active`, `key_not_next`, `next_key_outside_rotation`) are audited with a critical alert.
  - **The rotation file's limits.** Its lifetime is capped at 7 days (`lifetime_too_long`). Old and new key must
    differ (`same_key`). Both fingerprints are computed from the keys, never taken from input. Both artifacts are
    verified against their keys before they are kept.
  - **Refusals.** A server whose base was signed by another key (for example still on the owner's Mac key) is refused
    `server_trusts_another_key`. While a client's rotation is signed or confirmed, any other signing for it is refused
    (`rotation_in_progress`).
  - **Audit:** `features.rotation_requested` (host), `features.rotation_signed`, `features.rotation_delivered`,
    `features.rotation_confirmed` (refused, with a critical alert, when the server reports another trusted key),
    `features.rotation_failed` and `features.rotation_finished`. Their details carry fingerprints, ids and the file's
    sha256 only.
  - **Built but not called yet: no delivery (3h).** The state changes after delivery: `next` becomes `active` and the
    old key `retired` only once every client whose server installed a panel file confirmed the new key.

### 6.2m The signer screens (phase 3 PR 3d-2b; decision 36)

The client sheet's **Features file** tab, for holders of `features.manage` or `features.sign` with a client reader:
the latest request's state, a banner for each held request (what it removes or suspends, who asked, the reason, when
the hold ends in Cairo time, "Any Owner may cancel it"), and the requests and files lists. No list has an export, and
no route returns a file's bytes (decision 22). The UI only hides; the server decides again.

| Action | Who (UI) | Server checks |
| --- | --- | --- |
| "Sign features file" | shown to holders of `features.sign` only, for a client not archived | §6.2l's sign route, step-up `features.sign` |
| read the chosen set to sign (`GET /api/clients/<id>/features/sign/`) | `features.sign` **and** a client reader | the same answer as the Package tab's (the chosen set with its package, version and features, and also the reason it was chosen and `chosen_at`), so a holder of `features.sign` without `features.manage` sees what it signs and the version the request names. `ChosenPackage` may now be listed with `features.sign` (only here and in the sign route's 409 answer, which before this gave such a holder version 0) |
| "Cancel" on a held request | shown to Owners only, after a confirm dialog | §6.2l's cancel route, step-up `features.hold_cancel` |
| "Approve now" on a held suspend (the client's pending note; owner, 17 Dec) | shown to Owners who did not ask for it; the requester is told "Another Owner must approve it". A fresh code first, then a confirm | §6.2l's approve route, step-up `features.suspend_approve`; the client's suspension read says only `requested_by_me` and `approved`, never who asked |

Read-only fields on a request: `hold_ends_at` (while held: `hold_started_at` + its kind's length, 15 minutes for a
suspend, else `FEATURES_HOLD_MINUTES`), `approved_by` and `approved_at` (a suspend's standing early approval) and
`removed` (what the hold removes, as the signer told the Owners in its `features.hold_started` event). A file adds
`package_name`. Never the hold's seal or the step-up session.

### 6.2n Features delivery (phase 3 PR 3h; design/phase-3.md §3.6, §3.7)

`remote.install_features(server_id, file_id)` runs the literal `features install` as edtech-ops, with the file's
bytes from the database on stdin (at most 65 536) and nothing else; the ssh-worker reads only the one result line
(`{"step":"features","status":…,"version":…,"sha256":…,"reason":…}`) and stores no raw output. One new step-up
purpose: **`features.deliver`**. No new permission: delivering needs **`features.sign`**.

| Action | Who | Server checks |
| --- | --- | --- |
| read deliveries (`GET /api/clients/<id>/features/deliveries/`) | `features.manage` or `features.sign`, **and** a client reader | the client's deliveries, its servers in service with what each reports of its own file, and the confirmed file's days left. Never a file's bytes or the installer's output |
| "Deliver" (`POST /api/features/files/<id>/deliver/`) | `features.sign` **and** a client and server reader, + step-up `features.deliver` | the newest signed file, not failed, not a rotation's paired file; the client not archived; for every server in service that has not confirmed it: the server is the client's and in service, its host key pinned, no host hold, an SSH key, no other deployment or delivery on it (all or nothing, 409 with a stable code). The ssh-worker checks the person (active, enrolled, the permission, the session) and the pre-checks again before connecting |
| the renewal, its hourly retry, the end of a signing hold | the system (`deployments.tasks.features_tick`, every minute) | the same pre-checks; a refusal is recorded, audited and alerted |
| `features_renew <slug>` | Owner host command, in the `signer` container | renews now, audited with the system as actor (`features.renewal_requested`, via `host`) |
| `features_key mac-retired <fingerprint>` | Owner host command, in the `signer` container | an audit record only (`features.mac_key_retired`); refuses a fingerprint of one of the panel's own keys |

- **Confirmation**: exit 0 with `installed` or `unchanged` **and** the file's own version and sha256. Anything else
  never counts as success: another version or checksum is a critical `features.file_mismatch` alert; a non-zero
  exit is a refusal mapped by the reason string, never the number; exit 126 is "server cannot receive yet"; a lost
  session is `unknown` and is never retried automatically, except by a renewal's hourly retry (a new delivery of the
  same bytes). A server's own report of its file can confirm an `unknown` delivery when it names the same version.
- **Audit**: `features.delivery_requested`, `features.file_delivered`, `features.file_confirmed`,
  `features.file_mismatch`, `features.file_renewed`, `features.renewal_failed` (from the `deployments.DeliveryEvent`
  outbox, chained by `worker`), and `remote.command_run` for each call.
- **Alerts** (critical, Telegram): a delivery that failed, a mismatch, a renewal not confirmed 1 h after the 10-days
  point, again at 3 days left, and an expired file; each deduplicated per client and cause, resolved on confirmation.

### 6.2o Suspending a client (phase 3 PR 3i; design/phase-3.md §4)

`fleet/permission_catalog.py` adds **`clients.suspend`**, scope **`all` only**, **dangerous** (the 24 h grant wait,
decision 32 B; losing it ends the holder's sessions). Owners hold it through the system role. The catalog gives it to
the Admin role (§6.3, decision 32 C), but no code creates an Admin role: an Owner who builds one decides. It is a new
key, so no grant held before it existed "becomes dangerous" (the PR #26 re-verify note): every grant of it is new and
waits 24 h. One new step-up purpose: **`clients.suspend`**.

| Action | Who | Server checks |
| --- | --- | --- |
| "Suspend" / "Un-suspend" (`POST /api/clients/<id>/suspend/`, `…/unsuspend/`) | `clients.suspend` **and** a client reader, + step-up `clients.suspend` | the client's version (428 / 409 `stale_version`), a written reason (400), not archived (409 `client_archived`), no suspend or un-suspend of the client still undecided by the signer (409 `suspension_waiting`), a set to sign (409 `no_features_set`: the newest signed file's set, the latest intent, even when it is not confirmed or failed, else the chosen package; the signer re-reads it under its locks, verified, so a pending change is never undone by the suspension or its un-suspension). In one transaction: `Client.status` (`suspended` / `active`), the `SigningRequest` (kind `suspend` / `unsuspend`, the step-up's time and session), `client.suspended` / `client.unsuspended`, and the critical `clients.suspension_pending` alert (Telegram); at commit, the signer's task (the id only) and a notice to every Owner. Allowed when the status already shows the target ("restores agreement", §4.1) |
| read the state (`GET /api/clients/<id>/suspension/`) | a client reader | the state, the last request's kind, state, refusal and hold end, its file's version and state, servers in service and how many installed it, servers reporting the other state, and whether a support link is set. Never a reason, a person, a link or a file |
| edit the status (`PATCH /api/clients/<id>/`) | nobody | 409 `use_suspend_action`: the status changes only with the actions above (the current status sent back unchanged is no change). Restoring an archived client brings it back `suspended` when its last action was a suspend |

- **The signer** re-checks **`clients.suspend`** (not `features.sign`) for a suspend or un-suspend, and holds every one
  for its hour with the notices of design/signer.md §5 (a suspension is risky). The hold rules are unchanged.
- **Done** only when every server in service installed the file (the client's newest confirmed file agrees with the
  status and is not older than the action's file) and no server reports the other state (its own `suspended`, when
  it sends one; tolerated when absent). Until then the client shows "Suspension pending" / "Un-suspension pending",
  the alert stays open, and the file is sent again every hour (`suspension_retry`). Then `client.suspension_confirmed`
  (request, kind, file version) is recorded and the alert resolved.
- **Deploys** to a suspended client are refused (`client_suspended`, decision 23), at the request, the confirm, the
  run and again in the ssh-worker before it connects.

### 6.2p As built in PR F1 (finance: contracts, no screen; design/finance.md §7)

`finance/permission_catalog.py` registers four permissions, scope **`all` only** (a client has no account-manager field
yet). No role holds them at install except the Owner (who holds everything); who else gets them is FQ8.

| Action | Who | Server checks |
| --- | --- | --- |
| read contracts, versions and commission terms (`GET /api/finance/contracts/`, `?client=<id>`, `…/<id>/`) | `finance.view` (or `finance.manage`), through `for_user` | the list's filters are closed (400). A contract's status reads the client's payments only for `finance.view`; `finance.manage` alone gets the note `payments_hidden` (design/finance.md §1.1) |
| record a contract with its first version (`POST /api/finance/contracts/`) | `finance.manage` + step-up `finance.contract` | a client that exists and is not archived (404, 409 `archived`); a number unique per client (409 `number_taken`); no overlap with the client's earlier contracts (409 `contract_overlap`); the client's support end not before the start (409 `support_before_contract`); a known package (400 `unknown_package`) |
| add a version (`POST …/<id>/versions/`) | `finance.manage` + step-up | the contract's version (428 `version_required`, 409 `stale_version`); a start strictly after the newest version's (409 `version_overlap`); not an ended contract (409 `contract_ended`) |
| end a contract (`POST …/<id>/end/`) | `finance.manage` + step-up | the contract's version; a reason; once (409 `already_ended`); on or after the newest version's start (400 `ends_before_version`) |

- `finance.record_payment` and `finance.revenue` were registered here and reserved; F4 and F8 use them.
- `finance.manage` is **dangerous**: a grant waits 24 h, losing it ends the holder's sessions, and every write needs a
  fresh step-up (single use, spent only on a write that would happen). A refusal (403) is audited as refused.
- **Append-only.** Versions and commission terms are never updated or deleted (model, queryset and database triggers);
  a change of terms is a new version. A contract keeps its client, number and end (a trigger).
- **No default rate** anywhere (code, settings, migrations; guard tests), and no float in `finance` (a guard test).
  Inputs take amounts and rates as JSON integers only; nothing is rounded. `payment_terms_days` is not accepted
  until FQ7 is answered.
- **No sales figure** (decision 33): F1 stores and shows contract terms only; nothing in an answer is a client's
  orders or revenue.
- **Audit** (never an amount, a rate or a free text; `audit.view` holders are not finance readers):
  `finance.contract_created` (client id, `client_dates_changed`), `finance.contract_version_created` (client id,
  contract id, version number), `finance.commission_terms_set` (version id, model, `has_rate`),
  `finance.contract_ended` (client id, `reason_given`, `client_dates_changed`).
- **The client's dates.** Once a client has a contract, `contract_start` and `contract_end` are finance's mirror: fleet
  refuses a direct edit (409 `contract_managed_by_finance`).
- **Suspension stays a person's act.** An import-linter contract forbids `finance` importing `features`, `remote`,
  `deployments` or a network client.

### 6.2q As built in PR F2 (finance: the signed monthly report, no screen; design/finance.md §2, §7)

| Action | Who | Server checks |
| --- | --- | --- |
| send a monthly report (`POST https://<HOOKS_DOMAIN>/hooks/monthly/`) | the server's agent: its report token (`/hooks/report/`'s), from its registered address | in order (§2.6): token and source (401, 403 `wrong_source` with the critical alert, the per-address block counted for this path apart); 10 requests per server an hour (429 `too_many`); JSON, a length, ≤ 32 KB (413; the edge refuses more too); the envelope (422 `bad_envelope`); `signed_by` a **trusted** key of this server (422 `unknown_key`, `key_pending`, `key_retired`, `key_revoked`, `key_mismatch`, `key_limit`, `test_key`); the Ed25519 signature over `edtech-monthly/1\n` + payload (422 `bad_signature`); the strict schema (422 with one code, `totals_mismatch` among them); the token's server and client (422 `wrong_server`, `wrong_client`); the period (422 `period_open`, `period_too_old`, `generated_early`, `no_contract`); the version (409 `version_conflict` with a critical alert; a lower version 204, ignored). Any refusal keeps nothing of the body: a refusal row and a refused audit event with the code only |
| read the monthly reports (`GET /api/finance/monthly-reports/`, `?client=`, `?period=YYYY-MM`) | `finance.view` (or `finance.manage`), through `for_user` | the totals and the mismatch days only with `clients.business_metrics` as well (decision 33 (3)) |
| read the report keys (`GET /api/finance/report-keys/`, `?server=`) | `finance.view`, `finance.manage` or `servers.secrets` | fingerprints and states only |
| trust, retire or revoke a report key (`POST /api/finance/report-keys/<id>/trust/`, `retire/`, `revoke/`) | an Owner or `servers.secrets` + step-up `finance.report_key` | checked before the body is read or the key looked up (403, audited); the key's version (428, 409 `stale_version`); trust: a `pending` key and its fingerprint as typed (400 `fingerprint_mismatch`), the trusted key retired in the same transaction; retire: the `trusted` key; revoke: any key not revoked, its reports marked `signer_revoked`, never deleted |

- **Never trusted on first sight.** A key presented by a server is stored `pending`; only a person trusts it. The RFC
  8032 test key of the shared vector is refused from any server.
- **Verification only.** `finance.report_signature` imports the Ed25519 public-key API and never a private key (an
  import-linter exception and a guard test); the private half exists only on the client server.
- **Stored as signed.** A report's bytes, hash, signature, signer, client, period and version never change, and no
  report or refusal row is deleted (triggers, finance migration 0004); `manage.py finance_verify_reports` checks
  every stored report's hash, signature and accepted audit event again.
- **Alerts with an audience.** `finance.report_missing` (warning, from the 3rd, Cairo) and `finance.report_conflict`
  (critical) carry the audience `finance.view`: shown in-app and emailed only to `finance.view` holders and Owners
  (a holder of `finance.view` without an alert permission sees them, and only them, in `/api/alerts/`), never to the
  other alert readers, and never sent to Telegram until FQ11 is answered.
- **Audit** (never an amount or a count from a report): `finance.monthly_report_accepted` (client, server, report id,
  period, version, the version it supersedes, `payload_sha256`, check, late), `finance.monthly_report_refused` (server,
  period, the refusal code), `finance.report_key_presented` (server, fingerprint, rotation),
  `finance.report_key_trusted` (server, fingerprint, the retired fingerprints; GAP 4c: actor system, reason
  `prepare_pinned` and the prepare id when the server's own "Prepare server" pinned the key), `finance.report_key_retired`,
  `finance.report_key_revoked` (server, fingerprint, the number of reports marked).
- **F1's write views** check `finance.manage` before reading the request or looking a contract up: a caller without
  it gets 403 (audited as refused), never a 400 or a 404 that would say whether a contract exists.

### 6.2r As built in PR F3 (server cost history, no screen; design/finance.md §1.6)

| Action | Who | Server checks |
| --- | --- | --- |
| set or clear a server's cost (`POST /api/servers/<id>/cost/`, unchanged) | `servers.costs` (and a server reader, to find it) | as before; the change is also appended to the server's cost history in the same transaction |
| read a server's cost history (`GET /api/finance/servers/<id>/cost-history/`) | `finance.view` (every server), or `servers.costs` for the servers its holder reads with a server permission (`servers.costs` alone: 404) | — |
| read a month's cost rows (`GET /api/finance/cost-months/?month=YYYY-MM`, `&server=`, `&client=`) | the same | a closed month written `YYYY-MM` (400 otherwise) |
| compute a closed month (`manage.py finance_cost_months --month YYYY-MM`; beat on the 2nd, Cairo) | the host, or the system | the month has ended in Cairo |

- **Append-only.** `fleet.ServerCostChange` is never updated or deleted (model, queryset and database triggers); an
  insert must be the server's next sequence and not in force before its newest change.
- **Costs, not sales.** These answers carry what the servers cost Khatwa, never a client's business numbers.
- **No float** in the cost history or in `finance` (guard tests); one rounding per month row, `ROUND_HALF_UP`.
- **Audit**: the cost endpoint keeps `servers.cost_updated` (field names only); the computation records
  `finance.cost_months_computed` (the month and the number of rows, never an amount).
- `FxRate` exists as an empty table only: no route, no screen, no code writes it (FQ4). PR F8 (§6.2za) builds the entry.

### 6.2d Clients and servers linked to releases (phase 2 PR 2d)

| Action | Who | Server checks |
| --- | --- | --- |
| pin a client to a release, or clear the pin (`POST /api/clients/<id>/pin/`) | `clients.manage`; setting a pin also needs `releases.view` or `releases.manage` | the client's version (428/409); not archived (409); the release exists and is visible (else 404 `release_not_found`, the same answer for a missing id and for a caller without a release reader, so ids cannot be probed); neither withdrawn nor alerted (400 `release_withdrawn` / `release_integrity_alert`) |
| record or clear a server's installed release (`POST /api/servers/<id>/installed/`) | `servers.manage`; recording one also needs a release reader | the server's version; not archived; the release exists and is visible. Any release, a bad one included: it records reality |
| read the client choices (`GET /api/clients/choices/`) | any client or server reader | five fields only (id, name, kind, stage, status), at most 500 rows; contacts stay with client readers |
| read a server's `client_name` | any server reader | the client's name only |

Locks: the actor's row (step 1), the client or server row (step 2b), then the named release row (step 2c,
`FOR NO KEY UPDATE`, so a concurrent withdraw or integrity alert either waits or is seen), then the session and the
audit event, last. Audit actions `clients.pin_set`, `clients.pin_cleared`, `servers.installed_set` and
`servers.installed_cleared` carry ids only (`release_id`, `previous_release_id`): never a tag, a name or a URL.

**Why pinning is not a dangerous permission yet.** A pin, the installed release and the update eligibility are
displayed and nothing reads them to deploy: releases are records only until the signed `release.json` (platform item
P10), and there is no deployment engine before Phase 3. A wrong pin today misleads a reader; it moves no code. The UI
shows the picker only to `clients.manage` holders with a release reader, and hides archived or bad releases from it; the
server checks all of it again.

**Phase 3 must re-evaluate this.** Once a pin decides what gets deployed (decision 7: "the control plane refuses to
deploy anything newer than the pinned version"), changing a pin decides which code runs at a client. Phase 3 must decide
then whether pin changes become a dangerous permission (24 h wait, step-up, session revocation on loss), whether a live
client's pin change needs a second approval like a live deploy (decision 15), and how eligibility and the pin combine
at deploy time. The installed release must then come from the server itself (signed manifest and health checks), not
from a manual record.

### 6.2s As built in phase 4 PR C1 (crm: prospects, backend only)

docs/design/crm.md §4, PR C1. Five keys, registered by `crm/permission_catalog.py`; none is dangerous.

| Permission | Scopes | What it opens |
| --- | --- | --- |
| `crm.view` | all, own | `GET /api/crm/prospects/` and `/<id>/` (no contact data: the list has none, the detail each one masked), `POST /api/crm/prospects/lookup/`, `GET /api/crm/options/` |
| `crm.manage` | all, own | also: create (`POST /api/crm/prospects/`), edit (`PATCH /<id>/`), `stage/`, `lost/`, `reopen/`, and `reveal/` (one contact in clear) |
| `crm.assign` | all | `/<id>/assign/` and the bulk `/api/crm/prospects/assign/` (at most 50, all or nothing); choosing an assignee other than oneself at creation |
| `crm.erase` | all | reserved: erasure on request (PR C8), with a step-up at each use |
| `pipeline.configure` | all | PR C7: `POST /api/crm/pipeline/<list>/` (add), `PATCH /<list>/<id>/` (rename, recolour, deactivate, reactivate), `POST /<list>/order/` (the full new order) for `stages`, `lost-reasons` and `sources`; also `GET /api/crm/options/`. Checked before the body or the row is read (403 before any 400 or 404) and again under the actor's lock |

- **`own` = the prospects whose `assignee` is the user** (§4.1 of the note; the creator is not an owner).
  `Prospect.objects.for_user` under the caller's widest reader key (`crm.view` or `crm.manage`) finds every prospect;
  one the caller may not see answers 404 on every endpoint, the same as one that does not exist. A visible prospect the
  caller may not manage (for example `crm.view` all with `crm.manage` own) answers 403 `permission_denied`, recorded
  as refused. The assignee filter of the list (`unassigned` or a person) is accepted only at scope `all`.
- **Assignment is a grant** (rule 10). On every path that sets an assignee (assign, bulk, self-assignment, an assignee
  chosen at creation): (1) the actor holds `crm.assign` (403 `permission_denied`); (2) the assignee holds `crm.view`
  now (400 `assignee_cannot_see`, also for an unknown or deactivated account); (3) rule 3: the actor holds, at a scope
  covering the prospect (`all`, or `own` on a prospect assigned to the actor, or a new one being created), every
  `own`-scoped CRM permission the assignee holds, pending grants included (403 `assign_exceeds_actor`). Without
  `crm.assign`, a new prospect is assigned to its creator only. Unassigning needs check 1 only. The assignee's account
  row is locked with the actor's (lock order step 1).
- **Contacts** (phone, WhatsApp, email) are encrypted under `DATA_KEK` (`vault.services.encrypt`, AAD
  `crm_prospect|<row id>|<field>|<key version>`) with a keyed digest each (`crm.phone` for phone and WhatsApp,
  `crm.email`), computed on the normalised value (E.164 with `+20` by default; lower-cased email). A search tries every
  key of the ring, so a DATA_KEK rotation does not hide older rows.
- **Two contact budgets per user**: `crm_contact_reveal` (120 an hour, `CRM_CONTACT_REVEAL_RATE`), one per reveal or
  lookup, the guard against copying contacts; and `crm_contact_dupcheck` (600 an hour, `CRM_CONTACT_DUPCHECK_RATE`), one
  per create or edit that sets contacts, however many (the duplicate check). Beyond one: 429 `throttled` with
  `retry_after` in seconds; a refused reveal or duplicate check is recorded as refused (`refusal: "throttled"`), so
  copying contacts or testing a list of numbers shows in the audit log.
- **The duplicate check** looks across all prospects (it must, or duplicates slip in under `own`) and answers only 409
  `duplicate_contact`: never which prospect, its name or its assignee.
- **The lookup** is a `POST` (the value in the body, never in a URL) and answers only the prospects the caller may see,
  in the list form. The reveal and the lookup answer with `Cache-Control: no-store`.
- **The estimate and the package of interest** (design/crm.md §2.8) are read by whoever may see the lead and written with
  `crm.manage` covering it. The totals per currency, `due_today` and the demo figures run on the caller's scoped
  queryset, so they say nothing about a lead the caller cannot see. `GET /api/crm/options/` gives the active packages'
  ids and names to `crm.manage` holders only (not their features, which stay with `features.manage`).
- **Audit** (`crm.prospect_created`, `crm.prospect_updated`, `crm.prospect_assigned`, `crm.stage_changed`,
  `crm.prospect_lost`, `crm.prospect_reopened`, `crm.contact_revealed`): ids, slugs and field names only; never a
  name, a contact, notes or a description.
- **The pipeline's settings** (PR C7): `crm.stage_saved`, `crm.lost_reason_saved`, `crm.source_saved`, one per row
  changed, with its `slug`, the names of the fields changed and `created` (never a name; §4.3 of the note says `key`,
  a detail name the audit catalog refuses). Never deleted; the system stages `converted` and `lost` renamed and
  recoloured only (409 `system_stage`); one active open stage and one active lost reason always remain; every edit and
  the reorder name versions (428, 409 `stale_version`); the server makes every slug; the colour is a closed list.

- **The conversion to a client** (PR C6, design/crm.md §3): `POST /api/crm/prospects/<id>/convert/` needs
  `crm.manage` at a scope covering the prospect AND `clients.manage` (403 without either, before the body is read,
  and again on the locked actor row). No step-up (CQ6: the typed slug is the confirmation); no undo (CQ5). One
  transaction in the lock order (actor, prospect, then fleet's `Client` through `fleet.services.create_client` and
  `add_contact`, so every fleet rule, its audit events and the registry sync apply as for a client made by hand),
  inside `audit.batch()`. The prospect's version (428, 409 `stale_version`), then 409 `already_converted` (with the
  client's id only for a caller holding a client reader permission), `prospect_erased`, `prospect_lost` (recorded as
  refused); fleet's 409 `slug_taken` writes nothing. Twice is refused by the row lock and the version, and by the
  database (the unique `converted_client`; the check: client, time and person set exactly on `converted`). Audited as
  `crm.prospect_converted` (`client_id`, `contact_copied`, `from_stage`). The copied contact is plain, as every
  `ClientContact` is today (§2.6 of the note). A converted prospect names and links its client (`converted_client`,
  `converted_client_name` on the sheet) only to a caller who may see clients. `GET
  /api/crm/prospects/by-client/<client id>/` ("Sales history", CRM readers) answers the prospect through `for_user`,
  404 when there is none or it is not the caller's to see.

### 6.2t As built in phase 4 PR C2 (crm: activities, notes, follow-ups, backend only)

docs/design/crm.md §2.3, §2.4, §4.1, PR C2. No new permission: activities, notes and follow-ups follow their prospect.

| Permission | Scopes | What it opens |
| --- | --- | --- |
| `crm.view` | all, own | `GET /api/crm/prospects/<id>/timeline/` (activities and the stage history), `GET /<id>/follow-ups/`, "My follow-ups" `GET /api/crm/follow-ups/` |
| `crm.manage` | all, own | also: log an activity (`POST /<id>/activities/`, which may move the stage, complete one follow-up and set the next), a note (`POST /<id>/notes/`), set a follow-up (`POST /<id>/follow-ups/`), and `POST /api/crm/follow-ups/<id>/complete/`, `reschedule/`, `cancel/` |
| `crm.assign` | all | also: a follow-up assigned to anyone but the prospect's assignee |

- **Scope.** `ProspectActivity` and `FollowUp` are listed through `for_user` with the owner field
  `prospect__assignee`: under `own`, the activities and follow-ups of the prospects assigned to me, whoever a
  follow-up's own assignee is. One of a prospect the caller may not see answers 404, as the prospect does. "My
  follow-ups" is that queryset narrowed to the follow-ups assigned to the caller, so a follow-up assigned to me on a
  prospect I may not see is not listed and cannot be acted on. Its assignee filter (`anyone` or a person) is accepted
  only at scope `all`. A write needs `crm.manage` covering the prospect, decided on the locked row (403
  `permission_denied`, recorded as refused).
- **A follow-up's assignee is a grant** (§4.1 of the note): the prospect's assignee needs no check; anyone else passes
  the three checks of an assignment: (1) `crm.assign` (403 `permission_denied`); (2) the assignee holds `crm.view` at
  scope `all`, since `own` would not show them someone else's prospect (400 `assignee_cannot_see`, also for an unknown
  or deactivated account); (3) rule 3 (403 `assign_exceeds_actor`). The default assignee is the prospect's, or the
  actor for an unassigned prospect (then the checks apply).
- **Reassignment** moves the prospect's open follow-ups assigned to the previous assignee to the new one, in the same
  transaction (so the previous assignee loses the prospect and its follow-ups together). Unassigning moves none.
  **Marking lost** cancels every open follow-up of the prospect (`crm.followup_cancelled`, `automatic: true`).
- **Append-only timeline.** An activity is never edited or deleted: the model, its queryset and database triggers
  (crm migration 0004) refuse UPDATE, DELETE and TRUNCATE whatever the client; no route edits one. Erasure (PR C8)
  will narrow the trigger to emptying the text. Activity text, notes and follow-up titles are plain text, shown as
  text.
- **Versions.** Complete, reschedule and cancel name the follow-up's `version` (428 `version_required`, 409
  `stale_version` with the current follow-up). Logging an activity or a note and setting a follow-up are appends and
  name none, unless the same request moves the stage (the prospect's `version`) or completes a follow-up (its
  `version`).
- **Audit** (`crm.activity_logged`, `crm.followup_set`, `crm.followup_done`, `crm.followup_rescheduled`,
  `crm.followup_cancelled`; `crm.prospect_assigned` gains `followups_moved`): the prospect as the target, ids, kinds
  and flags only; never an activity's text, a follow-up's title or a contact.

### 6.2u As built in PR F4 (finance: payments, no screen; design/finance.md §1.3, §7, §9.3)

| Action | Who | Server checks |
| --- | --- | --- |
| read a client's payments (`GET /api/finance/clients/<id>/payments/`) and one payment (`GET /api/finance/payments/<id>/`) | `finance.view` or `finance.record_payment`, through `for_user` | a client or payment that exists (404) |
| read the payments of all clients (`GET /api/finance/payments/`) | the same | filters are closed (400); the rows of the per-client list, read only |
| record a payment or a refund (`POST /api/finance/clients/<id>/payments/`) | `finance.record_payment` + step-up `finance.payment` | checked before the body is read or the client looked up (403, audited); closed input, the amount a JSON integer above zero (a float, a string or a bool: 400); a known kind (`payment`/`refund`) and method; an ISO currency; `fx_rate`, a decimal string above zero (400 `invalid_fx_rate`), never for EGP (400 `same_currency`) and required for another currency (400 `fx_rate_required`, checked last, after the duplicate warnings and the step-up, whose proof it keeps); a received day not in the future, Cairo (400 `received_in_future`); duplicate warnings (decision 45; reversed rows never count): with a reference, another row of the same kind whose reference matches after NFKC, whitespace removal and casefold, at any time (409 `duplicate_reference`); without one, a payment of the same amount, currency and method, or any refund, within 7 days (409 `possible_duplicate`); either is recorded only with `confirm_duplicate` and a reason code (`separate_payment`, or `other` with a note; 400 `duplicate_reason_required`, `note_required`) |
| reverse a payment or a refund (`POST /api/finance/payments/<id>/reverse/`) | `finance.record_payment` + step-up `finance.payment` | checked first (403, audited); a reason (400); not a reversal (409 `cannot_reverse_reversal`); once (409 `already_reversed`) |
| say or correct which service a payment or refund is for (`POST /api/finance/payments/<id>/service/`) | `finance.record_payment` + step-up `finance.payment` | checked first (403, audited); a known service or null (400); not a reversal (409 `cannot_tag_reversal`); the version seen (428 `version_required`, 409 `stale_version`); a change (409 `service_unchanged`). It adds an append-only tag; the payment never changes (design/finance.md §1.8) |
| classify or correct what a payment or refund is for (`POST /api/finance/payments/<id>/purpose/`) | the same | the same, with a known purpose or null (409 `purpose_unchanged`); design/finance.md §1.3 |
| link a payment to an invoice it pays (`POST /api/finance/payments/<id>/allocations/`), or while recording it (`invoice`, `allocate_minor` on the record request: one transaction) | `finance.record_payment` + step-up `finance.payment`; for an invoice with a commission line, `clients.business_metrics` too (403 `business_numbers_hidden`, before any amount is compared) | checked first (403, audited); 404 `not_found`, `invoice_not_found`; one client (409 `other_client`) and currency (409 `currency_mismatch`); a payment (409 `not_a_payment`; recording: 400 `refund_pays_nothing`, `invoice_required`) not reversed (409 `payment_reversed`); an issued invoice (409 `not_issued`, `invoice_void`); within the payment (409 `exceeds_payment`) and what is open (409 `exceeds_open`). No version: it changes no row, and the sums are read under the locks (design/finance.md §1.9) |
| cancel such a link (`POST /api/finance/allocations/<id>/cancel/`) | the same | a reason (400); once (409 `already_cancelled`); never a cancellation (409 `cannot_cancel_cancellation`); not of a reversed payment, whose links no longer count (409 `payment_reversed`) |
| read the currencies a client already deals in (`GET /api/finance/clients/<id>/currencies/`) | `finance.view` or `finance.record_payment` | codes only, no amount |
| read what a payment could pay (`GET /api/finance/clients/<id>/open-invoices/?amount_minor=&currency=`) | `finance.view` | suggestions only; an invoice whose total is hidden gives no open amount and never says it matches |

- **Immutable from creation.** A payment is never updated or deleted (model, queryset and database triggers refusing
  UPDATE, DELETE and TRUNCATE, finance migration 0007). A mistake is undone by a `reversal` row that names it, with a
  reason, and copies its amount, currency and method (an insert trigger checks the copy and refuses a reversal of a
  reversal; a unique column keeps one reversal per row, and the reversed row is locked first).
- **Single use.** Each write spends one step-up proof, only when it would write: a double submit finds no proof left
  (403 `step_up_required`); a refusal before the write (400, 404, 409) keeps it. The client row is locked for every
  write, so two submissions cannot both pass the duplicate checks.
- **Amounts.** `finance.view` sees a payment's amount (design/finance.md §7.1 lists payments among what it reads; a
  payment is not a client's sales figure). A payment also shows its links to invoices and
  `unallocated_minor`; a link to an invoice whose total the reader may not see is left out (`allocations_hidden`).
  A holder of `finance.record_payment` alone reads no invoice, but a refused link tells them that an amount is above what is
  open on the invoice they named.
- **Known inference, accepted (decided 25 Dec 2026)**: without `clients.business_metrics`, one payment with
  `allocations_hidden` beside one invoice whose `settlement` is `paid` still tells that invoice's hidden total, when the
  client has no other invoice or payment to explain it. The audit entry of the link names the same payment and invoice.
  Payments are shown to `finance.view` on purpose, because collecting needs them, so this is not closed. Never read an
  invoice's total as a secret from someone who reads the client's payments.
- **Audit** (never an amount, a reference or a free text): `finance.payment_recorded` and `finance.refund_recorded`
  (payment id, client id, kind, method, `has_reference`, `has_fx_rate`, `duplicate_confirmed`, `duplicate_reason` as a code),
  `finance.payment_reversed` (the reversal's id, the reversed payment's id, client id, kind, the reversed kind, method,
  `reason_given`), `finance.payment_service_tagged` (payment id, client id, the service and the previous one as codes,
  the version), `finance.payment_purpose_tagged` (the same with the purposes), `finance.payment_allocated` and
  `finance.payment_allocation_cancelled` (allocation, payment, invoice and client ids and the invoice number; `settled`,
  `reason_given`). A refusal (403) is audited as refused under the same action.

### 6.2v As built in phase 4 PR C3 (crm: the prospects list and the prospect sheet)

docs/design/crm.md §3, PR C3. No new permission, no new env key. The screens use the C1 and C2 endpoints; the
backend adds two reads.

| Permission | Scopes | What it opens |
| --- | --- | --- |
| `crm.view` | all, own | also: `GET /api/crm/prospects/counts/` (the list's pill counts) |
| `crm.assign`, or `crm.view` at `all` | all | `GET /api/crm/assignees/` (the assignee picker) |

- **Counts are scoped.** `counts/` counts the caller's `for_user` queryset with the same search and drawer filters as
  the list, so under `own` it counts only the prospects assigned to the caller. Numbers only, `no-store`.
- **The assignee picker** lists active staff holding `crm.view`: id and name only, never an email. A `crm.view`
  holder at scope `own` without `crm.assign` gets 403.
- **Contacts on screen.** The sheet shows each contact masked. Show calls `reveal/` for one field (`crm.manage`,
  audited, throttled). The value stays in that field's component state only: gone on Hide or on leaving the page,
  never in the API cache, `localStorage` or `sessionStorage`. A lookup by phone or email keeps no result either.
- **Navigation.** The sidebar's Prospects entry and the `/crm` routes need `crm.view` or `crm.manage`. Buttons are
  shown only to users who may use them; the backend still decides every write.
- **A lost prospect allows only Reopen** (design/crm.md §2.2). Edit, log an activity or a note, set a follow-up,
  assign (one, or in a bulk assignment, which is then refused as a whole) and reveal answer 409 `prospect_lost`. The
  refusal comes after the 404, 403 and version checks, on the locked row, before any write. It is audited as refused
  under the action tried. The sheet shows Reopen alone, and the list never selects a lost row. A converted prospect is
  not affected.

### 6.2w As built in phase 4 PR C4 (crm: the board)

docs/design/crm.md §6, PR C4. No new permission, no new env key, no new endpoint.

- **The board** (`/crm?view=board`) reads what the list reads: each column is `GET /api/crm/prospects/?stage=<slug>`
  (the caller's `for_user` queryset, at most 50 cards a page), its header is `counts/?board=true` (the same scoped
  counts, with the drawer's next follow-up status applied as well). A card carries no phone or email.
- **Moving a card** is `POST …/stage/` (`crm.manage`, version checked, audited as C1 built it). A drop on Lost opens
  the lost-reason dialog (`…/lost/`). Converted is never a drop target, and a lost or converted card cannot be
  dragged. Only a `crm.manage` holder sees drag handles: at scope `own`, only on the cards assigned to them. The
  backend still decides every move.
- **The table/board choice** is in the URL (`view=board`), never in `localStorage` or `sessionStorage`.

### 6.2x As built in phase 4 PR C5 (crm: My follow-ups and in-app reminders)

docs/design/crm.md §5.1-§5.3, §6, PR C5. No new permission, no new env key. One new column,
`FollowUp.reminded_at` (crm migration 0005). The daily digest email of §5.2 is **not built**: it waits for the owner's
CQ7 (no email, no beat job).

| Permission | Scopes | What it opens |
| --- | --- | --- |
| `crm.view` or `crm.manage` | all, own | `GET /api/crm/follow-ups/counts/` (the pills and the 7-day strip), `GET /api/crm/follow-ups/reminders/` (the sidebar badge and the toasts), `POST /api/crm/follow-ups/<id>/reminded/` (mine only); "My follow-ups" `GET /api/crm/follow-ups/` gains `?tab=` and `?day=` |

- **Counts are scoped.** `counts/` counts the same queryset the list reads: the caller's `for_user` follow-ups,
  narrowed to the caller, or at scope `all` to `anyone` or one person (refused with 400 at `own`). Numbers only,
  `no-store`. The tabs split the open follow-ups by the Cairo day (overdue; due today or before and not overdue; due
  after today), plus done; the strip counts the open follow-ups due on each of the next 7 Cairo days.
- **Reminders are the caller's only.** `reminders/` reads the caller's own follow-ups on prospects the caller may
  see: how many are due or overdue (the badge) and at most five due ones not yet reminded (title, prospect name and
  due time: no contact). The sidebar polls it every 60 s and not while the tab is hidden or unfocused.
- **Once across tabs and devices.** `reminded/` sets `reminded_at` by one conditional `UPDATE … WHERE reminded_at IS
  NULL` (and the follow-up still open and due or overdue, and assigned to the caller): the first caller gets
  `{"show": true}`, every later one `false`, and the panel shows the toast only on `true`. A follow-up of someone else,
  or on a prospect the caller may not see, answers 404 (found through `for_user` and narrowed to the caller first). It
  raises no version and is **not audited**: it is not a security event (a reminder shown, not a change of anyone's
  data). Rescheduling a follow-up, or moving it with its prospect to another assignee, clears the mark.
- **No browser storage.** Which follow-ups this tab already asked about is kept in memory only; nothing in
  `localStorage` or `sessionStorage`.

### 6.2x As built in PR F5a (finance: Settings, commission, invoices; no screen; design/finance.md §1.2, §3, §4, §11)

No new permission. New step-up purposes `finance.settings` and `finance.invoice`; new env key
`FINANCE_ISSUING_ENABLED` (a boolean, on by default).

| Action | Who | Server checks |
| --- | --- | --- |
| read the Settings (`GET /api/finance/settings/`) | `finance.view` or `finance.manage` | — |
| change the Settings (`PATCH /api/finance/settings/`) | `finance.manage` + step-up `finance.settings` | checked first (403, audited); closed input; the version (428, 409 `stale_version`); default terms: not `tiered` (400 `commission_model_retired`), bands checked (400 `invalid_bands`, `bands_not_student_band`); day counts 1–365; the company name and the invoice footer are one line of plain text (400 `invalid_name`, `invalid_footer`), escaped where an invoice is rendered; the audit names the field, never the text. A change that changes nothing spends no step-up |
| read invoices (`GET /api/finance/invoices/`, `/api/finance/invoices/<id>/`) | `finance.view` or `finance.manage`, through `for_user` | a commission line's amount and basis, the totals that would reveal it and the snapshot need `clients.business_metrics` too (else `"commission": "hidden"`), and so do the paid, open and overpaid amounts and the linked payments; the word `settlement` stays (design/finance.md §1.9) |
| build a month's draft (`POST /api/finance/invoices/`), rebuild one (`…/rebuild/`) | `finance.manage` + step-up `finance.invoice` | a closed month (400 `period_open`); a contract version in force (409 `no_contract`); one contract invoice per month (409 `draft_exists`, `already_issued`) and one invoice per month and currency (409 `currency_invoice_exists`); only a draft is rebuilt (409 `not_a_draft`); the version |
| read a client's service charges (`GET /api/finance/clients/<id>/charges/`) | `finance.view` or `finance.manage`, through `for_user` | each with its state: `pending`, `invoiced` or `reversed` (design/finance.md §4.6) |
| reverse a service charge (`POST /api/finance/charges/<id>/reverse/`) | `finance.manage` + step-up `finance.invoice` | checked first (403, audited); a reason (400); once (409 `already_reversed`); on no issued invoice (409 `charge_invoiced`) |
| record a service charge | no route: another app's service calls `finance.charges.record` | that app has checked its own permission, session and step-up; the same source and reference give one charge; audited `finance.charge_recorded` |
| add an adjustment to a draft (`…/adjustments/`) | `finance.manage` + step-up `finance.invoice` | a whole, signed, non-zero amount and a reason (400); a draft (409 `not_a_draft`); the version |
| issue (`…/issue/`) | `finance.manage` + step-up `finance.invoice` | the flag (409 `issuing_disabled`, audited); a draft with lines and a total ≥ 0 (409 `not_a_draft`, `empty_invoice`, `negative_total`); up to date: its lines are worked out again, and a difference marks the draft and refuses (409 `stale_draft`: rebuild it); revenue share missing for a reason the contract has terms for is confirmed by naming every reason (409 with that reason; design/finance.md §3.3); the version |
| void (`…/void/`) | `finance.manage` + step-up `finance.invoice` | a reason and a code (400); issued or overdue (409 `not_issued`, `already_void`); no credit note (409 `has_credit_notes`); no payment linked (409 `has_payments`); no later invoice crediting its orders (409 `orders_credited`); the version |
| issue a credit note (`…/credit-notes/`) | `finance.manage` + step-up `finance.invoice` | the flag; an amount > 0 and a reason (400); issued or overdue (409 `not_issued`); the sum of credit notes ≤ the total (409 `credit_exceeds_total`); with an open order credit, whether the note is for it (409 `order_credit_open`, `credit_exceeds_order_credit`; 400 `no_order_credit`); the version |
| read what was corrected after invoicing (an invoice's `correction`, `GET /api/finance/corrections/`; design/finance.md §2.4.1) | `finance.view` or `finance.manage`, through `for_user` | every figure (sales, orders, commission, the difference) needs `clients.business_metrics` too (else null and `"figures": "hidden"`); the state, the dates and the decision stay |
| settle or dismiss it (`POST /api/finance/invoices/<id>/correction/close/`) | `finance.manage` **and** `clients.business_metrics` + step-up `finance.invoice` | checked first (403, audited); the correction's version (428, 409 `stale_version`); open, on an issued invoice (409 `correction_not_open`); settled: one document (400 `document_required`) of this client (400 `unknown_document`), its currency (409 `document_other_currency`), made after the difference was found (409 `document_too_old`), in its direction (409 `document_wrong_direction`), used once (409 `document_used`), not a note for reversed orders (409 `document_for_orders`); dismissed: a reason (400 `reason_required`) |

- **Immutable once issued** (model and database triggers, finance migration 0009): an issued invoice keeps every
  column but its status (issued → overdue, issued/overdue → void), the void's fields and its version; its lines never
  change; credit notes never change; a counter only moves up by one. A void keeps its number.
- **Snapshot.** Issuing and crediting store the document as canonical JSON with a random 32-byte salt; its SHA-256 is
  in `finance.invoice_issued` / `finance.credit_note_issued` in the hash-chained audit log, and
  `manage.py finance_verify_invoices` re-hashes every snapshot against it.
- **Audit** (never an amount, a rate or a free text): `finance.settings_changed` (field names), `finance.invoice_drafted`,
  `finance.adjustment_added`, `finance.invoice_issued` (number, `snapshot_sha256`, report id and version),
  `finance.invoice_voided` (number, `reason_kind`), `finance.credit_note_issued`, `finance.invoice_overdue` (the daily
  sweep), `finance.charge_recorded` and `finance.charge_reversed` (ids, service and kind; the reason stays on the row),
  `finance.invoice_correction_found` (by the system) and `finance.invoice_correction_closed` (ids, the number, the month,
  the outcome; the reason stays on the row).
  `finance.commission_terms_set` gains `from_settings`.
- **Grants (FQ8).** The four finance permissions are granted like any other through the roles API: an Owner can put
  each into a role and give it (`finance.manage`: step-up and the 24 h wait); a non-Owner cannot grant one they do not
  hold (rule 3). Tested in `tests/finance/test_finance_grants.py`.

### 6.2y As built in PR FQ12 (finance: resolve a conflicting monthly report; decision 44, design/finance.md §2.4)

No new permission, no new env key. New step-up purpose `finance.report_resolve`; new table
`finance_monthlyreportcandidate` (finance migrations 0010, 0011); alerts gain a `link` (notifications migration 0003).

| Action | Who | Server checks |
| --- | --- | --- |
| list the open conflicts (`GET /api/finance/conflicts/`), read one side by side (`GET /api/finance/conflicts/<report id>/`) | `finance.view` itself (403 without it, whatever else is held), through `for_user` | a side's totals are a client's sales: shown only with `clients.business_metrics` too (`totals_visible`) |
| resolve (`POST /api/finance/conflicts/<report id>/resolve/`) | `finance.view` + `finance.manage` + step-up `finance.report_resolve` | checked first (403, audited); closed input; the conflict's version (428, 409 `stale_version`); still open (409 `conflict_closed`); a known open choice (400 `unknown_choice`); a candidate only while no higher version is held (409 `conflict_outdated`) and its key not revoked since (409 `candidate_key_revoked`). The step-up is spent only on a resolution that happens |

- **Kept, not discarded.** A same-version report with other bytes that passed the trusted key's signature and the
  schema is stored as a candidate (distinct bytes only, at most 5 per client, month and version; past that refused
  unkept). The ingest still answers `409 version_conflict`. Candidates are append-only (model, queryset and database
  triggers): only the state moves, once, `open` to `chosen` or `rejected`.
- **No conflict can be muted.** Each kept candidate opens its own critical alert (audience `finance.view`), so a later,
  different conflict is never folded into one already open; a newer version no longer closes a conflict alert; only
  the resolution does. Bytes a person already decided on are refused again with no new alert.
- **Choosing a candidate** makes a new `MonthlyReport` row from its bytes (the daily check run again) that
  `supersedes` the kept row, which becomes `rejected` (stored, no longer holding its version). An issued invoice is
  never changed (§2.4); the screen and the audit say whether the month is invoiced.
- **Audit** (never an amount): `finance.monthly_report_candidate_kept` (ids, period, version, both SHA-256),
  `finance.monthly_report_conflict_resolved` (ids, period, version, the choice, the SHA-256 of every side, `invoiced`);
  a chosen candidate's row also gets `finance.monthly_report_accepted` (with `candidate_id`), so
  `finance_verify_reports` still checks it.
- **An alert's link** is a path of this panel only (`^/[a-z0-9_-][a-z0-9/_-]*$`, checked by the service and a
  database constraint), used in the alert sheet and its messages; never a URL to another host.

### 6.2z As built in PR F6 (finance: overdue alerts and the suspension proposal; no screen; design/finance.md §4.5, §5, §7.4)

No new permission, no step-up purpose, no env key. New alert audience `owners` (notifications migration 0004); new
table `finance_proposaldismissal` (finance migration 0013).

| Action | Who | Server checks |
| --- | --- | --- |
| the "invoice overdue" warning (the daily sweep, the day after the due date) | read and emailed: `finance.view` holders and Owners (audience `finance.view`) | once per invoice (its dedupe); in-app and email, never Telegram; the client's name and the invoice number, never an amount; links to the client's contracts in Finance (`/finance/contracts/<id>`) |
| the "service charge waits for a contract" warning (when a charge is recorded or a contract changes, and daily at 06:45) | read and emailed: `finance.view` holders and Owners (audience `finance.view`) | one per client; in-app and email, never Telegram; the client's name only, never an amount or what was bought; links to the client's finance page (`/finance/contracts/<id>`); clears by itself |
| the "changed after its invoice was issued" warning (new numbers of an invoiced month; design/finance.md §2.4.1) | read and emailed: `finance.manage` holders and Owners (audience `finance.manage`, notifications migration 0008) | one per invoice, opened by new data only; in-app and email, never Telegram; the client's name and the month, never an amount; links to `/finance/contracts/<id>`; clears by itself, by the decision or by a void |
| the suspension proposal (the sweep, from `FinanceSettings.overdue_proposal_days`, read at each run) | read and emailed: **Owners only** (audience `owners`): no permission, `alerts.*` and `finance.*` included, reaches it | once per invoice; in-app and email, never Telegram; never an amount; links to `/clients/<id>` (the Clients page with the client's sheet and its Suspend action); audited `finance.suspension_proposal_opened` (ids, number, days) |
| dismiss a proposal (`POST /api/finance/suspension-proposals/<alert id>/dismiss/`) | the **Owner role** (no step-up: §5 asks none and §7.2 asks one for money writes only) | checked first (403 `owner_only`, audited, before the body is read or the proposal looked up); a reason (400); the alert's version (428, 409 `stale_version`); still open (409 `proposal_closed`); a proposal only (404). Audited `finance.suspension_proposal_dismissed` (ids, number, `returns_on`; never the reason) |

- **Clearing.** A void, or the credit note or payment link that leaves nothing open on the invoice, resolves both alerts
  in its own transaction (`finance.overdue.clear`); an invoice with nothing open (paid or credited,
  design/finance.md §1.9) is never swept or warned about. A reversed payment opens it again: the next sweep warns.
- **Return.** A dismissed proposal is raised again 7 days after the dismissal (not before) if the invoice is still
  overdue with something open.
- **Never automatic.** Nothing in `finance` suspends a client, signs a features file or changes `Client.status`; an
  import-linter contract forbids any import chain, direct or indirect, from `finance` to `features.suspension`,
  `features.signer` and the features code that drives them (tested against the real import graph). An Owner who
  agrees uses the client's Suspend action (PR 3i) with `clients.suspend`, a reason and a step-up.

### 6.2za As built in PR F8 (finance: the revenue dashboard and the monthly exchange rates; design/finance.md §6, §1.7)

No new env key. `finance.revenue` is no longer reserved. New step-up purpose `finance.fx`; finance migration 0014 makes
`finance_fxrate` append-only (triggers on UPDATE, DELETE, TRUNCATE).

| Action | Who | Server checks |
| --- | --- | --- |
| the revenue dashboard (`GET /api/finance/revenue/`) | `finance.revenue` **and** `clients.business_metrics` (403 without either, before anything is read) | the cost, margin and per-provider values, and the unassigned row, only with `servers.costs` too **and** the cost API's rule (`cost_scope`: `servers.costs` alone, with no server read permission, reads no server's cost): without them the answer has **no such field** (not hidden in the browser; margin minus revenue would give the cost) and no cost or rate is read |
| the Finance page's cards (`GET /api/finance/overview/`) | `finance.view` or `finance.record_payment` (scope `all`) | the money collected, per currency; the revenue share only with `finance.view`, `sales.view` **and** `clients.business_metrics`, else `{"amounts": "hidden"}` and no sales row is read |
| our share per client and month (`GET /api/finance/revenue-share/`) | `finance.view` (scope `all`) | as the card: without `sales.view` and `clients.business_metrics` only `{"amounts": "hidden"}`. Read only |
| list the rates (`GET /api/finance/fx-rates/`, `?month=YYYY-MM`) | `finance.view` or `finance.manage`, through `for_user` | — |
| enter a month's rate (`POST /api/finance/fx-rates/`) | `finance.manage` + step-up `finance.fx` | checked first (403, audited); closed input; the rate a decimal **string** (a JSON number is a 400), above zero, at most 10 significant digits and 10 decimals (400 `invalid_rate`); a month up to the current one (400 `month_in_future`); two different ISO codes (400 `same_currency`, `invalid_currency`); the rate it replaces (428 `version_required` without `replaces`, 409 `stale_version` when another rate is newest) |

- **Read-only numbers.** Revenue is issued invoices minus credit notes, each by the month it was issued; void invoices
  and their credit notes are left out; payments never change it. Sums run in the database on integer minor units.
- **Append-only rates.** A change is a new row; the newest of a (month, from, to) wins; the model, its queryset and the
  triggers refuse an update or a delete.
- **Audit**: `finance.fx_rate_set` (the rate's id, the id it replaced, the month and the two currencies; **never the
  rate**). Reading the dashboard is not audited.
- **Nothing leaves the page** (decision 22; the `activity` export of decision 56 is the server's, §6.2zh): no export, copy or print; the charts are drawn in the page.

### 6.2ze As built: expenses, the ledger, vendor register and categories (owner, 24 Dec)

New step-up purpose `finance.expenses`. No role holds the permissions at install; Owners do, through the system role.

| Action | Who | Server checks |
| --- | --- | --- |
| list or read vendors and categories (`GET /api/finance/vendors/`, `.../expense-categories/`) | `finance.expenses.view` or `finance.expenses.manage`, through `for_user` | — |
| the subscriptions due within a month, and the next vendor due (`GET /api/finance/vendors/due/`) | the same | expected amounts per currency, never added across two |
| who a vendor can be given to (`GET /api/finance/vendor-owners/`) | `finance.expenses.manage` | active staff, id and name only |
| add or change one (`POST`, `PATCH .../<id>/`) | `finance.expenses.manage` + step-up `finance.expenses` | checked first (403, audited); closed input; a change names its version (428 `version_required`, 409 `stale_version`); a name once, whatever its case (409 `name_taken`); a card or account **label** with 6 or more digits is refused (400 `label_has_number`); a due day and month only where the way of billing has them (database constraint too); an owner is an active staff member (400 `invalid_owner`); nothing is deleted |
| list or read expenses, the report (`GET /api/finance/expenses/`, `.../expense-report/`) | `finance.expenses.view` or `finance.expenses.manage`, through `for_user` | the same filters on both: `period`, `vendor`, `category`, `client`, `service`, `recurring`, `paid_from` (the exact label) |
| read the profit and loss (`GET /api/finance/profit-and-loss/`) | `finance.revenue` and `clients.business_metrics` and (`finance.expenses.view` or `finance.expenses.manage`) | checked before the query is read; without any of them 403 and nothing partial (profit with one side gives the other). Totals of the payments received and the expenses only, never a client, a payment or a vendor, so `finance.revenue` still reads no payment by itself (design/profit-and-loss.md) |
| record an expense (`POST /api/finance/expenses/`) | `finance.expenses.manage` + step-up `finance.expenses` | checked first (403, audited); closed input; an active vendor and category; a day up to today (Cairo); the amount a JSON integer above zero; the exchange rate a decimal string with its currency, or neither; allocation lines adding up to the amount (400 `allocation_sum`) |
| reverse one (`POST /api/finance/expenses/<id>/reverse/`) | the same | a reason; once (409 `already_reversed`); never a reversal (409 `cannot_reverse_reversal`) |
| add a receipt (`POST /api/finance/expenses/<id>/receipts/`, multipart, one `file`) | the same | checked first (403, audited); the type from the file's own bytes: PDF, PNG, JPG or WebP (400 `receipt_type`), the same as its name and declared type (400 `receipt_mismatch`), with no mark of a second format (400 `receipt_mixed`); 5 MB at most (400 `receipt_too_big`); not on a reversal; 5 that count and 20 in all for each expense (409 `too_many_receipts`) |
| mark a receipt withdrawn (`POST .../receipts/<id>/withdraw/`) | the same | a reason; once (409 `already_withdrawn`); the receipt and its file are kept |
| download a receipt (`GET .../receipts/<id>/`) | `finance.expenses.view` or `finance.expenses.manage`, through `for_user` | the receipt belongs to the expense in the address (404 otherwise); an attachment under a name the panel makes, `nosniff`, `no-store`, a `sandbox; default-src 'none'` CSP |

- **Receipts of a payment** (owner, 25 Dec) work the same way at `/api/finance/payments/<id>/receipts/`: the same file
  check (`core/receipt_files.py`), limits, codes and download headers, private and with no address of their own.
  Adding and withdrawing need `finance.record_payment` + step-up `finance.payment`; reading needs `finance.view` or
  `finance.record_payment`, through `for_user`. A refund takes one too, a reversal none. They and their withdrawals
  refuse UPDATE, DELETE and TRUNCATE (finance migration 0033). A receipt may hold the payer's personal data; the audit
  keeps ids, the type and the size only.
- **Append-only.** Expenses and their lines refuse UPDATE, DELETE and TRUNCATE (model, queryset, triggers of expenses
  migration 0004). Receipts and their withdrawals do too (migration 0008). Each row
  has a number (`EXP-0043`) from a counter locked in the recording transaction, so the series has no gap; the counter
  only moves up by one (migration 0010). Reports are per currency. Beside those
  totals the report gives one EGP total (`converted`) from the rate stored on each expense; rows without a rate to EGP
  are left out and counted. The vendors' due cards do the same with the expected amounts. Each expense and each group
  by category or vendor has its own `converted`, and `recurring` is the monthly cost in EGP; the rules are in
  `expenses/reports.py`. A report filtered by client or service counts **whole expenses**, as the list does, not the
  part allocated to it (`by_client` and `by_service` give the parts).
- **People.** An expense names who recorded and who reversed it, and a receipt who added and who withdrew it: the id and
  the panel name, never an email. The name is read at each request and stored nowhere, so it follows a rename.
- **Vendor reminders** (daily, 07:00 Cairo): one alert, `finance.vendor_due`, for each vendor and due date. It opens as
  info 3 days before the date, 30 for a yearly one, and is escalated to warning when nothing of that cycle is recorded
  more than 3 days after it. Audience `finance.expenses.view`: in-app and by email to whoever may read expenses
  (`finance.expenses.manage` included) and Owners; never to other alert readers, never Telegram, never an amount.
- **Receipts are in the database**, so the panel's encrypted backup holds them and no file or public address exists. The
  panel never opens, renders or converts one: it looks only for format marks. The uploaded file's name is not kept.
- **Body size.** The upload route alone (`POST /api/finance/expenses/<uuid>/receipts/`) takes a body of 6 MB, in both
  Caddyfiles and the host's nginx site; every other route keeps its limit (`deploy/smoke/smoke-edge-proxy.sh` checks
  both). An nginx site rendered before this needs one edit (`deploy/RUNBOOK-shared-server.md`, "Receipts above 1 MB").
  Django needs no change: its 2.5 MB limit does not count files, and a larger file waits in the container's 64 MB `/tmp`.
- **Audit**: `finance.expense_recorded`, `finance.expense_reversed`, `finance.expense_receipt_added` (with the type and
  size), `finance.expense_receipt_withdrawn`, `finance.vendor_saved`, `finance.expense_category_saved` (ids, month, field
  names; **never an amount, a name, a label or a note**). Reading and downloading are not audited.

### 6.2zi As built: partners, their shares, contributions and loans (owner, 24 Dec; design/partners.md)

New step-up purpose `finance.partners`. No role holds the permissions at install; Owners do, through the system role.
These records are **never revenue, an expense or a payment**, and no report or export reads them.

| Action | Who | Server checks |
| --- | --- | --- |
| list or read partners, shares, entries and balances (`GET /api/finance/partners/`, `.../partner-shares/`, `.../partner-entries/`, `.../partner-balances/`) | `finance.partners.view` or `finance.partners.manage`, through `for_user` | — |
| add or change a partner (`POST`, `PATCH .../partners/<id>/`) | `finance.partners.manage` + step-up `finance.partners` | checked first (403, audited); closed input; a change names its version (428, 409 `stale_version`); a name once (409 `name_taken`); 6 or more digits refused (400 `label_has_number`); not switched off while holding a share (409 `partner_has_share`) |
| record shares from a day (`POST .../partner-shares/`) | the same | names the history's version (428, 409); one line per partner, 0 to 10,000 basis points; a share above zero needs an active partner; any total is stored, and the read says whether it is usable |
| record a contribution, loan or repayment (`POST .../partner-entries/`) | the same | a day up to today (Cairo); a JSON integer above zero; a note without a long number; a repayment within the partner's loans in that currency on every day, under the partner's lock (409 `repayment_exceeds_loans`) |
| reverse one (`POST .../partner-entries/<id>/reverse/`) | the same | a reason; once (409 `already_reversed`); never a reversal (409 `cannot_reverse_reversal`); not a loan already repaid (409 `loan_already_repaid`) |

- **Append-only.** Shares and entries refuse UPDATE, DELETE and TRUNCATE (model, queryset, triggers of expenses
  migration 0006); a reversal must copy the row it cancels. Currencies are never added.
- **Audit**: `finance.partner_saved`, `finance.partner_shares_recorded`, `finance.partner_entry_recorded`,
  `finance.partner_entry_reversed` (ids, kind, month, a share's start day, field names; **never a name, a share, an
  amount or a note**). Reading is not audited.

### 6.2zb As built in GAP 11b (the first gated deploy of a fresh server; design/first-gated-deploy.md)

A release that gates modules needs a confirmed features file, and only a server that runs a release can confirm one.
So the **first** deploy of a **fresh** server may ship the client's signed file, which the ssh-worker installs right
after the deploy, in the same job. No new permission. One new step-up purpose: **`deploy.first_gated`**.

| Action | Who | Server checks |
| --- | --- | --- |
| "First deploy with features file" (`POST /api/clients/<id>/deployments/` with `first_gated_file` and `confirm`) | **an Owner only** (`owner_required` otherwise), with the client's deploy permission and a client and server reader, one server, the client's slug typed, + step-up `deploy.first_gated` (in place of `deploy.request`) | every pre-check of a first deploy, the features row replaced by: the release gates a module (`first_gated_not_needed` otherwise); the server is fresh (provisioned, no installed release, no `release` key at all in its agent's last report, no deployment of it ever ran, no delivery to it ever reached the installer; `not_fresh`) and the file is the client's shippable one (its newest, `signed` or `delivered`, not a rotation's pair, no `suspended_mode`, signed by the active key, 10 or more days left; `first_gated_file_not_shippable`). Checked again at confirm, at run and in the ssh-worker's claim, against the same file id (the deployment keeps it: write-once, a database trigger; only on a `first` deployment, a check constraint) |
| the dry-run | the ssh-worker | the server's own word: a result line with `dry_run: true`, `exit_code: 0` and `fresh: true`, strict JSON values (Platform PR 197). A missing or non-boolean `fresh` is not fresh: `dry_run_failed` / `not_fresh`. `previous` is never a signal |
| the install | the ssh-worker, right after the run ended `deployed` | one `first_deploy` delivery of the stored file, linked to the deployment; it is the one delivery the busy rule and the "no release" rule let through. No second person's action: the Owner's step-up covered both |

- **No delivery to a server with no release.** A person's delivery and the tick's are refused before SSH
  (`server_has_no_release`): the platform's installer verifies inside the running image, so it would refuse the file
  and could fail the very file the first gated deploy must ship.
- **Audit**: `deployment.first_gated_requested` (the job, server, tag, file id, version and sha256) and
  `deployment.first_gated_finished` (the same, the delivery id, its state and result, the file's state). Never a
  token, the file's bytes or its signature.
- **Alert** (critical, Telegram): `deployment.first_gated_features_failed` when the install did not confirm (refused,
  lost, a mismatch): "deployed, gated modules OFF". The deployment still verifies normally; the Owner delivers the file
  again (`features.deliver`), which works now that the server runs a release.
- A `live` client is still refused `live_gate_closed`: the fresh client deploys while `uat`.

### 6.2zc As built in GAP 8b (a client's rebuild under the same version, accepted by an Owner)

The platform's build-client may re-publish a release's `release.json` with ONE client's frontend and dashboard digests
changed (INBOX_CP "Platform → CP 00:58"; agreed "CP → Platform 01:05"). The mirror keeps the version tag immutable and
copies the new images under `<version>-r<N>` (§4.3); the client's servers keep the old digests until an Owner accepts.
No new permission. One new step-up purpose: **`releases.accept_rebuild`**. Migration `releases 0005`: `ReleaseRebuild`.

| Action | Who | Server checks |
| --- | --- | --- |
| list a release's client rebuilds (`GET /api/releases/<id>/rebuilds/`) | `releases.view` or `releases.manage` | through `for_user`; the slug, derived tag, old and new digests and state, never the pair |
| accept a pending rebuild (`POST /api/releases/<id>/rebuilds/<rebuild>/accept/`, with `version`) | **an Owner only** (`owner_required`), + step-up `releases.accept_rebuild` | under the client's, the release's and the rebuild's locks: the version (`stale_version`); not `superseded` or `already_accepted`; the release not withdrawn or alerted; no mirror run under way (`mirror_running`); the release's pair still the one it replaced (`release_changed`); its pair verifies NOW with the pinned key and is still that one-client change (`not_verified`); no active deploy job of the client for the release (`deploy_in_progress`). Every refusal is audited |

- **What a deploy sends.** One stored pair per release (`Release.release_json`), the one `remote.services` frames: the
  old pair until acceptance, the rebuild's verified pair after. The two differ only in the rebuilt client's entry, so
  every other client's deploys pull the same digests either way. The pending pair waits on the `ReleaseRebuild` row.
- **Delivery to servers already on the version** (platform PR #205, DEPLOY_SCRIPT.md "Same version, new signed
  images"): accept, then deploy vX to its servers again. The `same_version` pre-check lets it through only while the
  client has an accepted rebuild newer than the start of the server's last deploy of vX that delivered images
  (`deployed` or `updated_images`, then verified or degraded). Its dry-run must end 0 with a non-empty
  `changed_services`, else `dry_run_failed`: `rebuild_images_unchanged` (`[]`) or `deploy_script_too_old` (none). A run's
  `updated_images` verifies like any deploy and is the delivery; `unchanged` is `rebuild_not_delivered` (a warning:
  "this server's deploy.sh is too old to pick up rebuilt images; re-run the v1.3.0 setup"); exit 11 at
  `same_version_check` changed nothing; `rolled_back` (20) restored the old images and is never retried.
- **Audit**: `releases.client_rebuild_mirrored`, `releases.client_rebuild_accepted` (the slug, N, the derived tag, the
  old and new sha256 and digests), `releases.client_rebuild_superseded`. Never the pair's bytes.
- **Alert** (warning, Owners only, never Telegram): `release.client_rebuild_pending`, "Client <slug>'s images were
  rebuilt: accept, then deploy vX to its servers again", resolved by the acceptance or when superseded.
- **One more client changed on top of a pending rebuild** (one client changed against the pending rebuild's file):
  refused as `rebuild_pending_blocks`, a WARNING (`release.mirror_refused`, cause `rebuild_pending_blocks`), never the
  integrity refusal. The release stays `mirrored` with its pair, so every client's deploys of it go on; the newer file
  is not mirrored until an Owner accepts the pending rebuild (or the platform supersedes it), and the next run then
  mirrors it as usual and resolves the warning. Two clients changed with no pending rebuild stay critical (#101's
  rule). *Built pending the Supervisor's confirmation.*

### 6.2zd The sealed env backup vault (R27; decision 51; `envbackup/`)

| Action | Permission | Also |
| --- | --- | --- |
| see which clients have a copy, versions, drills (`GET /api/env-backups/`, `GET /api/clients/<id>/env-backups/`) | `env_backups.view` | never returns a file |
| upload (`POST /api/clients/<id>/env-backups/`, `{blob, server?}`) | `env_backups.upload` | step-up `env_backups.upload`; audited, a refused file too (its code only) |
| download (`POST /api/env-backups/<id>/download/`) | `env_backups.download` (**dangerous**) | step-up `env_backups.download`; audited before the file is returned; `no-store` |
| record a restore drill (`POST /api/env-backups/<id>/drills/`, `{result, performed_on?}`) | `env_backups.drill` | audited; no free text |

All scope `all`. Copies and drills are append-only (database triggers); there is no edit or delete.

**What the upload check proves** (`envbackup/age.py`): the text is one well-formed armored age v1 file of at most
256 KiB and nothing else; its header has exactly one recipient stanza, `ssh-ed25519`, with the 4-byte tag of
`ENV_BACKUP_RECIPIENT`; the payload has a length age can produce; no private-key marker and no `NAME=value` line shows
in the text or the decoded bytes. **What it cannot prove** without the private key: that the file decrypts at all (the
header MAC, the wrapped file key and the payload are unverifiable); that it was really sealed to that key (the tag is a
public hash of a public key, so anyone can write it); or what the plaintext is. It stops mistakes (a plaintext file, the
wrong key), not a malicious uploader. **Only a restore drill proves a copy is usable.** A file with a second recipient,
a passphrase or a grease stanza (`rage` adds one) is refused: seal with `age`.

**The panel's own fetch** (`deployments/env_copies.py`): once a day, and soon after a job that changes a server's env
files ended, the ssh-worker runs the forced command `server-env seal` on each server in service. The server seals to the
key that root fixed on it; the request can only make it refuse, never name another key. What comes back passes the same
checks as an upload, and becomes a new version only when it differs from the newest one. Nobody uploads it
(`uploaded_by` is null), and each new version is in the audit log (`server.env_copy_fetched`). A server that gave no
copy for three days opens the warning `env_backup.copy_missing`; the old copies stay. Nothing is asked while
`ENV_BACKUP_RECIPIENT` is not set.

A copy is due for a drill `ENV_BACKUP_DRILL_DAYS` (90) after the last passed one, or after the first upload; a failed
drill is overdue at once. A daily task opens a warning alert per client and server, closed by a passed drill. Drills are
a person's statement: the panel cannot check them.

The panel's database, and so its backups, hold these files: deploy/RUNBOOK.md, "Sealed env backups".

### 6.2ze As built: Contabo, read only (decision 49)

`monitoring/permission_catalog.py` adds `servers.provider`, scope `all`, not dangerous. Every endpoint needs it **and**
a server reader (`servers.view`, `servers.manage` or `servers.set_host_key`).

| Action | Rules |
| --- | --- |
| list the snapshot (`GET /api/provider/instances/`) | the tagged instances, each with the panel server it matches, if any |
| one server's instance (`GET /api/servers/<id>/provider/`) | with `usage` from the server's own agent report, never from Contabo |
| ask for a fresh read (`POST /api/provider/refresh/`) | 202; audited (`provider.refresh_requested`); the worker reads at its next tick, within its limits; changes nothing at Contabo, so no step-up |

Credentials: the `worker`'s environment only (production settings refuse them elsewhere); never in the database, a log,
an audit event, an answer or an error. The token lives in the worker's memory for at most 4 minutes.

### 6.2zf The platform's sales events (`edtech-sales/1`; `finance/sales.py`; intake, off by default)

| action | who | checks |
|---|---|---|
| send a batch of sales events (`POST https://<HOOKS_DOMAIN>/hooks/sales/`) | the server's agent: its report token, from its registered address | the `SALES_RECEIVER_ENABLED` switch (off: 410 `sales_disabled`); token and source; `SALES_BATCHES_PER_HOUR` per server (429); JSON, a length, ≤ 32 KB; the envelope; `signed_by` a trusted report key of this server (the monthly report's key and trust rules); Ed25519 over `edtech-sales/1\n` + payload; the strict schema (≤ 50 events, no personal data field; `kind` one of `paid`, `reversed`, `adjusted` and `order_status` one of `PENDING`, `PAID`, `CANCELLED`, else 422 `unknown_value`); the token's server and client; the server is the client's business source, or its only server while there is none (403 `not_business_source`, warning alert, nothing kept) |
| read them (`GET /api/finance/sales-events/?client=`) | `sales.view` (held by no role at install), through `for_user`; amounts also need `clients.business_metrics` | read only; no other method |

- Answer: `200 {"accepted_through": seq}`, the last contiguous sequence number held for the client, or `{"code": ...}`.
  A resend changes nothing. Other content under a held `seq` or `event_id` is kept apart and raises a critical alert;
  nothing at or after a gap is kept, with a warning alert. Both tables are append-only (database triggers).
- `seq` and `event_id` are unique per **client** (the platform's database numbers them and moves with the client), so a
  new or re-registered server record goes on from N. Only one server writes at a time (above), under the client's row
  lock, so a stale old server cannot take numbers. A restored or recreated platform database repeats numbers: those
  events are kept as conflicts for a person, never applied over what is held.
- A new `kind` or `order_status` is deployed on the panel before the platform sends it: `422 unknown_value` stops the
  sender until its agent restarts (its outbox keeps the events).
- **Audit** (never an amount): `finance.sales_key_refused`, `finance.sales_candidate_kept`. Accepted events are their
  own log.
- Inbound only: no new outbound destination (decision 18).

### 6.2zg Sales totals and reconciliation (`edtech-sales-totals/1`; `finance/sales_totals.py`, `sales_reconciliation.py`)

| action | who | checks |
|---|---|---|
| send a month's totals (`POST https://<HOOKS_DOMAIN>/hooks/sales-totals/`) | the server's agent: its report token, from its registered address | as §6.2zf (the same switch, token, source, key and writing-server rule), with 30 requests per server an hour, ≤ 16 KB, Ed25519 over `edtech-sales-totals/1\n` + payload; strict schema (totals and counts, no order reference, no personal data); the current Cairo month or up to 13 back; `generated_at` neither more than 10 minutes ahead (`future_time`) nor before its month began |
| read the comparison (`GET /api/finance/sales-reconciliation/?client=`) | `sales.view`, through `for_user`; amounts also need `clients.business_metrics` | read only; no other method |

- A report is an append-only snapshot (database triggers). The same bytes or an older `generated_at` change nothing; the
  same `generated_at` with other bytes is `409 conflict`, a critical alert and an audit event, and the first stays.
- Compared per currency: the panel's stored `paid` and `reversed` events with `seq <= through_seq` and `occurred_at` in
  the Cairo month, against the report's. While the panel holds less than `through_seq` the month is pending (alert after
  an hour, beat every 5 minutes). Alerts also when the platform's own checks of paid orders against events are above
  zero, and when its oldest undelivered event is older than 15 minutes. Approved-order totals are shown, not alerted on
  (a reversal in a later month makes them differ from the events). Nothing is corrected. No amount in an alert, an audit
  event or a log line.

`amounts_match` is returned even to a caller who may not see the amounts: it is a yes/no only.

### 6.2zh Data export (decision 56; `exports/`)

`GET /api/exports/datasets/` lists what the caller may export. `POST /api/exports/` with
`{dataset, format, language, filters}` answers with the file (`no-store`, its sha256 in `X-Content-SHA256`). A POST, so
filters stay out of URLs and access logs. No table, no migration, no file kept. `format` is `csv` or `xlsx`. With a
`language` (`en`, `ar`) the file is for a person: headings and codes in words, without the panel's own ids, and the Arabic
Excel sheet runs from right to left. Without one it keeps the API's column names and codes.

| Dataset | Needs | Rows | Filters |
| --- | --- | --- | --- |
| `finance` | `finance.export` and `finance.view` | invoices (`settlement`, `paid_amount`, `open_amount`, the amounts hidden with the total), credit notes, payments, refunds, reversals (last columns: `fx_rate`, `amount_egp`) | `client`, `period` |
| `clients` | `clients.export` and `clients.view` or `clients.manage` | one per contact, one for a client without | `client`, `status`, `stage`, `kind`, `include_archived` |
| `expenses` | `finance.export` and `finance.expenses.view` | one per expense and one per reversal: the rows of `GET /api/finance/expenses/` | that page's: `period` (with `from`, `to`), `vendor`, `category`, `client`, `service`, `recurring`, `paid_from` |
| `expense_allocations` | the same | one per allocation line of the expenses the same filters give | the same |
| `vendors` | the same | the register, switched-off vendors too (`active`) | none |
| `contracts` | `finance.export` and `finance.view` | the Contracts tab: status, plan, value | `client`, `status` |
| `invoices`, `payments` | the same | `finance` in two: invoices with credit notes; payments with refunds and reversals | `client`, `period` |
| `revenue_share` | also `sales.view` and `clients.business_metrics` | the Revenue tab of one month: a client's sales and our share | `period` (the current month) |
| `profit_and_loss` | `finance.export`, `finance.expenses.view` or `manage`, `finance.revenue` and `clients.business_metrics` | the page's months, in EGP, without a total row | that page's |
| `activity` | `activity.export` and `clients.business_metrics` | one per client and day: the counts of the client's activity page (students, enrolments, lectures, exams, Speaking) and the day's paid orders per currency; empty = not measured. Internal clients too (`client_kind`), which the company view leaves out | `client`, `period` (with `from`, `to`; the last 30 days without one) |
| `leads` | `crm.export` and `crm.view` or `crm.manage` | the leads list, `GET /api/crm/prospects/`, in its order and under the caller's own scope (`own`: only theirs) | that list's, by the same names, its `sort` too: `search`, `stage`, `include_closed`, `next`, `never_contacted`, `assignee`, `source`, `subject`, `lost_reason`, `priority`, `created_from`, `created_to`, `activity_from`, `activity_to` |
| `crm_activity` | the same as `leads` | the feed of every action on every lead, `GET /api/crm/activity/`, newest first and under the caller's own scope (`own`: the actions on their leads) | that feed's, by the same names: `seller`, `kind`, `outcome`, `stage`, `period` (with `from`, `to`) |

- **Permissions**: the export permissions (`finance.export`, `clients.export`, `activity.export`, `crm.export`, and `reports.export` for the report files, 6.2zm) are dangerous (step-up to grant, 24 h wait, Owner notices); at install
  only Owners hold them. Rows come from `for_user` with the read permission.
- **Expenses**: `finance.expenses.manage` alone exports nothing. A reversal is its own row (`kind`, `reverses_id`), its
  amount positive as stored: `kind` gives the direction, and the `net_…` column is below zero for it, for
  adding up. The exchange rate and its currency are as entered.
  **Allocations are a dataset of their own**, so an expense split over three clients has its amount once in `expenses`
  and never beside its lines. All lines of a chosen expense are there (they add up to it), also when the filter names
  one client; a company-wide expense has none (`allocation_count` 0).
- **Step-up**: purpose `exports.create`, single use: one code, one file.
- **Hidden and masked**: the amount of an invoice with a commission line, and of its credit notes, is empty
  (`amount_hidden`) without `clients.business_metrics`. Contact emails and phones are always masked. Free text
  (notes, references, reasons, a vendor's purpose), join links are no column, and business numbers are in `activity` only.
- **Leads**: the list makes the rows (`crm.lead_list`, its serializer), so a file never holds more than the list shows. The
  phone is masked for everybody, also for a `crm.manage` holder: a contact in clear comes only from `reveal/`, one at a
  time, with its budget (`crm_contact_reveal`), its audit event and its refusals. An export neither spends that budget nor
  gives a way around it. There is no column for the email, the standing notes or the reason text of a lost lead. The two texts people typed
  that the list shows are here too: the next step's title and the last action's first line. A phone or email typed into either, or into the name, the brand
  or the subject, is `•••` in the file (the list itself hides it in the last action only).
- **CRM activity**: the feed makes the rows (`crm.feed.listed`, its serializer), whole and not by page: who, when, the lead, what was
  done, its result, minutes and text, and the stage it moved the lead from and to. By default what people did; what the
  services recorded only when its `kind` is asked for, as in the feed. `revealed` says which contact was shown and never the contact.
  There is no column for a lead's phone or email. One typed into the action's text, the lead's name or its brand is `•••` for everybody
  (the feed itself hides it in the text only).
- **Finance signs**: `amount` is as stored, always positive for a credit note, a refund or a reversal (`record_type` gives
  the direction). Two signed columns are for adding up, each whole, **per currency**. `net_cash` is on payments, refunds
  and reversals only: a refund is below zero, a reversal has the other sign of the row it cancels. `net_invoiced` is on
  invoices and credit notes only: a credit note is below zero; a draft or void invoice, and a void one's credit notes,
  are zero. To match the revenue screen, filter by the issue date column (`date`), not by `period`, which is the
  invoice's own month. An amount that is hidden is empty in every column. A payment's `purpose` and `service` are the
  ones that count now (design/finance.md §1.3, §1.8).
- **The file**: UTF-8 with BOM, every cell quoted. A text cell starting with `= + - @`, tab, CR, LF or a full-width
  sign gets a leading `'`; numbers are written as numbers. In Excel files (`exports.xlsxfile`, no library) text is stored
  as text, never as a formula, and amounts and days are real numbers and days. Amounts are exact decimals beside their currency, never
  added up. None is converted, except a payment's `amount_egp`: its amount by the rate stored on it, empty without one.
- **Limits**: more than 10,000 rows answers 409 `too_many_rows`, never a shorter file. 10 attempts per user per hour.
- **Audit**: `exports.created` for every attempt, refused ones too (permission, step-up, bad request, too many rows,
  throttle): dataset, format, filters as codes and ids (of `paid_from` only that it was given; of `leads` and
  `crm_activity` only the names of the filters given, `filter_names`, because a search may be a person's name), row count, sha256. No value from a row and none of the
  caller's own text.
- **Guards**: the frontend still may not export (decision 22's scan); in the backend only `exports` writes a CSV, and
  only it and two named downloads (the sealed env copy, the brand zip) answer with a file.

### 6.2zj The clients list's summary and counts (`clientlist/`; read only)

Both need a client reader (`clients.view` or `clients.manage`) and take `kind`, `support_policy`, `updates_blocked`
(`true` or `false`), `search` and `health`. `GET /api/clients/` takes the same filters but `health`.

- `GET /api/clients/summary/`: the rows, order, paging and other filters (`status`, `stage`, `include_archived`) of
  `GET /api/clients/`, each row with four more fields.
- `GET /api/clients/counts/`: `{"all", "uat", "live", "stopped", "archived"}` under the same filters. `uat` and `live`
  are active clients, `stopped` the suspended ones, and `all` is the three together, without the archived. `status`,
  `stage` and `include_archived` answer 400 here: the counts are split by them.

| Field | Shown to | When shown (`"hidden": false`) |
| --- | --- | --- |
| `health` | a server reader (`servers.view`, `servers.manage`, `servers.set_host_key`) | `status`: `healthy`, `warn`, `down`, `unknown`, `maintenance`, or null with no server in service; the rule of `/api/clients/<id>/health/` (`monitoring.client_health`) |
| `version_running` | a server reader | `versions` on its servers in service, `running` when there is only one, `source`: `reported` by the server, or `recorded` by staff when it reported none |
| `share` | a finance reader (`finance.view`, `finance.manage`) who also holds `clients.business_metrics`, as on the contracts | the terms in force today: `model`, `rate_bp` when there is one rate, `rates_bp` with each rate of the student bands |
| `package` | `features.manage` | `package` (id and name; null for a custom set or none), `custom`, `outdated`, `matches_package` |

- Without its permission a field is `{"hidden": true}`; the rest of the list is unchanged.
- `health` takes one or more statuses with commas, and `none` for no server in service. Without a server reader the
  filter is refused (403) on both routes: filtered rows, or their count, would tell what the field hides.
- The number of queries does not grow with the rows.

### 6.2zm The Reports section (`reports/`; read only)

| Route | Needs, all at scope `all` | Without it |
| --- | --- | --- |
| `GET /api/reports/money/` | `finance.revenue`, `clients.business_metrics`, and `finance.expenses.view` or `.manage`: what the profit and loss needs | 403, nothing partial |
| `GET /api/reports/client-health/` | `clients.business_metrics` and `finance.view`: the score holds how late an invoice is | 403 |
| `GET /api/reports/khatwa-ai/` | `clients.business_metrics`, `aireviewer.view` and `aireviewer.costs`: what the Money tab of Khatwa AI needs | 403, nothing partial |
| `GET /api/reports/overview/` | `clients.business_metrics` at scope all. `money` also what the profit and loss needs, `khatwa_ai` what the Money tab of Khatwa AI needs, client health also `finance.view` at scope all, backups a server and an alert read permission | 403; for a block `{"hidden": true}`, and `attention.hidden` names what is missing |
| `GET /api/reports/sales/` | a CRM read permission; its scope decides the leads (`own`: those assigned to the reader). What a source's clients paid also needs `finance.revenue` and `clients.business_metrics` at scope all. No contact, note or activity text | 403; `collected` is `{"hidden": true}` |
| `GET /api/reports/crm-activity/` | a CRM read permission; its scope decides the leads, and only what was done on them is counted | 403 |
| `GET /api/reports/operations/` | a server read permission; rows are the servers its scope reaches. `deployments` also a deploy and a client read permission, `alerts` also an alert one | 403; for the two blocks `{"hidden": true}` |
| `GET /api/reports/library/` | signed in: only the reports whose page opens for the reader, and when each was last downloaded (never by whom) | an empty list |
| `POST /api/reports/library/`: a report as an Excel file | **`reports.export`** (dangerous) and what the report's own page needs, + step-up `exports.create` (last); 10 exports an hour. The file is made from the page's answer to the same reader; hidden blocks are named without a figure. Every attempt is audited (`reports.exported`): codes, the client's id and the sha256, never a figure or a name | 403 `permission_denied` |

The pages have no permission of their own, so they can show nobody a figure they could not already read. Answers are `no-store`.
Definitions: `docs/design/reports.md`.

### 6.2zk Settings, Catalogs: providers, regions, server plans, OS images and currencies (`catalogs/`)

What a form may offer, and which currencies new money may use. No new permission key. Only the currencies are seeded (EGP, the default, then USD, EUR, SAR, AED
and GBP); the other lists start empty.

| Action | Who | Server checks |
| --- | --- | --- |
| read the five lists (`GET /api/catalogs/`) | a server reader (`servers.view`, `servers.manage`, `servers.set_host_key`), through `for_user` | hidden entries included, each with its use count (`servers`) |
| read the currencies alone (`GET /api/catalogs/currencies/`) | any signed-in staff member: a list of codes is no secret, and finance people may hold no server permission | hidden entries included, without the use count |
| add (`POST /api/catalogs/<list>/`), edit, hide, show, make default (`PATCH .../<id>/`), order (`POST .../order/`) | `servers.manage` | checked first (403, audited); closed input; an edit names its version, an order the version of every entry of one list (428 `version_required`, 409 `stale_version`); a name once per list (409 `name_taken`); 100 entries a list (409 `list_full`) |
| read or write a plan's `monthly_price_minor` and `currency` | the above **and** `servers.costs` | without it the two fields are absent from every answer, and a request that names one is refused (403, audited); both or neither (400 `price_incomplete`) |

- **No step-up**, like the pipeline's lists (`pipeline.configure`) and a server's own cost.
- **Nothing is deleted**: there is no DELETE route, an entry is hidden (`is_active` false). A region or a plan stays
  with its provider.
- **One default** among the providers, one among the OS images, one among the currencies, and one among each provider's regions and plans; never a hidden one
  (409 `default_hidden`). A new default clears the old one.
- **EGP is never hidden or renamed** (409 `currency_of_totals`): every total is in it, and a rate has to name it.
- **Servers are not changed.** A server keeps its own text and specs. The use count compares that text with the names,
  whatever the case and spaces, archived servers left out: the provider; provider and region; provider and plan; the OS. After
  a rename, servers with the old name are no longer counted.
- **New money uses a listed currency.** A currency a person chooses must be on the list and not hidden, else 400
  `currency_not_listed` with the field's name and one sentence that says where the list is. Checked for: a contract
  version and its commission terms, a payment or refund, a month's exchange rate (both sides), an expense and its rate's
  currency (an AI wallet top-up is one), a partner entry, a vendor's default, the default commission terms, a lead's
  estimate, a server's cost and a server plan's price.
- **What keeps its currency is never blocked by the list.** An edit, a contract's next version in the same currency, a
  corrected exchange rate for the same month and pair, a reversal, a credit note, an adjustment and a payment's link to
  an invoice all keep the currency they have, even if it is hidden now. So does everything the panel computes (drafts,
  service charges at a price already approved, cost months) and everything a client's server reports: those keep their
  own checks. Reading, filtering and exporting never ask the list.
- **Who already uses a currency may go on using it.** A payment or refund, a new contract, a contract's next version
  and its commission terms, of a client that already has a contract, an invoice, a payment, an adjustment or a service
  charge in the currency; the repayment of a loan in it; and
  a new month's exchange rate for a currency that a rate, any of those rows, an expense or a server's cost already
  holds (never a partner's entry: those records are private and in no report). So can the next bill
  of a vendor whose own currency it is, or that already has a bill in it, or one billed in it and paid in another (owner,
  30 Dec); its answer lists those bills' currencies in `billed_in`. The same
  holds for a partner's entry (`currencies`) and for the cost of a server that had one in it.
- **How it is asked.** `core/currencies.py` is the one place. `catalogs` answers it, because `catalogs` imports `fleet`:
  `fleet`, `finance`, `expenses` and `crm` never import `catalogs` (import-linter). The service asks inside the write's
  transaction, after the permission check and before the step-up is spent. The list is read without a lock: a currency
  whose hiding was saved before that read is refused; a write that read first is kept, even if it is saved after the
  hiding. A plan's price holds the catalogs' own lock, so there the two never overlap.
- **A currency has no use count** (null, never 0): no honest count is possible without reading `finance`, which
  `catalogs` may not import, and money its readers may not see.
- **Which currencies the list takes.** A real ISO 4217 code (`catalogs/currencies.py`; else 400 `invalid_currency`) with two decimals.
  A code with three (KWD, BHD, JOD) or none (JPY) is refused (400 `currency_not_two_decimals`): a server's cost, its
  text on the status pages, and the orders of the client activity page and file still write two decimals for every
  currency, so an amount could be recorded or shown wrongly.
- Audit: `catalogs.entry_saved` with the list, the field names and `created`, never a name or a price.

### 6.2zl Cloudflare's connection test (decision 50; `cloudflare/connection.py`; no screen)

`GET /api/cloudflare/` and `POST /api/cloudflare/test/` are for **Owners only**; the POST confirms the role and the
session again under the account lock. No step-up: a test only reads at Cloudflare, like a domain's "check". `web` queues
a random request id; the default worker, the only process with the token, makes the calls and stores one fixed code, the
time and a keyed fingerprint (HMAC) of the token and account, which no answer shows: once either is replaced, the
worker's timed job drops the result within five minutes. Audit: `cloudflare.test_requested` (no details) and `cloudflare.tested` (`result`, the code).

### 6.3 Default roles at first install (4)

| Role | Holds |
| --- | --- |
| **Owner** (system) | everything |
| **Admin** | users, roles, sessions, settings; all `clients.*` except `clients.live_approval`, contacts, notes, todos, `support_policy.manage`, `pipeline.configure`; `servers.view`, `releases.view`, `alerts.*`, `audit.view`. **No `deploy.*`, no `servers.bootstrap/secrets/decommission`** |
| **Operator** | `clients.view`, `notes.*`; `servers.view/manage/bootstrap`; `releases.*`; `deploy.uat`, `deploy.live`, `deploy.approve`; `alerts.*` |
| **Viewer** | every `.view` except `audit.view` and `users.view` |

`servers.secrets`, `servers.decommission`, `clients.live_approval` and every `finance.*` permission are Owner-only at install (finance: design/finance.md §7.1, FQ8; Admin's "all `clients.*`" and Viewer's "every `.view`" do not include `finance.*`). **Admin holds
`clients.suspend`** (phase 3) through "all `clients.*` except `clients.live_approval`": intended (decision 32 C). It is
a dangerous permission, so a new grant of it, like `features.manage` and `features.sign`, takes effect after 24 h (decision 32 B, rule 6).
Account manager, Sales and Finance roles are in the Later list; an Admin can create them at any time.

### 6.4 Review finding: Admin + users.manage + deploy.live + deploy.approve

In the first draft, Admin held `users.manage`, `deploy.live` and `deploy.approve`, so an Admin could self-approve. The
Admin could invite a second account, give it a role with `deploy.approve` (allowed by rule 3, because the Admin holds
it), and approve their own live deploy with it. Fixed by four independent rules: Admin no longer has any `deploy.*`
permission; rule 11 excludes, for 30 days, an approver invited by, created by, or given `deploy.approve` by the requester
(through a user grant or by adding the permission to the approver's role); rule 6 delays the new grant 24 h with an Owner
notification, whichever way it is made; and a puppet is never an eligible approver in its first 30 days, so the requester
either needs a real approver or deploys as `single_holder`, which sends a Telegram alert. The opposite route, making a real
approver ineligible (removing their `deploy.approve`, deactivating them, or re-granting their role so that they become linked),
alerts all Owners at once and bars the actor from deploying alone for 30 days (rule 11, approver-removal bar).

### 6.2zg Panel self-update (decision 53; `selfupdate/`; off by default, `PANEL_SELF_UPDATE`)

| action | who | checks |
|---|---|---|
| see checks, requests and logs (`GET /api/panel-update/...`) | Owners | Owner role; no permission grants it |
| check what an update would do | Owners | switch on; a full commit hash; one open check |
| ask for an update | Owners | step-up `panel.update_request`; a passed check under 1 h old; no missing setting; one open update |
| approve | another Owner, never the requester | step-up `panel.update_approve`; names the commit; within 24 h |
| update alone | an Owner, with a written reason | as asking; critical alert, every Owner told |
| cancel | any Owner, before the worker takes it | step-up `panel.update_cancel` (also with the switch off) |

- Only the default worker reads or writes the host's folders (uid 10871, `deploy/compose.selfupdate.yml`;
  import-linter keeps web's code from `selfupdate.spool`). It re-reads the approval, the Owners and their sessions
  before writing a `run` line, at least 2 minutes after the approval.
- **Not a boundary against a compromised panel**: whoever runs code in `web` can write rows the worker then hands over.
  The host's own checks are (design/panel-self-update.md §5).
- No new outbound destination (decision 18).

### 6.2zm Learning documents (`edtech-learning/1`; `learning/`; off by default, `LEARNING_RECEIVER_ENABLED`)

| action | who | checks |
|---|---|---|
| send a day's document (`POST https://<HOOKS_DOMAIN>/hooks/learning/`) | the server's agent: its report token, from its registered address | the panel's switch and the client's; 120 requests per server an hour; ≤ 256 KB as sent, gzip or none, never unpacked beyond 700 KB; Ed25519 over `edtech-learning/1\n` + payload by the server's trusted report key; strict schema; only the client's business source |
| see the switch and which days arrived (`GET /api/clients/<id>/learning/`) | `clients.business_metrics` | read only; no figure of a document |
| turn a client on or off (`PUT` the same) | `clients.manage` and `clients.business_metrics` | the switch's version; audited |

- **Counts only**: no name, no student id, no free text. No number about fewer than 10 students, and none that lets one be
  worked out: such a document is refused whole. The server withholds first, so the small number never leaves it.
- A document is append-only (database triggers) and never purged. A correction is a higher revision of the day. The same
  revision with other content is `409 conflict` with the highest revision held, an alert and an audit event. A day's
  state is taken once (`state_twice`), and no day before 2024 is taken, since a document cannot be removed.
- More than 31 revisions of a day open an alert; from 100 on the day is refused. No figure stands in an alert, an audit
  event or a log line.

### 6.2zn Video billing: libraries, costs, selling prices and plans (`video/`; no screen; off by default, `VIDEO_BILLING_ENABLED`)

While the switch is off, every route answers `404` to whoever is signed in (and `401` to anyone else), and nothing is
read or written.

| action | who | checks |
|---|---|---|
| see the clients with a library or a plan, and one client (`GET /api/video/clients/`, `clients/<id>/`) | `video.view` | read only. A markup, a package price and the reason for no margin are null without `video.costs` or `video.manage` (`may_see_prices`), as for the AI plans (decision 57) |
| link a library (`PUT clients/<id>/library/`) | `video.manage` | step-up `video.client`; the version; not an archived client; the client has no library now (`already_linked`), and the library no client (`library_taken`) |
| unlink it (`DELETE clients/<id>/library/?version=`) | `video.manage` | step-up `video.client`; the version. The row stays, dated |
| record a plan (`POST clients/<id>/plan/`) | `video.manage` | step-up `video.client`; the version; not an archived client; exactly the fields of its mode; a first day from 2000 to a year ahead. A plan with no margin: an Owner and a reason (below) |
| type a client's GPU minutes of a month (`POST clients/<id>/months/<yyyy-mm>/extra/`) | `video.manage` | the version (of that month); not an archived client; a month that has begun. No step-up: it changes no plan, price or library |
| see the cost list (`GET rates/`) | `video.costs` | read only |
| record a cost list (`POST rates/`) | an Owner | step-up `video.rates`; the version; the same bounds of the first day |
| see the selling prices (`GET prices/`) | `video.costs` | read only. `at_or_below_cost` names the items that today's list sells at or below today's cost |
| record a selling price list (`POST prices/`) | an Owner | the same as a cost list; a cost list must count on its first day (`no_cost_list`); an item at or below our cost needs a reason (below) |

**The margin** (owner rule):

- The default plan is `price_list`: the client pays the selling price list of the day. Each item has its own price, so
  storage and delivery have margins of their own. A request without a `mode` gets it, and `default_mode` in the answer
  names it. A client nobody gave a plan has none: no charge is made up for it.
- A `price_list` plan needs a price list in force on its first day (`409 no_price_list`).
- **No margin only by an Owner's choice.** It is one of three: the plan `pass_through`, a package price at or below what
  its limits cost us (0 always is), or a selling price at or below our cost. Each needs the Owner role (`403 owner_required`, audited) and a reason
  (`400 reason_required`): `test_client`, `own_client`, `agreement` or `other`, with an optional note of up to 200
  characters. Anything with a margin refuses a reason or a note (`400 reason_not_used`).
- **The reason of a price list is for the items it names** (`no_margin_items`), exactly those at or below our cost:
  another one that low answers `400 no_margin_items_missing` with its name, one that is not `400 no_margin_items_unused`.
- A selling price is compared with the cost on every day its list counts: its first day, and the first day of each
  later cost list already recorded, up to the next price list.
- A cost list recorded afterwards may reach a selling price. It is taken, because the cost is a fact. `at_or_below_cost`
  shows it. No plan is put on that price list (`409 price_list_too_low`), judged on every
  day the plan would count, those before today and a cost already recorded for later included, unless every such item is one the Owner named when recording the list. Plans already on it stay.
- A package price is compared with the cost of both its limits used whole, on every day it counts, with the delivery cost
  of its DRM tier. A cost list must count on its first day (`409 no_cost_list`), except for a price of 0. GPU time has no
  limit in a package, so it is not compared. Whoever records the plan without seeing the costs learns from a refusal on
  which side of our cost a price is: it is judged only after a valid step-up, and each refusal is audited.
- Check constraints hold the same shapes. The one for the plan's reason was added as `NOT VALID` (migration 0006):
  Postgres checks every new row and leaves the older ones, which are append-only and cannot get a reason. So a plan
  with no margin and no reason is older than the rule. The comparison with the cost is the service's alone.


- A write without a version answers `428 version_required`; one made on an older version, `409 stale_version`.
- Each write is one audit event: ids, versions, the first day, the plan's mode, DRM tier and GPU choice, and the reason's
  code. Never a price, a markup, a limit, a rate or the note.
- No price stands in the code or in a setting. The app calls no server but for the hourly reading below.

**Reading the use** (`video/usage_client.py`, `video/usage_reader.py`, `video/usage.py`; the command `video_usage_read`,
hourly in `web`, deploy/RUNBOOK.md step 16c).

- **The credential.** `VSTREAM_ACCOUNT_KEY` is a separate key of the service with the scope `analytics:read`, so it can
  change nothing there. Only `web` has it: compose hands it to no other service, and production settings stop the
  default worker, the ssh-worker or the signer that holds it. `beat` and `migrate` cannot be told from `web` by a
  setting; a test reads the compose files. `check-env.sh` refuses the account-wide key in its place. It is never in the
  database, an error, an audit event or a log. No request of the panel's API reaches this code (import contract).
- **The client**: one fixed `https` host, certificates checked, no redirect, no retry, 8 seconds, 1 MB, `GET` only,
  strict parsing, fixed error codes. A value of a wrong type fails the whole reading. A missing one is kept as null.
- **What is kept**: a row for today at every run, and a row for another day of the trend when a value is new or changed.
  Nothing is changed or deleted. One library's failure stops no other. A second run at the same time reads nothing.
- **Whose day**: the client's that had the library on it. On the day a library moves, the new client's alone.
- **In the answer** (`use` of `GET clients/<id>/`): this month so far and up to twelve ended months, each with the mean
  storage, the delivery and the typed GPU minutes, the days read and the ended days missing. A value that is not known
  is null with a reason (`no_library`, `not_read`, `not_typed`). No cost is worked out yet.
- **Alert** `video.reading_missing`: a library linked for 26 hours or more with no storage read in the last 26 hours. One
  per client, opened and closed by the default worker's tick.
- Audit: `video.extra_usage_recorded` with the month and the version, never the minutes. A reading by the command is no
  audit event: the row itself is the record.

**A client's library at the service** (`video/library_jobs.py`, `video/library_requests.py`, `remote/video_jobs.py`,
`remote/vstream.py`; no screen; off by default). These routes answer `404` unless `VIDEO_LIBRARY_ENABLED` is on too.

| action | who | checks |
|---|---|---|
| create a library and link it (`POST clients/<id>/library/create/`) | `video.manage` | step-up `video.client`; the link's version; not an archived client; no library now; a main domain on record (`no_domain`, `domain_not_apex`); no other job (`job_active`) |
| read a library's settings (`POST clients/<id>/library/check/`) | `video.manage` | the same, with a library linked. No step-up: it changes nothing |
| apply the settings (`POST clients/<id>/library/apply/`) | `video.manage` | the same as a check, and the step-up `video.client` |
| connect the library to the client's server (`POST clients/<id>/library/connect/`) | `video.manage` | the same as an apply |
| set the library up, or give it a new key (`POST clients/<id>/library/setup/`, `rotate/`) | `video.manage`; with `library_key`: an Owner | the same as an apply; `setup` also without a library; `worker_not_ready` when nothing is there to seal a key to |
| say that the older key is deleted at the service (`POST clients/<id>/library/old-key-deleted/`) | `video.manage` | step-up `video.client`; the link's version; an older key is listed (`no_old_key`) |
| see the newest job (`GET clients/<id>/library/job/`) | `video.view` | read only: codes, ids, the settings wanted and found. Never the credential or an answer as received |

- **The credential.** `VSTREAM_ADMIN_KEY` covers the whole account and could delete every client's library. Only the
  ssh-worker has it: compose hands it to no other service, and production settings stop any other service that holds it.
  So web only writes a job, and sends its id. The credential is never in the database, a task, an audit event, an error
  or a log. The HTTP client has no delete: a test reads its source.
- **The client** (`remote/vstream.py`): one fixed `https` host, certificates checked, no redirect, no retry, 8 seconds,
  1 MB, strict parsing, fixed error codes.
- **Create.** The library's name is the client's slug. Signed links are on, Basic DRM is on, Enterprise DRM is off, and
  only the client's own sites may show videos (the domain, `www.` and `dashboard.`). The whole list is read first: a
  library of that name stops the job (`library_exists`) for a person to decide, and so does a list that cannot be read
  to its end. When it is linked to another client the code is `library_of_another`, and its number is not given.
  A lost or unreadable answer to the create is `unknown`, and is never sent again by itself.
- **The player.** The same for every client, but for its colour: download, screenshots, picture in picture, AirPlay
  and its full screen (on an iPhone: the system's own player) are off, because nobody has seen the student's watermark
  on what they give out. The client's page has a full-screen button of its own, from platform v1.4.2 on.
  The window that lists the player's features and keyboard keys is off too, as are its notes and repeat; the keys still work. The student's watermark
  is on (`watermark_enabled`) and small, so that the name, phone and date fit a phone; its settings are sent whole. The
  player's own `watermark` feature is not what draws it and is off, as in the set the platform tested on a real library.
  A library set up before any of these shows the difference at its next check, and an apply puts it right. The colour
  is the client's main brand colour (its last merged brand edit, else the wizard's finished Brand step), in the nearest shade that can be seen on
  the player's dark bar: the same rule as the platform's own players. A client with no finished brand in the panel gets
  a neutral grey. A job keeps the colour it was asked with. After a brand change a check shows the difference and an
  apply puts it right; nothing is sent by itself. A create has no field for the player, so a change follows at once. If
  that change fails, the library is linked all the same and the job ends `created_not_set_up`; an apply repairs it. The
  whole player is sent each time: a part of it could reset the rest.
- **Setup** (`video/library_setup.py`, `remote/video_setup_jobs.py`): one job does everything: the library, its
  settings, the library's values on every server of the client in service, the webhook, the test message. It looks first
  and does only what is missing, and its four steps are on the job. The webhook moves only when every server has the
  values.
  - **The library's key.** The service has no API that makes one, so `needs: library_key` asks an Owner to paste it, once.
    Web seals it to the ssh-worker (`vault.services.seal_to`: X25519, HKDF, AES-GCM; the private half comes from
    `SSH_KEK`, so web and the default worker cannot open it), bound to that one job. It is erased when the job takes it,
    when the job ends, and after ten minutes in any case. The ssh-worker refuses the account's own key, a key that does not
    reach the library, and one that opens any other library that the account lists: a server of one client never gets a
    key of more. Where the account has no other library to try it on, the key is not taken either (`key_unproven`): an
    empty library, made once at the service, is enough.
    What this does not stop: web sees the key while it seals it, and whoever can write to the database can put another
    public half in place of the worker's. The worker writes its own back every day, and a key sealed to another one is
    refused (`key_unreadable`).
  - **The webhook's secret and the signing pair** are read from the service by the ssh-worker, for the length of the job.
  - **On the server:** `video-install show` and `set` (the platform's VSTREAM_VIDEO.md), two literals with one line on
    stdin. The server answers with fingerprints, and puts its old values back by itself when it is not healthy with the
    new ones. When that fails too: the critical alert `video.site_at_risk`, closed once every server has the values.
    An answer that was lost opens it as a warning, and ends the job as not known. After either, the job touches no other
    server. After a lost answer the server's word is not enough (its file may be ahead of what runs): the values are sent
    again. Another library on the server is never replaced from here.
  - **Kept:** the key's fingerprint and last four characters, who gave it and which server has it since when
    (`VideoLibraryKey`, `VideoServerKey`). No secret is in a row, a log, a task, an audit event, an error or an answer: a
    test reads the whole database, the logs and the answers.
  - **A new key** (`rotate`) is the same job. No API deletes a key, so the older one is shown (`old_key`) once every server
    has the new one, until a person says it is deleted (`video.old_key_deleted`).
- **By hand, as before:** a person can type the key and the webhook's secret on the client's server, by a script of the
  platform; the panel shows the line to run (`server.command`), with the library's id and the client's sites in it. A
  setup then takes the server as it is.
- **Connect**, after that: an apply that also sets the webhook (`https://api.<domain>/api/vstream/webhook/` and its four
  events), then asks the service for a signed test message. `connected_at` says when that was last asked for, not that
  the message arrived. From the first connect that read the settings, even one whose change was refused, a check shows
  the webhook and an apply sends it too, so that a change cannot lose it and one that was not kept is not called right.
- **Apply.** It reads first, then sends signed links, the domains and the player, and nothing when they are right already. A
  DRM difference is shown and never fixed, because DRM costs money; if the answer shows that DRM changed all the same,
  the job fails with `drm_changed`. A setting that the answer does not hold is `not_reported`.
  What the change did is judged first: a code about the test message is the reason only when the change itself is
  right. `test_not_sent`: ask again. `test_refused`: the service refused the panel's account, so asking again cannot
  help. `test_unsure`: no readable answer came, so it may have been sent. `test_sent` is true, false, or null (not asked,
  or not known).
- **Each check runs again** when the ssh-worker takes the job: the switches, the person's permission, the client, its
  slug, its domains and its link. While a job is active, the library is not linked or unlinked by hand.
- **Audit and alert.** `video.library_job_requested`, `video.library_job_finished`, `video.old_key_deleted`, and for a created library the same
  `video.library_linked` as a link by hand. One alert, `video.library_unsure`: a job that ended `unknown`, a created
  library that could not be linked, or a DRM change nobody asked for. Something may then be at the service that no page
  of the panel shows, and the job may end an hour after its request. A library linked by hand, or a later create or
  apply that ends well, closes it. A plain failure opens none: nothing was changed.
  Another, `video.settings_not_applied`: the service's answer to an apply or a create does not confirm the protection or
  player settings, so the lectures may be less protected than they must be. A setting that the answer shows as something
  else counts, and so does an answer without `require_signed_urls` or `watermark_enabled`, the two of these settings that the
  service is known to tell. It closes when an apply, a connect or a check shows as right those two and every setting an earlier
  job of the library found wrong (an answer that leaves one of them out closes nothing), or when the library is
  unlinked. A connect's test message that was not sent does not keep it open.
- **The wizard's step.** While both switches are on, the onboarding wizard has an optional "video" step after the
  domain (`video/wizard_check.py`); otherwise it has its 12 steps only, and "video" is an unknown step. It says
  `library_linked`, `library_missing` (a warning) or, without `video.view`, `hidden`. A client may skip it: it is never
  the first open step, it is in neither `steps_done` nor `steps_total`, and its `number` is null. Every other step has
  the `number` the screens show ("Step 7 of 12").

## 7. Audit log

- **Recorded (the target, filled app by app; phase 1 below)**: every API write; every denied request on a protected endpoint; logins, logouts, TOTP and recovery
  code use; every job start and end; state transitions; webhooks (accepted or rejected); secret create, rotate and destroy
  (fingerprint only); role and permission changes (rule 7); every approval decision with the eligibility it used; every `remote.bootstrap` call; host-side commands (`actor_type=host`).
- **Fields**: `AuditEvent` in DATA_MODEL.md. `details` holds only the fields its action declares in the fixed action
  catalog (`audit/catalog.py`), as scalars or lists of scalars; permission changes are before/after `key:scope` lists,
  never whole objects. A field whose name could carry a secret or personal data (password, token, secret, code,
  cookie, session, link, email, ...) is refused when the catalog loads and again by `record()`: nothing is written.
  Never in an event: a password, TOTP seed or code, recovery code, link token, session id, cookie or personal data
  other than the actor's email label and the client address. Free text a person typed is not stored either (a
  reason becomes `reason_given: true`, a role is named by its id; the reason text goes only to the Owners' notice),
  and `request_id` is the server-generated id, never an `X-Request-ID` a client sent. An event made by nobody signed
  in (a lockout, a password reset by link) has actor `anonymous`, not the account it concerns, which is its target.
- **What is recorded (phase 1)**: sign-in (after the second factor), sign-out and every session revocation with its
  reason, lockout transitions (not each failed password: the throttle and lockout counters hold those, so an attacker
  cannot flood the table), the new-sign-in email, recovery-code sign-in, TOTP enrolment, recovery codes regenerated,
  step-up success and failure, password reset requested (recorded by the worker, so the answer does not depend on the
  account) and completed, enrolment link and invitation redeemed, invite / resend / cancel / deactivate / re-invite /
  activation, TOTP reset and wait cancelled by an Owner, dangerous permissions back, role create / edit / delete, role
  assignment, a dangerous grant and its wait (or an Owner's immediate grant), a delayed grant becoming effective, and
  the host commands `create_owner`, `recover_owner`, `make_owner`, `remove_owner` (actor `host`).
- **Refusals**: a privileged action refused with a 403 (escalation, not a subset, own account or role, Owner only,
  step-up required), a 401 (the session ended) or a 409 `stale_version` is recorded once, `outcome = refused`, with
  the refusal code, in a short transaction after the refused one rolled back. Other errors (400, 404, a name taken)
  are not.
- **Where**: `audit.services.record()` is the only writer. A success event is appended inside the transaction of the
  change it describes: a rolled-back change leaves no event, a committed one exactly one.
- **Chain**: `hash = HMAC-SHA256(key, canonical JSON of seq, time, actor, action, target, outcome, request id, address,
  details, prev_hash and key id)`, sorted keys, no spaces. The key is derived with HKDF (`audit-chain-v1`) from the
  `DATA_KEK` ring, and each row stores the `key_id` it was made with, so rows made before a key rotation still verify
  while that key stays in `DATA_KEK_RETIRED` (do not drop a retired key that audit rows use). The first event's
  `prev_hash` is 64 zeros. `record()` locks the one chain-head row (`SELECT ... FOR NO KEY UPDATE`), takes the next
  seq and the previous hash, inserts and moves the head: concurrent appends form one gapless chain. That lock is the
  last lock of any transaction (DEVELOPMENT.md, "Lock order").
- **No edit, no delete, for anyone**: there is no API, admin page or command that changes or removes an event, an
  Owner included. The model and its queryset refuse every update and delete; database triggers refuse UPDATE, DELETE
  and TRUNCATE on the event table, and let the head row only move forward to an existing event. Only DDL by the table
  owner (disabling or dropping the triggers) gets past them: that is host-level access, below.
- **Reading** (`GET /api/audit/`, `audit.view`): an answer adds two names looked up at that moment, never stored:
  `actor_name` (the staff member's name, beside the email label every reader already gets) and `target_name`. A target
  is named only to a reader who may see that object by its own rule (`audit/targets.py`): a client needs a client reader,
  a server a server reader, a staff member `users.view` or `users.manage` (or it is the reader), a role a role reader, a
  release, package or prospect its own reader (a prospect at the reader's scope), and a deployment (named by its server)
  a deploy reader who may see the client. Otherwise, and for every other type, it is null, the same as for a row that
  does not exist. `search` looks in the action's key and label, the actor's label and the target's id, never in a
  target's name, so a search cannot confirm a hidden name. `GET /api/audit/actions/` lists the fixed catalog.
- **Verification**: `manage.py verify_audit_chain [--from-seq N]` recomputes the chain with every key of the ring and
  exits non-zero at the first broken seq: a gap, a duplicate or out-of-order seq, a wrong `prev_hash`, a wrong hash, an
  unknown key id, or a head that does not name the last event.
- **Anchor**: `manage.py audit_anchor` prints one line, `seq=<n> at=<UTC time> head=<hash>`. The owner runs it
  regularly (at least weekly, and before and after any host maintenance) and stores the line **off the server**. A
  later verification compares the chain with the stored lines: the event at that seq must still carry that hash.
- **What the chain proves, and its limits**:

| Who changes the log | Detected? |
| --- | --- |
| the application (any code path, any role) | **cannot**: refused by the model and the triggers |
| anyone with database access but without `DATA_KEK` (a stolen dump edited and restored, a database-only intrusion) | **yes**: any edited, deleted, inserted, reordered or forged row breaks the chain at that seq |
| partial tampering by someone with the key who does not recompute every later row | **yes** |
| someone with root on the host **and** the environment (`DATA_KEK`), who recomputes the chain from the change onwards | **not by the chain alone**: only against an anchor line stored off the server before the change (the rewritten head no longer matches it), and later against the off-host bucket |
| events written after the host is compromised | **no**: the attacker can write valid-looking new events |

- **Off host (deferred, DECISIONS.md decision 16)**: before the first real use, `audit.ship` will write the new events
  every 5 min as one JSONL object (`first_seq`, `last_seq`, `last_hash`) to object storage with **Object Lock in
  compliance mode**, using a credential that can only put objects, and the nightly job will compare the database chain
  with the shipped objects. Which providers offer this is **unverified** (OPEN_QUESTIONS.md Q6). Until then the anchor
  line is the only off-host evidence. Since phase 3 PR 3a the anchor line is also sent to the alert Telegram chat
  once a day (beat, `notifications.tasks.send_audit_anchor`): a copy off the server every day, without a person.
- **Retention**: 3 years, a placeholder to confirm (OPEN_QUESTIONS.md Q9).

### Server access: the people who may log in to client servers (2026-12-28)

| Permission | Allows | Dangerous |
| --- | --- | --- |
| `servers.access.manage` | read and change the list of people's public SSH keys that "Prepare server" installs for the `deploy` login of new servers | yes |

| Action | Who | Server checks |
| --- | --- | --- |
| read the list (`GET /api/server-access/`) | `servers.access.manage` | the servers each key was sent to; a removed key stays visible while a server still has it |
| add a key (`POST /api/server-access/`) | `servers.access.manage` + step-up `servers.access` | one public key line of a type the platform accepts; a private key, a panel key and the recovery key are refused and never stored |
| remove a key (`POST /api/server-access/<id>/remove/`) | `servers.access.manage` + step-up `servers.access` | the row is kept; servers that have the key keep it until a person removes it there |

Every change is audited (the fingerprint, no name) and told to every Owner. Design: `docs/design/prepare-server.md` §9.
