# Break glass: operating without the control plane

Use this when the control plane is **down**, **suspected compromised**, or a deploy is `needs_human`. It relies only on
what each teacher server already has (platform:SERVER_CONTRACT.md §2.2, §7; platform:IMAGE_ACCESS.md (b);
platform:DEPLOY_SCRIPT.md). Nothing here needs the control plane, and no password is typed anywhere except the server's own
prompt.

## 1. What keeps working without the control plane

| Capability | Without the control plane? | Why |
| --- | --- | --- |
| teacher sites serving students | yes | no runtime dependency on the control plane |
| nightly + off-site backups | yes | cron on each server. With P2, a failed status-file write must not fail the backup |
| human root access | yes | `deploy` user (key or password) + tmux + `sudo -i` |
| deploying a release | yes, by hand | `deploy.sh vX.Y.Z < /dev/null` with locally loaded images (§2) |
| rollback | yes | deploy.sh's automatic rollback, or a re-run of the previous version |
| images | yes | GHCR + `release.json` from the platform repo, pulled on the owner's machine |
| monitoring, alerts, registry, audit, panel deploys | **no** | they are the control plane. Use an external uptime check meanwhile |

**Kept offline** so this works when the control plane is gone: a **fleet inventory** (per server: slug, IP, SSH port, host key
fingerprint, edtech-ops key fingerprint, `APP_DIR`, `BACKUP_DIR`, `REGISTRY_HOST`). It is exported weekly by the control plane
as a file the owner stores in the password manager. It holds no secrets.

## 2. Deploy by hand

On the owner's machine (logged in to GHCR; the credential stays there):

```bash
V=vX.Y.Z; S=<slug>; R=<REGISTRY_HOST of that server, from the inventory>
gh release download "$V" -R <owner>/edtech-platform-fullstack -p release.json
for app in backend frontend dashboard; do
  ref=$(jq -er --arg app "$app" --arg s "$S" '(.images.backend, .images.clients[$s][]) | select(.app == $app) | .ref' release.json)
  docker pull --platform linux/amd64 "$ref"        # pulling by digest: Docker refuses content that does not match it
  name=${ref%@*}; docker tag "$ref" "$R/${name##*/}:$V"
  docker image inspect -f '{{.Id}} {{json .Config.Labels}}' "$R/${name##*/}:$V" >> "$S-$V.ids"
done
docker save "$R/edtech-backend:$V" "$R/edtech-frontend-$S:$V" "$R/edtech-dashboard-$S:$V" -o "$S-$V.tar"
shasum -a 256 "$S-$V.tar"; cat "$S-$V.ids"
scp "$S-$V.tar" "$S-$V.ids" deploy@<server>:
```

What this can and cannot verify. The `digest` in `release.json` is the **manifest** digest. `docker image inspect .Id` is the
**config** digest, a different value, and `docker load` drops `RepoDigests`, so the manifest digest **cannot** be checked on the
server. The chain that holds instead: the Mac pulls by digest (Docker verifies it); the Mac records each image ID and its labels
(`.ids`); the tar's sha256 is compared on both ends; on the server the loaded image IDs and labels must equal the `.ids` file.
This is the check the first client's onboarding used. Caveat (**unverified** per Docker version): with Docker's containerd image
store (a Docker Desktop option), `.Id` on the Mac may be the manifest or index digest rather than the config digest, so it will
not equal the server's. Then the IDs cannot be compared; rely on the tar hash and the labels, and say so in the deploy log.

