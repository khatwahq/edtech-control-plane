# edtech-control-plane

Internal system that runs the white-label LMS business: clients from lead to support, their servers, releases
and deploys. It holds access to every teacher server, so security is the first requirement.

Status: **Phase 1** (skeleton and security baseline done; accounts in progress, then roles and the audit log). The design lives in
[`docs/`](docs/); the phases are in [`docs/PHASES.md`](docs/PHASES.md).

The LMS itself lives in a separate repository (`edtech-platform-fullstack`). This repository never changes it.

## Layout

| Path | What |
| --- | --- |
| `backend/` | Django 5.2 LTS + DRF + Celery, PostgreSQL, Redis. Apps: `core`, `accounts`, `rbac`, `audit`, `vault` |
| `frontend/` | React + TypeScript + Tailwind (shadcn style), RTK Query, sonner, Radix Dialog |
| `docker-compose.dev.yml` | local Postgres, Redis, backend, worker and frontend |
| `.github/workflows/ci.yml` | CI: backend, guard tests, frontend, dependency audit, secret scan |
| `docs/` | design (Phase 0) and [`DEVELOPMENT.md`](docs/DEVELOPMENT.md) |

## Quick start (local only)

```sh
cp .env.example .env && docker compose -f docker-compose.dev.yml up --build   # placeholders work locally
```

- SPA: http://localhost:5173 (it proxies `/api/` to Django, so the browser sees one origin)
- API health: http://localhost:8000/api/health/
- First Owner: `docker compose -f docker-compose.dev.yml exec backend python manage.py create_owner --email … --name …`
  (prompts for the password); the first sign-in enrols the authenticator. Details in `docs/DEVELOPMENT.md`.

## Tests

```sh
docker compose -f docker-compose.dev.yml run --rm backend pytest          # backend + guard tests
docker compose -f docker-compose.dev.yml run --rm backend ruff check .
docker compose -f docker-compose.dev.yml run --rm backend lint-imports
cd frontend && npm ci && npm run lint && npm run typecheck && npm test && npm run build
```

Without Docker for the apps, see [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md).

Proprietary. All rights reserved. No license is granted.
