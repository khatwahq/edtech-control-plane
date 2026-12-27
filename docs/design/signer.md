# The features signer: design note (status: approved, decision 36, 2026-12-08)

This note designs the panel's server-side signer from the owner's principle and requirements of 2026-12-08. It adds
no code and no key material. The Supervisor approved it under the owner's delegation, with §9's S1–S5 as recommended
(DECISIONS.md decision 36). Where it changes phase-3.md §3.2, §3.3 and §3.5 and decisions 26, 27 and 32, this note and
decision 36 win; phase-3.md points here. The screens come later, with screenshots.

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
| The key at rest | a `SigningKey` row holds the private key encrypted with AES-256-GCM under `SIGN_KEK` (a 12-byte nonce; the row id and the purpose as associated data). The row also has the public key, its fingerprint, `state` (`active`, `next`, `retired`, `revoked`, or `external`: a verify-only public key with no private part, such as the owner's old key, §5), created_at and retired_at |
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
  `features.sign`, used once and valid 5 min, SECURITY §5) and a written reason. The step-up is checked **when the
  request is made**. The signer later checks that it was fresh at that moment, not at signing time, which may be after
  a 1 h hold.
  - `web` writes a `SigningRequest` (client, the set, reason, requester, step-up id) and queues `features.sign(id)`.
    The Celery argument is the id only.
  - The signer re-reads the request, then re-checks the requester, their grant, the step-up and every §3.5 rule.
  - It writes a `FeatureFile` (state `signed`) and a `SignEvent` row in one transaction.
  - **The signer has no `DATA_KEK`, so it cannot extend the audit chain itself.** As with the ssh-worker's
    `SshEvent` (3e), the default `worker` chains each `SignEvent` into the audit log and sends the notices of §5.
