# Open questions

Owner decisions are in [DECISIONS.md](DECISIONS.md). Questions settled by them are listed first. The rest are ranked by
importance, with options, trade-offs and a recommendation (**Rec.**). Third-party facts come from their official docs,
read 2026-12-02; anything else is marked **unverified**.

**Phase 0 accepted (2026-12-02, owner-confirmed):** merging PR #1 is the owner's acceptance of Phase 0. Q1–Q4 are deferred
to the phases the docs name (Q1 registry: phase 2). Q5 items (c) and (d) are done by platform PRs #37 and #38; still open
from Q5 are the setup-script comment and Q10 (ufw source restriction).

## Settled since the first review

| Former question | Settled by |
| --- | --- |
| Approval rule for live deploys | decision 15; rules in SECURITY_AND_PERMISSIONS.md §6.1 rule 11 |
| UAT and Live on one server | decision 3: one stack that flips. P7 withdrawn. No staging gate for customer deploys (decision 39) |
| First-install role set | 4 roles (SECURITY_AND_PERMISSIONS.md §6.3); 3 more in the Later list |
| Q1 Registry | decision 34 ([design/registry.md](design/registry.md), D1–D6 as recommended) |
| deploy.sh and a dropped SSH session | platform PR #37 (head `44c8518`), **merged** into main as `12bec79` (P1); re-test against it in phase 2.5 |
| FQ13 Payment duplicate checks ([design/finance.md](design/finance.md) §9.3) | **closed**: decision 45 and the Supervisor's answers of 2026-12-09 (a warning by kind plus a normalised reference, at any time; without a reference the amount rule for payments and the kind for refunds, within 7 days; reversed rows never count) |

## Q1. Registry: Zot with per-deploy pull passwords (**settled by decision 34**, 2026-12-08; design/registry.md)

**Settled:** Zot on the panel's VPS, per-deploy pull passwords (a static per-client password only if check V1 fails), option B for image integrity. The text below is the original question, kept for its reasoning.

Requirement: each client account may **pull only** `edtech/edtech-backend`, `edtech/edtech-frontend-<slug>` and
`edtech/edtech-dashboard-<slug>`; pushing is done by a separate mirror account kept only in the worker, without tag overwrite;
no signing key in `web`. The mirror job re-fetches `release.json` from GitHub itself and accepts only refs in the platform's own
GHCR namespace and expected repositories (SECURITY_AND_PERMISSIONS.md §4.3).

