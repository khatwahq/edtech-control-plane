# The features signer: design note (status: proposal, for the owner's review)

This note designs the panel's server-side signer from the owner's principle and requirements of 2026-12-08. It adds
no code and no key material. The owner reviews it himself, and his answers to §9 become a DECISIONS.md entry that
amends decisions 26 and 27 where this note changes them. The screens come later, with screenshots.

## 1. The principle (owner, 2026-12-08)

> Signing must not depend on Moataz's Mac. He must work from any device and delegate.

- **The panel signs, and nothing else does.** Every file is signed by the panel's `signer`, from the first panel-signed
  file on.
- **The private key never leaves the panel.** It is born inside the `signer` container, is stored only encrypted,
  and never exists on anyone's computer.
- **A person signs through the panel.** They use a panel action, from any device, with a permission they can be granted
  (`features.sign`, §4) and a fresh second factor, so the owner can delegate signing.
- **The interim signer is withdrawn.** phase-3.md §3.1 put one on the owner's computer until PR 3h; it is not built.
  The key already on the owner's computer (the "Mac key") is retired through §6. It is never imported.

## 2. What stays as already designed

- The platform's file format `edtech-features/1`, the 65 536-byte limit, and `issued_at` set to the real signing time
  (phase-3.md §3.1).
- Ed25519.
- The version rule `max(last + 1, now)` under a client row lock (§3.5).
- Every re-check of §3.5: the `suspended_mode` rule, the pending rule, renewals that re-sign only the verified installed
  set, and holds after a restore.
