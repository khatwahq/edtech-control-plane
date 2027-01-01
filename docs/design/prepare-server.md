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
  generated in the ssh-worker, encrypted with SSH_KEK at once, **destroyed 24 h after issue whatever happens**).
  - **Made from the panel** (owner, 17 Dec 2026; this replaces "never an API" of phase-3 §0 for these two keys): an Owner asks
    with a step-up (`POST /api/servers/<id>/prepare/keys/`) and the ssh-worker makes what is missing. A private half never leaves it.
  - Refused while the server is being prepared or deployed. The host command `ssh_key` still works, and is the only way to
    rotate or destroy a key.
  - The panel **shows its public half only**, with its fingerprint and expiry,
  for the Owner to give Contabo as the order's "SSH key" (or to add to root's `authorized_keys`).
- **User `root`**, key login only (`PermitRootLogin prohibit-password`, what Contabo sets with an SSH key). The
  forced-command `ssh_edtech_ops` key keeps its narrow rights: it is only *written* to the server (`--pubkey`), never
  used to log in during prepare. Both keys must exist before a prepare starts; the panel makes them.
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
  slug> --backup-dir /opt/edtech/<client slug>/backups --from <REMOTE_PREPARE_FROM> --stage uat|live`, then removes the
  folder. `--stage` is the client's own (`live` for a live client, never `uat`), and is left out for a release whose
  setup has no such flag. Only
  checked values reach the command (slug pattern; `--from` parsed by `ipaddress`); the command is checked again
  against one fixed pattern. `release-signing.pub`, when the tag commits one, travels with the others, so setup pins
  the release key.

## 3. Where it runs: the job and its states

`deployments.ServerPrepare`, one row per attempt, **at most one active per server** (a unique index, and the server
row locked at request); refused while the server has an active deployment.

`requested` → (ssh-worker: host-key scan, no login) → `host_key_shown` → (Owner confirms) → `confirmed` → (Owner
runs; after the pin's 1-hour hold if the server was prepared before) → `fetching` (default worker) → `baseline` (ssh-worker, as root; §8) → `running`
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
step-up `servers.set_host_key`, every Owner told; **a new server has no hold**, a server prepared before has the 1-hour hold). If a pin exists and
matches, the job goes straight to `confirmed`; if it differs, the job fails `host_key_mismatch` with the critical
host-key alert. Every later connection pins it before authentication; a pin changed after the confirmation refuses
`host_key_changed`.

A prepare belongs to the client it was asked for. If the server moves to another client meanwhile, confirming, Start
and every step refuse `client_changed`, before any connection. Only the removal of the panel's own root key goes on.

On `ok`: the server moves `planned` → `provisioned` (it is fresh: no release, never deployed), audited.
Events: `server.ssh_keys_requested`, `server.prepare_requested`, `server.prepare_host_key_confirmed`, `server.prepare_started` (web);
`remote.prepare_run` per SSH session (every root session told to all Owners); `server.prepare_finished` (outcome,
code, result fields; alert `server.prepare_failed`, warning, resolved by a later `ok`); `server.prepare_key_left`
(critical alert `server.prepare_root_key_left`). Never a key, stdin, the log or an address in the audit log.

## 4. What the Owner sees (Servers sheet, Owner only: "Prepare server")

1. The provisioning public key to add (copy-free: it is shown, selectable) with its fingerprint and expiry, or the
   a button that makes the missing keys; the release (verified, with `server_scripts`); type the label; code.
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

## 9. The steps after the setup: the app folder (2026-12-28)

The platform's signed release brings four more scripts since v1.3.1: `server-app.sh`, `server-env.sh`, `server-sites.sh`
and `server-harden.sh`. Until now an Owner ran them by hand, and without them a first deploy cannot work. The panel runs
them after the setup, one pull request each. **This section covers the frame they share and the four steps.**

- **The frame** (`provisioning.STAGES`): a step has a state, a limit, the script's name in its result line, and the fields
  kept for the Owner. After the setup ended `ok`, the same ssh-worker job runs each step as a root session of its own with
  the one-time key, and only when the step before ended `ok`. The key is removed after the **last** step. Each step is a
  row (`ServerPrepareStage`): start, end, exit status, the summary and the scrubbed log.
- **A step is claimed and decided as the setup** (§3, §8): the requester is still an Owner, the pin is still the confirmed one;
  `ok` only when the last line says `status:"ok"`, `exit_code:0` **and** the session exited 0. Otherwise `<step>_failed`,
  `<step>_no_result`, `<step>_lost` or `timeout`. Nothing else runs then, and the key stays for "Run again" until its 24 h.
  Every script may be run again: a second run changes nothing.
- **`app`** runs `server-app.sh --app-dir /opt/edtech/<slug> --slug <slug> --files <folder>`: the deploy user (uid 1000,
  password locked), the app folder and the release's files. The slug is the only value in the command. Never `--adopt`.
  With `--owner-keys` it adds the people of the **Server access** list to the `deploy` login.
- **Server access** (owner decision O4; `fleet.access_keys`, `/api/server-access/`): people and their **public** keys, managed with
  `servers.access.manage` (dangerous, Owners by default) and a step-up. Every change is audited and told to every Owner. A pasted
  private key, one of the panel's own keys and the company recovery key are refused. The key types are the platform's:
  ssh-ed25519, ecdsa and RSA from 3072 bits. On the server a line's comment is the row's id, never a name.
  - **At least one key**, or a prepare is refused, `no_access_key`: hardening closes every other way in.
  - The panel records which servers a key was sent to, just before it is sent.
  - **Not possible yet: changing a server that is already prepared.** The platform has no command to add or remove a person's key there.
    A removed key reaches no new server, and the list keeps showing the servers that still have it until a person removes it by hand.
- **The files** come from the release's `server_files`: a path, a sha256, a mode and a fixed role for each. They are fetched
  and checked as the scripts are (§2), again in the ssh-worker, and twice on the server (`sha256sum -c`, and the script's own
  check). The panel names no file itself: it accepts the list as signed, in its strict form, and the release's own script knows
  the roles. A list out of form, or files without the script of a step, is refused `bad_server_files`.
- **`env`** runs `server-env.sh --app-dir … --slug … --domain <domain> --features-key <public key> --registry-host <host>`:
  the app's `.env` and `backend/.env.prod`. **The database password, the secret key and the health token are made on the
  server and never leave it**; the script prints the names of the keys only. The four values the panel sends are public: the
  client's slug and domain, the panel's active signing key (its public part) and the panel's registry host. Never `--adopt`.
  - **Sealed copy:** always (owner decision O5). `ENV_BACKUP_RECIPIENT`'s line goes along as `recovery.pub` with `--seal-to`, and the
    server keeps `/root/edtech-env-<slug>.age`, which only the recovery key's holder can open. The step shows its sha256. Without the
    key a prepare is refused, `no_recovery_key`. Bringing the copy into the panel's vault is not built yet: until then it is
    lost with its server, unless a person uploads one (`envbackup`).
    The wizard's "recovery key" step asks nothing of anybody: the key is one for the whole company. `GET /api/onboarding/<id>/`
    has `recovery_key` (the public half's fingerprint, as `ssh-keygen -l` shows it; null while it is not set) and
    `recovery_servers`, for who may see servers: when each was sealed to **that** key (`sealed_at`, from the env step, which
    keeps the key's tag as `sealed_to`) and when the vault got a copy (`stored_at`). A copy sealed to an earlier key is none, nor is
    one from before the tag was kept: "Prepare server" run again says it.
  - **Asked for before anything runs**, for a release that brings the step: `no_domain`, `domain_not_apex` (`www.`, `api.` and
    `dashboard.` are added by the script), `endpoints_not_configured`, `no_features_key`.
  - A second run keeps both files. A changed domain or signing key is therefore **not** written into files that exist.
- **`sites`** runs `server-sites.sh --app-dir … --domain <domain> --email <contact> --public-ip <the server's IPv4>`: the nginx
  sites, then one Let's Encrypt certificate for the domain, `www.`, `dashboard.` and `api.`, and a rehearsal of its renewal.
  Never `--adopt` or `--staging`. The step shows the certificate's expiry date.
  - The contact address is the company's: `ACME_CONTACT_EMAIL` in `deploy/.env`. Asked for before anything runs: `no_contact_email`,
    `address_not_ipv4`.
  - **`sites_dns_not_ready`** (exit 3): a name does not point to the server yet; the step changed nothing. All four names need an
    A record with the server's address, no other address, and no proxy in front (Cloudflare: "DNS only").
  - **`sites_certificate_later`** (exit 4): Let's Encrypt did not answer or its limit was reached.
  - After both, **"Run again"** repeats the whole prepare: the earlier steps change nothing the second time. The one-time key
    lives 24 h; if DNS takes longer, a new key is needed. So: set the DNS records first, then prepare.