On the server: `ssh deploy@<server>`, `tmux new -s root-<date>`, `sudo -i` (the owner types deploy's password), then:

```bash
sha256sum /home/deploy/<slug>-<V>.tar          # must equal the Mac's hash; stop otherwise
docker load -i /home/deploy/<slug>-<V>.tar
for t in <the 3 tags, in the .ids order>; do docker image inspect -f '{{.Id}} {{json .Config.Labels}}' "$t"; done \
  | diff - /home/deploy/<slug>-<V>.ids && echo "IDs and labels match"   # stop on any difference
/usr/local/lib/edtech/deploy.sh <V> --dry-run < /dev/null; echo "dry-run exit $?"
rc=0; /usr/local/lib/edtech/deploy.sh <V> < /dev/null || rc=$?; echo "deploy exit $rc"
rm /home/deploy/<slug>-<V>.tar /home/deploy/<slug>-<V>.ids   # after the post-deploy checks
```

Read the exit code with WORKFLOWS.md §2.5. Exit 21: SERVER_CONTRACT §7 ("a human, manually"). When the control plane is back,
record the hand deploy. Until then it shows `degraded` (version mismatch), which is the intended signal.

## 3. Read and repair the version state by hand

In the root shell, in `APP_DIR`:

```bash
cat .deploy/current_version .deploy/previous_version 2>/dev/null
tail -n 5 .deploy/history.jsonl; tail -n 20 .deploy/deploy-log.jsonl
test -f .deploy/in_progress && cat .deploy/in_progress      # an interrupted switch
PLATFORM_VERSION=$(cat .deploy/current_version) docker compose -f docker-compose.prod.yml ps
PLATFORM_VERSION=$(cat .deploy/current_version) docker compose -f docker-compose.prod.yml exec -T django python /app/healthcheck.py --show
```

- **`in_progress` exists**: do not edit it or the version files. Run `deploy.sh <its target> < /dev/null`. deploy.sh finishes or
  rolls back the interrupted switch first (platform:DEPLOY_SCRIPT.md "Interruptions"). Exit 4 naming `in_progress` (corrupt) →
  stop and decide with the owner.
- **Version files disagree with what runs** (for example after a hand compose command): prefer a deploy.sh re-run of the version
  that should run, so deploy.sh writes the state. Write `current_version` by hand only with the owner's approval, and record it in
  the deploy log.
- **Re-tag** (the registry host changed or is gone, and the images of the current and previous versions must keep their names):
  for each of the 3 repositories and each of `current_version` and `previous_version`:
  `docker tag <old REGISTRY_HOST>/<repo>:<v> <new REGISTRY_HOST>/<repo>:<v>`. Then change `REGISTRY_HOST` in `.env`, and check
  `PLATFORM_VERSION=$(cat .deploy/current_version) docker compose -f docker-compose.prod.yml config -q`. The automatic rollback needs the
  previous version under the new name too.

## 4. Revoke every control-plane key across the fleet

When the control plane is suspected compromised. For **each** server in the offline inventory (≈ 5 min each):

1. `ssh deploy@<server>` (check the host key against the inventory), tmux, `sudo -i`.
2. `rm -f /var/lib/edtech-ops/.ssh/authorized_keys`. The setup script cannot write an empty key list
   (platform:SERVER_CONTRACT.md §2.1, "Revoking").
3. `grep -c . /root/.ssh/authorized_keys 2>/dev/null` and remove any leftover bootstrap key line (comment `cp-bootstrap-…`).
   Also used alone when `bootstrap.sh close` never succeeded before the 24 h deadline, so the control plane destroyed the private
   key with the public line still installed (WORKFLOWS.md §4, "Close order").
4. `journalctl -t edtech-ops --since "<incident start>"` and the auth log: list every accepted `deploy` and note it.
5. Check `.deploy/current_version` against what the business expects; if a release you did not approve was deployed, run §2
   with the right version.

Then, off the fleet: rotate the GitHub webhook secret, revoke the GitHub App key and any GHCR credential, rotate the Telegram bot
token and SMTP password, stop Zot (or remove all accounts), and revoke every server's report token, issuing a new one when the server is
reinstalled. Rebuild the control plane from a clean image and a backup taken before the incident, with **new** KEKs and new
per-server keys. Then re-install access with §5 for each server.

## 5. Manual edtech-ops setup (key rotation, onboarding an existing server, file updates)

SERVER_CONTRACT §2 says edtech-ops is "created only by `edtech-ops-setup.sh`, run by the control plane's bootstrap, never by
hand". In practice the same script must also be run by the owner for key rotation, the first client's onboarding, deploy.sh updates
and re-installs after §4. "Never by hand" should read: **never edited by hand; changed only by running the setup script**, by the
bootstrap or by the owner in the tmux root shell (OPEN_QUESTIONS.md Q5). Steps:

1. In the control plane (`servers.manage`): download the bundle (setup script, deploy.sh, dispatcher from the tag) and the
   server's edtech-ops **public** key. Note the sha256 values it shows.
2. Copy both to the server (`scp … deploy@<server>:`), open the tmux root shell, compare each `sha256sum` with step 1.
3. `install -o root -g root -m 0755 deploy.sh edtech-ops-dispatch /usr/local/lib/edtech/` if they are new, then
   `bash edtech-ops-setup.sh --pubkey cp-<slug>.pub --app-dir <APP_DIR> --backup-dir <BACKUP_DIR> --from <cp IP>`
   (the first client: `--app-dir /opt/<client-slug> --backup-dir /root/backups`). Read its `changed:` summary.
4. From the control plane: `deploy <current> --dry-run` → exit 0, and the `id` check → 126. Record the file hashes
   (`ServerFileSet`, source `manual`). For a rotation, the control plane then destroys the old key.
5. Remove the copied files; `exit`; `tmux kill-session`. Record it in the deploy log.

## 6. Test plan (what the design promises to keep working)

| Promise | Test | When |
| --- | --- | --- |
| hand deploy (§2) works with no control plane | on the internal staging server with the control plane stopped, deploy the next release by hand; exit 0; then the control plane shows `degraded` and accepts the record | phase 3 acceptance, then every 6 months |
| state reading and an interrupted switch (§3) | on the platform's throwaway server: kill a deploy after `switch`; follow §3; the re-run recovers | phase 3 (reuses the platform's interruption tests) |
| fleet key revocation (§4) | on the staging server: revoke, then show the control plane's dry-run fails (permission denied) and the timing per server | phase 3, then yearly |
| manual setup (§5) | rotate the staging server's key with §5; dry-run 0 with the new key, refused with the old one | phase 3, then yearly |
| backups without the control plane | stop the control plane for a night; the nightly and off-site backups exist and a missing panel did not fail them (P2) | after P2 |
| offline inventory is current | compare the latest export with the control plane's server list | monthly drill |
