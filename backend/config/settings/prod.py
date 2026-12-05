"""Production. Every value that matters must come from the environment; nothing falls back to a dev default."""

import os

from django.core.exceptions import ImproperlyConfigured

from config.env import checked_hosts, env_int, env_list
from notifications import telegram
from vault.services import parse_ring

from .base import *  # noqa: F403
from .base import DATA_KEK, DATA_KEK_ID, DATA_KEK_RETIRED, DEBUG, SECRET_KEY

if DEBUG:
    raise ImproperlyConfigured("DJANGO_DEBUG must be off in production")
if len(SECRET_KEY) < 50 or SECRET_KEY.lower().startswith(("change-me", "placeholder", "django-insecure")):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY is missing, too short or a placeholder")

if any(key.startswith(b"dev-only") for key in parse_ring(DATA_KEK_ID, DATA_KEK, DATA_KEK_RETIRED).values()):
    raise ImproperlyConfigured("DATA_KEK must not use a dev placeholder")

ALLOWED_HOSTS = checked_hosts(env_list("DJANGO_ALLOWED_HOSTS"))
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS is required in production")

# Production always runs behind proxies on the same host; never expose gunicorn directly (ARCHITECTURE.md §9).
#   1 (default): standalone server. The Caddy edge (deploy/edge/Caddyfile) terminates TLS and sets X-Forwarded-For to
#     the client address it saw.
#   2: shared server (deploy/compose.proxy.yml). Host nginx terminates TLS and sets X-Forwarded-For to its peer; the
#     edge trusts only nginx and appends its own peer. The client is then the second entry from the right.
# Either way the entry Django reads was written by a proxy, never by the client (SECURITY_AND_PERMISSIONS.md §2).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
NUM_PROXIES = env_int("DJANGO_NUM_PROXIES", 1)
if NUM_PROXIES not in (1, 2):
    raise ImproperlyConfigured("DJANGO_NUM_PROXIES must be 1 (standalone server) or 2 (behind host nginx)")
REST_FRAMEWORK = {**REST_FRAMEWORK, "NUM_PROXIES": NUM_PROXIES}
SECURE_SSL_REDIRECT = True
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"  # never the console in production
# HSTS in two steps: start at 300 s, raise to a long value once TLS is verified (configuration, not code).
SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 300)
# Deliberate: no includeSubDomains and no preload while HSTS is in its first step (SECURITY_AND_PERMISSIONS.md §2).
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

# Critical alerts go to Telegram (decision 12, design/phase-3.md §6.1): without a usable bot token and chat, a critical
# alert would reach only the panel and email. Read here only to refuse a bad start; notifications.telegram reads them
# again when it sends. Neither value is ever printed.
if not telegram.TOKEN_PATTERN.fullmatch(os.environ.get(telegram.TOKEN_ENV, "")):
    raise ImproperlyConfigured(f"{telegram.TOKEN_ENV} is required in production (the bot token, <digits>:<secret>)")
if not telegram.CHAT_PATTERN.fullmatch(os.environ.get(telegram.CHAT_ENV, "")):
    raise ImproperlyConfigured(f"{telegram.CHAT_ENV} is required in production (a chat id, or @channel)")
