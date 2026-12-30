# Development

Local development only. No server, no deploy, no real secrets: `.env` holds values you generate yourself and is never
committed (`.env.example` has placeholders only).

## Run

```sh
cp .env.example .env && docker compose -f docker-compose.dev.yml up --build
```

`.env.example` works as-is for a local throwaway database (set `POSTGRES_HOST_PORT` if 5432 is taken). Its values are
clearly fake placeholders that `prod.py` refuses; replace them if the machine is shared.

**Phase 1 PR 2 changes the user model** (`accounts.StaffUser` from the first migration). Reset an older dev database
once, and copy the new `DATA_KEK` placeholder into your `.env`:

```sh
docker compose -f docker-compose.dev.yml down -v      # drops the dev database volume
grep DATA_KEK .env.example >> .env                     # or: cp .env.example .env
docker compose -f docker-compose.dev.yml up --build
docker compose -f docker-compose.dev.yml exec backend python manage.py create_owner --email you@example.test --name You
```

`DATA_KEK` must be 32 random bytes, urlsafe base64 (the dev placeholder in `.env.example` qualifies). A missing or
malformed value stops `runserver`, `migrate` and `manage.py check` with `vault.E001` and a hint (the value is never
printed). Generate one with
`python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"`.

RBAC migration 0003 preserves assignment dates and grantors while enabling multiple roles.
Accounts migration 0005 marks every existing account as activated. Other staff join by invitation (`POST /api/users/`);
in development the invitation email, link included, is printed to the backend console like every other email.
Run `python manage.py make_owner --email <email>` to replace an active, TOTP-enrolled staff user's roles with Owner.
Use `python manage.py remove_owner --email <email> --role <name>` or `--no-role` to demote an Owner.
The last active Owner must remain. Dev Compose starts Celery beat. Its five-minute sweeps record grant expiry
and send suspension-return notices. Authorization reads the timestamps on each request.

`DATA_KEK_ID` defaults to 1 and fits the TOTP key-version column (1–32767). During rotation, increment it and list previous keys in `DATA_KEK_RETIRED`
as comma-separated `id:urlsafe-base64-key` entries. See SECURITY_AND_PERMISSIONS.md §3 before retiring a key.

`create_owner` asks for the password twice and refuses when an active Owner exists. Open the single-use link printed
on the host terminal and enter your email and password. Enrol the authenticator and save the recovery codes shown once. In development every email (password-reset
and enrolment links included) is printed to the backend console, and only there.

Every port is bound to `127.0.0.1`. The SPA (Vite, port 5173) proxies `/api/` to Django (port 8000), so the browser
sees one origin and there is no CORS (SECURITY_AND_PERMISSIONS.md §2). Session and CSRF cookies are `__Host-` and
`Secure`; Chrome and Firefox accept them on `http://localhost`, Safari does not.

`DJANGO_DEBUG` is off unless `.env` sets it to `true`. Settings: `config/settings/{base,dev,test,prod}.py`; `prod.py` refuses to
start with DEBUG on, a missing or placeholder secret key, no hosts or a wildcard host.

### Status pages demo (`seed_status_demo`)

