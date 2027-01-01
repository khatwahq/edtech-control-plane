# Handoff: one page for the next session

Read this first. Then open only the document that a row names. This repository is public: no client names, prices,
addresses of servers, or secrets in code, tests, docs, commits or pull requests.

## What this is
The control panel: clients, sales, money, and the servers that run each client's platform. It deploys releases to those
servers over SSH and signs each client's list of modules. The platform itself is another repository. **No client's site
needs the panel to run.**

| Part | Where |
| --- | --- |
| API, Django 5.2, Python 3.13, PostgreSQL 17 | `backend/`, one app per subject. Apps use each other only through `services` and `models` |
| Background work | `worker` (default), `ssh-worker` (the only one that opens SSH), `signer` (the only one that signs), `beat` (the clock) |
| Deploying to clients | `backend/deployments/`; the SSH side is `backend/remote/` |
| The panel's own server | `deploy/`: compose files, `RUNBOOK.md`, `RUNBOOK-shared-server.md` (behind another nginx), `RESTORE.md` |
| Why things are as they are | `docs/DECISIONS.md`; rules in `docs/SECURITY_AND_PERMISSIONS.md` |

## Tests, fast
Once: `cd backend && python3.13 -m venv .venv && . .venv/bin/activate && pip install --require-hashes -r requirements/base.txt -r requirements/dev.txt`,
and a throwaway database:

```sh
docker run -d --name cp-test-pg -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_USER=control_plane -e POSTGRES_DB=control_plane -p 127.0.0.1:55440:5432 postgres:17
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55440 POSTGRES_PASSWORD=unused
```

The three commands that matter, in `backend/`:

```sh
pytest tests/<app you changed> -q --create-db                    # minutes
ruff check . && ruff format --check . && lint-imports            # seconds
pytest tests/guards -q --create-db                               # 1 to 2 minutes: the house rules
```

Changed a model? `DJANGO_SETTINGS_MODULE=config.settings.test python manage.py makemigrations <app> -n <name>`. The full
suite is long: let CI run it, in three parts. Only one test run at a time per database name; for a second one set
`POSTGRES_DB` to another name.

## Releasing the panel
The panel has no tags. A release is a commit on `main` with every CI job green.

1. Merge with `gh pr merge <n> --merge --match-head-commit <sha>`, so that what was reviewed is what goes in.
2. Rehearse on a copy of the production data: restore a backup into a throwaway stack, migrate, look.
3. On the panel's server, in tmux, as root: `deploy/scripts/update.sh --dry-run <full sha>`, then without `--dry-run`. It
   makes a backup first and stops at the first failure. Its last line says how it ended; the exit codes are in its header.
4. Going back is by hand (`deploy/RUNBOOK.md` step 18, "To go back"), and only while nothing new depends on the new version.

A client's platform is released by the other repository: a tag signed by the owner. Here it is checked, its images are
copied to the panel's registry, and it is deployed from the client's page.

## Hard rules
- Production, passwords, tags and keys are the owner's. A session never opens SSH to a real server.
- Never `down -v`, never delete a volume, never restore a database over a live one, never migrate backwards.
- Never change `SSH_KEK`, `SIGN_KEK` or `DATA_KEK` in `deploy/.env`: what they encrypt can then not be read any more.
- Nothing may delete audit events, usage, sales, behaviour or agent reports. No cleanup, no expiry.
- No secret in code, logs, errors or answers. No exception for the secret scan: rename, or build the value in the test.
- A guard that fails is right until proven otherwise. The markers `# guard: unscoped-ok: <reason>` and
  `# guard: not-a-secret: <reason>` are for reviewed cases; never restructure code to get past a guard.
- `deploy` on a client's server never gets passwordless sudo and never joins the `docker` group.
- A lost answer from a server is "not known", never "failed" and never "done". A read decides.
- Every new alert kind, audit event or error code gets its English and Arabic words in the same pull request.
- Force push and history rewrite: never.

## Switched off on purpose
All are lines in `deploy/.env`, explained in `deploy/env.example`. Empty means off.

| Switch | What it does | Before switching on |
| --- | --- | --- |
| `LEARNING_RECEIVER_ENABLED` | daily learning figures from a client | also a switch per client; the client has to agree first |
| `SALES_RECEIVER_ENABLED` | sales reports from a client's platform | the platform must send them |
| `VIDEO_LIBRARY_ENABLED` | makes a client's video library | **never tried against the real service.** First a test library, never a live client |
| `VIDEO_BILLING_ENABLED` | reads video usage and cost | its read-only key; RUNBOOK 16c |
| `PANEL_SELF_UPDATE` | the update button | leave it off: decided against for now |

## The ten most likely problems
| You see | Look at |
| --- | --- |
| The panel does not open | `docker compose ... ps` on its server, then the logs of `edge` and `backend`. RUNBOOK step 21, or step 19 of the shared one. Sites are not affected |
| A deployment has no clear end | its page, the last steps. **Do not press Deploy again.** `backend/remote/deploy_jobs.py`, `docs/BREAK_GLASS.md` §3 |
| Deploy is refused | the code under the message says why (`docs/SECURITY_AND_PERMISSIONS.md`); mostly the features file, a busy server, or an unconfirmed host key |
| A client's modules file is about to end | the client's page, Features. Renewal runs hourly from 10 days before the end; if it fails: the `signer` log, then the alert's text |
| "Stale" or "silent" server | the agent on that server, or the report host's certificate. `docs/design/monitoring-agent.md` |
| A change to contact or payment details is "not known yet" | wait for the next read, then look at the site's own payment page. `backend/deployments/site_changes.py` |
| A release cannot be fetched or copied | the GitHub token's last day, then `deploy/RUNBOOK.md` 18b |
| No mail or Telegram message | `EMAIL_*` and `TELEGRAM_*` in `deploy/.env`, then RUNBOOK step 14 |
| The nightly backup is old | `/var/backups/control-plane` and RUNBOOK step 16 (exit codes) |
| A test passes alone and fails in CI | a guard, the audit's lock order (`LockOrderViolation`: put the work in `audit.batch()`), or Python other than 3.13 |
