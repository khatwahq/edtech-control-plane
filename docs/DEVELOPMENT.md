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

`create_owner` asks for the password twice and refuses when an Owner exists. Sign in at http://localhost:5173: the
first sign-in enrols the authenticator and shows the recovery codes once. In development every email (password-reset
and enrolment links included) is printed to the backend console, and only there.

Every port is bound to `127.0.0.1`. The SPA (Vite, port 5173) proxies `/api/` to Django (port 8000), so the browser
sees one origin and there is no CORS (SECURITY_AND_PERMISSIONS.md §2). Session and CSRF cookies are `__Host-` and
`Secure`; Chrome and Firefox accept them on `http://localhost`, Safari does not.

`DJANGO_DEBUG` is off unless `.env` sets it to `true`. Settings: `config/settings/{base,dev,test,prod}.py`; `prod.py` refuses to
start with DEBUG on, a missing or placeholder secret key, no hosts or a wildcard host.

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
`npm ci` and `pip install --require-hashes`. Dependabot opens update PRs; a human merges them.

## Guard tests (`backend/tests/guards/`)

They fail CI. Each has a repository scan (or a runtime check) and a proof that it fails on a known-bad example
(`fixtures/`, including every snippet an independent review found the first version missing).

| Guard | Fails on |
| --- | --- |
| serializers | a class that subclasses `ModelSerializer`/`HyperlinkedModelSerializer` instead of `core.serializers.StrictModelSerializer`; `fields = "__all__"` or `ALL_FIELDS`; `exclude`; `depth` other than 0; `X.Meta.fields = ...` after the class; `setattr(Meta, "fields"/"exclude"/"depth", ...)`. `StrictModelSerializer` itself refuses `__all__`, `exclude`, `depth` and nested non-strict model serializers when the class is defined and again when it builds its fields. **Runtime**: every module of every project app (taken from `INSTALLED_APPS`) is imported, then every `ModelSerializer` subclass (walking `__subclasses__()`, plus every serializer class bound in a project module) must be a `StrictModelSerializer` without `depth`, `'__all__'` or `exclude`; this catches aliases (`ModelSerializer as MS`, `Base = serializers.ModelSerializer`) and classes built with `type()` |
| view querysets | in `views.py`/`viewsets.py`/`api.py` (or `views/`, `api/`): any `Model.objects.<x>` other than `Model.objects.for_user(...)`, and `_default_manager`/`_base_manager`. Reviewed exception: `# guard: unscoped-ok: <reason, 10+ chars>` on the line or the line above |
| secrets | `==`/`!=` where either side names a secret-like value (token, secret, signature, password, hmac, digest, hexdigest, totp, otp, code, recovery_code, csrf, auth, …), calls `.hexdigest()`/`.digest()`, or reads a header/mapping key containing signature/token/secret/auth/password (`headers.get("X-Hub-Signature-256")`, `META["HTTP_AUTHORIZATION"]`); unless the other side is `None`, a number, a boolean or an empty literal. `status_code`/`exit_code`/`returncode` are not secrets. Use `core.security.constant_time_equals`, the only allowed way. Exception: `# guard: not-a-secret: <reason>` |
| processes | `shell=True`; `os.system`, `os.popen`, `os.exec*`, `os.spawn*`, also through `import os as o`, `from os import system` and `getattr(os, "system")` |
| Celery | serializers other than JSON in the configured app; `pickle` in code |
| CORS | `corsheaders`, `CORS_*` settings or `Access-Control-Allow-Origin` anywhere in the repo; any `Access-Control-*` header on a response |
| browser storage | `localStorage`, `sessionStorage`, `indexedDB`, an `Authorization` header or a bearer token in `frontend/src` (ESLint enforces the same) |
| app boundaries | an app importing another app's modules other than `services`/`models` (`core` excepted); the guard's app list must equal the project's own `INSTALLED_APPS` |
| endpoints | **runtime**, two checks. (1) Every URL route (router and ViewSet actions included, sample values for path parameters) gets an anonymous request with GET, HEAD, OPTIONS, POST, PUT, PATCH, DELETE and TRACE; any answer other than 401/403 outside the allowlist fails. A route it cannot sample fails too. (2) A 401/403 is not trusted by itself: for every route, method and action outside the allowlist, the authentication classes must be exactly the default and `IsAuthenticated` itself (not a subclass, not inside `\|`/`~`/`&`) must be among the permissions; other permission classes may only narrow it. A view that overrides `initial`, `check_permissions`, `perform_authentication` or `get_authenticators`, and any plain Django view, fails. The allowlist (`UNAUTHENTICATED_ALLOWLIST`) maps each path to a written reason; a stale entry or a reason under 10 characters fails |
| owner flag | **runtime**: no serializer in a project module declares or lists `is_owner` (temporary until rbac, PR 3) |
| settings | DRF not deny-by-default or not throttled; cookies not `__Host-`, Secure, HttpOnly (session), SameSite=Strict; missing security headers; wildcard hosts; a CORS app or `django.contrib.admin` installed; `.env.example` must boot dev and be refused by prod |

**What the guards cannot see.** They are heuristics with known gaps, not proofs:

- renamed variables (`expected = mac.hexdigest()` then `expected == given`);
- dynamic imports (`importlib.import_module`, `__import__`) and string concatenation (`"local" + "Storage"`, `"__al" + "l__"`);
- `getattr(Model, "objects")`, `getattr(window, name)` and other dynamic attribute access;
- related managers (`user.notes.all()`), `get_object_or_404(Model, ...)` and `prefetch_related` in views;
- querysets built in services, serializers or mixins (only view modules are scanned today);
- view modules with unusual file names.

**False positives are expected.** The broad words make the guards flag harmless code too: `code` matches
`country_code`, `auth` matches header keys such as `Authorization-Mode`, `depth` matches a tree depth assigned in a
serializer module. Do not rename to dodge the guard: allow the line with the reviewed exception marker and a reason
(`# guard: not-a-secret: <reason>` or `# guard: unscoped-ok: <reason>`, 10+ characters, on the line or the line above),
which the reviewer checks.

**Code review stays mandatory** for every PR. The PR 3 acceptance items in PHASES.md close several of these gaps.

**import-linter** (`backend/pyproject.toml`) enforces only the contracts it really has: `core` and `vault` import no
business app; apps never import `config`; nothing imports `subprocess`, `pty`, `asyncssh` or `paramiko` until the
`remote` app exists. The services/models rule between apps is **not** an import-linter contract: the custom scanner
above checks it. Extend both whenever an app is added.

## Proxies and throttling

Local dev and tests run without a proxy: `NUM_PROXIES = 0`, so throttling counts `REMOTE_ADDR` and ignores
`X-Forwarded-For`. Production always runs behind **exactly one** proxy (nginx on the same host, ARCHITECTURE.md §9):
`prod.py` sets `NUM_PROXIES = 1`, and DRF counts the last `X-Forwarded-For` entry, the one nginx appended. Never expose
gunicorn directly, and never put a second proxy in front without changing this value.

## Merging

Branch protection is not available, so CI is a required check **by convention**: a PR is merged only when every CI
job is green and the owner has approved it.
