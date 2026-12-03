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
| querysets | **every module of every project app** (views, viewsets, serializers, mixins, permissions, services, tasks, host commands; not migrations or tests): any `Model.objects.<x>` other than `Model.objects.for_user(user, permission)` (`create`/`bulk_create` read nothing and pass); `_default_manager`/`_base_manager`; `get_object_or_404`/`get_list_or_404` whose first argument is not built from `for_user`; related managers (a queryset method on an attribute: `obj.notes.all()`, `user.grants.filter(...)`, `obj.grants.get(pk=...)`, any `x_set`); `prefetch_related(...)` unless every lookup is `Prefetch(..., queryset=<for_user>)`; a related serializer field (`PrimaryKeyRelatedField(queryset=...)` …) whose queryset is not built from `for_user`. Direct cursor calls, `.raw()`, `RawSQL()`, `.extra()` and direct `QuerySet` or `ScopedQuerySet` construction also fail. Reviewed exception: `# guard: unscoped-ok: <reason, 10+ chars>` on the line or the line above |
| serializer related fields | **runtime**: every serializer of every project app is built (implicit fields included); a writable related field (DRF gives it an unscoped class-level queryset: take an id and resolve it with `for_user`), a nested list of model serializers (it reads a related manager unscoped: use a `SerializerMethodField` with `for_user`), any to-many related field (including read-only), a writable field named or sourced from `is_system`, or any `is_owner` fails |
| permission catalog | every literal permission key in a key position (`for_user`'s second argument or `permission=`; literal key keywords as well as positional keys in `require`, `require_any`, `has_permission`, `scope_of`, `_require`; `scope_permissions`, `read_permissions`, `write_permissions`, `*_READERS`) is in the catalog; every project catalog key is used by code or carries a `reserved` reason, and a reserved key that is used fails. At startup rbac refuses a model whose queryset names an unknown key, or allows an `own`-scoped permission without an explicit `owner_field` that points at the staff user |
| secrets | `==`/`!=` where either side names a secret-like value (token, secret, signature, password, hmac, digest, hexdigest, totp, otp, code, recovery_code, csrf, auth, …), calls `.hexdigest()`/`.digest()`, or reads a header/mapping key containing signature/token/secret/auth/password (`headers.get("X-Hub-Signature-256")`, `META["HTTP_AUTHORIZATION"]`); unless the other side is `None`, a number, a boolean or an empty literal. `status_code`/`exit_code`/`returncode` are not secrets. Use `core.security.constant_time_equals`, the only allowed way. Exception: `# guard: not-a-secret: <reason>` |
| processes | `shell=True`; `os.system`, `os.popen`, `os.exec*`, `os.spawn*`, also through `import os as o`, `from os import system` and `getattr(os, "system")` |
| Celery | serializers other than JSON in the configured app; `pickle` in code |
| CORS | `corsheaders`, `CORS_*` settings or `Access-Control-Allow-Origin` anywhere in the repo; any `Access-Control-*` header on a response |
| browser storage | `localStorage`, `sessionStorage`, `indexedDB`, an `Authorization` header or a bearer token in `frontend/src` (ESLint enforces the same) |
| app boundaries | an app importing another app's modules other than `services`/`models` (`core` excepted); the guard's app list must equal the project's own `INSTALLED_APPS` |
| endpoints | **runtime**, two checks. (1) Every URL route (router and ViewSet actions included, sample values for path parameters) gets an anonymous request with GET, HEAD, OPTIONS, POST, PUT, PATCH, DELETE and TRACE; any answer other than 401/403 outside the allowlist fails. A route it cannot sample fails too. (2) A 401/403 is not trusted by itself: for every route, method and action outside the allowlist, the authentication classes must be exactly the default and `IsAuthenticated` itself (not a subclass, not inside `\|`/`~`/`&`) must be among the permissions; other permission classes may only narrow it. A view that overrides `initial`, `check_permissions`, `perform_authentication` or `get_authenticators`, and any plain Django view, fails. The allowlist (`UNAUTHENTICATED_ALLOWLIST`) maps each path to a written reason; a stale entry or a reason under 10 characters fails |
| owner role | **runtime**: no serializer in a project module declares or lists `is_owner` (the flag was removed in PR 3) and none can write `Role.is_system` (above); the model has no `is_owner` field. API tests check that no endpoint assigns, removes, edits or deletes the Owner role |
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
