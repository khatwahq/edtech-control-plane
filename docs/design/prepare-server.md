# GAP 4: "Prepare a new server" from the panel (status: approved, 2026-12-16)

Rules (Supervisor, 15 Dec 22:00): Owner only, a new step-up purpose `deploy.provision`, the Owner types the server's
label, audited, one server per request. The panel never handles a password. It runs the platform's
`scripts/server/edtech-ops-setup.sh` from a **release tag**, each file checked against the sha256 in that release's
VERIFIED `release.json` `server_scripts` (platform PR 204; EDTECH_OPS.md "Unattended runs and the result line";
RELEASES.md). It decides on the result line's `status` and `exit_code` only. Fail closed everywhere.

This replaces TOMORROW_PROD **e5 (pin) + e6 (keys shown) + e7 (setup)** and, since GAP 4b (§8), e4.2's package
baseline: the panel runs the platform's `server-baseline.sh` before the setup. It does **not** replace the Owner's
hardening, the env files, nginx sites or the certificate.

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
runs, after the pin's 1-hour hold) → `fetching` (default worker) → `baseline` (ssh-worker, as root; §8) → `running`
(ssh-worker, as root) → `closing` →
**`ok`** | **`key_left`**; any step → **`failed`** with a fixed `failure_code`. Each step claims the row in its
state, so a lost or repeated task does nothing. The beat tick fails a row stuck past its deadline (`timeout`).
Transport timeout 15 min (each step's limit starts when the ssh-worker claims it, §7); the log (stdout and stderr, scrubbed: no key blob, no PEM block, at most 400 lines) and the
parsed result line (`status`, `exit_code`, `changed`, `floor`, `release_key`; `reason` stored as display text only,
never parsed) are kept on the row. GAP 4c: `report_key_fingerprint` (exactly `sha256:<64 hex>`, or `""`; absent on
older setups; anything else ignored as absent with the code `invalid`, logged) is kept from a setup that ended ok and,
when the prepare ends `ok`, pinned for the monthly ingest, which trusts that report key on first sight
(design/finance.md §2.3). It never decides the outcome. **Decision:** `ok` only when the LAST stdout line is a JSON object with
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
   `failed`: the code in words, the result line's fields, the log, **Run again** (a new attempt, idempotent setup),
   and **Abandon this prepare** (§9).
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
- **Q2: the Owner installs the baseline by hand for now** (superseded by GAP 4b, §8: the platform shipped
  `server-baseline.sh`, and the panel runs it first). Setup needs e4.2's packages (`docker`, `sudo`, `flock`,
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

## 8. GAP 4b: the baseline before the setup (platform #211, 9eddebe)

Contract: INBOX_CP "Platform → CP 16 Dec 10:50", its 11:05 addendum and 11:55; platform EDTECH_OPS.md "Baseline before
setup".

- **A new state, `baseline`, between `fetching` and `running`.** The fetch now ends in `baseline` and queues the same
  ssh-worker job as before (`remote.prepare_jobs.run`). That job runs **two root sessions** with the same checked tar on
  stdin: first the baseline (`claim_baseline` → `remote.prepare_baseline` → `record_baseline`), then, only when it ended
  `ok`, the setup (`claim_run` → `remote.prepare` → `record_run`), then the key removal as before. Each claim checks the
  requester is still an Owner, the server still preparable and the pin still the confirmed one. Separate sessions keep
  each result line the last line of its own output, and give each step its own limit.
- **The command is one literal** (`remote.actions.prepare_baseline_command`, no parameter): unpack and `sha256sum -c`
  as for the setup, then `bash "$d/server-baseline.sh" --swap 4 </dev/null`. The time zone keeps its default
  (Africa/Cairo). The panel **never** passes `--accept-dropins` or `--no-reload`. A refusal at the sshd Include step is
  the Owner's to read. Nothing typed by anyone reaches the command: it is matched again against its fixed form, and the
  surface and argv tests pin it.
- **Limits.** The transport gives the session 20 minutes (the platform asks for at least 15: apt on a fresh VPS);
  the step's deadline is 25 minutes from the claim; the job's soft limit covers baseline + setup + close.
- **Decision**, as for the setup (`provisioning.parse_baseline`): `ok` only when the LAST line is a JSON object with
  `step:"result"`, `tool:"server-baseline"`, `status:"ok"`, `exit_code:0` (strict types) **and** the session exited 0.
  Otherwise the prepare ends `failed`:
  - `baseline_failed`: the line says failed, or the exit codes disagree;
  - `baseline_no_result`: the last line is missing or unparsable;
  - `baseline_lost`: the session ended without an exit status (the transport's limit included);
  - `timeout`: the tick, past the step's deadline;
  - a connection refusal: its own code, as for the setup.

  Nothing else runs after a failure. The provisioning key is not removed, because "Run again" needs it. It is destroyed
  at its 24 h either way.
- **Kept on the row**:
  - `baseline`, a typed summary: status, exit_code, changed, the `installed` list's **count**, docker, compose, swap,
    ssh_include, timezone;
  - `reason`, scrubbed and capped at 300 characters exactly like the setup's. It is display text only, never parsed.
    "another server-baseline run is in progress" and "nothing was removed" are reasons like any other;
  - `baseline_exit_status` and `baseline_log` (scrubbed, bounded, like `log`).

  The audit event `server.prepare_finished` gains `baseline_status`, `baseline_exit` and `baseline_changed`, never the
  log or the reason.
- **Releases.** `releases.server_scripts.listed` now requires `server-baseline.sh`. A release that lists scripts without
  it (built before #211) is refused `baseline_missing`: "This release has no server-baseline.sh; prepare needs v1.3.0
  or later". The refusal comes at request and at run (409), at the fetch, and again in the ssh-worker. The dialog lists
  such releases under "Not offered" with that sentence. The setup's result line may carry more `sha256` keys
  (`panel_endpoints`, GAP 15): they are ignored, and the line still decides.
- **Run again** after a baseline failure is a new attempt, as today. The pin is known, so the attempt goes straight to
  `confirmed`, and the same provisioning key is used while it is valid. The baseline is idempotent (`changed: 0` on a
  re-run). With an expired key, the request is refused `provisioning_key_expired`, as before.
- **The dialog** shows the progress as "Fetch and check the scripts", "Server baseline", "Platform setup" and "Remove the
  panel's root key". After the baseline it shows its summary (packages installed, Docker, Compose, swap). On a failure
  it shows the reason and the baseline's log.

## 9. FINDING-11: "Abandon this prepare" (R15 C1)

A `failed` prepare may leave the panel's provisioning key line in root's `authorized_keys` (the setup or the baseline
failed after the Owner added it). Before this, only the key's 24 h end made that line useless.

- **Who and how.** An Owner, from the `failed` state of the server's **newest** prepare: the label typed, step-up
  `deploy.provision` (single use). `POST /api/servers/<id>/prepare/<prepare>/abandon/` with `confirm`.
- **What runs.** Exactly the close of §1, nothing new: the row goes `failed` → `closing` (so it is active again: one
  active prepare per server, and "Run again" is refused `prepare_in_progress` meanwhile), the ssh-worker removes every
  line holding the key's blob (`remote.prepare_close`, the same fixed command), checks that root now **refuses** the
  key (`transport.login_refused`), and only then destroys it → **`abandoned`** (`root_line_removed`). If the removal,
  the check or the connection fails, the row ends **`key_left`** with the critical alert, as after a setup;
  **Remove the key again** then ends `abandoned`, and a `key_left` whose key reached its 24 h ends `abandoned` too
  (never `ok`: the server was not prepared, its status is unchanged and nothing is pinned).
- **Refused** (409, nothing runs): not `failed` (`wrong_state`); a newer prepare exists (`not_latest`); anything else
  under way on the server (`prepare_in_progress`, `server_busy`); the server archived or not planned/provisioned
  (`server_state`); the pin is not the one confirmed for this prepare, or none was (`host_key_changed`: the close
  never scans and never connects without that pin); the pin's hold still runs (`host_hold`); the provisioning key is
  already destroyed (`no_provisioning_key`: the line left on the server opens nothing). An expired key not yet destroyed
  still closes (the close may use it, §1).
- **Only the prepare's own key** (review M1). The prepare records the fingerprint of the provisioning key it used
  (`bootstrap_fingerprint`: at the request and at Run setup, refreshed when a root step is claimed). An abandon closes
  only that key: when the server's active provisioning key is another one (the Owner generated a new key for the next
  attempt), it is refused `key_replaced` and the beat skips the row (no `auto_at`). The old key is already destroyed
  then, so its line opens nothing. A row from before the fingerprint was recorded owns only a key created before it
  ended.
- **Kept.** The row keeps its `failure_code` through the close (`abandoned_at`, `abandoned_by`: null when the beat did
  it). The database allows a code outside `failed` only on an abandoned row, and `abandoned` only with `abandoned_at`.
- **The beat.** `prepare_tick` abandons a server's newest `failed` prepare left alone, with the same checks and the
  same close: **24 h after it failed, but 2 h before the provisioning key's own 24 h end at the latest** (the close
  logs in with that key, and the key-expiry beat destroys it at its end whatever happens; 2 h covers the ssh-worker's
  queue, 1 h, and the close's 10 minutes). With the key issued before the attempt, the second bound is the one that
  applies. A refusal leaves the row for the next beat; a prepare that never had a confirmed pin is never touched.
  A refusal inside the key's last `ABANDON_LEAD` is logged as a warning and every Owner is told once
  (`auto_abandon_refused_at`): the key's end then destroys the key, but its line stays until removed by hand. The
  Owners' email after the beat's abandon gives the reason that applied: the 24 h, or the key's end (neutral).
- **No race with Run again.** "Run again" (`request`), the Owner's abandon and the beat all take the server's row lock
  first, then the prepare's, and re-check the state under them: whichever comes second finds `closing` (Run again:
  `prepare_in_progress`) or a newer prepare (`not_latest`: the beat closes nothing, and the key the new attempt needs
  stays). The unique index on active prepares backs this.
- **Told and audited.** `server.prepare_abandoned` (`failure`, `trigger`: `owner` or `expiry`; a refusal is recorded
  `refused`), every Owner told at once by email; then, as for every root session, `remote.prepare_run` (all Owners
  told) and `server.prepare_finished` with `state: abandoned`, which resolves the root-key alert (the failure's warning
  stays until a later `ok` or an Owner closes it).
- **The dialog.** The failed state shows **Abandon this prepare** next to **Run again**, with what it does in plain
  words and when the panel will do it by itself; the button is off with the reason when it is refused. `abandoned`
  shows "Prepare abandoned" and **Prepare again** (it needs a new provisioning key).