| | Zot (v2.1.23, 2026-11-02*) | CNCF Distribution (v3.1.2, 2026-09-24) |
| --- | --- | --- |
| Per-account, per-repo, pull-only | **built in**: `accessControl.repositories` (globs, most specific wins), per-user `policies`, actions `read/create/update/delete`, `defaultPolicy`, `anonymousPolicy` ([authn-authz](https://zotregistry.dev/v2.1.23/articles/authn-authz/)) | only with `token` auth, decided by an **external token server we would write and sign for** ([jwt spec](https://distribution.github.io/distribution/spec/auth/jwt/)); htpasswd has no per-repository authorization in the docs |
| Credential changes | htpasswd watched and reloaded; `accessControl` reload not in the docs (**unverified**) | htpasswd loaded once at startup |
| Mirroring | built-in sync that preserves digests (not used: we copy by digest with `skopeo` so the mirror job controls and checks it) | proxy mode: one upstream, no push, documented for Docker Hub |

\* year from the docs footer, **unverified**.

**Rec.: Zot**, htpasswd + `accessControl`, no token server and no signing key anywhere. Per-client password set at the start of
each deploy and revoked at its end (SECURITY_AND_PERMISSIONS.md §4.3). If the htpasswd reload is not reliable within seconds,
use static passwords rotated every 90 days instead. To verify in phase 2: reload timing, whether `accessControl` changes need a
restart, and that `docker login` + pulls work through deploy.sh. No-registry option (P8, a `docker save` stream over SSH) only if
Zot fails these checks. Until phase 2 ships: the manual image copy (BREAK_GLASS.md §2).

**Image integrity (phase 2 decides, gate before the first live client).** A registry alone does not stop a compromised worker
(T6): deploy.sh checks labels only, so an image pushed with the mirror account runs anywhere. Options (SECURITY_AND_PERMISSIONS.md
§4.4): **A** image signatures verified by deploy.sh (P6); **B** a signed `release.json` verified by deploy.sh, which pulls by its
digests (P10); C immutable tags + digests from the control plane (does not stop T6; kept as defense in depth). **Rec.: B**, with
P5 and a version + slug check against replay; B does not cover a compromised GitHub or Actions (T9). Key storage, signing
triggers, namespace and key rotation are gate items (PHASES.md).
Not required for the internal staging server or the first client's UAT path.

## Q2. Disaster recovery of the control plane

| Option | RPO / RTO | Trade-offs |
| --- | --- | --- |
| A. encrypted backups every 6 h off-site + restore to a new VPS | 6 h / ~4 h | a new VPS gets a new egress IP, which breaks every server's `from=` pin until §5 of BREAK_GLASS is redone per server |
| B. warm standby | minutes / < 1 h | double cost; a second host holding keys |
| C. A + a provider reserved IP that moves to the new VPS | 6 h / ~4 h | needs a provider that offers it (**unverified** per provider) |

**Rec.: C**, with the offline fleet inventory and BREAK_GLASS.md as the fallback during the outage.

## Q3. Backup freshness signal

(A) signed heartbeat from `backup.sh`/`offsite-restic.sh` (P2); (B) a read-only `backup-status` SSH command (polling over SSH is
forbidden by the contract); (C) listing the restic bucket (off-site only); (D) manual. **Rec.: A**, with D until P2 ships.

## Q4. GitHub credentials for the GHCR mirror

Whether a GitHub App installation token or a fine-grained PAT can read private GHCR packages is **unverified**. **Rec.:** test the
App in phase 2; fall back to a classic PAT with only `read:packages`, in the worker's env only, rotated every 90 days.
**The mirror PR is credential-agnostic:** the worker reads `GHCR_USERNAME` and `GHCR_TOKEN` (both empty: anonymous reads, public
packages only) and passes them to skopeo in an auth file; any of the three kinds works if GitHub accepts it. Which one does is
still to check, on the staging server, with the first mirror (deploy/RUNBOOK.md, "The GHCR mirror").

## Q5. Contract text to update (platform side)

(a) SERVER_CONTRACT §2.1 / C10 plans the root password typed into the control plane's UI; this design never takes a password
(WORKFLOWS.md §4). (b) §2 says edtech-ops is set up "never by hand", but rotation, onboarding and file updates run the setup script
manually (BREAK_GLASS.md §5). (c) SERVER_CONTRACT §3 (fail2ban) still says the control plane's IP SHOULD be in `ignoreip`; this
design keeps it **out** (SECURITY_AND_PERMISSIONS.md §4.2), so a compromised control plane is banned like anyone else. (d) The row
added by PR #37 to SERVER_CONTRACT (interrupted deploy) says the control plane should "read `deploy-log.jsonl` / `current_version`
after a lost session"; the control plane can only run `deploy vX.Y.Z [--dry-run]`, so it must read "control plane: re-run
`deploy <target>` and read its result (exit 3 while the first run is still finishing)" (WORKFLOWS.md §2.4). **Rec.:** change all
four texts in one platform docs PR. Platform PR #38, **merged** (main `0c20455`), did (b), (c) and (d) and added the reconcile
dry-run rule (WORKFLOWS.md §2.4). Still open on the platform side: (a), whose text is still in SERVER_CONTRACT §2.1 at
`0c20455`; the code comment on line 4 of `scripts/server/edtech-ops-setup.sh` ("Run as root by the control plane's bootstrap
(never by hand …)"), which should match (b); and the possible ufw source restriction (Q10). Nothing is changed by this
repository.

## Q6. Off-host audit storage

The design needs object storage with Object Lock in compliance mode and a put-only credential. **Rec.:** choose a provider that
documents both (S3-compatible Object Lock support varies: **unverified**), in a different account from the backups. Fallback:
a separate small log host that accepts appends only.

## Q7. Bringing the first client under the control plane

The first client's server has no edtech-ops, HEALTH_TOKEN last recorded unset, `/root/backups`, no swap, no off-site backup
(platform:SERVER_CONTRACT.md §11). **Rec.:** phase 3, BREAK_GLASS.md §5 + the report token (decision 33; it replaces HEALTH_TOKEN and the heartbeat key) + restic, set to `ready`
directly (it already runs v1.0.0). The 2 weeks of dry-runs before the first panel deploy are dropped (decision 39). That client is a **UAT** client
(`Client.stage = uat`): demo data, no real students. The first-live-client gate (SECURITY_AND_PERMISSIONS.md §4.4) applies when
any client's stage becomes `live`, the first client included.

## Q8. Hosting, email, Telegram

No signups made. **Rec.:** a provider with a reserved IP (Q2), off-site backups and the audit bucket elsewhere. The owner decides.

## Q9. Audit and personal-data retention

3 years is a placeholder; Egyptian requirements are **unverified**. **Rec.:** ask a lawyer before phase 4.

## Q10. Restricting SSH by source address with ufw (new decision)

Today the only IP pin is `from="<cp-ip>"` on the control plane's own key (`edtech-ops-setup.sh --from`). There is **no** ufw rule
limiting SSH to the control plane: port 22 is open to the world under `ufw limit` + fail2ban (platform:SERVER_CONTRACT.md §3).
A ufw source restriction would also lock out humans, who log in as `deploy` from changing addresses, and break-glass
(BREAK_GLASS.md) needs that login. Options: (A) keep as is; (B) restrict 22 to the control plane + a fixed admin IP or VPN
(decision 10 says no VPN for now); (C) a second sshd port for `deploy` with its own rule. **Rec.: A** until a VPN or fixed admin
address exists. The owner decides.

## Q11. Third-party lockout (decided in phase 1 PR 3b)

Lock and throttle by (account, address): the exact IPv4 address or the IPv6 /64, for at most 15 minutes. No request
sleeps and there is no cross-network delay. Links have their own 5-failure budget. Someone on the user's exact public
address can still lock that address; other addresses and host recovery still work, and the VPN is the real fix. See
SECURITY_AND_PERMISSIONS.md §5.1.

## Q12. Platform: the support group link with the lock epic (3h)

The panel stores each client's support WhatsApp group link (`Client.support_whatsapp_url`, SECURITY_AND_PERMISSIONS.md
§6.2k) and delivers it with the lock epic (PHASES.md, 3h). The platform needs, in its own PRs: (a) **the field in the
delivered payload** (proposed: `support_whatsapp_url`, a string or null, in what the panel delivers with the lock
epic), kept out of its logs because the link lets anyone join the group; and (b) **the alert UI**: the staff
dashboard's alert shows "contact Khatwa Support" with that link, and shows nothing when it is null. Which file carries
it (the signed features file or its own) is decided with 3h. Nothing is sent before then.

**Answered (platform, 2026-12-09):** the signed features file carries it, as the optional top-level payload field
`support_whatsapp_url`, OMITTED when there is no link (not null), read by the platform only after the signature with
the same rule as `fleet.validators.SUPPORT_WHATSAPP`. The panel's signer emits it (design/phase-3.md §3.1).
