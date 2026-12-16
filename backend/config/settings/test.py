"""Test settings. A random secret key per run; nothing secret is stored in the repository."""

import base64
import os
import secrets

os.environ.setdefault("DJANGO_SECRET_KEY", secrets.token_urlsafe(64))
os.environ.setdefault("DATA_KEK", base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
os.environ.setdefault("POSTGRES_PASSWORD", secrets.token_urlsafe(16))  # overridden by CI and docker compose

from .base import *  # noqa: F403
from .base import ACCOUNTS, INSTALLED_APPS

DEBUG = False
ALLOWED_HOSTS = ["testserver"]
INSTALLED_APPS = [*INSTALLED_APPS, "tests.scopedapp"]
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
# Speed only; tests hold no real passwords. tests/accounts checks that base settings use argon2id.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
CELERY_TASK_ALWAYS_EAGER = True
# The step-up grace window is off in the general suite (each test then needs its own proof, as it always did); the tests
# of the grace window itself turn it on.
ACCOUNTS = {**ACCOUNTS, "STEP_UP_GRACE_SECONDS": 0}
