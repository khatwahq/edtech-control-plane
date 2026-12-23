# Backend image (web, Celery worker and beat). Two targets:
#   prod: runtime requirements only, gunicorn, non-root. Built by deploy/compose.prod.yml (`target: prod`).
#   dev (the last stage, so the default): adds the development tools; used by docker-compose.dev.yml and CI.
# python:3.13-slim (pinned by digest; docs/DEVELOPMENT.md, "Image digests")
FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# cpworker (10871) is reserved for the worker alone: the one uid that may write self-update requests on the host
# (deploy/host/install-cp-update.sh; decision 53). No service runs as it yet.
RUN groupadd --system app && useradd --system --gid app --home-dir /app app \
    && groupadd --gid 10871 cpworker \
    && useradd --uid 10871 --gid cpworker --no-create-home --home-dir /app --shell /usr/sbin/nologin cpworker
WORKDIR /app

COPY requirements/ requirements/
RUN pip install --require-hashes -r requirements/base.txt


# Production: no dev tools, no tests, code owned by root and read-only to the app user.
FROM base AS prod
# skopeo, from Debian's own packages (trixie: 1.18.0+ds1-1, built as +b5, read 2026-12-08): the GHCR mirror copies a
# release's images into zot by digest with it (decision 34; releases/mirror.py; only the worker holds its
# credentials). No recommended packages; the build stops if Debian ships another minor version, so a change of the
# tool is a reviewed PR.
RUN apt-get update \
    && apt-get install -y --no-install-recommends skopeo \
    && rm -rf /var/lib/apt/lists/* \
    && skopeo --version | grep -Eq '^skopeo version 1\.18\.'
COPY . .
RUN rm -rf tests requirements/dev.* && python -m compileall -q . >/dev/null
# The ssh-worker's mount point of the zot-auth volume (deploy/compose.prod.yml): an empty named volume takes this
# directory's owner when it is first mounted, so the ssh-worker (the registry's one writer) can write there.
RUN mkdir -p /var/lib/zot-auth && chown app:app /var/lib/zot-auth && chmod 0755 /var/lib/zot-auth
USER app
EXPOSE 8000
# Workers and the rest come from deploy/compose.prod.yml; this default is only a fallback.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--worker-tmp-dir", "/dev/shm"]


# Development (default target): adds the dev requirements; the source is mounted over /app by the dev compose file.
FROM base AS dev
RUN pip install --require-hashes -r requirements/base.txt -r requirements/dev.txt
COPY --chown=app:app . .
USER app

EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
