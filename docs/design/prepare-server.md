# GAP 4: "Prepare a new server" from the panel (status: approved, 2026-12-16)

Rules (Supervisor, 15 Dec 22:00): Owner only, a new step-up purpose `deploy.provision`, the Owner types the server's
label, audited, one server per request. The panel never handles a password. It runs the platform's
`scripts/server/edtech-ops-setup.sh` from a **release tag**, each file checked against the sha256 in that release's
VERIFIED `release.json` `server_scripts` (platform PR 204; EDTECH_OPS.md "Unattended runs and the result line";
RELEASES.md). It decides on the result line's `status` and `exit_code` only. Fail closed everywhere.

This replaces TOMORROW_PROD **e5 (pin) + e6 (keys shown) + e7 (setup)**. It does **not** replace e4.1-e4.6 (the
Owner's hardening, the package baseline with Docker, the app folder, the env files, nginx, the certificate): the
setup script itself refuses a server without `docker`, `sudo`, `flock` and the sshd `Include` line (§6, Q2).

## 1. Which key and which user

- **A separate key pair, the existing per-server `ssh_bootstrap` credential** (fleet.ServerCredential: Ed25519,
  generated in the ssh-worker by the Owner's host command `ssh_key generate --server <label> --kind bootstrap`,
  encrypted with SSH_KEK at once, **destroyed 24 h after issue whatever happens**). Keys are still made only by the
  host command (phase-3 §0: never an API). The panel **shows its public half only**, with its fingerprint and expiry,
  for the Owner to give Contabo as the order's "SSH key" (or to add to root's `authorized_keys`).
- **User `root`**, key login only (`PermitRootLogin prohibit-password`, what Contabo sets with an SSH key). The
  forced-command `ssh_edtech_ops` key keeps its narrow rights: it is only *written* to the server (`--pubkey`), never
  used to log in during prepare. Both keys must exist before a prepare starts; the dialog names the two host commands.
- **Root access ends as the last step, by the panel.** `edtech-ops-setup.sh` does not touch root's `authorized_keys`
  (read at platform `main` d3c3666), so after `status:"ok"` the panel runs one fixed root command that removes every
  line holding its own bootstrap key's base64 blob from `/root/.ssh/authorized_keys`, then checks that root now
  **refuses** that key (`transport.login_refused`, authentication only), and only then destroys the private key
  ("close first, destroy second", WORKFLOWS.md §4). If the removal or the check fails, the job ends **`key_left`**: the
  server is provisioned but the first deploy is **not** offered; a critical alert says so; the UI tells the Owner
  "The panel's root key is still on the server: remove the line ending `cp-bootstrap-<label>` from
  /root/.ssh/authorized_keys, then press Remove the key again" (that action treats an `auth_refused` as removed). The
  24 h expiry still destroys the private key; the line left on the server is then useless.

## 2. Where the scripts come from

- The release must be: not withdrawn, no integrity alert, tag `vX.Y.Z`, `release_signature == verified` (the pair
  verified with the pinned release key), `sha256(release_json) == release_json_sha256`, and its `release.json` must
  carry `server_scripts` (else **refused `no_server_scripts`**: releases before v1.3.0) and a `git_sha` equal to the
  commit the panel recorded for the tag (else `git_sha_mismatch`).
- The **default worker** (it has the GitHub read-only token; the ssh-worker has no network but SSH) fetches every file
  listed in `server_scripts` from the GitHub contents API at that `git_sha` (`api.github.com`, the host the release
  poll already uses; raw media type, no redirect followed, 1 MiB per file), checks each against its sha256, and
  stores the bytes on the job (`ServerPrepareFile`). One wrong sha256, a missing file, a name outside
  `scripts/server/<name>`, or a missing required file (setup, deploy.sh, dispatcher, the two installers, trust-reset)
  fails the job before any SSH.
- The **ssh-worker** checks every stored file again against the release's stored, verified `release.json`, then
  sends them on **stdin** as a tar it builds in memory (no `curl | bash`, nothing fetched on the server): one fixed
  root command unpacks them into `/root/edtech-prepare`, runs `sha256sum -c` on the panel's list (the second end),
  writes nothing else, and runs `bash edtech-ops-setup.sh --pubkey <dir>/edtech-ops.pub --app-dir /opt/edtech/<client
  slug> --backup-dir /opt/edtech/<client slug>/backups --from <REMOTE_PREPARE_FROM>`, then removes the folder. Only
  checked values reach the command (slug pattern; `--from` parsed by `ipaddress`); the command is checked again
  against one fixed pattern. `release-signing.pub`, when the tag commits one, travels with the others, so setup pins
  the release key.

## 3. Where it runs: the job and its states

`deployments.ServerPrepare`, one row per attempt, **at most one active per server** (a unique index, and the server
row locked at request); refused while the server has an active deployment.

