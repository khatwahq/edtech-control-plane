# Development

Local development only. No server, no deploy, no real secrets: `.env` holds values you generate yourself and is never
committed (`.env.example` has placeholders only).

## Run

```sh
cp .env.example .env    # generate DJANGO_SECRET_KEY and POSTGRES_PASSWORD; set POSTGRES_HOST_PORT if 5432 is taken
docker compose -f docker-compose.dev.yml up --build
```

Every port is bound to `127.0.0.1`. The SPA (Vite, port 5173) proxies `/api/` to Django (port 8000), so the browser
sees one origin and there is no CORS (SECURITY_AND_PERMISSIONS.md §2). Session and CSRF cookies are `__Host-` and
`Secure`; Chrome and Firefox accept them on `http://localhost`, Safari does not.

`DJANGO_DEBUG` is off unless `.env` sets it. Settings: `config/settings/{base,dev,test,prod}.py`; `prod.py` refuses to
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

They fail CI. Each has a repository scan and a proof that it fails on a known-bad example (`fixtures/`).

| Guard | Fails on |
| --- | --- |
| serializers | `fields = "__all__"` or `exclude = ...` anywhere (also refused at class creation by `core.serializers.StrictModelSerializer`) |
| view querysets | in `views.py`/`viewsets.py`/`api.py` (or `views/`, `api/`): any `Model.objects.<x>` other than `Model.objects.for_user(...)`, and `_default_manager`/`_base_manager`. Reviewed exception: `# guard: unscoped-ok: <reason, 10+ chars>` on the line or the line above |
| secrets | `==`/`!=` where either side names a secret-like value (token, secret, signature, password, hmac, digest, totp, csrf, …), unless the other side is `None`, a number, a boolean or an empty literal; and any `shell=True`. Use `core.security.constant_time_equals`. Exception: `# guard: not-a-secret: <reason>` |
| Celery | serializers other than JSON in the configured app; `pickle` in code |
| CORS | `corsheaders`, `CORS_*` settings or `Access-Control-Allow-Origin` anywhere in the repo; any `Access-Control-*` header on a response |
| browser storage | `localStorage`, `sessionStorage`, `indexedDB`, an `Authorization` header or a bearer token in `frontend/src` (ESLint enforces the same) |
| app boundaries | an app importing another app's modules other than `services`/`models` (`core` excepted) |
| endpoints | a URL that is open to anonymous users and not in the allowlist (today: `api/health/`), or a non-DRF view |
| settings | DRF not deny-by-default or not throttled; cookies not `__Host-`, Secure, HttpOnly (session), SameSite=Strict; missing security headers; wildcard hosts; a CORS app or `django.contrib.admin` installed |

import-linter contracts (`backend/pyproject.toml`) keep `core` and `vault` free of business apps, keep apps away from
`config`, and forbid `subprocess`/`pty`/`asyncssh`/`paramiko` everywhere until the `remote` app exists. Extend them
whenever an app is added.

## Merging

Branch protection is not available, so CI is a required check **by convention**: a PR is merged only when every CI
job is green and the owner has approved it.
