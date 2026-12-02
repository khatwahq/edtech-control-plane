"""Production. Every value that matters must come from the environment; nothing falls back to a dev default."""

import base64
import binascii

from django.core.exceptions import ImproperlyConfigured

from config.env import checked_hosts, env_int, env_list

from .base import *  # noqa: F403
from .base import DATA_KEK, DEBUG, SECRET_KEY

if DEBUG:
    raise ImproperlyConfigured("DJANGO_DEBUG must be off in production")
if len(SECRET_KEY) < 50 or SECRET_KEY.lower().startswith(("change-me", "placeholder", "django-insecure")):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY is missing, too short or a placeholder")

try:
    _kek = base64.urlsafe_b64decode(DATA_KEK.encode("ascii"))
except (binascii.Error, UnicodeEncodeError, ValueError):
    _kek = b""
if len(_kek) != 32 or _kek.startswith(b"dev-only"):
    raise ImproperlyConfigured("DATA_KEK is missing, not 32 bytes of urlsafe base64, or the dev placeholder")

ALLOWED_HOSTS = checked_hosts(env_list("DJANGO_ALLOWED_HOSTS"))
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS is required in production")

# Production always runs behind exactly one proxy: nginx on the same host terminates TLS, sets X-Forwarded-Proto and
# appends the client address to X-Forwarded-For (ARCHITECTURE.md §9). Never expose gunicorn directly.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
REST_FRAMEWORK = {**REST_FRAMEWORK, "NUM_PROXIES": 1}
SECURE_SSL_REDIRECT = True
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"  # never the console in production
# HSTS in two steps: start at 300 s, raise to a long value once TLS is verified (configuration, not code).
SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 300)
# Deliberate: no includeSubDomains and no preload while HSTS is in its first step (SECURITY_AND_PERMISSIONS.md §2).
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
