# The features signer: design note (status: proposal, waiting for the owner)

This note turns phase-3.md §3.1–§3.5 into a signer that can be built now. It also records a correction from the owner
and lists what the owner must decide. It changes no code. The owner's answers to §6 become a DECISIONS.md entry.

## 1. The requirement (owner, 2026-12-08)

**No features file is ever signed on the owner's computer.** The owner says this was a day-one requirement, not a new
one. So:

- **The interim signer is withdrawn.** phase-3.md §3.1 described one: `scripts/features_sign.py` on the owner's
  computer, used until PR 3h. It is not built, and no server is ever given a file it signed.
- **The panel's `signer` is the only signer** of every file a server accepts, from the first file on (K1, §3.2,
  decision 26).
- **The private key is born in the `signer` container** on the panel's server. It never exists on the owner's
  computer or in any other process.
- **The owner keeps only `SIGN_KEK`**, offline in two places like the other KEKs (RUNBOOK §10). It is not the key; it
  only decrypts the key inside the signer.

What this changes elsewhere, written into phase-3.md and PHASES.md in this PR:

- **§3.8 item 7:** every server's first valid file comes from the panel. So the release that gates all modules waits
  for the signer and a way to get its files onto the servers (§4).
- **PR 3d is split:**
  - **3d-1** packages, record only (done, #48).
  - **3d-2** the signer, the top priority after the registry PR.
- **The 3h row** no longer "retires the interim signer": there is none.

## 2. What is already decided (do not reopen here)

- **Format and size:** the platform's format `edtech-features/1` and the 65 536-byte limit (§3.1). The signer sets
  `issued_at` to the real signing time.
- **The key:** Ed25519, encrypted with `SIGN_KEK`. Only the `signer` holds `SIGN_KEK`. `web`, `worker` and
  `ssh-worker` never do, and the signer holds no SSH key and no `DATA_KEK` (§3.2).
- **Generation:** an Owner host command run inside the signer container, `features_key generate`. It prints only the
  public key and its fingerprint (§3.2).
- **Every signing:** needs a fresh step-up by the requester, except a renewal, and is audited (§3.2, §3.3).
- **Re-checks:** the signer re-reads every request and re-checks it, including the `suspended_mode` rule, the pending
  rule, renewals and holds (§3.5).
- **Accepted risk:** code running in `web` can make the signer sign any set. The re-checks stop bugs, not that
  attacker (§3.2, T5).

## 3. Proposed shape (PR 3d-2)

| Part | Proposal | Why |
| --- | --- | --- |
| Service | a `signer` container in `deploy/compose.prod.yml` (and dev). A Celery worker on its own queue `sign`, concurrency 1 | one place holds the key; one signing at a time makes the version rule simple |
| What it holds | `SIGN_KEK` and the database, nothing else. Like the ssh-worker, it is NOT on the shared backend env: no `DATA_KEK`, no Django secret key, no SMTP, Telegram or GitHub credential, no `SSH_KEK`. Production settings refuse any of them next to `SIGN_KEK`, and the ssh-worker's settings refuse `SIGN_KEK` | a leak of one container never gives both the key and a channel to send |
| The key at rest | one `SigningKey` row: the private key encrypted with AES-256-GCM under `SIGN_KEK` (12-byte nonce, the row id and purpose as associated data), the public key, its fingerprint, created_at, retired_at | the same pattern as `ServerCredential` under `SSH_KEK` (3e) |
| How work arrives | `web` writes a `SigningRequest` row: client, the set or package, reason, requester, step-up id, bulk id. It queues `features.sign(request_id)` on `sign`. The Celery argument is the id only, and the result is a status only | a request never carries a key, a set the signer trusts, or a file |
| What the signer does | it locks the client row, re-checks every §3.5 rule, computes the version (§3.5: `max(last + 1, now)`), builds the payload, checks the final envelope size, signs, and writes a `FeatureFile` row (state `signed`) and the audit event in one transaction | the rules live in one process; `web` only asks |
| Alerts | the signer cannot send Telegram or email. A refusal that §3.5 calls critical is written as an outbox row, and the default worker raises the alert (the `fleet.SshEvent` pattern, 3e) | the signer stays without credentials |
| Code boundary | an import-linter contract: only `features.signer` imports the Ed25519 signing API and `SIGN_KEK`. The rest of the panel imports only verify functions. A static guard: `SIGN_KEK` is read in exactly one module | catches a second signer by accident |
| Key commands | `features_key generate`, `features_key show` (public key and fingerprint), `features_key retire`. All are host commands that only work inside the signer container; there is no API. Audited with fingerprints only, actor `host` (§3.7) | as §3.2 |
| Test vector | a panel-signed file and the same file with one byte changed, committed to both repositories. The platform's verifier test accepts the first and refuses the second. The vector's key is a test-only key generated for the vector, never a real key | proves the format end to end |

## 4. Getting a file onto a server before 3h

Delivery over SSH (3h) needs the platform's `features install` with its floor (platform 7.1 item 3) and the 3e
channel. Until both exist, a panel-signed file still has to reach a server, and it must not go through the owner's
computer as a signer. **Proposal (S2):**

- **The command:** an Owner host command on the panel, `features_file print <client> [--version N]`. It prints the
  signed envelope from its `FeatureFile` row. The envelope is public data: a signature, not a secret.
- **The install:** the Owner installs it with the platform's manual root install (platform
  TESTING_AND_DEPLOYMENT_GUIDE §4.1), and then marks it delivered with `features_file delivered <client> <version>`.
  Both steps are audited.
