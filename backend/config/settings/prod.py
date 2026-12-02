"""Production. Every value that matters must come from the environment; nothing falls back to a dev default."""

from django.core.exceptions import ImproperlyConfigured

from config.env import checked_hosts, env_int, env_list

from .base import *  # noqa: F403
from .base import DEBUG, SECRET_KEY

if DEBUG:
    raise ImproperlyConfigured("DJANGO_DEBUG must be off in production")
if len(SECRET_KEY) < 50 or SECRET_KEY.lower().startswith(("change-me", "placeholder", "django-insecure")):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY is missing, too short or a placeholder")

ALLOWED_HOSTS = checked_hosts(env_list("DJANGO_ALLOWED_HOSTS"))
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS is required in production")

# TLS ends at nginx on the same host, which sets X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
# HSTS in two steps: start at 300 s, raise to a long value once TLS is verified (configuration, not code).
SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 300)
# Deliberate: no includeSubDomains and no preload while HSTS is in its first step (SECURITY_AND_PERMISSIONS.md §2).
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