`requested` → (ssh-worker: host-key scan, no login) → `host_key_shown` → (Owner confirms) → `confirmed` → (Owner
runs, after the pin's 1-hour hold) → `fetching` (default worker) → `running` (ssh-worker, as root) → `closing` →
**`ok`** | **`key_left`**; any step → **`failed`** with a fixed `failure_code`. Each step claims the row in its
state, so a lost or repeated task does nothing. The beat tick fails a row stuck past its deadline (`timeout`).
Transport timeout 15 min (each step's limit starts when the ssh-worker claims it, §7); the log (stdout and stderr, scrubbed: no key blob, no PEM block, at most 400 lines) and the
parsed result line (`status`, `exit_code`, `changed`, `floor`, `release_key`; `reason` stored as display text only,
never parsed) are kept on the row. **Decision:** `ok` only when the LAST stdout line is a JSON object with
`step:"result"`, `tool:"edtech-ops-setup"`, `status:"ok"`, `exit_code:0` (strict types) **and** the session's exit
status is 0. Anything else, a missing or unparsable last line included, is `failed` (`setup_failed`,
`no_result_line`).

The host key: the scan presents the server's Ed25519 fingerprint. If the server has no pin, the Owner compares it
with the provider's console and confirms it: the panel pins it through `fleet.set_host_key` (the existing path:
step-up `servers.set_host_key`, every Owner told, **the 1-hour hold**, any Owner can revert). If a pin exists and
matches, the job goes straight to `confirmed`; if it differs, the job fails `host_key_mismatch` with the critical
host-key alert. Every later connection pins it before authentication; a pin changed after the confirmation refuses
`host_key_changed`.

On `ok`: the server moves `planned` → `provisioned` (it is fresh: no release, never deployed), audited.
Events: `server.prepare_requested`, `server.prepare_host_key_confirmed`, `server.prepare_started` (web);
`remote.prepare_run` per SSH session (every root session told to all Owners); `server.prepare_finished` (outcome,
code, result fields; alert `server.prepare_failed`, warning, resolved by a later `ok`); `server.prepare_key_left`
(critical alert `server.prepare_root_key_left`). Never a key, stdin, the log or an address in the audit log.

## 4. What the Owner sees (Servers sheet, Owner only: "Prepare server")

1. The provisioning public key to add (copy-free: it is shown, selectable) with its fingerprint and expiry, or the
   two host commands when a key is missing; the release (verified, with `server_scripts`); type the label; code.
2. The presented fingerprint, "compare it with the provider's console", Confirm (code); the hold's end.
3. Run setup (label, code) → live progress (fetching, running, closing).
4. `ok`: "Prepared. Next: First deploy with features file" → the client's deploy screen (#111's flow).
   `failed`: the code in words, the result line's fields, the log, **Run again** (a new attempt, idempotent setup).
   `key_left`: the warning above and **Remove the key again**.

## 5. Threat model (short)

| Threat | What stops it |
| --- | --- |
| A man-in-the-middle on first contact | Nothing authenticates before the Owner confirms the fingerprint against the provider console; the pin is then held 1 h with every Owner told. |
| Tampered scripts (GitHub, the worker, the database) | sha256 from the signed `release.json`, checked at fetch, again in the ssh-worker, and a third time on the server. |
| Command injection | One fixed command; the slug and `--from` are pattern-checked and the whole command is matched again. Files go on stdin, never into the command. |
| A stolen Owner session | Step-up per step (single use), the typed label, every root session told to all Owners, audit. |
| Root access left behind | The panel removes its line and checks root refuses the key; else `key_left` + critical alert; the 24 h expiry destroys the private key regardless. |

## 6. Platform questions, answered (Supervisor, 16 Dec 03:10)

- **Q1: yes.** The panel removes its own root key line, with the fixed command above, as the last step (§1).
- **Q2: the Owner installs the baseline by hand for now.** Setup needs e4.2's packages (`docker`, `sudo`, `flock`,
  the sshd `Include` line) and does not create the env files, nginx or the certificate. The dialog's first step says
  so ("Before you start"). e4.1's `PermitRootLogin no` comes **after** prepare: the panel logs in as root with the
  provisioning key. A platform baseline step in `server_scripts` is a later follow-up.
- **Q3: keep the GitHub contents API at `git_sha`** (§2).

## 7. Review round (before merge)

- **Deadlines start at the claim.** The ssh-worker runs one task at a time, so a prepare's SSH step may wait behind
  deploys. Until it is claimed, a step's deadline is the queue's (1 hour). The claim resets it to the step's own limit
  (scan 5 min, run 20 min, close 10 min), so the tick never times out a setup while it is running.
- **Long output.** The transport keeps the first 1000 lines, one marker line, and the LAST lines (at most 5000), so the
  result line survives however much the setup printed before it.
- **Scrub.** `SHA256:` fingerprints stay visible, because the Owner compares them. Also redacted:
  - quoted secrets (`"password": "…"`, `'token': '…'`; `release_key` is the result's public field);
  - `--token value` flag values (a path value such as `--pubkey /root/…` stays);
  - the same rules apply to the result line's `reason`.
- **Deploys wait.** A deployment is refused `server_busy` while a prepare of the same server is active (`key_left`
  included).