- **The limits:** there is no API, no button and no download, so decision 22 (no export from the UI) still holds. The
  owner's computer only carries bytes. It never signs and never holds the key.
- **The end:** when 3h ships, delivery goes over the SSH channel and this command stays only for break-glass.

## 5. What must be verified before or in the PR

| # | Check | If it fails |
| --- | --- | --- |
| S-V1 | the shared vector: the platform verifier accepts the panel's file, and refuses it with one byte changed | the format is wrong: stop |
| S-V2 | `SIGN_KEK` exists in the signer only: the settings refusals in every other service, and a compose test that greps the rendered env | fix the compose and settings |
| S-V3 | `features_key generate` prints no private material. Test it with a capturing stdout and log handler: no 32- or 64-byte value and no PEM | fix it before merge |
| S-V4 | every §3.5 refusal has a test, including the `suspended_mode` rule in both directions, a pending file, a hold, and a renewal whose installed payload disagrees | as §3.5 |
| S-V5 | a backup holds the key only encrypted, and the restore drill (#44) restores a panel that can sign again with the offline `SIGN_KEK` and nothing else | fix the runbook |
| S-V6 | two requests for one client at once produce two increasing versions, never the same version twice | fix the locking |

## 6. Decisions for the owner (recommendation in brackets)

- **S1. Is any server already trusting a key made on your computer?** If yes: [generate a new key in the signer, put
  its public key on that server by a deploy, re-sign its file from the panel, then delete the old private key
  yourself]. The old key is **never imported** into the panel: moving a private key is the leak this design avoids.
- **S2. The gap before 3h.** [`features_file print`, as in §4.] The alternative is to wait for 3h before the first
  file, which delays the release that gates all modules.
- **S3. When the key is generated.** [On the panel's own server, right after it is live (Thursday or later), by you, as
  the first host command after `migrate`.] Then copy `SIGN_KEK` offline (RUNBOOK §10) before signing anything.
- **S4. Rotation overlap.** [Ask the platform for a key id and a list of accepted keys (phase-3.md §7.1 item 7)
  before the second key is ever needed.] Without it, a rotation is a deploy to every server plus a re-sign of every
  client.

## 7. Order of work

1. **3d-2, the signer** (this design). It needs no server and no key: the tests use a test-only key. It can be built
   and merged before the panel's server exists.
2. **The key on the panel's server** (S3): an Owner step, never automated.
3. **The first files through the §4 gap** (S2) to the servers that need one, before the gating release (§3.8
   item 7).
4. **3h**, delivery over SSH. After it, §4 is break-glass only.

The signer never touches a client server, and no part of this note needs one.