- Delivery and the floor on the server (§3.6, PR 3h, the CLIENT LOCK epic's P1).

## 3. Where the key lives (K1, decision 26, unchanged in substance)

| Part | Design |
| --- | --- |
| Service | a `signer` container: a Celery worker on its own queue `sign`, concurrency 1 |
| What it holds | `SIGN_KEK` (from the panel's env file on the server, `deploy/.env`) and the database. Nothing else: no `DATA_KEK`, Django secret key, SMTP, Telegram or GitHub credential, and no `SSH_KEK`. Production settings refuse any of them next to `SIGN_KEK`, and every other service's settings refuse `SIGN_KEK`, as for the ssh-worker (3e) |
| The key at rest | a `SigningKey` row holds the private key encrypted with AES-256-GCM under `SIGN_KEK` (a 12-byte nonce; the row id and the purpose as associated data). The row also has the public key, its fingerprint, `state` (`active`, `next`, `retired`, `revoked`), created_at and retired_at |
| Never | `SIGN_KEK` is never in the database, logs, git or a backup. The private key is never shown, logged, exported or backed up in plaintext. Neither is ever a Celery argument or result |
| Custody | the owner keeps `SIGN_KEK` offline in two places like the other KEKs (RUNBOOK §10). It is not the key: it only decrypts the key inside the signer, on the panel's server |
| Generation | an Owner host command inside the container, `docker compose run --rm signer python manage.py features_key generate`. It prints the public key and its fingerprint only |
| Code boundary | an import-linter contract: only `features.signer` imports the Ed25519 signing API. A static guard: `SIGN_KEK` is read in exactly one module |

## 4. Who signs, and how (amends decision 27)

- **The new permission `features.sign`.** It is dangerous (a 24 h wait on the grant, scope `all`), separate from
  `features.manage`, which edits packages and choices (#48).
  - Choosing a package is a record. **Signing** turns a client's chosen set into a signed file.
  - The owner can therefore let one person prepare packages and another sign them.
  - Owners hold it through the system role.
- **Signing is a panel action.** "Sign the chosen set for this client" asks for a fresh step-up (TOTP, purpose
  `features.sign`) and a written reason.
  - `web` writes a `SigningRequest` (client, the set, reason, requester, step-up id) and queues `features.sign(id)`.
    The Celery argument is the id only.
  - The signer re-reads the request, then re-checks the requester, their grant, the step-up and every §3.5 rule.
  - It writes a `FeatureFile` (state `signed`) and the audit event in one transaction.
- **Renewals** re-sign the verified installed set with no person, as in §3.5.
- **Suspension** keeps its own permission, `clients.suspend` (§4, the CLIENT LOCK epic's MAIN step). Its file still
  goes through this signer.
- **Audit:**
  - `features.sign_requested`, `features.file_signed`, `features.sign_refused` (with the reason code), the hold events
    of §5, and the key events of §6.
  - Details are flat: ids, versions, key lists, fingerprints.
  - Never a signature, a private key or a whole file.

## 5. Holds and notifications for risky changes

A **risky** file waits in a hold before the signer signs it:

- it adds or drops `suspended_mode`, which means a suspend or an un-suspend;
- it removes a module the client's installed file has: a key in the verified installed set that is missing from the
  new set;
- it is a key rotation file (§6).

Anything else signs at once: a renewal, a file that only adds modules, or a client's first file.

- **During the hold:**
  - **Length:** 1 hour by default (`FEATURES_HOLD_MINUTES`), the same as the host-key hold of 3e.
  - **Notice:** every Owner gets an in-app notice and an email, and a critical Telegram alert is sent. It names the
    client, the change (which modules, suspend or un-suspend), the requester and the reason.
  - **Cancel:** any Owner can cancel the request, with a step-up; it is audited. The requester cannot shorten the
    hold.
  - **Second Owner:** an Owner may release the hold early with a step-up, but only a different Owner from the
    requester. With one Owner, the hold runs its full time.
- **After the hold:** the signer signs, unless the request was cancelled or a re-check now fails, for example the
  client changed meanwhile.
- **What the hold does:** it turns "a stolen session signs anything" into "a stolen session asks, and every Owner hears
  about it for an hour". A file that only adds modules is not held: it cannot switch a platform off, and its risk is
  accepted (§7).

## 6. Rotation, revocation and migration from the Mac key

### 6.1 How a server learns a new key (a platform change, proposed)

Today a server trusts exactly one key, its `FEATURES_PUBLIC_KEY`, and changing it is a root deploy.

- **The proposal (P-ROT, for the platform):** a **signed rotation file**, `edtech-features-rotation/1`. Its payload is
  `{client, old_fingerprint, new_public_key, new_fingerprint, issued_at, not_before}`, signed by the **currently
  trusted** key.
- **What the installer does:**
  - It verifies the signature against the key it trusts now, the client, and that `old_fingerprint` matches.
  - Then it records the new key as trusted, atomically (`/var/lib/edtech/features/trusted_key`, root:root 0600; the
    env value stays as the fallback for a fresh install), and from then on accepts files signed by the new key only.
- **How it arrives:** like a features file, through `features install` over the SSH channel (3h).
- **Why a stolen key alone cannot rotate:** the rotation file also needs the SSH channel and that server's pinned
  `edtech-ops` key. A person holding only a copy of the key cannot rotate anything.

### 6.2 Planned rotation (the panel's key)

1. `features_key generate --next` creates the next key (state `next`).
2. The panel signs a rotation file per client with the active key. It is held and notified as risky (§5).
3. Each file is delivered and confirmed through the health answer (§3.6 (2): the trusted fingerprint).
4. When every server confirms, the new key becomes `active`.
5. The old key is `retired`, kept encrypted for audit only, and never used to sign again.

### 6.3 Revocation (a suspected leak)

A leaked key can sign a rotation to the attacker's own key. So **a revocation never relies on a file signed by the
leaked key**. Instead:

- an Owner, as root on each server (BREAK_GLASS.md, a new section), writes the new public key into `trusted_key` and
  `FEATURES_PUBLIC_KEY`;
- the panel marks the old key `revoked`;
- every client is re-signed with the new key.

This is the slow path on purpose. §7 says what holds until it is done.

### 6.4 Migration from the Mac key

The existing client servers trust the Mac key today, and keep trusting it until they are rotated (owner, 2026-12-08).

1. The panel generates its key on its own server (S3).
2. **The Mac signs one rotation file per server**, from the old key to the panel's public key. This is the Mac key's
   last act. The owner runs the platform's signing script once, with the panel's public key as input, from his Mac.
   The file is installed over the SSH channel (3h) or by the manual root install. It is a one-off, and it is what lets
   the owner stop needing the Mac afterwards.
3. The panel confirms each server now trusts its key (the health answer), then re-signs that client's file with it.
4. **The owner destroys the Mac key**, records it in the audit trail with a host command
   (`features_key mac-retired <fingerprint>`), and says so in DECISIONS.md.

**If P-ROT is not built first,** step 2 becomes a root update of `FEATURES_PUBLIC_KEY` on each server: the
revocation path of §6.3, without any leak. Either way, the Mac key is never imported into the panel.

## 7. Threat model: what a panel compromise can do

| Who or what is compromised | What they can do | What limits it |
| --- | --- | --- |
| A staff session (stolen cookie) without the second factor | nothing that signs: every signing needs a fresh TOTP step-up | step-up (SECURITY §5) |
| A person with `features.sign`, or a stolen session with its TOTP | ask for any set for any client | additions sign at once (accepted). Removals, suspensions and rotations wait 1 h with every Owner notified on three channels, and any Owner can cancel. The 24 h wait on granting `features.sign`. Audit of every request |
| Code running in `web` (T5) | write the rows the signer re-checks, so it can request **any** file, and fake a requester | the hold still applies to risky files, and the notifications go out from `worker`, not from `web`. The installer refuses anything not signed by the trusted key. **Accepted:** additions; and an attacker who also controls `worker` can suppress the notices (decision 26's accepted risk, narrowed by §5) |
| The `signer` container, or the whole host (T6) | read `SIGN_KEK`, decrypt the key, sign anything, skip the hold | delivery still needs the SSH channel to each server. Recovery is revocation (§6.3) by root on each server. This is the largest risk; the key is on the same host as the panel by design (K1) |
| A database dump or a backup | nothing: the key is encrypted, and `SIGN_KEK` is never in the database or the backup | AES-GCM with associated data |
| `SIGN_KEK` alone (an offline copy) | nothing without the database | two separate secrets |
| The Mac key, until §6.4 is done | sign files the existing servers accept | delivery needs the SSH channel or root. Migration finishes it, and then the key is destroyed |

## 8. What must be verified (in PR 3d-2)

| # | Check |
| --- | --- |
| S-V1 | a shared test vector, committed to both repositories with a test-only key: the platform's verifier accepts the panel's file and refuses it with one byte changed |
| S-V2 | `SIGN_KEK` exists in the signer only: settings refusals plus a test on the rendered compose environment |
| S-V3 | `features_key generate` prints no private material: test with captured stdout and logs |
| S-V4 | every §3.5 refusal and every §5 hold case has a test: removal held, addition not held, suspension held, cancel, an early release by another Owner, an early release refused for the requester, and a re-check that fails after the hold |
| S-V5 | the restore drill (#44) restores a panel that can sign again with the offline `SIGN_KEK` alone |
| S-V6 | two requests for one client at once give two increasing versions, never the same version twice |
| S-V7 | a rotation file (once P-ROT exists): accepted when signed by the trusted key; refused when signed by another key or naming another client; a later file signed by the old key is refused |

## 9. Decisions for the owner (recommendation in brackets)

- **S1. `features.sign` as a permission separate from `features.manage`.** [Yes, as §4.] This amends decision 27.
- **S2. What is risky (§5), and the hold length.** [Removals, suspend or un-suspend, and rotations; 1 hour; an early
  release only by a different Owner.]
- **S3. When the panel's key is generated.** [On the panel's own server, by the owner, right after it is live. Copy
  `SIGN_KEK` offline (RUNBOOK §10) before the first signing.]
- **S4. P-ROT, the signed rotation file.** [Ask the platform for it before 3h, so the Mac-key migration (§6.4) and
  later rotations need no root work.] Without it, every rotation is a root update on each server.
- **S5. A gap path before 3h.** [None needed if 3h ships before the release that gates all modules. If not: an Owner
  host command prints a panel-signed file for the manual root install. It is never an API, a button or a download
  (decision 22).]

## 10. Order of work

1. **This note:** the owner's review.
2. **PR 3d-2, the signer.** It needs no server and no real key (the tests use a test-only key). It adds `SigningKey`,
   `SigningRequest`, `FeatureFile`, `features.sign`, the holds and notices, the host commands and the vector. The
   screens come with screenshots.
3. **The platform:** P-ROT, the verifying installer with its floor, and the trusted fingerprint in the health answer.
4. **3h** (the CLIENT LOCK epic's P1): delivery, confirmation, renewal, the Mac-key migration (§6.4). Then the
   platform's suspended mode (P2), then 3i (MAIN).

Nothing in this note touches a client server.