- **One domain for each client.** The env files and the sites use the client's one recorded domain. A prepare of a client's second
  server, while another of its servers is set up, is refused before anything runs: `second_server`. A test server with a domain of
  its own needs a domain on the server's record: after 1 January 2027.
- **`harden`** is the last step. `server-harden.sh` turns the firewall on (SSH limited, the web open) and root and password logins off.
  - **Just before it**, the panel logs in with its lasting `edtech-ops` key and sends `ping`, which runs nothing. Without the right
    answer the step does not start: `ops_login_failed`, and root's login stays on.
  - The script checks by itself that a listed person's key works for `deploy`. If not, it changes nothing: `harden_lockout` (exit 5).
  - **The panel's root key line goes in the same session**, only after a success: nobody can log in as root again. The closing step
    then sees root refuse the key, which is the proof it needs, and destroys the key.
  - The firewall drops more than five new SSH connections in 30 seconds from one address. From the `ping` to the end the panel opens
    four.
  - `harden_lost` (also `harden_no_result`, `timeout` or `worker_error` during this step): the server may be locked down already, and then
    "Run again" cannot log in as root. The dialog shows the way back, and shows it again under `auth_refused`:
    1. Contabo Customer Panel (my.contabo.com) → Servers & Hosting → VPS/VDS → More (three dots) → Access → VNC Control: the VNC
       address, port and password. If VNC is off: "Toggle VNC enabled/disabled", confirm, and reboot when asked.
    2. Connect with a VNC viewer. At the Linux prompt log in as `root` with the server's password, not the VNC one (forgotten:
       Manage → Password reset).
    3. `rm /etc/ssh/sshd_config.d/00-hardening.conf && systemctl reload ssh`
    4. `grep -cF '<the last 12 characters of the panel's present key>' /root/.ssh/authorized_keys`; on 0, add the line the
       dialog shows under "Run again". Never by the comment `cp-bootstrap-<label>`: a line left by an expired key has the
       same one. With no key now, make a new one first.
    5. `logout`, turn VNC off again, press "Run again". The last step closes root and password login again.
- **A release without `server_files`** (before v1.3.1) ends after the setup, as before.
- **A new refusal at the request, `slug_length`:** the client's short name must have 3 to 40 characters. The platform's scripts
  take no other, and a failure after the setup would come too late.
- **What an app step can overwrite:** it installs the release's own compose file, scripts and templates over different ones. A
  prepare is only possible on a planned or provisioned server, which has never been deployed to.
- **An unfinished prepare and the first deploy.** The setup makes a server `provisioned`, so a step that fails after it does not
  stop a first deploy. The deploy dialog then warns `prepare_unfinished`. A warning and not a refusal: an Owner may have
  finished the step by hand.
- **`uid 1000 is taken`** means that the provider's image has a user of its own. The dialog says what to do: reinstall the server
  with root login only.
