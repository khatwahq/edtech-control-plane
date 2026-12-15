# The image registry: design for Q1 (status: approved as recommended, decision 34, 2026-12-08)

This note turns OPEN_QUESTIONS.md Q1 and SECURITY_AND_PERMISSIONS.md §4.3 and §4.4 into a plan that can be built. The
owner approved every decision of §5 as recommended on 2026-12-08 (DECISIONS.md decision 34); Q1 is closed.

**Why now:** the panel's own server (panel.khatwahq.com) is being prepared. The SSH channel (3e) is merged. The deploy
engine (3f) is the next consumer, and it needs the registry for the per-deploy pull password (§4.3) and the mirror.

## 1. What the existing design already says (do not reopen here)

- Images live under `edtech/`, and each client pulls only its own three repositories (§4.3's table).
- The per-deploy pull password, **as designed** (§4.3 keeps a static fallback; which one is used depends on check V1
  and on D3 below):
  - It is created at the start of a deploy, sent on stdin, and replaced by a discarded value at the end, whatever
    the result (`unknown` included), and at the latest by phase-3.md §5.2's deadline. Between deploys the account
    has no usable password.
  - It is never a Celery argument or result (PHASES.md, 3f).
- The mirror job re-fetches `release.json` from GitHub itself, accepts only refs in the platform's GHCR namespace and
  repositories, copies by digest, reads the digest back and refuses a tag overwrite (§4.3 "Mirror rules").
- Image integrity is a gate before the first live client: option A (P6) or B (P10, recommended), §4.4.
- The signing key lives in platform CI only, never on the panel.

## 2. Proposed shape

| Part | Proposal | Why |
| --- | --- | --- |
| Software | **Zot**, one container, version pinned by digest like every other image | per-account, per-repository read rules built in; no token server to write (Q1 table) |
| Where | **on the panel's own VPS**, in `deploy/compose.prod.yml`, behind the existing Caddy edge | one server to run and back up. The registry holds only copies of images that GHCR already holds, so losing it loses nothing (re-mirror) |
| Host name | **`registry.panel.khatwahq.com`**, its own Caddy site block with its own TLS certificate, never behind the panel's IP allowlist (client servers pull from changing addresses) | matches `hooks.panel.khatwahq.com`; one more A record on the same IP |
| Storage | a named volume `zot-data` on the panel VPS. Retention: keep the last N tags per repository (N to choose; §5 D4), with garbage collection by Zot | images are large. A 2–4 GB RAM VPS usually has 40–80 GB of disk; to check on the bought VPS |
| Accounts | htpasswd + `accessControl` exactly as §4.3. `defaultPolicy: []`, `anonymousPolicy: []` | no anonymous pulls, no default access |
| Who writes htpasswd | **only the ssh-worker**, through one serialized writer (a lock on the file, PHASES.md "Zot htpasswd write locking"). The file is on a volume shared read-write with the ssh-worker and read-only with Zot | the per-deploy password must never leave the ssh-worker. **What this grants (as ARCHITECTURE §9 already does):** the `mirror` account's hash is in the same file, so a compromised ssh-worker could replace it and push (T6) or lock the mirror out. P10 (§4.4) is what limits the damage: a pushed image is not in any signed `release.json`. Option: keep the mirror in a second htpasswd file the ssh-worker cannot write, if Zot supports more than one file (to check, V7) |
| Account names | client accounts are the client slug; **`mirror` and any other service account name are reserved slugs** (a client named `mirror` must be refused at creation) | otherwise a client would share the mirror account |
| Mirror | `worker` holds the `mirror` account password (env), and `skopeo` copies by digest (§4.3). `web` never holds it | as already designed |
| Outbound | the mirror needs **new outbound destinations** for the `worker`: `ghcr.io` for the images, the host GHCR redirects image layers to (probably `pkg-containers.githubusercontent.com`; to confirm, V8), and the host GitHub redirects a release asset download (`release.json`) to; today's release poll fetches no assets. All of them must be named in the Q1 decision entry (§5 D6). The ssh-worker's login check uses Zot's **internal** service address, not the public name, so it adds no outbound call. Client servers connect **in** to the registry | every outbound host is written down |
| Backups | **not** backed up (as ARCHITECTURE §9): the registry can be rebuilt from GHCR by re-mirroring the needed tags. The base Zot config is in git; the per-client `accessControl` entries are generated from the panel's clients (by whoever adds or removes a client, to define in the registry PR), and after a rebuild the mirror's hash is set again from its password in `worker`'s env. **Risk:** if GHCR deletes an image, a client pinned to that version cannot get it back; keep the platform's GHCR retention longer than any pin | keeps the nightly dump and the off-site copy small |
| Exposure | open to the internet (not behind the allowlist), on the panel's host: Caddy rate limits on `/v2/` (bcrypt logins cost CPU the panel needs) and a body-size limit; in proxy mode (Caddyfile.proxy, host nginx) a registry block with the same limits | protects the panel from login floods |

## 3. How a deploy uses it (unchanged from §4.3, mapped to the services)

1. 3f's job (worker) asks the ssh-worker to run `deploy` on a server.
2. The ssh-worker generates the password, writes its bcrypt hash for `<slug>` under the htpasswd lock, waits until a
   login to Zot's internal `/v2/` with it succeeds, and sends it on stdin with the command.
3. deploy.sh logs in and pulls (by digest once P10 is in).
4. At the end, whatever the result, the ssh-worker replaces the hash with that of a discarded random value, and checks
   that the old password now fails. If the ssh-worker crashes mid-deploy, a sweep task **on the ssh-worker queue**
   revokes any password older than phase-3.md §5.2's deadline.

## 4. What must be verified on a throwaway Zot before building (phase-2 items still open)

Each is a test in the registry PR, against a pinned Zot in a throwaway container. A failure changes the plan as noted.

| # | Check | If it fails |
| --- | --- | --- |
| V1 | htpasswd changes take effect within a few seconds without a restart | fallback of §4.3: a static password per client, rotated every 90 days, encrypted with `SSH_KEK` |
| V2 | `accessControl` changes (adding or removing a client) without a restart | restart Zot on client add/remove (brief pull outage; at a quiet time) |
| V3 | the `mirror` account with `read`+`create` and no `update` cannot overwrite an existing tag | add a mirror-side check plus a periodic digest audit; consider a different registry |
| V4 | a client account cannot list or pull another client's repositories (`/v2/_catalog` included) | not acceptable: stop and re-plan (this is the phase-2 "registry ACL wrong" risk) |
| V5 | `docker login` + pull works through the platform's deploy.sh with the password on stdin | platform change |
| V6 | garbage collection after untagging frees disk, and never removes a tag still referenced | lower N or prune by hand |
| V4b | a client cannot fetch another client's blob or manifest **by digest through its own repository path** (Zot shares identical layers between repositories); cannot push, delete or tag; anonymous `/v2/` and `_catalog` are refused; a revoked password fails even on a session already logged in; `mirror` cannot read outside `edtech/`; a client slug `mirror` is refused | as V4: stop and re-plan |
| V7 | Zot can read more than one htpasswd file (so the mirror's hash can live where the ssh-worker cannot write) | accept the grant described in §2 |
| V8 | the exact hosts GHCR and the release-asset download redirect to | name them in D6 |

### 4.1 Results (the registry PR, 2026-12-08)

Run by `deploy/zot/check.sh` (backend/tests/registry_it) against a throwaway Zot v2.1.24 on 127.0.0.1, with
`deploy/zot/config.json` (GC every 5 s for the test) and the panel's real writer, `remote.registry`. The machine
could not pull from `ghcr.io` (no registry on the internet was contacted), so the checks ran the **same release's
binary** (`zot-linux-arm64`, sha256 checked against the release's `checksums.sha256.txt`) in a local container; the
image in compose.prod.yml is that release's non-root image, pinned by the digest GitHub lists for it.

| # | Result |
| --- | --- |
| V1 | **pass.** A new password was accepted 1.3 s after the write, and refused 1.4 to 1.6 s after the revoke, without a restart (Zot polls the file every second). D3 stands: per-deploy passwords. |
| V2 | **pass.** A client's rules applied 1.6 to 1.7 s after `config.json` was rewritten; archiving removed its rules and its account in 1.6 s. No restart. |
| V3 | **pass.** `mirror` (`read`+`create`) got 403 on pushing an existing tag with another digest and on every delete; a new tag was 201, and the old tag kept its digest. |
| V4 | **pass.** A client's `_catalog` lists `edtech/edtech-backend` and its own two repositories only; every path of another client's repositories (tags, manifest by tag and digest, blob) is 403. |
| V4b | **pass**, with one finding. Another client's layer and manifest digests answer 404 through every own path (frontend, dashboard and the shared backend), with `dedupe` on. A client's push, re-tag and delete are 403, on its own repositories too. Anonymous `/v2/`, `_catalog` and `tags/list` are 401. `mirror` gets 403 on pushing or reading outside `edtech/`, and its catalog lists `edtech/` only. `mirror` and every reserved name are refused by the writer and at client creation. **Finding:** a request with Zot's UI header (`X-ZOT-API-CLIENT: zot-ui`) gets a session cookie that **still works after the password is revoked** (up to its 2 h). The edge therefore drops that header and every cookie on the registry host; through the edge, a revoked password fails, with or without the header, and a cookie alone is 401 (checked). |
| V5 | **not testable here.** deploy.sh is the platform's; the check's `docker login --password-stdin` + pull part (`ZOT_TEST_DOCKER=1`) could not run: Docker Desktop's daemon cannot reach the host's loopback port, and pointing it elsewhere needs an insecure-registry change to the daemon. To run on the staging server before the first deploy (PHASES.md). |
| V6 | **pass.** Seven tags pushed to one repository with a client pinned to the oldest: retention removed the second oldest only, kept the pinned tag and the last 5, and GC removed that tag's own layer from the volume while the layer every tag shares stayed. Note: Zot's GC visits one repository per round (about 20 s apart in the test), so with many repositories a removal can take minutes; with `gcInterval` 1h that is fine. N = 5 stands. |
| V7 | **fail** (expected from Zot's source: `http.auth.htpasswd.path` is one string). `zot verify` refuses a config with two files. So the grant of §2 stands: the `mirror` hash is in the file the ssh-worker writes. Also, since the ssh-worker writes Zot's generated `config.json`, it could change the access rules: the same T6 grant, limited by P10. |
| V8 | **from docs, unverified until the mirror PR:** GHCR layers from `pkg-containers.githubusercontent.com` (with `ghcr.io`), release assets from `release-assets.githubusercontent.com` ([GitHub: self-hosted runner hosts](https://docs.github.com/en/actions/reference/runners/self-hosted-runners), "packages or containers" and "release assets"). No request was sent to `ghcr.io`. Recorded in decision 34. |

**Who writes `accessControl`:** the ssh-worker, under the same file lock as htpasswd (`remote.registry.sync_access`).
It generates Zot's whole `config.json` from `deploy/zot/config.json` (git) and the clients that are not archived, and
writes it only when it changed: when the ssh-worker starts (before Zot, which waits for it), when a client is added,
archived or restored (a task sent at commit by `fleet`, with no argument), and every 10 minutes (beat, which also
picks up pins). Consistent with V2: Zot reloads it without a restart. An archived client's htpasswd line goes with it.

**Retention (D4)** is expressed in full: the base policy keeps the 5 most recently pushed tags of every `edtech/`
repository, and the generated config puts in front of it, per repository, a policy that keeps by name every tag a
client is pinned to or one of its servers runs (Zot takes the first policy that matches a repository, and within it
the first tag rule that matches a tag). In a client's own two repositories it also keeps the derived tags
(`<version>-r<N>`, GAP 8b) of that client's pending and accepted rebuilds of those releases: an accepted rebuild's
images are what its servers pull, by digest, and Zot deletes an untagged manifest.

**Rate limit:** stock Caddy has no rate limiter (it is a plugin), so on a standalone server the limit is Zot's own (20
requests a second over all clients) plus a CPU cap of half a core on the zot container; on a shared server host nginx
also limits per address. A per-address Caddy limit needs a custom Caddy build (PHASES.md).

## 5. Decisions for the owner (recommendation in brackets)

- **D1. Where the registry runs.** [On the panel's VPS, as in §2.] Alternative: a separate small VPS, which isolates the
  registry from the panel but adds one server to run.
- **D2. Host name.** [`registry.panel.khatwahq.com`.] Any name works if its A record exists.
- **D3. Per-deploy password or static.** [Per-deploy, if V1 passes; otherwise the static fallback.]
- **D4. Retention.** [Keep the last 5 tags per repository, plus every tag that any client's pin or current version
  still needs.]
- **D5. Image integrity.** [Option B (P10), as SECURITY §4.4 recommends.] Decided separately, but it must be decided
  before the first live client.
- **D6. The mirror's outbound destinations:** `ghcr.io`, its layer-redirect host, and the release-asset redirect host
  (V8). [Yes, for the `worker` only, each named in the Q1 decision.]

## 6. Order of work once decided

1. The registry PR: Zot in compose.prod.yml, the Caddy site block, the config in git, the htpasswd writer in the
   ssh-worker, and tests V1–V8 (with V4b) on a throwaway Zot, and the reserved-slug check. **Built** (§4.1).
2. The mirror PR: `release.mirror` with skopeo, the mirror rules and their alerts. **Built** (SECURITY_AND_PERMISSIONS.md
   §4.3, "As built in the mirror PR"). V8's hosts stay as recorded: the PR sent no request to them; to confirm on the
   staging server.
3. 3f (deploy engine) uses both.

Nothing here touches a client server. The registry needs the panel's VPS to be live first.