The status pages (`/fleet/status` and a server's "System status") need monitoring data. In development,
`seed_status_demo` writes a demo fleet: six invented clients and eight servers (`demo-*`, addresses in the TEST-NET
range), in these states: healthy, warnings, down, maintenance, agent silent, a failed backup and planned. They come with
48 h of reports, 30 days of hourly rollups, a year of daily uptime, slowest routes, backups, a maintenance window and
the open alerts that go with them.

It also fills the business pages (`/business` and a client's business page). Each demo client's business source is set
by the app's own rule (`fleet.services.settle_business_source`, audited as `client.business_source_changed` by the
system), since the beat that runs the rule is not started for the demo. Every client with a source then gets 30
Africa/Cairo days of business numbers from it: student totals that grow by each day's registrations, active students,
orders per currency, watch hours, exam attempts, answers and actions, with fewer on the Friday and Saturday weekend and
the newest day counted so far. One client, Foxglove Classes, has two servers in service and none chosen, so its
business page shows the "no business source" warning and no numbers. A source chosen by hand during a demo is undone
by the next run.

It refuses unless `DJANGO_DEBUG=true` and the settings are not `prod`. It creates no user and no password, so sign in
with your own account (any role that holds `servers.view`, and `clients.business_metrics` for the business pages).

Every demo client and server is marked: its notes hold the demo's fixed note (`monitoring.demo.MARK`). Running it
again replaces only marked rows. Before it writes anything, it checks the demo's client slugs and domains and its
server labels. If a row has one of them without the mark, the command exits with an error that names the row and
writes nothing. Rename or remove that row first. Editing a demo row's notes removes the mark, and the demo then
leaves that row alone.

Start the stack **without the worker and beat**: their probe cycle would check the demo addresses, fail, and mark
every demo server unknown within a minute.

```sh
docker compose -f docker-compose.dev.yml up -d postgres redis backend frontend
docker compose -f docker-compose.dev.yml exec backend python manage.py seed_status_demo            # once
docker compose -f docker-compose.dev.yml exec backend python manage.py seed_status_demo --follow   # or: keep it live
```

`--follow` adds one report a minute to the reporting servers until Ctrl-C, so "last check" and the 24-hour charts stay
current. Without it the values go stale after three minutes, which also shows the stale badges. The business numbers
stay as seeded either way: run the command again (on a later day, say) to move them on.

### Panel demo seed (`seed_panel_demo`)

**LOCAL ONLY. Never run it, or the browser sweep below, against the shared host or any production panel.**

`seed_panel_demo` fills every page and tab of a local panel with realistic, made-up data, so no demo shows an empty
table, chart, list or tab. Run it after every demo refresh. It is idempotent: a second run creates nothing new.

- It refuses unless `DJANGO_DEBUG=true` and the settings are not `prod` (the guard of `seed_status_demo`). It writes
  nothing then. There is no flag to override this.
- It acts as the demo Owner that already exists: the Owner named by `DEMO_OWNER_EMAIL`, or else the first active
  Owner. It only reads that Owner: no password, TOTP or role is created or changed. With no Owner, it says how to
  create one and writes nothing.
- It writes only rows it created. Each one has a reserved name or key (`Sample …`, `sample-srv-…`,
  `demo-seed-staff…@example.test`, `DEMO-SEED-…`) and a mark the seed sets itself (a note, or its audit tag). Any
  other row with the same name is left alone and listed in the command's output. It never changes the finance
  Settings, the invoice and credit note counters or the release poll's state.
- Its live clients get a go-live day some months back, once (an older demo gets them on its next run). Reports count a
  client from that day on; the clients in UAT and the internal one have none and are in no total.
- It runs `seed_status_demo`'s fleet, then adds clients, servers with a cost history, releases, feature packages,
  finished deployments, roles and five staff users, leads, follow-ups, the pipeline, contracts, payments and
  invoices: a draft, one overdue a day (the "invoice overdue" warning, for `finance.view` holders and Owners) and one
  overdue past the proposal days (the suspension proposal, for Owners only). The first client's finance page has
  every kind on its Invoices and Payments tabs: also an issued invoice with a credit note (its own reserved number,
  never the panel's counter), a void one, a refund, and a reversed payment with its reversal. Sample Client 03 (uat) gets a release to
  offer (v1.9.0, its images rows written by the seed) and its server `sample-srv-03` in service with no agent, so its
  deploy dialog shows the "no monitoring agent" warning. Sample Client 04's Features file tab shows a move from the
  Mac key to the panel's key part way through (GAP 7): a made-up rotation with a FAKE signature, its paired file and a
  delivery whose answer was lost, written directly (no signer key in a local demo). For the revenue dashboard (PR F8) it adds
  12 months of issued invoices (`DEMO-SEED-H…`), each seed server's cost per month and a made-up exchange rate
  (EUR to EGP) for each of the 12 closed months but one, which shows "No rate". One of them is paid and one partly paid (payments
  linked to them). The daily overdue sweep will later mark the other past-due ones overdue and raise their alerts, as it
  would for real ones. The names are `Sample …`, emails `@example.test`, phones `+20 100 000 0xxx`, domains
  `*.example.test`, and addresses come from the documentation ranges.
- It writes through the apps' own services, so the audit log fills itself. It opens one session for the Owner and
  revokes it at the end. The module docstring of `monitoring/panel_demo.py` lists the few direct writes and what is
  not seeded (a monthly-report conflict, a features file signed by the signer, a suspended client). One lead, `Sample Prospect 19`,
  is converted through the conversion service into the seed's client `sample-client-06` (PR C6).
- The onboarding part starts a wizard for Sample Client 03 and finishes its Brand step with a logo and favicon.
  The draft's legal name, `Sample Brand Demo LLC`, is its ownership mark.
- The expenses part adds eight made-up vendors (every way of billing, with due days) and their expenses, two for a
  vendor with a due date. A vendor's note is its mark; amounts and exchange rates are invented.
- For a look at the Alerts page as someone other than the Owner: `demo-seed-staff3@example.test` (role
  `Sample Finance`, with `finance.view`) and `demo-seed-staff4@example.test` (`Sample Support`, without it) are
  invited, not activated. Open their invitation link from the backend's console mail and set them up yourself.

```sh
docker compose -f docker-compose.dev.yml exec backend python manage.py seed_panel_demo
```

**Seed coverage.** `backend/tests/demo_coverage.json` maps every route of `frontend/src/app/router.tsx`, and every tab
on its pages, to the API reads that fill them. In CI, `backend/tests/test_demo_seed.py` seeds an empty database and
checks that each read returns at least one row. A route with no entry in the map fails the test. So a new page ships
with its seed, or with a written exemption in the map.

**Browser sweep (not in CI).** `frontend/scripts/demo-seed-coverage.mjs` opens every page and tab in the map, in a
headless Chrome on your machine. It lists each page that shows the panel's empty state, a "No …" text or a table
with no row, and exits 1 if it finds any. It refuses any `--base` that is not this machine. Sign in to the local
panel, then copy that tab's cookie header (DevTools → Application → Cookies) into `PANEL_COOKIE`, and its
`navigator.userAgent` into `PANEL_USER_AGENT` (a session is bound to its browser):

```sh
cd frontend
PANEL_COOKIE='__Host-cp_session=…' PANEL_USER_AGENT='Mozilla/5.0 …' node scripts/demo-seed-coverage.mjs --base http://localhost:5177
```

It needs Chrome (`CHROME_PATH` overrides where to find it) and no npm package.

## Production compose versus development compose

| | `docker-compose.dev.yml` (your machine) | `deploy/compose.prod.yml` (the server, deploy/RUNBOOK.md) |
| --- | --- | --- |
| configuration | `.env` from `.env.example` (fake placeholders) | `deploy/.env` from `deploy/scripts/generate-secrets.sh` (real random secrets, 0600, server only) |
| settings | `config.settings.dev` (console email) | `config.settings.prod` (SMTP, HTTPS redirect, HSTS, `check --deploy` clean) |
| backend | `runserver`, source mounted, migrates on start | gunicorn (`GUNICORN_WORKERS`, default 3), image `target: prod`, read-only filesystem, migrated by hand (RUNBOOK) |
| frontend | Vite dev server on 5173, proxies `/api/` | the SPA image (nginx, CSP with nonce) behind the edge |
| TLS and HSTS | none (`http://localhost`) | Caddy edge: automatic certificate, HTTP→HTTPS, HSTS, optional IP allowlist |
| ports | every service on `127.0.0.1` (postgres, redis, 8000, 5173) | only the edge: 80 and 443; postgres and redis on an internal network |
| hardening | none | non-root everywhere, `no-new-privileges`, no capabilities, memory limits, log rotation, healthchecks |
| backups | none | `deploy/scripts/backup.sh` daily from cron; restore by hand (deploy/RESTORE.md) |

Never point the dev compose at production data or the prod env file, and never copy `deploy/.env` off the server except
to the owner's offline password manager. Shell scripts under `deploy/` must pass `shellcheck` (CI does not run it; run
`docker run --rm -v "$PWD:/mnt:ro" -w /mnt koalaman/shellcheck:stable deploy/scripts/*.sh deploy/postgres/*.sh deploy/smoke/*.sh deploy/host/*.sh deploy/host/cp-update-dispatch`).

### Two deploy modes

The same images and `deploy/compose.prod.yml` serve both; the mode is which compose files are named and `PANEL_MODE` in
`deploy/.env` (read by `backup.sh` and `check-env.sh`).

| | **standalone** (`deploy/RUNBOOK.md`) | **proxy** (`deploy/RUNBOOK-shared-server.md`) |
| --- | --- | --- |
| when | a server for the panel alone | a shared server whose own nginx already owns 80/443 |
| compose | `-f deploy/compose.prod.yml` | `-f deploy/compose.prod.yml -f deploy/compose.proxy.yml`, every time |
| project, networks, volumes | `control-plane`, `control-plane_*` | `control-plane-panel`, `control-plane-panel-{web,data,egress}`, `control-plane-panel_*` |
| TLS, certificate | the edge (Caddy, Let's Encrypt), `deploy/edge/Caddyfile` | host nginx + certbot `--nginx`, `deploy/nginx/panel.conf.template`; the edge runs `deploy/edge/Caddyfile.proxy`, plain HTTP |
| published | `0.0.0.0:80`, `0.0.0.0:443` | `127.0.0.1:${PANEL_LOCAL_PORT:-8090}` only |
| proxies before gunicorn | 1 (the edge): `DJANGO_NUM_PROXIES` unset = 1 | 2 (nginx, the edge): the proxy file sets `DJANGO_NUM_PROXIES=2` |
| edge trusts `X-Forwarded-*` from | nobody | only the `web` network's gateway (`PANEL_WEB_GATEWAY`, default 172.30.247.1): the host side of the loopback port |
| `PANEL_MODE` | empty or `standalone` | `proxy` |

Everything else (the hardening, the limits, postgres and redis unpublished, the headers, backups, restore) is the same.
Proxy mode's chain and why a client cannot choose its address: SECURITY_AND_PERMISSIONS.md §2, "Shared server".

**Smoke test of proxy mode** (a machine with Docker Desktop; never a server): `deploy/smoke/smoke-proxy.sh` builds and
starts the proxy-mode stack with throwaway secrets, puts an nginx container running the real site template (plus the
HTTPS listener certbot would add, with a self-signed certificate) in front of it, and checks: only
`127.0.0.1:<port>` is published; HSTS, CSP, `nosniff` and `Referrer-Policy` appear once over HTTPS; two simulated
clients that forge `X-Forwarded-For` are counted by the login lockout on their own addresses; a peer the edge does not
trust can claim neither an address nor HTTPS. It removes everything it started (`--keep` leaves it running, `--down`
removes it). `compose config` for both modes needs only an env file:
`docker compose --env-file <test env> -f deploy/compose.prod.yml [-f deploy/compose.proxy.yml] config -q`.

## Backend without Docker (Python 3.13)

```sh
cd backend
python3.13 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements/base.txt -r requirements/dev.txt
docker compose -f ../docker-compose.dev.yml up -d postgres redis
set -a; . ../.env; set +a; export POSTGRES_HOST=localhost POSTGRES_PORT=${POSTGRES_HOST_PORT:-5432}
pytest                      # all tests, guards included (CI=1 also makes the frontend scans mandatory)
ruff check . && ruff format --check . && lint-imports
```

## Dependencies

Exact pins everywhere. Python: edit `requirements/*.in`, then regenerate the hashed files:

```sh
uv pip compile requirements/base.in --generate-hashes --python-version 3.13 --python-platform linux -o requirements/base.txt
uv pip compile requirements/dev.in  --generate-hashes --python-version 3.13 --python-platform linux -o requirements/dev.txt
```

Frontend: `npm install <pkg>@<exact version>` (`.npmrc` has `save-exact`), commit `package-lock.json`. CI installs with
`npm ci` and `pip install --require-hashes`; the backend image installs with `--require-hashes` too, so a requirement
without a hash, or a file whose hash changed, fails the build. Dependabot opens update PRs; a human merges them.

Dependabot (`.github/dependabot.yml`) proposes minor and patch updates only, grouped into one PR per ecosystem per week,
at most 3 open per ecosystem. Major versions, and a new Python (3.14+), Node (25+), nginx (1.31+) or Postgres line,
are manual: one reviewed PR that also updates the docs, the guards and every place the version is named. Security
updates are separate PRs and stay on.

## Build hardening

### Images

| Image | Built from | Runs as | Notes |
| --- | --- | --- | --- |
| backend (dev, the default target) | `backend/Dockerfile` | `app` (system user) | `pip install --require-hashes` of base + dev requirements; the dev compose mounts the source over it |
| backend (prod: `target: prod`) | `backend/Dockerfile` | `app` (system user) | base requirements only (gunicorn among them), no tests, code owned by root; web, worker and beat in `deploy/compose.prod.yml` |
| SPA | `frontend/Dockerfile` | build: `node`; serve: uid 101 | `npm ci --ignore-scripts` from the lockfile; served by `nginx-unprivileged` on port **8080** |
| edge | `deploy/edge/Dockerfile` | uid 10001 | Caddy with `deploy/edge/Caddyfile` (proxy mode: `Caddyfile.proxy`, the only other file in its build context); the binary's file capability is dropped so it runs with no capabilities and `no-new-privileges` |

The SPA image serves files only (`frontend/nginx/spa.conf`). In production the edge (Caddy, `deploy/edge/Caddyfile`)
terminates TLS, proxies `<domain>/` to the SPA container on 8080 and `<domain>/api/` straight to gunicorn, so the API
has exactly one proxy in standalone mode and two in proxy mode ("Proxies and throttling" below). `deploy/compose.prod.yml` maps no host
port for the SPA; only the edge reaches it. Locally: `docker build -t control-plane-spa frontend` and
`docker run --rm -p 127.0.0.1:8080:8080 control-plane-spa`.

### SPA security headers and CSP

`frontend/nginx/security-headers.conf` is included in every location (an `add_header` in a location replaces the
inherited ones). It sets the CSP below, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: same-origin`, a `Permissions-Policy` that denies the features listed in that file (84 on
2026-12-03, client hints and `unload` included; the SPA uses none of them; `ch-ua-high-entropy-values` also gates a
JavaScript API, `navigator.userAgentData.getHighEntropyValues()`). Any feature not listed keeps its browser default,
often `self`, so the list is reviewed when a browser adds a feature: `verify-spa.mjs` compares the configured list
exactly, and `document.permissionsPolicy.allowedFeatures()` in Chrome on the served page shows what is still allowed (it
returned an empty list on 2026-12-03). Allow a feature only when the app starts using it. It also sets `Cross-Origin-Opener-Policy`/`Cross-Origin-Resource-Policy: same-origin`. The page is
`Cache-Control: no-store` (its nonce changes per response); `/assets/` carry the one-year immutable header only on the statuses
nginx adds a header to without `always` (200, 201, 204, 206, 301, 302, 303, 304, 307 and 308, so a 206 or 304 can carry
it too). A missing asset is a 404 without that header, never the page; a client or cache may still cache that 404
heuristically for a short time.

```
default-src 'self'; script-src 'self';
style-src 'self' 'nonce-<per response>' 'sha256-<sonner's stylesheet>' 'sha256-<empty string>';
img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self';
frame-ancestors 'none'
```

No inline script, no `eval`, no `'unsafe-inline'` anywhere. Two libraries insert `<style>` elements at run time, so
`style-src` allows exactly those:

- **sonner** inserts one fixed stylesheet when it loads: allowed by its hash. It first appends the element empty, so the
  hash of the empty string is listed too; the browser checks the element again when its text is added, so that hash
  allows an empty stylesheet and nothing else (a test injection proved it).
- **Radix's scroll lock** (react-style-singleton, used by every modal dialog) writes a stylesheet with pixel values, so
  a hash cannot work. It tags its element with the nonce: nginx writes `$request_id` (128 random bits) into the page's
  `csp-nonce` meta tag and into the header on every response, and `src/cspNonce.ts` hands it to the library and removes
  the tag. The nonce allows styles only.
- **Radix Select** renders one fixed `<style>` element in its list (it hides the scrollbar). `components/ui/select.tsx`
  passes it the same per-response nonce (`cspNonce()`); no new hash and no `'unsafe-inline'`.

Everything else sets styles through CSSOM, which CSP does not restrict: Radix positions popovers, menus and tooltips
through React's `style` prop (React assigns `element.style`, never an HTML `style` attribute), TanStack Table renders
no styles, and the dashboard's bar chart sizes its bars with SVG geometry attributes (`width`), not with a style.
**A new UI library is checked before it is added**: grep its build for `dangerouslySetInnerHTML`, `createElement("style")`,
`insertRule`, `innerHTML` and `cssText`, and load every page that uses it under the production CSP (below) with the
console open.

**Browser check under the production CSP**: build the SPA image (`docker build -t cp-spa frontend`), run it with a
proxy in front that sends `/api/` to a backend and the rest to the image (the production edge, or a local Caddy), then
open each page in Chrome, open its menus, selects, dialogs and sheets, and look for `securitypolicyviolation` events or
"Refused to apply" console errors. There must be none.

**HSTS is not set by this image**: it does not terminate TLS. The edge sets `Strict-Transport-Security` on every
HTTPS response that has none (the two steps in SECURITY_AND_PERMISSIONS.md §2, "Edge"). `verify-spa.mjs --url` refuses
HSTS from the image; `--url https://<domain>/ --edge` checks the same headers through the edge and requires HSTS.

`frontend/scripts/verify-spa.mjs` checks this, and CI runs it in the frontend job: statically after `npm run build`
(the exact directives, no `unsafe-*`/wildcard/scheme sources, the sonner hash recomputed from `node_modules`, no inline
script, event handler or style in `dist/index.html`, no `eval`/`new Function` or `data:` URI in the bundle), then
against the built image (`--url`: the served CSP equals the configured one with that response's nonce, the nonce
differs per response, every header is served, the image does not run as root). **A sonner update that changes its
stylesheet fails this check**: put the new hash it prints into `security-headers.conf`.

### Image digests

Every `FROM` and every compose or workflow `image:` names `<image>:<tag>@sha256:<digest>`: the digest is what is
pulled, the tag says what it is (the `image digests` guard fails otherwise). Digests are those of the multi-platform
index, resolved from the registry, never typed by hand:

```sh
docker buildx imagetools inspect node:24-alpine --format '{{json .Manifest}}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["digest"])'
```

To update a pinned image safely: resolve the digest for the **same tag**, replace it in every file that names that image
(the postgres image is in both `docker-compose.dev.yml` and `.github/workflows/ci.yml`; no Dependabot ecosystem reads
the workflow's service image), rebuild what uses it, run the full checks, and let CI pass before merging. A tag change
(a new line) is a manual major update (above).

## Guard tests (`backend/tests/guards/`)

They fail CI. Each has a repository scan (or a runtime check) and a proof that it fails on a known-bad example
(`fixtures/`, including every snippet an independent review found the first version missing).

| Guard | Fails on |
| --- | --- |
| serializers | a class that subclasses `ModelSerializer`/`HyperlinkedModelSerializer` instead of `core.serializers.StrictModelSerializer`; `fields = "__all__"` or `ALL_FIELDS`; `exclude`; `depth` other than 0; `X.Meta.fields = ...` after the class; `setattr(Meta, "fields"/"exclude"/"depth", ...)`. `StrictModelSerializer` itself refuses `__all__`, `exclude`, `depth` and nested non-strict model serializers when the class is defined and again when it builds its fields. **Runtime**: every module of every project app (taken from `INSTALLED_APPS`) is imported, then every `ModelSerializer` subclass (walking `__subclasses__()`, plus every serializer class bound in a project module) must be a `StrictModelSerializer` without `depth`, `'__all__'` or `exclude`; this catches aliases (`ModelSerializer as MS`, `Base = serializers.ModelSerializer`) and classes built with `type()` |
| querysets | **every module of every project app** (views, viewsets, serializers, mixins, permissions, services, tasks, host commands; not migrations or tests): any `Model.objects.<x>` other than `Model.objects.for_user(user, permission)` (`create`/`bulk_create` read nothing and pass); `_default_manager`/`_base_manager`; `get_object_or_404`/`get_list_or_404` whose first argument is not built from `for_user`; related managers (a queryset method on an attribute: `obj.notes.all()`, `user.grants.filter(...)`, `obj.grants.get(pk=...)`, any `x_set`); `prefetch_related(...)` unless every lookup is `Prefetch(..., queryset=<for_user>)`; a related serializer field (`PrimaryKeyRelatedField(queryset=...)` …) whose queryset is not built from `for_user`. Direct cursor calls, `.raw()`, `RawSQL()`, `.extra()` and direct `QuerySet` or `ScopedQuerySet` construction also fail. Reviewed exception: `# guard: unscoped-ok: <reason, 10+ chars>` on the line or the line above |
| serializer related fields | **runtime**: every serializer of every project app is built (implicit fields included); a writable related field (DRF gives it an unscoped class-level queryset: take an id and resolve it with `for_user`), a nested list of model serializers (it reads a related manager unscoped: use a `SerializerMethodField` with `for_user`), any to-many related field (including read-only), a writable field named or sourced from `is_system`, or any `is_owner` fails |
| permission catalog | every literal permission key in a key position (`for_user`'s second argument or `permission=`; literal key keywords as well as positional keys in `require`, `require_any`, `has_permission`, `scope_of`, `_require`; `scope_permissions`, `read_permissions`, `write_permissions`, `*_READERS`) is in the catalog; every project catalog key is used by code or carries a `reserved` reason, and a reserved key that is used fails. At startup rbac refuses a model whose queryset names an unknown key, or allows an `own`-scoped permission without an explicit `owner_field` that points at the staff user |
| secrets | `==`/`!=` where either side names a secret-like value (token, secret, signature, password, hmac, digest, hexdigest, totp, otp, code, recovery_code, csrf, auth, …), calls `.hexdigest()`/`.digest()`, or reads a header/mapping key containing signature/token/secret/auth/password (`headers.get("X-Hub-Signature-256")`, `META["HTTP_AUTHORIZATION"]`); unless the other side is `None`, a number, a boolean or an empty literal. `status_code`/`exit_code`/`returncode` are not secrets. Use `core.security.constant_time_equals`, the only allowed way. Exception: `# guard: not-a-secret: <reason>` |
| processes | `shell=True`; `os.system`, `os.popen`, `os.exec*`, `os.spawn*`, also through `import os as o`, `from os import system` and `getattr(os, "system")` |
| Celery | serializers other than JSON in the configured app; `pickle` in code |
| CORS | `corsheaders`, `CORS_*` settings or `Access-Control-Allow-Origin` anywhere in the repo; any `Access-Control-*` header on a response |
| image digests | a Dockerfile `FROM` (other than an earlier stage or `scratch`) or a compose/workflow `image:` (`.yml` or `.yaml`, block or flow style) that is not `<image>:<tag>@sha256:<64 hex>`, including an image named through a build argument; the scan must find the backend and SPA Dockerfiles, the dev compose file and the CI workflow |
| browser storage | `localStorage`, `sessionStorage`, `indexedDB`, an `Authorization` header or a bearer token in `frontend/src` (ESLint enforces the same) |
| no data export | in `frontend/src`: a `Blob`, `URL.createObjectURL`, a `download` attribute, a save-file call (`saveAs`, `showSaveFilePicker`), `window.print`, the clipboard API, a `data:` URL file, a CSV/Excel/PDF MIME type, or an import of a CSV, spreadsheet or PDF library; in `frontend/package.json`: a dependency on such a library. There is no exception (the recovery codes are written down by hand since PR 2c); a test pins the empty exception list |
| backend file answers | a `Content-Disposition`, `FileResponse` or `as_attachment` outside `exports/views.py`, `envbackup/views.py` and `onboarding/views.py`; a CSV or spreadsheet library or MIME type outside `exports` (decision 56) |
| app boundaries | an app importing another app's modules other than `services`/`models` (`core` excepted); the guard's app list must equal the project's own `INSTALLED_APPS` |
| endpoints | **runtime**, two checks. (1) Every URL route (router and ViewSet actions included, sample values for path parameters) gets an anonymous request with GET, HEAD, OPTIONS, POST, PUT, PATCH, DELETE and TRACE; any answer other than 401/403 outside the allowlist fails. A route it cannot sample fails too. (2) A 401/403 is not trusted by itself: for every route, method and action outside the allowlist, the authentication classes must be exactly the default and `IsAuthenticated` itself (not a subclass, not inside `\|`/`~`/`&`) must be among the permissions; other permission classes may only narrow it. A view that overrides `initial`, `check_permissions`, `perform_authentication` or `get_authenticators`, and any plain Django view, fails. The allowlist (`UNAUTHENTICATED_ALLOWLIST`) maps each path to a written reason; a stale entry or a reason under 10 characters fails |
| owner role | **runtime**: no serializer in a project module declares or lists `is_owner` (the flag was removed in PR 3) and none can write `Role.is_system` (above); the model has no `is_owner` field. API tests check that no endpoint assigns, removes, edits or deletes the Owner role |
| credential writers | a function in `accounts/services.py` or `rbac/staff.py` that writes credential state (a `RecoveryCode` or `AccountLink` create/update/delete, an `update()` or `save(update_fields=...)` of a password or TOTP field, or a call to a credential primitive) before calling `accounts.services.locked_account` or a gate built on it; a credential primitive called from any other app module; a stale name in the guard's lists (see "Lock order and credential writers" below) |
| alert kinds | an alert kind any app can raise that has no line in `notifications/categories.py` (its inbox tab), a line no code raises, or a kind that cannot be traced to a constant (`tests/guards/alert_kinds.py` follows it from `open_alert` and the outbox rows' `alert_kind` through variables, branches, tuples and helper functions) |
| audit writers | outside `audit/`, any name of `AuditEvent`/`AuditChainHead` or SQL on their tables (other apps call `audit.services.record`); inside `audit/`, a write (`save`, `create`, `update`, `delete`, `bulk_*`, a model constructor, SQL that writes the tables) anywhere but `audit.services._append`. At run time the model, its queryset and the database triggers refuse every change; the lock-order guard (step 5 below) refuses a lock after the head lock |
| network code | an import of a network client (`socket`, `ssl`, `http`, `urllib.request`, `urllib3`, `requests`, `httpx`, `aiohttp`, `smtplib`, `ftplib`, `xmlrpc`, SSH clients, …, also through `__import__` or `importlib.import_module` with a literal) in any backend module but `releases/github.py`, since phase 3 PR 3a `notifications/telegram.py` (the Telegram channel, decision 12), since observability O1 `monitoring/probes.py` (the client servers' outside probe; its own scan refuses name resolution, URL-level clients, weakened certificate checks and credential headers, and needs `target()` before any connection), and since phase 3 PR 3e `remote/transport.py` (the SSH client, `asyncssh`; reached only through `remote/services.py`), and `aireviewer/client.py` (the AI Speaking Reviewer's admin API, decision 52), and `remote/vstream.py` (the hosted-video service's library API, the ssh-worker only) and `video/usage_client.py` (the same service, read only, `web`'s hourly command) (`manage.py`, `config`, every app and any package added later; tests excluded); `urllib.parse` is allowed. An import-linter contract enforces the same for the top-level packages. Email goes through Django's mail backend. Decision 18 |
| no credentials in models | a model field, in any app but `accounts`, whose name suggests a credential (password, secret, token, private, credential, cert, otp, seed, cookie, pem, nonce, cipher, hmac, api or access key, ssh_key, or the word `key`): a static scan of every `models.py` and a runtime check of every installed model. Reviewed exceptions, by exact name: `audit.key_id` (which ring key made the hash), `fleet.ssh_host_key_fingerprint` (public), and `monitoring.key_id` and `monitoring.secret_sha256` (a report token's public id and the one-way hash of its random secret, O2). Since phase 4 PR C1, `crm`'s `phone_*`, `whatsapp_*` and `email_*` `key_version`, `nonce` and `ciphertext` (a prospect's contacts: personal data encrypted under `DATA_KEK`, not credentials; docs/design/crm.md §2.6). One named model exception, and only one (a test checks the list): `fleet.ServerCredential`, the per-server SSH keys encrypted with `SSH_KEK` (decision 25, PR 3e). Decision 17 |
| settings | DRF not deny-by-default or not throttled; cookies not `__Host-`, Secure, HttpOnly (session), SameSite=Strict; missing security headers; wildcard hosts; a CORS app or `django.contrib.admin` installed; `.env.example` must boot dev and be refused by prod |

**What the guards cannot see.** They are heuristics with known gaps, not proofs:

- renamed variables (`expected = mac.hexdigest()` then `expected == given`);
- dynamic imports (`importlib.import_module`, `__import__`) and string concatenation (`"local" + "Storage"`, `"__al" + "l__"`);
- `getattr(Model, "objects")`, `getattr(window, name)` and other dynamic attribute access;
- a related manager reached through a variable (`notes = obj.notes` then `notes.all()`), through a call
  (`obj.get_notes().all()`, `super().get_queryset()`), or with a call shape the scanner treats as non-queryset (a
  `.get(...)`/`.filter(...)`/`.values()` with a positional non-`Q` argument, a bare `.values()`): it tells querysets from
  dicts and lists by method name and arguments only;
- a queryset built by a helper function that returns an unscoped queryset (`rbac.services.active_owners()` is reviewed
  that way): the scanner sees the helper's body, not its callers;
- `select_related` (a to-one join from a row the user can already see) is not flagged; a nested **to-one** model
  serializer and read-only to-one related fields are allowed for the same reason;
- a permission key passed in a variable (`for_user(user, key)`) is not checked statically; at run time `for_user`
  refuses a key its model does not declare and every rbac function refuses an unknown key;
- "used" catalog keys are string literals equal to a key anywhere in app code, so a key that only appears in a string
  that is not a permission check would count as used;
- an imported alias for `RawSQL` or `QuerySet` (`from django.db.models.expressions import RawSQL as R`, then `R(...)`):
  the raw-SQL rule matches the call by name;
- a permission check called through a function alias with a literal keyword (`check = rbac.has_permission`, then
  `check(user, permission="no.such_key")`): keyword keys are checked only on the known function names;
- a writable `source="*"` field whose value is a mapping holding `is_system`: the `is_system` rule sees the field's
  `source`, not what its value contains;
- a plain nested `Serializer(many=True, read_only=True)` (not a `ModelSerializer`) that reads related rows: the
  to-many rule flags related fields and nested model serializers only;
- the reviewed exceptions in `accounts/services.py` (the authentication core) are many: each is a system lookup or a
  write on a row the function was given, and each must be read in review, not trusted because it is marked.

**False positives are expected.** The broad words make the guards flag harmless code too: `code` matches
`country_code`, `auth` matches header keys such as `Authorization-Mode`, `depth` matches a tree depth assigned in a
serializer module. Do not rename to dodge the guard: allow the line with the reviewed exception marker and a reason
(`# guard: not-a-secret: <reason>` or `# guard: unscoped-ok: <reason>`, 10+ characters, on the line or the line above),
which the reviewer checks.

**Code review stays mandatory** for every PR. PR 3 closed the gaps it was given (services, serializers, mixins,
`get_object_or_404`, related managers, `prefetch_related`); the list above is what remains.

**import-linter** (`backend/pyproject.toml`) enforces only the contracts it really has: `core` and `vault` import no
business app; apps never import `config`; nothing imports `subprocess`, `pty` or `paramiko`, and only
`remote.transport` imports `asyncssh`; only `remote.services` imports `remote.transport`. `fleet` never imports `crm` (phase 4), and `crm` imports no network client, `remote` or `deployments`. The services/models rule
between apps is **not** an import-linter contract: the custom scanner above checks it. Extend both whenever an app is
added.

## The throwaway SSH test (`tests/remote_it`)

The SSH channel (`remote`, PR 3e) is tested in two layers. `tests/remote` runs everywhere, CI included, with the
transport replaced by a fake: every rule, refusal and audit event. `tests/remote_it` drives the real `asyncssh` client
against a **throwaway container** built from `backend/tests/remote/sshd/` (Ubuntu with sshd, the platform's own
`edtech-ops-dispatch` copied from the platform repository, and stand-ins for `deploy.sh` and `bootstrap.sh` that print
what they received). It is skipped unless `REMOTE_SSH_IT=1`, and needs Docker. It publishes the container's port 22 on
`127.0.0.1` only, generates every key at run time, never connects to any other host, and removes the container and
its image at the end, whatever happened. Run it from `backend/` with the usual test environment (see "Backend without
Docker"), inside a heavy-job slot when several worktrees share the machine:

```sh
REMOTE_SSH_IT=1 pytest -q -p no:cacheprovider tests/remote_it -s
docker ps -a --filter name=cp-remote-sshd; docker images cp-remote-sshd-test   # both empty afterwards
```

When the platform's `edtech-ops-dispatch` changes, copy it into `tests/remote/sshd/` again (the header says from
which commit); `tests/remote/test_surface_and_argv.py` checks that `remote/actions.py` uses the same version pattern.

## Lock order and credential writers

**One global lock order.** Every transaction that takes more than one row lock takes them in this order, and inside each
step by ascending id, so two transactions never wait on each other in a cycle:

1. **`StaffUser` rows**: the actor's and every target's, by ascending id, `FOR NO KEY UPDATE`, only through
   `accounts.services.locked_account` (directly, or through `rbac.services.lock_actor` / `lock_owner_action`). A new
   invitation inserts its own row. Host commands may then take a stronger lock on a row they already hold.
2. **rbac rows**: `UserRole` rows (the Owner role's rows on host paths, then the target's own), then `Role` rows, by id.
   `update_role` locks the permanent Owner `Role` first to serialize shared-role edits.
2a. **crm rows** (phase 4 PR C1): `Prospect` rows by ascending id (`FOR NO KEY UPDATE`), then (PR C2) `FollowUp`
   rows by ascending id, only of prospects already locked. A crm path takes no rbac row. An assignment locks the
   assignee's account row with the actor's at step 1 (so a role change of the assignee waits for it, or is seen by
   it), then the prospects, then their open follow-ups that move with them; a follow-up naming an assignee locks that
   account row at step 1 too. Activities are only inserted (append-only), never locked. The conversion (PR C6) takes the prospect here and then
   fleet's `Client` (step 2b), never the other way round. The "reminded" mark of a follow-up (PR C5) is one
   conditional `UPDATE` of that one `FollowUp` row (`reminded_at IS NULL`) in its own statement: it takes no other
   lock and holds none while taking another, so it cannot join a cycle. A pipeline settings write (PR C7) takes, after
   the actor, every row of the one list it edits (`Stage`, `LostReason` or `Source`) by ascending id, and no prospect
   row; the prospect services read those rows without a lock, so the two never wait on each other.
2b. **fleet rows**: `Client` rows by ascending id, then the `Server` row (`FOR NO KEY UPDATE`, the same row lock as
   the steps around it). A contact is written only under its client's row. Fleet paths take no rbac row.
   The triggers of finance migration 0028 lock, inside a write on an `Invoice` or `CreditNote` row and after it, the
   commission `InvoiceLine` rows of the invoice it credits, by ascending id (`FOR NO KEY UPDATE`). A service that
   writes them holds the client's row already, so it never waits there; the lock is for a writer that skips the client.
   The insert trigger of finance migration 0029 locks the allocated `Invoice` row, then the `Payment` row, for the same
   reason; `finance.payments.allocate` takes them in that order, after the client.
2c. **releases rows**: `Release` rows by ascending tag (a poll inserts each tag in its own savepoint, so a concurrent
   poll waits on the unique index and then compares instead of duplicating), then the one `ReleasePollState` row.
   The network call of a poll runs with no transaction open; the cooldown claim is its own short transaction.
   A fleet write that links a release (a client's pin, a server's installed release, phase 2 PR 2d) takes the one
   `Release` row it names here, after its `Client` or `Server` row (step 2b), `FOR NO KEY UPDATE`: a withdraw or an
   integrity alert on that release waits for it, or is seen by it.
2d. **notifications rows**: the one `Notification` row a worker delivers (`FOR UPDATE SKIP LOCKED`, so a second worker
   skips it instead of sending it twice), then `Alert` rows (`FOR NO KEY UPDATE`): the open alert of a dedupe value
   being opened, escalated or resolved, or the alert being acknowledged. No path locks an `Alert` and then a
   `Notification`. The send itself runs with the notification row held (a 10 s timeout), so the claim and the result
   are one transaction.
2e. **monitoring rows** (observability O1): a probe cycle's transaction per server takes that server's `ServerHealth`
   row first (`FOR UPDATE`), then writes its sample, outage and uptime rows, then opens or resolves alerts (step 2d),
   all inside `audit.batch()` so the audit head stays last. A maintenance action locks the server's `Client` row and
   then the `Server` row (step 2b; ending or starting maintenance can change the client's business source) and then
   writes its `MaintenanceWindow`; the expiry sweep does the same per window. The network calls of a cycle run
   with no transaction open, and one cycle at a time holds a Postgres advisory lock. **O2:** a report takes the
   server's `ServerHealth` row first, then its `ReportToken` row (and, on a rotation's first report, the token it
   replaces), then its `ReportStream` rows, then writes samples, route, backup rows and alerts, inside
   `audit.batch()`. Token issue, rotate and revoke lock the actor (step 1), the `Server` row (step 2b), then the
   server's `ReportToken` rows, then the session (step 3). The cycle's token sweep locks one token at a time.
   **O3:** a live report evaluates the rules under the same `ServerHealth` lock (reading `AlertRule` and `BackupRun`
   without locks) and opens or clears their alerts (step 2d). A limit change locks the actor (step 1), the `Server`
   row for a server's override (step 2b), then the one `AlertRule` row of that rule and scope, then the session
   (step 3).
   **O5:** a report of the client's business source takes that client's `BusinessDay` row of the report's day
   (`FOR UPDATE`; a day's first row is inserted in a savepoint) after the samples, route and backup rows and before
   the alerts (step 2d): `ServerHealth`, `ReportToken`, `ReportStream`, samples, `BusinessDay`, alerts. The ingest
   reads the client row without a lock. The business-source sweep (`fleet.services.settle_business_sources`) locks
   one `Client` row per transaction (step 2b) and reads its servers without a lock: every write that changes a
   server's client, status or archive takes the client row first.
2f. **expenses rows**: the vendor or category, or the reversed expense; for the partners, `Partner` rows by ascending
   id (a new share locks all of them, an entry or its reversal the one it names). A partner entry is only inserted and
   read, never locked. A new expense and the daily reminders take the vendor first, then its alerts (step 2d).
2g. **inbox rows**: the person's own `InboxState` rows by ascending alert id (`notifications.inbox`). A mark takes no
   other lock: it reads the alert without one, and names the revision it was made on.
2h. **the catalogs** (`catalogs`): one advisory lock for the three lists, which may hold no row to lock.
2i. **video**: a client's library link and plan are written under its `Client` row (step 2b); a new cost list and a
   new selling price list take one advisory lock, the same for both, because a table may hold no row to lock and a
   price is judged against the cost. A library job is asked for, claimed and recorded under the
   `Client` row, then its `VideoLibraryJob` row; the default worker's tick takes the same two, then the client's alert
   (step 2d). No path locks that alert and then a job. The hourly reading holds one advisory lock for the whole run and
   stores each library's rows under its `Client` row, one client per transaction; typed GPU minutes are written under
   the `Client` row too.
3. **`UserSession` rows** by ascending id: the sessions of every account the transaction may revoke, the actor's
   included (`accounts.services.lock_sessions`, `revoke_all`), then the request's own session confirmed live by one
   conditional update (`require_live_session`). A path that touches only its own session locks that one row.
4. **Credential rows**, by table and by ascending id inside each: `AccountLink`, then `RecoveryCode`, then `LoginLock`, then `TrustedDevice` (always taken under the account row; a device's sessions are taken before it).
5. **The audit chain head**, LAST: `audit.services.record()` locks the one `AuditChainHead` row (`FOR NO KEY UPDATE`)
   to append an event. After it, the transaction may read and insert, and record more events, but any other row lock
   or row change (`SELECT ... FOR ...`, `UPDATE`, `DELETE`) raises `LockOrderViolation`: a database execute wrapper
   (`audit.services.lock_guard`, installed on every connection) refuses it, in production as in tests. A path that
   records and then keeps working (a role edit that revokes sessions, a deactivation) wraps its transaction body in
   `audit.batch()`: the events wait and are appended together when the body ends, so the head lock is still last.

**Fleet versions** (phase 2 PR 2a) follow the same pattern: a client, contact or server write compares the `version` it
names on the `Client` or `Server` row it already holds (step 2b) and raises it with an update of that row.

**Version checks take no lock of their own.** The optimistic-concurrency check of a role edit compares `Role.version` on
the role row `update_role` already holds (step 2, after the Owner `Role`), and that of a role assignment compares
`StaffUser.roles_version` on the target's account row `set_roles` already holds (step 1). Each raises its version with
an update of that same row, so the order below is unchanged.

A transaction takes a lock of a step only while it holds none of a later step. Every path in the table below ends
with step 5 when it records an event. The statements that touch a link or a
session without the account lock (an attempt reservation, a session's last-seen time, a step-up proof) are single
autocommit updates that lock one row and wait for nothing while holding it, so they cannot close a cycle.

| Path | Locks, in order |
| --- | --- |
| deactivate, cancel, resend, reinvite | actor + target accounts → (reinvite: target's UserRole, Role) → actor + target sessions → links, codes, address locks |
| invite | actor account (+ the inserted row) → Role → actor session → the new account's link |
| set_roles | actor + target accounts → target's UserRole → Role → actor + target sessions |
| create_role, delete_role | actor account → (delete: Role) → actor session |
| update_role | actor + holders' accounts → Owner Role, Role, RolePermission → actor + holders' sessions → (a dangerous key lost: holders' trusted devices) |
| reset_totp, cancel_dangerous_wait | actor + target accounts → actor + target sessions → link, codes, address locks |
| verify_mfa (code or recovery code) | account → its session → recovery code / address lock |
| confirm_enrolment | account → UserRole (activation) → every session of the account → recovery codes, address locks, trusted devices |
| reset_password, accept_invitation, redeem link, sign-in | account → (reset: sessions) → link → address locks |
| regenerate recovery codes, start enrolment, reset email | account → (its session) → codes / link |
| recover_owner, create_owner (host) | account → (create: Owner rows) → sessions → links, codes |
| fleet: client edit, archive, restore, contact add / edit / remove | actor account → Client → actor session |
| fleet: server create, edit, assign, archive, restore | actor account → Client(s) (old and new, by id) → Server → actor session |
| fleet: host-key change | actor account → Server → actor session (+ step-up proof) |
| releases: poll claim (API) | actor account → ReleasePollState (conditional update: the cooldown) → actor session |
| releases: poll record (API, command, beat) | Release rows by tag (insert or lock) → ReleasePollState → audit head |
| releases: withdraw, restore | actor account → Release → actor session |
| alerts: open, escalate, resolve (system) | Alert (the open one of its dedupe, or the inserted row) → audit head |
| alerts: deliver (worker, beat) | Notification (skip locked) → (a failing or recovered channel: its Alert) → audit head |
| alerts: acknowledge | actor account → Alert → actor session → audit head |
| crm: prospect create | actor account (+ a chosen assignee's) → actor session → audit head |
| crm: prospect edit, stage, lost, reopen | actor account → Prospect → actor session → audit head |
| crm: assign, bulk assign | actor account + the assignee's (by id) → Prospect rows (by id) → actor session → audit head |
| crm: reveal | actor account → actor session → audit head |

**The actor is read again under its row.** Every role and lifecycle operation decides on the actor as it is after step
1 (`lock_actor`: active and activated, permissions recomputed then), never on the request's copy, and confirms the
request's session live at step 3. A deactivation or a lost role that committed first refuses it; one that comes later
waits for it.

**Credential writers.** Every function that creates, updates or deletes credential state (recovery codes, links, the
TOTP seed or a pending seed, the password hash) first calls `locked_account(user_id, *allowed_statuses)` inside its
transaction: the account row is locked and its status (`active`, `invited`, `inactive`) checked there, so a deactivation
that committed after the request was admitted leaves nothing behind, and one that comes later waits and wipes it. A
write on a session (a pending seed) is also a conditional update on a live session. The credential primitives
(`create_link`, `generate_recovery_codes`, `_burn_links`, `close_account`, ...) assume their caller holds the row.

The guard (`tests/guards`, "credential writers") checks this by AST, in source order. **Its gaps**: it sees only
`accounts/services.py` and `rbac/staff.py`; it checks the call order in the source, not the run-time path (a gate inside
a branch that is not taken counts); a write through `**kwargs` (`rotate(session, request, pending_totp_ciphertext=...)`
passes its fields as `**changes`), a raw SQL statement, a write through a variable holding a queryset or a model class,
an in-memory assignment saved later without `update_fields`, and a new row created with a credential at construction
(`StaffUser(..., password=...)`) are not seen; a gate is recognised by name; the spend-only functions (`_reserve_attempt`,
`_claim_link`, `use_recovery_code`) and the primitives are listed by hand, and a primitive's body is not checked. Review
every new write to these models and fields.

## Audit log

**How to add an event.** Add an `Action` to `audit/catalog.py` (key `<area>.<event>`, label, and the detail fields
it may carry: names that cannot hold a secret or personal data; the catalog refuses the rest at import). Call
`audit.services.record(action, actor=..., target_type=..., target_id=..., request=..., details={...})` inside the
transaction of the change, after its last row lock (or anywhere inside `audit.batch()`). For a privileged service,
decorate it with `@audit.refusals(action, target_type=..., target_arg=...)` so a 401, 403 or `stale_version` refusal
is recorded once after the rollback. Never record a failed unauthenticated attempt: log it (`accounts.services._log_only`).
`tests/audit/test_call_sites.py` fails on an unknown action, an undeclared or forbidden literal detail field, or a
catalog action no code records.

**Verify and anchor** (on the host):

```sh
docker compose exec backend python manage.py verify_audit_chain        # exit 1 and the first broken seq on a break
docker compose exec backend python manage.py verify_audit_chain --from-seq 5001 --prev-hash <head of an anchor at 5000>
docker compose exec backend python manage.py audit_anchor              # seq=<n> at=<UTC time> head=<hash>
```

Store each anchor line off the server (SECURITY_AND_PERMISSIONS.md §7). Since phase 3 PR 3a the beat also sends it to
the alert Telegram chat once a day; that copy does not replace the ones the owner keeps. Keep every `DATA_KEK` id that signed audit rows
in `DATA_KEK_RETIRED` after a rotation, or `verify_audit_chain` reports `unknown key id`.

**Tests.** The triggers refuse `TRUNCATE`, which Django's flush (the end of every transactional test) runs on every
table: `tests/conftest.py` makes the TEST database's flush disable the audit triggers around its `TRUNCATE` and put the
genesis head back. No production path flushes. The trigger lets an update that changes nothing through (serialized
rollback re-saves the head row).

**Size and retention.** A row is about 1 KB (more for a role edit with long permission lists), with six indexes. At a
few thousand events a day that is a few GB a year: no partitioning is needed in phase 1. Retention (OPEN_QUESTIONS.md
Q9) is a later, deliberate, **host-level** procedure, never an application feature: anchor the head, archive the old
range off the server (verified against the anchor), then prune it as the table owner with the triggers disabled for
that one statement, and record the checkpoint (`seq` and hash of the last pruned row) so verification starts after it
(`verify_audit_chain --from-seq <seq + 1> --prev-hash <hash>`); monthly partitioning comes with it if the volume calls for it.

## Proxies and throttling

Local dev and tests run without a proxy: `NUM_PROXIES = 0`, so throttling counts `REMOTE_ADDR` and ignores
`X-Forwarded-For`. Production always runs behind proxies on the same host (ARCHITECTURE.md §9), and `prod.py` takes their
number from `DJANGO_NUM_PROXIES`, accepting only 1 or 2 (anything else stops the start with `ImproperlyConfigured`):

- **1, standalone** (the default): the Caddy edge. It trusts no proxy, so it replaces any incoming `X-Forwarded-For`
  with the TCP peer address, and DRF counts the last entry.
- **2, proxy mode** (`deploy/compose.proxy.yml` sets it): host nginx, then the edge. nginx replaces the header with its
  peer, the edge trusts only the host side of its loopback port and appends its own peer, and DRF reads the second
  entry from the right, the one nginx wrote (SECURITY_AND_PERMISSIONS.md §2, "Shared server").

Never expose gunicorn directly, and never put another proxy (a CDN, a load balancer) in front without changing this
value, the trusted proxies of every hop, and the tests that pin them (`tests/test_settings_environments.py`,
`tests/accounts/test_network_lockout.py`, `deploy/smoke/smoke-proxy.sh`).

## Frontend pages

- **Gating**: a page's nav entry goes in `components/layout/navigation.ts` with the permissions that open it; its route
  wraps the page in `RequirePermission` with the same list. `visibleNavItems` filters both the sidebar and the home
  page's links. This shapes the UI only: the server checks every request.
- **States**: a list or table shows `TableSkeleton` while loading, `EmptyState` when empty, and `EmptyState` with the
  shared error text (`describeApiError`) and a "Try again" button when the request fails.
- **Errors**: every top-level route (sign-in, enrolment, password reset, the protected tree) and the shell's pages have
  an `errorElement`. It shows a fixed message, never the error or its stack. A new top-level route gets one too.
- **Server text**: render it as React text only. Values whose shape is not fixed (audit `details`) go through a
  formatter that shows scalars and lists of scalars and hides anything else; never `dangerouslySetInnerHTML` and never
  a raw JSON dump.
- **Secrets shown once** (recovery codes): keep them in component state only. Call `reset()` on the mutation's request
  as soon as it settles, so the API cache does not keep them either; never browser storage.
- **Navigation groups**: the sidebar has Today (the page after sign-in) and Overview, then the groups of `NAV_GROUPS`: **Operations** (Clients, Servers,
  Releases), **Business** (no page yet) and **Admin** (Roles, Staff, Audit log). A group is shown only if the user may
  open at least one of its pages, so Business stays hidden until it has one. A new page goes into its group with the
  permissions that open it, and its route wraps it in `RequirePermission` with the same list (`clientReaders`,
  `serverReaders`, `releaseReaders` match the server's `*_READERS`). A direct URL without the permission shows the "no
  access" page and sends no request for the page's data.
- **List pages** (Clients, Servers, Releases): the filters live in the URL (`useFilterSet`: a form edits a draft,
  "Apply" writes it and goes back to page 1), the page number is the server's (`page`), and the side panel's record id
  is the only other URL value (`?client=`, `?server=`, `?release=`). Nothing else goes in the URL: never a contact's
  name, email or phone, never a code or a token.
- **Versioned writes**: a form opens on the record and its `version` (`useVersionedDraft`) and sends only the fields
  the person changed, with that version. On 409 `stale_version` the API layer puts the server's `current` record into
  the cache (the panel shows it with no second request) and the form replays the person's own changes on it
  (`rebase`): fields only someone else changed show their new value, fields this person changed keep what they typed
  (if both changed the same field, the form shows this person's value and the panel behind shows the other), and
  nothing is saved until the person saves again, on the new version. 428 `version_required` says the page is out of
  date and keeps the edit. Archive, restore, withdraw, removing a contact and taking a server off its client go through
  `ConfirmAction`, which keeps the version on screen when the dialog opened; assigning a server keeps the version from
  when the client was chosen. A change that arrives in between makes the server refuse (409), so a confirmation never
  applies to a state the person did not see.
- **Personal data** (client contacts): only in component state and the in-memory API cache. Never in the URL, browser
  storage or the console; a contact write's answer is dropped from the mutation state once it settles.
- **Sign-out empties the cache in one place**: the login page, when it mounts. Sign-out, a 401 (an ended session) and
  a sign-out in another tab all end there; by then the protected pages have unmounted, so none can fetch its data
  again, and an answer still in flight is dropped (its cache entry is gone). Emptying the cache earlier, while pages
  are mounted, makes them refetch. A sign-out (or a 401) is announced to the panel's other tabs on a
  `BroadcastChannel` (`signOutBroadcast.ts`, a fixed word, nothing stored), and each goes to its login page. The
  signed-in user (`/api/me/`) is asked again when a tab regains focus and, in a browser without `BroadcastChannel`,
  every 60 s as well, so a session ended elsewhere is found by its 401 within a minute at most.
- **Release links** (PR 2d): the client panel shows the pinned release, a warning when it went bad (`pin_attention`)
  and the update eligibility in words (display only); the server panel shows and records the installed release
  (`installed_attention`). Pickers keep the chosen release with the version on screen when it was chosen, as Assign
  does: a change that arrives meanwhile is refused (409), the choice stays and saving again is a new decision. The
  pin picker needs `clients.manage` and a release reader and lists only releases that are neither withdrawn nor
  alerted. The server pages read client names from `/api/clients/choices/` and the server's `client_name`.
- **Redux DevTools are off in every build**, development included: actions carry passwords, link tokens,
  authenticator codes and client contacts.
- **Server address and host key**: since PR 3e set and changed **only** through "Change address or host key"
  (`servers.set_host_key`), in every status, where the server's 403 `step_up_required` opens the step-up dialog for a
  fresh authenticator code each time and the request is sent once more. The page shows why these fields decide where
  deployments go. The fingerprint is public and shown as is. Every change starts a 1-hour hold
  (SECURITY_AND_PERMISSIONS.md §4.1); the API returns `host_hold_until`, `host_prior_address` and
  `host_prior_fingerprint`, and an Owner can revert. **The UI is behind** (a follow-up in PHASES.md; it needs the
  owner's screenshot approval): the edit form still offers the two fields for a planned server to `servers.manage`,
  and the API now refuses them there (403 `host_key_permission_required`); no page shows the hold or offers the
  revert yet.
- **No export in the frontend yet** (decision 56 allows export through the server, `POST /api/exports/`; no screen
  calls it, and a first one needs a named exception in the guard): the panel offers no CSV, Excel or PDF, no download, print or "copy all", and
  builds no file in the browser. The company's records (client contacts above all) stay in the panel, where every
  read is permission-checked and every change audited; a file leaves that control for good. The guard "no data
  export" enforces it, with no exception: since PR 2c even the recovery codes are written down by hand (§5.2 of
  SECURITY_AND_PERMISSIONS.md).
- **Releases**: the page says that releases are records only and not trusted for deployment. A release with an
  integrity alert is marked in the list and explained in its panel ("this tag moved to a different commit after it
  was first recorded"), and nothing calls a release safe or deployable. "Check now" honours the server's cooldown: on
  429 it is disabled for `retry_after` seconds with a countdown and is not sent again meanwhile.
- **Tests**: `src/test/renderApp.tsx` renders the real routes for a given `/api/me/` answer with `fetch` stubbed;
  `src/test/api.ts` has the shared helpers (a user with given permissions, the API error shape, a page of results,
  the list of requests sent).

## Merging

Branch protection is not available, so CI is a required check **by convention**: a PR is merged only when every CI
job is green and the owner has approved it.

The backend tests run as parallel shards (`backend-tests`, `pytest --shard I/N`, `backend/conftest.py`); the check
`backend (ruff, import-linter, tests)` passes only when every shard did. To change the number of shards, change the
matrix list in `ci.yml`. To rerun one locally: `pytest --ignore=tests/guards --shard 2/3`.
