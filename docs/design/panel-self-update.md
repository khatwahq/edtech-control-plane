# Panel self-update: design note (decision 53)

A routine panel update today needs a root shell on the panel's server (RUNBOOK step 18). The aim: one Owner asks for
"update to commit X" in the panel, a different Owner approves it (both with step-up), and the server runs the existing
`deploy/scripts/update.sh X`. The only new root code is a small dispatcher.

**Built so far: the host side, preview only.** It cannot change what is deployed. Nothing installs it by itself, no
container mounts its folders, and the panel has no code for it yet.

## 1. Transport

A spool folder and a systemd path unit: no new listener, no sshd change, and the run is a systemd job, so it survives
the panel's own containers restarting.

| Path | Owner, mode | Use |
|---|---|---|
| `/var/lib/cp-update/inbox` | uid 10871, 0700 | requests, written by the worker only |
| `/var/lib/cp-update/taken` | root, 0700 | a request is moved here before it is looked at |
| `/var/lib/cp-update/outbox` | root, 0755 | `<id>.status`, `<id>.result`, `<id>.log`, each 0644; read-only for the worker |
| `/var/log/cp-update` | root, 0700 | the full output of each dry run |

uid 10871 is the image's `cpworker` user. No service runs as it yet; wiring the worker (that uid, the two mounts) comes
with the panel's side. `web` never gets either mount.

## 2. The request grammar (the whole interface)

One line of at most 128 bytes per file:

```
v1 <id> preview <to>
v1 <id> run <from> <to>
```

`<id>` is 32 lower-case hex characters, `<from>` and `<to>` 40 each. There are no flags, paths or values. A file whose
name starts with "." is a write in progress: write there, then rename. Anything else is deleted and logged (`rejected`).

## 3. What the dispatcher checks itself

In this order, before `update.sh` runs, so they hold even if a later `update.sh` is weaker:

1. The checkout and the folder holding it are root's and writable by nobody else. Otherwise no git command runs in it.
2. `git fetch origin`, hooks and fsmonitor off.
3. `<to>` is on `origin/main`, **and on its first-parent chain**: a commit from inside a merged branch was never the
   reviewed state of main.
4. `<to>` **contains HEAD**. "Not an ancestor of HEAD" is not enough: an old side commit passes that.
5. For `run`: HEAD is `<from>`, the commit the Owners saw.
6. The tracked tree is clean.
7. The owner signed exactly `<to>` with the release key (panel-release-signing.md).

Then `env -i` (only `PATH` and `LC_ALL`) and `update.sh --dry-run <to>`. Refusal codes in the result: `unsafe_checkout`,
`fetch_failed`, `unknown_commit`, `not_on_main`, `older_than_current`, `stale_request`, `dirty_tree`, `unsigned_release`,
`preview_failed`, `not_supported` (every `run`, for now). A replayed id is ignored.

## 4. The result of a preview

JSON: the running commit and its title, main's tip, the merged pull requests between them, new migrations per app, names
of settings that `deploy/env.example` at `<to>` has and `deploy/.env` lacks (names only), changed files under
`deploy/nginx/` and `deploy/host/`, the dry run's exit code and the dispatcher's sha256. The `.log` beside it holds only
the lines the deploy scripts write themselves: other output (a docker compose error can quote a line of `deploy/.env`)
stays in the root-only log.

Limits: 5 files in the inbox (extras deleted), one dispatcher at a time, 50 results and 200 logs kept, and systemd start
limits. A flood stops the watch until root runs `systemctl reset-failed cp-update.path cp-update.service`.

## 5. Threat model: a compromised panel

Assume code execution in every panel container that is given the mounts, plus database writes.

- It **can** ask for previews and, once `run` exists, forge both approvals and update to any newer tip of main at a time
  of its choosing.
- It **cannot** run a command, script, path, flag or environment value as root, run code that was not main's tip, or go
  back to an older commit.
- The trust root stays GitHub `main`: whoever can merge there gets root on the server at the next update, with or
  without this feature.
- The second Owner's approval guards against mistakes and one stolen session. **It is not a boundary against a
  compromised panel**: the host cannot check a second factor.

## 6. Install (once, by hand, not part of any update)

After the server's owner agrees, from the root-owned checkout:

```sh
cd /opt/control-plane && deploy/host/install-cp-update.sh
```

It prints the sha256 of the three files it installs. It refuses if a host account already has uid or gid 10871, if Docker
remaps user namespaces, or if anyone but root can change the checkout. Updates never replace the installed dispatcher.
Do not install it before the panel side exists: until then it has no caller.

## 7. Next

1. Panel side: the request and approval records, step-up, audit, the worker writing requests and reading results.
2. `run` mode: dry run, then run, a status per step, and a host-side Telegram line a compromised panel cannot suppress.
   The unit's `ReadWritePaths` must then cover the backup folder and whatever the build writes.
3. The Settings page.

Later, each its own decision: code-only rollback, a signed release tag checked on the host, a minimum age since merge.
