# Panel self-update: the signed release (decision 53)

The dispatcher takes a commit, for a preview or a run, only with the owner's signature of **exactly that commit**.
Otherwise the request ends `refused` with `unsigned_release`. Self-update itself stays off (panel-self-update.md).

The panel repository publishes no release of its own, so this is the whole artifact:

| Thing | Value |
| --- | --- |
| Key | the client releases' Ed25519 key (`ssh-keygen -Y sign` / `-Y verify`). No new key |
| Namespace / identity | `edtech-panel-release-v1` / `edtech-panel-release` (clients: `edtech-release-v1` / `edtech-release`) |
| Signed message | two lines, each ending in a newline: `edtech-panel-release-v1` and `commit <40 lower-case hex>` |
| Where the signature lives | a tag `panel-release/<the same 40 hex>` on origin that points at the signature itself (a blob) |
| Public key on the panel's host | `/etc/cp-update/release_signers`, root, 0644, one line. Never taken from the checkout |

The namespace is part of what SSH signs, so a client release signature does not verify here, and a panel signature does
not verify on a client server.

## What the host does

After its other checks (panel-self-update.md §3), the installed dispatcher:

1. reads the pinned file: root-only, in a root-only folder, exactly the one line below;
2. fetches that one tag from origin (a tag removed from origin refuses, whatever was fetched before);
3. requires a blob of at most 16384 bytes;
4. builds the two-line message from the requested commit and runs `ssh-keygen -Y verify`.

Any failure is `unsigned_release`. Everything used for the check (the dispatcher, the pinned key, `ssh-keygen`, `git`)
is on the server before the update; nothing from the requested commit is read or run for it.

## Once: pin the public key (the owner, on the panel's server, as root)

Take the public line of the release key (`ssh-ed25519 AAAA...`), from your own copy. Then:

```sh
install -d -m 0755 /etc/cp-update
printf 'edtech-panel-release namespaces="edtech-panel-release-v1" ssh-ed25519 %s\n' 'PASTE_THE_AAAA_PART' \
  > /etc/cp-update/release_signers
chmod 0644 /etc/cp-update/release_signers
awk '{ print $3, $4 }' /etc/cp-update/release_signers | ssh-keygen -lf -    # compare with the key's fingerprint
```

## Every panel release: sign one commit (the owner only)

On a computer **where no AI coding tool runs**, never on a server and never in CI. You need a clone of this repository
and the private release key from your backup. macOS or Linux (on Windows use Git Bash).

```sh
cd edtech-control-plane
git fetch origin
COMMIT=$(git rev-parse origin/main)      # or the full hash of the merge on main that you mean to release
git log -1 --stat "$COMMIT"              # read what you are about to release, and that CI passed on it

WORK=$(mktemp -d) && chmod 700 "$WORK"
# save the private key from your backup as "$WORK/release_key", then:
chmod 600 "$WORK/release_key"
printf 'edtech-panel-release-v1\ncommit %s\n' "$COMMIT" \
  | ssh-keygen -Y sign -f "$WORK/release_key" -n edtech-panel-release-v1 > "$WORK/release.sig"

# check it as the server will
ssh-keygen -y -f "$WORK/release_key" \
  | awk '{ print "edtech-panel-release namespaces=\"edtech-panel-release-v1\"", $1, $2 }' > "$WORK/signers"
printf 'edtech-panel-release-v1\ncommit %s\n' "$COMMIT" \
  | ssh-keygen -Y verify -f "$WORK/signers" -I edtech-panel-release -n edtech-panel-release-v1 -s "$WORK/release.sig"

BLOB=$(git hash-object -w --no-filters "$WORK/release.sig")
git push origin "$BLOB:refs/tags/panel-release/$COMMIT"
rm -rf "$WORK"                            # the key leaves this computer again
```

Then check for the update in the panel. To sign the same commit again (a bad upload), delete the tag first:
`git push origin ":refs/tags/panel-release/$COMMIT"`.

## Limits

- The signature says the owner released this commit. It covers that commit's tree and history (git's SHA-1 names, with
  git's collision detection), so also every merge between the running commit and it.
- There is no revocation list. Deleting the tag stops the host from taking that commit, but anyone who can push tags and
  kept a copy could put it back. The host never goes to an older commit; a leaked key means a new key, pinned again.
- Root on the server can still run `update.sh` by hand: that path does not check the signature. This is deliberate,
  as the break-glass way in.
- When `run` is built: it must verify the signature again immediately before the checkout, and check out that commit
  by its SHA, never by a branch or tag name. A preview's check is not enough.
- A host whose dispatcher was installed before this check keeps the old one: run `install-cp-update.sh` again.