- **Renewals** re-sign the verified installed set with no person, as in §3.5.
- **Suspension** keeps its own permission, `clients.suspend` (§4, the CLIENT LOCK epic's MAIN step). Its file still
  goes through this signer.
- **Audit** (chained by `worker` from `SignEvent` rows):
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

**Owner decision, 17 Dec (APPROVALS "Owner decision 17 Dec 10:53", 10:59):** of the risky files, only these are held:
a **suspend** (15 minutes, and a second Owner may end the hold early: below), a removal and a key rotation (1 hour, no
early end). An **un-suspend is not held**: resuming a client is immediate. It still goes through the signer and every
re-check of §3.5 (the requester, their step-up, `clients.suspend`, the set), so a stolen session that un-suspends a
client is still refused for anything those checks refuse; it only no longer waits. (An un-suspend never removes a
module: its set is the client's latest intent. If one ever did, it would keep the hold of a removal.)

**"Removes" and "first" are measured against what the server really has.** The base is the verified installed payload
when the server reports one (§3.6 (2)); otherwise it is the panel's newest confirmed `FeatureFile`. A file is a "first
file" only when the server reports no installed file **and** the panel has none. A server that still runs a file signed
by the owner's old key (§6.4) is compared against that payload, verified with the old **public** key, which the panel
stores as a verify-only `SigningKey` (state `external`, no private part). So a removal or suspension on a migrated
server is never mistaken for a first file.

- **During the hold:**
  - **Length:** a suspend 15 minutes (`FEATURES_SUSPEND_HOLD_MINUTES`; production accepts 15 to 1440); a removal or a
    rotation 1 hour by default (`FEATURES_HOLD_MINUTES`), the same as the host-key hold of 3e. `features.models
    .hold_minutes(kind)` is the one rule; the signer times holds with it and web shows their end with it.
  - **Notice:** every Owner gets an in-app notice and an email, and a critical Telegram alert is sent. It names the
    client, the change (which modules, suspend or un-suspend), the requester and the reason.
  - **Cancel:** any Owner can cancel the request, with a step-up (purpose `features.hold_cancel`, used once, valid
    5 min); it is audited.
  - **Early release: a suspend only, by a second Owner (owner, 17 Dec).** During a suspend's hold, an Owner who is
    **not** the requester may approve it now (`POST /api/clients/<id>/suspend/approve/`, step-up purpose
    `features.suspend_approve`, its own). Web checks it (Owner, `clients.suspend`, a client reader, never the requester:
    403 `self_approval`; this very request, a suspend in its hold: 409 `not_approvable`; once per hold: 409
    `already_approved`), records the approver, the time, their step-up's time and a copy of the hold's seal on the
    request, audits `features.suspend_approved` (approver, requester, request, the hold's start, `reason_given`), tells
    every Owner and queues the signer. **The signer is the authority**: under the client's and the request's locks it
    re-checks that the request is a suspend in a hold it sealed for exactly this content and that the approval names
    that seal (so an approval never moves to another request or to a hold started again: a new hold also clears it);
    that the approver is active, enrolled, an Owner and holds `clients.suspend`, and is not the requester (ids); that
    the approval was made during this hold within `STEP_UP_SECONDS` of the step-up; and that the append-only audit log
    holds both the approver's `auth.step_up` for `features.suspend_approve` between those two times and the
    `features.suspend_approved` event for this request and this hold's start. Only then does it sign before the end; its
    `features.file_signed` names the approver, and the worker tells every Owner from the signer's own outbox. An
    approval that fails any check is dropped, recorded (`features.hold_approval_refused`, critical alert), and the hold
    runs to its end: a bad approval never shortens a hold, refuses or cancels the suspend. Every other kind (a removal,
    a rotation, a Mac rotation) has **no** early release: its hold always runs its full time.
  - **Approve and cancel.** Both take the client's row lock first, as the signer does, so they never cross: an Owner
    may cancel a suspend that another Owner approved until the signer has signed it (the cancel wins, nothing is
    signed); once it is signed, the cancel is refused (409 `not_cancellable`); an approval after a cancel is refused
    (409 `not_approvable`). A cancelled suspend or un-suspend is told to every Owner on the request notice's channels
    (in-app, email, Telegram), naming the client, who cancelled and when (owner, 17 Dec 12:29); a cancelled removal
    or rotation is audited and shown on the Features file tab, as before.
  - **What the early release costs (T5).** The signer has no `DATA_KEK`, so it cannot check a TOTP itself: code
    running in `web` could still forge an approval, as it could forge the requester. What it must forge is now an
    approval naming a real, active, enrolled second Owner, plus two events in the append-only audit log (that Owner's
    step-up and the approval) that it can never take back, and every Owner is told by the worker when the file is
    signed early. The owner accepted this to make a suspension quicker when two Owners agree (17 Dec).
  - **The signer starts the hold itself.** It records `hold_started_at` when it first reads the request, from its own
    clock, and refuses to sign before `hold_started_at` plus its kind's length (a suspend: unless a second Owner's
    approval verifies, above). A `hold_until` written by `web` is never trusted.
- **After the hold:** the signer signs, unless the request was cancelled or a re-check now fails, for example the
  client changed meanwhile.
- **A decided request stays decided.** `web` can write the request row back to `held` with its old seal (T5), so the
  signer does not trust the row's state: before it acts, it looks for a recorded decision that `web` cannot take
  back. A cancel is the `features.sign_cancelled` audit event that `web` writes in the cancel's own transaction (the
  audit log is append-only for the application's database role); its own decisions are its outbox rows and the
  signed file. A request found decided is set back to that state, refused (`already_decided`) with a critical alert,
  and never signed. A forged record can only make the signer refuse (PR #55 re-verify, PR #59 review note).
- **What the hold does:** it turns "a stolen session signs anything" into "a stolen session asks, and every Owner hears
  about it for an hour" (a quarter of an hour for a suspend, which a second Owner may also approve sooner; an
  un-suspend does not wait). A file that only adds modules is not held: it cannot switch a platform off, and its risk is
  accepted (§7).

## 6. Rotation, revocation and migration from the Mac key

### 6.1 How a server learns a new key (a platform change, proposed)

Today a server trusts exactly one key, its `FEATURES_PUBLIC_KEY`, and changing it is a root deploy.

- **The proposal (P-ROT, for the platform):** a **signed rotation file**, `edtech-features-rotation/1`. Its payload is
  `{client, old_fingerprint, new_public_key, new_fingerprint, issued_at, not_before, expires_at}`, signed by the **currently
  trusted** key.
- **What the installer does:**
  - It verifies the signature against the key it trusts now, the client, and that `old_fingerprint` matches.
  - It refuses a rotation file past its `expires_at` (short: 7 days from `issued_at`), so a signed rotation kept in
    the database cannot be delivered much later.
  - Then it records the new key as trusted, atomically, in **two** places:
    - `/var/lib/edtech/features/trusted_key` (root:root 0600, outside the containers' mount), for the installer;
    - `/etc/edtech/features/trusted_key.pub` (root:root 0644, inside the read-only folder mounted into `django` and
      `worker`). **The platform's runtime verifier reads this file**, so `django` and `worker` accept the new key's
      files with no deploy.
  - The runtime prefers `trusted_key.pub` whenever it exists; `FEATURES_PUBLIC_KEY` in the env is used **only** when
    no rotation has ever happened. After the first rotation,
    the installer writes a marker with the trusted fingerprint in **both** places: `/var/lib/edtech/features/rotated`
    (for the installer) and `/etc/edtech/features/rotated` (root:root 0644, in the mounted folder, so the runtime can
    read it). If either marker exists and a trusted-key file is missing or does not match it, the installer refuses
    and the runtime treats the server as having no valid file: fail closed, with a critical result, as the floor rule
    does (§3.6). It never falls back to
    the env key, because that would re-trust the old key.
- **How it arrives:** like a features file, through `features install` over the SSH channel (3h).
- **Why a stolen key alone cannot rotate:** the rotation file also needs the SSH channel and that server's pinned
  `edtech-ops` key. A person holding only a copy of the key cannot rotate anything.

### 6.2 Planned rotation (the panel's key)

1. An Owner runs the host commands `features_key generate --next` (the next key, state `next`) and then `features_key
   rotate --all` (or `--client <slug>`) on the panel's server: one rotation `SigningRequest` per client. Rotation is
   never an API or a screen (phase-3.md §3.3), and the host command needs no step-up because it runs as root on the
   panel's server. *(As built: §6.5.)*
2. The signer signs each rotation file with the active key, after the §5 hold and its notices. So a planned rotation
   takes at least one hour per batch; that is the cost of S2, accepted for a rare, planned step. **In the same
   transaction it signs the paired features file with the `next` key** (Q7, Supervisor 16:40): the client's current
   set, with only version, issued_at and expires_at changed. Both are installed in one call, so there is no all-OFF
   window between the new trust and the first new-key file (P-ROT.md C1).
3. Each pair is delivered and confirmed through the health answer (§3.6 (2): the trusted fingerprint).
4. When every server confirms, the new key becomes `active`.
5. The old key is `retired`, kept encrypted for audit only. **The signer refuses to sign with a `retired` or
   `revoked` key.** Renewal verification (§3.5) still accepts a `retired` key's signature on an installed payload, but
   never a `revoked` one.

### 6.3 Revocation (a suspected leak)

A leaked key can sign a rotation to the attacker's own key. So **a revocation never relies on a file signed by the
leaked key**. Instead:

- an Owner, as root on each server (BREAK_GLASS.md, a new section), writes the new public key into **every** place a
  key is trusted: `/var/lib/edtech/features/trusted_key`, `/etc/edtech/features/trusted_key.pub` and
  `FEATURES_PUBLIC_KEY`, and the new fingerprint into both `rotated` markers (creating them if this is the server's
  first change of key). Leaving any one of them behind would leave the installer or the runtime trusting the leaked key.
  The platform's break-glass section gives this as one root command, so no file can be forgotten;
- the panel marks the old key `revoked`;
- every client is re-signed with the new key.

This is the slow path on purpose. §7 says what holds until it is done.

### 6.4 Migration from the Mac key

The existing client servers trust the Mac key today, and keep trusting it until they are rotated (owner, 2026-12-08).

1. The panel generates its key on its own server (S3).
2. **The Mac signs one rotation file per server**, from the old key to the panel's public key. This is the Mac key's
   last act. The owner runs the platform's signing script once, with the panel's public key as input, from his Mac.
   The file is installed over the SSH channel (3h) or by the manual root install. It is a one-off, and it is what lets
   the owner stop needing the Mac afterwards. **If the platform's script cannot produce `edtech-features-rotation/1`**,
   P-ROT adds a `--rotation <new public key>` mode to it. Until then, step 2 is the root update below.
3. The panel confirms each server now trusts its key (the health answer), then re-signs that client's file with it.
4. **The owner destroys the Mac key**, records it in the audit trail with a host command
   (`features_key mac-retired <fingerprint>`), and says so in DECISIONS.md.

**If P-ROT is not built first,** step 2 becomes a root update of `FEATURES_PUBLIC_KEY` on each server: the
revocation path of §6.3, without any leak. Either way, the Mac key is never imported into the panel.

### 6.5 As built on the panel (P-ROT, panel side; backend only, no delivery)

**Host-only rotation requests (review of #59).** `web` can write any row, so a rotation request carries the host
command's mark: a MAC under a key derived from `SIGN_KEK` of the request, its client and the `next` key it rotates to.
The signer refuses a rotation without a valid mark (`rotation_not_from_host`, critical alert). It also refuses a `next`
key that was ever retired (`next_key_was_retired`). So `web` cannot insert a rotation, and cannot flip an old key back
to `next` to have the active key sign "trust this key". A `next` key changed after the request also voids the request,
so the Owner asks again. The mark also covers when the request was made, and the signer accepts a
rotation request for 24 hours only (`rotation_request_too_old`), so an old genuine request cannot be replayed.

**The format** is the one agreed with the platform (Supervisor 16:40; the platform's design check P-ROT.md §4.1):

- **Envelope:** `{"format": "edtech-features-rotation/1", "payload": "<b64url>", "signature": "<b64url>"}`, at most
  65 536 bytes, in the same shape and serialization as the features file (indent 2, final newline).
- **Signed bytes:** `b"edtech-features-rotation/1\n" + payload`, Ed25519. This is its own domain prefix, so a
  features signature never verifies as a rotation, and the reverse.
- **Payload:** compact UTF-8 JSON with sorted keys: `client`, `old_fingerprint`, `new_public_key` (the 32 raw bytes,
  base64url with no padding, 43 characters), `new_fingerprint`, and `issued_at`, `not_before`, `expires_at` (integer
  Unix seconds).
  - `not_before` = `issued_at`, and `expires_at` = `issued_at` + 7 days, the most the platform accepts.
  - A fingerprint is `sha256:` + the lowercase hex SHA-256 of the 32 raw public key bytes (`SigningKey.fingerprint`).
- **The order of the platform's checks:** P-ROT.md §4.1, ported in `backend/tests/features/platform_verifier.py`
  (`verify_rotation`).

**The panel side:**

- **The request.** `features_key rotate --client <slug> | --all` (in the signer container) writes one `rotation`
  request per client. `--all` means every client that is not archived and whose server installed a panel file. It is
  all or nothing. It is refused with no `next` key, for an unknown or archived client, for a client with no installed
  panel file, or for a client with a request waiting (pending or held, of any kind).
- **The signer's checks.** It holds the request for the §5 hour, and the seal covers the old and new fingerprints. It
  then re-checks everything:
  - the client is not archived and not on hold;
  - there is no pending file;
  - there is a base, and its signature verified with the `active` key (`server_trusts_another_key` otherwise, for
    example a server still on the Mac key);
  - `suspended_mode` agrees with the client's status;
  - both keys exist.
- **The two artifacts, in one transaction.** It writes a `RotationFile` (signed by `active`) and its paired
  `FeatureFile` (signed by `next`), linked to the one request. Each is verified against its key before it is kept,
  and a refusal part way through leaves neither. Audit: `features.rotation_requested`, `features.file_signed` (kind
  `rotation`, the next key's fingerprint) and `features.rotation_signed`.
- **The one door to a private key** (`features.signer._unlock`):
  - `next` opens only for the paired file of a `rotation` request;
  - every other file, the rotation file included, opens `active` only;
  - `retired`, `revoked` and `external` keys never open.
- **While a client's rotation is signed or confirmed** (and the `next` key is not yet active), every other signing
  for that client is refused (`rotation_in_progress`, critical alert). Its server trusts, or is about to trust, the new
  key, and the new key signs nothing but the paired file.
- **After delivery (3h calls these; nothing delivers yet):**
  - `mark_rotation_delivered`;
  - `confirm_rotation(trusted_fingerprint=…)`: refused with a critical alert unless the fingerprint is the new key's;
  - `fail_rotation`: the pair becomes `failed`, and the client is free again;
  - `finish_rotation`: `next` becomes `active` and the old key `retired`, once every client whose server installed a
    panel file has a confirmed rotation from the active key to the next key.
- **Shared vector:** `backend/tests/features/rotation_vector/` (S-V7). The platform commits the same bytes
  (PHASES.md).

### 6.6 As built: the Mac → panel move, delivered by the panel (GAP 7)

The §6.4 migration, without a features-OFF window: the panel delivers the Mac-signed rotation **together with** a
file signed by the panel's active key, in one `features rotate` call (platform FEATURES_INSTALL.md "Delivery: the pair
on one stdin"). Owner answers of 15 Dec (Q1 to Q4) decide the shape.

1. **Upload (the one screen exception, Q1).** On the client's Features file screen an Owner (with `features.sign` and
   a client reader, checked before the upload is read: 403 first) uploads the `rotation.json` the Mac wrote with
   `features_sign.py sign --rotation=<the panel's active public key>`. `…/mac-rotation/check/` verifies it and shows
   what it says (both fingerprints, its expiry, its sha256 to compare with the one the Mac printed) and the paired
   file's set: **every released module ON** (Q3), except a feature that needs the new screens (AI speaking): that one is
   turned on by a normal request. Nothing is stored by the check; the check itself is audited
   (`features.mac_rotation_checked`: a refused upload with its code, a passed one with its sha256 and fingerprints).
2. **Verify before storing** (`features.signer.verify_mac_rotation`, the platform's `verify_rotation` order and codes):
   size (`too_large`), JSON with no duplicate key (`bad_json`), `bad_format`, `unsigned`, `bad_encoding`, the
   installer's framing (`no_envelope_end`: its last line must be its first line that is exactly `}`), the signature by
   the stored `external` (Mac) key (`no_mac_key`, `bad_signature`, `mac_key_retired`), `bad_payload`, `wrong_client`,
   `stale_rotation`, `bad_new_key`, `same_key`, `not_yet_valid`, `expired`, `lifetime_too_long`, then the panel's:
   its new key is the panel's **active** key, compared by fingerprints computed from the keys (`no_active_key`,
   `not_panel_key`). Then the upload rules: the hold and an hour must fit before it expires (`expires_too_soon`), the
   same bytes were never stored except by an upload cancelled or refused before anything was sent
   (`already_uploaded`), no other move under way (`rotation_pending`), the client's servers do not trust a panel key
   yet (`already_on_panel_key`), not suspended, a server in service, no file or request waiting. Each code has a
   plain sentence on the screen. The platform's shared vector proves the verifier (`tests/features/rotation_vector/`).
3. **The request.** `…/mac-rotation/` (POST, a fresh step-up `features.mac_rotation`) stores the bytes unchanged in a
   `MacRotation` with a `mac_rotation` signing request (every released module), audited
   (`features.mac_rotation_requested`).
4. **The hold (Q2).** The signer holds it for `FEATURES_HOLD_MINUTES`, tells every Owner (the move, both fingerprints,
   the modules), and any Owner may cancel it. The seal covers both fingerprints and the rotation's sha256. Then the
   signer verifies the stored bytes **again** (`web` may write any row; it cannot forge the Mac's signature), refuses
   `modules_changed` when the released modules differ from the list pinned on the request at confirm time, locks the
   active key from the plan to the signature (refused `not_panel_key` if it changed), checks
   the requester is still an active Owner with `features.sign` and a step-up fresh when asked, and signs the paired
   file with the **active** key through the normal path (version `max(last + 1, now)`, 30 days, the support link).
5. **Delivery** (`deployments.delivery`): a `FeatureDelivery` per server in service, naming the rotation; the tick
   sends it once when the hold ends, an Owner may send it again (`features.deliver` step-up). The ssh-worker runs
   `remote.rotate_features`: the literal `features rotate`, stdin = the rotation's bytes then the paired file's,
   verbatim, no separator, then closed (`remote.actions.rotation_stdin` refuses any rotation the installer would not
   split back byte for byte). Same pre-checks and one-job-per-server rule (`server_busy`) as every delivery; an
   expired rotation is refused before connecting. While its rotation is under way the paired file goes only with it
   (`features rotate`), never by `features install`; once the rotation is confirmed it is an ordinary file for the
   client's other servers (below).
6. **Confirm.** A server is confirmed only by exit 0 with `rotated` or `unchanged`, the rotation's sha256, the paired
   file's version and sha256, `paired_status` installed or unchanged, and `new_fingerprint` the rotation's new key;
   anything else with exit 0 is a mismatch (critical). When every server of the client in service confirmed it, the
   rotation is `confirmed` (`features.mac_rotation_confirmed`): **this client trusts the panel's key**, and its later
   files are signed and delivered as usual. Refused everywhere, or expired before every server confirmed: `failed`
   (`features.mac_rotation_failed`); the servers keep the Mac key and their Mac-signed file, nothing goes OFF. A
   result line whose `exit_code` is not the real exit status is `result_disagrees`. **Partly confirmed**: while the
   rotation is valid an Owner may send it again (only to the servers that did not confirm it). At its expiry it
   becomes `partial`: the paired file is `confirmed` for the servers that confirmed it (renewed as usual, never
   pending again); the others (`deployments.delivery.on_mac_key`) keep the Mac key and their file, get no ordinary
   file, and a new Mac rotation is accepted for the client and sent to them only (`delivery.targets`). One status set
   (`fleet.models.DELIVERY_STATUSES`: provisioned, ready, maintenance) decides "in service" for both the delivery and
   the signer's `servers_on_mac_key`. That second move's paired file carries the set the other servers run
   (`signer.rotation_modules`), not every module: the panel-key servers' modules do not change, and the Mac-key
   servers move to the client's set (shown to the Owner before confirming; it may differ from their Mac file's). Its
   confirmation supersedes no file a server still runs, and its file then goes to the other servers as an ordinary
   install (or is confirmed at once when they run a newer confirmed or delivered one). The renewal and its alerts are
   timed by the earliest-expiring file a server actually runs (`running_expiry`, in the signer and the delivery). A
   move waiting for the Mac-key servers never holds back the others' renewal, and a renewal signed during the move's
   hold does not refuse the move (`file_pending` ignores it). A server still on the Mac key whose reported file has 10
   days or fewer left raises a warning per server
   (`features.mac_key_expiring`): only a new Mac rotation reaches it. The
   health answer's `features.trusted_fingerprint` / `trust_source` is not read by the panel yet (deferred: the agent's
   report does not carry it); the installer's result line is the confirmation.
7. **`mac-retired` (Q4), the LAST step of deploy day.** The host command `features_key mac-retired <fingerprint>` is
   refused (listing the clients) while any client that is not archived has a server (not archived or decommissioned,
   in service or not yet) that never confirmed a panel-signed file, or a move under way. When it passes it is audited and the stored `external` key gets
   `retired_at`: the panel then verifies nothing with it and accepts no rotation it signed. It stays a host command
   (§6.4: run as root on the panel's server, so no step-up), never a screen; the panel never held the Mac key.

## 7. Threat model: what a panel compromise can do

| Who or what is compromised | What they can do | What limits it |
| --- | --- | --- |
| A staff session (stolen cookie) without the second factor | nothing that signs: every signing needs a fresh TOTP step-up | step-up (SECURITY §5) |
| A person with `features.sign`, or a stolen session with its TOTP | ask for any set for any client | additions sign at once (accepted), and so does an un-suspend (owner, 17 Dec). Removals and rotations wait 1 h, suspensions 15 min, with every Owner notified on three channels, and any Owner can cancel; a suspension ends early only on a second Owner's approval, never the requester's. The 24 h wait on granting `features.sign`. Audit of every request |
| Code running in `web` (T5) | write the rows the signer re-checks, so it can request **any** file, forge a requester, a grant and a step-up; and (17 Dec) forge a second Owner's approval of a held suspend | the signer starts every hold from its own clock; only a suspend's hold can end early, and only on an approval the signer re-checks (a real, active second Owner, the exact sealed hold, and that Owner's step-up and the approval both in the append-only log, which `web` can never take back). Every other hold always runs its full time. The notices go out from `worker`, which `web` does not control, including the one for a suspend signed early. The installer refuses anything not signed by the trusted key. **Accepted:** files that only add modules sign at once (decision 26's accepted risk, narrowed by §5); an un-suspend signs at once, and a forged approval can shorten a suspend's 15-minute hold (owner, 17 Dec) |
| Code running in `worker` alone (T6 without the host) | drop or delay the hold notices, so a stolen `features.sign` session's removal or suspension goes unnoticed for its hour; forge audit chaining | it cannot sign (no `SIGN_KEK`) and cannot skip the hold. Owners still see held requests on the panel's screen (later screens). The audit anchor is shipped off the host (Q6), so a gap shows. **Accepted until** the notices also come from a second path |
| The `signer` container, or the whole host (T6) | read `SIGN_KEK`, decrypt the key, sign anything, skip the hold; **sign rotation files to its own key**, so the servers trust the attacker's key | delivery still needs the SSH channel to each server, which the host also has. A rotation to the attacker's key **outlives a rebuild of the panel**: until an Owner fixes each server as root (§6.3), those servers accept only the attacker's files. Recovery is revocation by root on every server. This is the largest risk; the key is on the same host as the panel by design (K1) |
| A database dump or a backup | nothing: the key is encrypted, and `SIGN_KEK` is never in the database or the backup | AES-GCM with associated data |
| `SIGN_KEK` alone (an offline copy) | nothing without the database | two separate secrets |
| The Mac key, until §6.4 is done | sign files the existing servers accept | delivery needs the SSH channel or root. Migration finishes it, and then the key is destroyed |

## 8. What must be verified (in PR 3d-2)

| # | Check |
| --- | --- |
| S-V1 | a shared test vector, committed to both repositories with a test-only key: the platform's verifier accepts the panel's file and refuses it with one byte changed |
| S-V2 | `SIGN_KEK` exists in the signer only: settings refusals plus a test on the rendered compose environment |
| S-V3 | `features_key generate` prints no private material: test with captured stdout and logs |
| S-V4 | every §3.5 refusal and every §5 hold case has a test: removal held, addition not held, suspension held, a migrated server's removal held (not a "first file"), cancel, a sign attempt before the signer's own hold end refused even when a row says otherwise, and a re-check that fails after the hold. **17 Dec:** a suspend's 15-minute hold ends on its own, other kinds keep 60, an un-suspend signs with no hold, and a second Owner's approval (self-approval refused, a non-Owner refused, no step-up refused, a non-suspend refused, a replay onto a restarted hold refused, approve and cancel in both orders, the signer and a cancel racing): `tests/features/test_suspend_approval.py` |
| S-V5 | the restore drill (#44) restores a panel that can sign again with the offline `SIGN_KEK` alone |
| S-V6 | two requests for one client at once give two increasing versions, never the same version twice |
| S-V7 | a rotation file: accepted when signed by the trusted key; refused when signed by another key or naming another client; a later file signed by the old key is refused. **Built (P-ROT, panel side):** `tests/features/test_rotation_vector.py` (the shared vector and the ported rules) and `tests/features/test_signer_rotation.py` |

## 9. Decisions for the owner (recommendation in brackets)

- **S1. `features.sign` as a permission separate from `features.manage`.** [Yes, as §4.] This amends decision 27,
  adds `features.sign` to SECURITY_AND_PERMISSIONS.md §6.1's dangerous list and to decision 32(B)'s 24 h grant wait,
  and changes who the signer re-checks in phase-3.md §3.3 and §3.5 (`features.sign` instead of `features.manage`).
- **S2. What is risky (§5), and the hold length.** [Removals, suspend or un-suspend, and rotations; 1 hour; cancel
  only, no early release.]
- **S3. When the panel's key is generated.** [On the panel's own server, by the owner, right after it is live. Copy
  `SIGN_KEK` offline (RUNBOOK §10) before the first signing.]
- **S4. P-ROT, the signed rotation file.** [Ask the platform for it before 3h, so the Mac-key migration (§6.4) and
  later rotations need no root work.] It replaces phase-3.md §3.2's proposal of a key id and a list of accepted keys.
  Without it, every rotation is a root update on each server.
- **S5. A gap path before 3h.** [None needed if 3h ships before the release that gates all modules. If not: an Owner
  host command prints a panel-signed file for the manual root install. It is never an API, a button or a download
  (decision 22).]

## 10. Order of work

The panel's order (Supervisor, 10:45): the registry PR, this note, the WhatsApp link, the mirror PR, then 3h. The
signer itself (3d-2) must exist before 3h can deliver, so it comes before 3h.

1. **This note:** the Supervisor's review (the owner delegated it).
2. **PR 3d-2, the signer.** It needs no server and no real key (the tests use a test-only key). It adds `SigningKey`,
   `SigningRequest`, `FeatureFile`, `features.sign`, the holds and notices, the host commands and the vector. The
   screens come with screenshots.
3. **The platform:** P-ROT, the verifying installer with its floor, and the trusted fingerprint in the health answer.
4. **3h** (the CLIENT LOCK epic's P1): delivery, confirmation, renewal, the Mac-key migration (§6.4). Then the
   platform's suspended mode (P2), then 3i (MAIN).

Nothing in this note touches a client server.
