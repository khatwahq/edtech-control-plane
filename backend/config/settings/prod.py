"""Production. Every value that matters must come from the environment; nothing falls back to a dev default."""

import os
import secrets

from django.core.exceptions import ImproperlyConfigured

from config.env import checked_hosts, env_int, env_list
from notifications import telegram
from vault.services import parse_kek, parse_ring

from .base import *  # noqa: F403
from .base import (
    DATA_KEK,
    DATA_KEK_ID,
    DATA_KEK_RETIRED,
    DEBUG,
    FEATURES_HOLD_MINUTES,
    FEATURES_SUSPEND_HOLD_MINUTES,
    REMOTE_ALLOW_PRIVATE_ADDRESSES,
    SECRET_KEY,
    SIGN_KEK,
    SSH_KEK,
)

if DEBUG:
    raise ImproperlyConfigured("DJANGO_DEBUG must be off in production")

# The ssh-worker (phase 3 PR 3e; ARCHITECTURE.md §9) is the one process with SSH_KEK, and it holds SSH_KEK and the
# database only (and, when set, the video service's account credential, below): no DATA_KEK (the default worker
# records its events in the audit chain, fleet.models.SshEvent), no
# Django secret key (it serves no request and signs nothing: it gets a random one per start), no SMTP password and no
# Telegram bot. A process that has SSH_KEK and any of these is refused, so a compose edit cannot hand them over.
SSH_WORKER = bool(SSH_KEK)
SSH_WORKER_NEVER = (
    "DATA_KEK",
    "DATA_KEK_RETIRED",
    "DJANGO_SECRET_KEY",
    "EMAIL_HOST_PASSWORD",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "RELEASES_GITHUB_TOKEN",
    # the mirror's credentials (decision 34; releases.mirror): the default worker's only
    "GHCR_USERNAME",
    "GHCR_TOKEN",
    "REGISTRY_MIRROR_PASSWORD",
    "BRAND_EDIT_GITHUB_TOKEN",
    # the AI Speaking Reviewer's admin credential (decision 52): web's only
    "AI_REVIEWER_ADMIN_KEY",
    # the video service's read-only credential (video.usage_client): web's only
    "VSTREAM_ACCOUNT_KEY",
)
# The GHCR mirror (decision 34; releases.mirror): only the default worker (PANEL_SERVICE=worker in
# deploy/compose.prod.yml) holds the GHCR credential and the registry's `mirror` password. web, beat, migrate and the
# ssh-worker never do, so a compose edit that hands them over (to x-backend-env, say) stops the service at start.
# The ssh-worker holds the mirror's bcrypt HASH only (it keeps Zot's htpasswd line); nobody else needs it.
PANEL_SERVICE = os.environ.get("PANEL_SERVICE", "")
MIRROR_CREDENTIALS = ("GHCR_USERNAME", "GHCR_TOKEN", "REGISTRY_MIRROR_PASSWORD")
if PANEL_SERVICE not in ("", "worker", "signer"):
    raise ImproperlyConfigured("PANEL_SERVICE must be empty, worker or signer")
if PANEL_SERVICE == "worker" and SSH_WORKER:
    raise ImproperlyConfigured("PANEL_SERVICE=worker is the default worker; the ssh-worker (SSH_KEK set) is not")
# The features signer (decision 36; design/signer.md §3; ARCHITECTURE.md §9) is the one process with SIGN_KEK, and it
# holds SIGN_KEK and the database only: no DATA_KEK (the default worker chains its events, features.SignEvent), no
# Django secret key (a random one per start), no SMTP, Telegram, GitHub or GHCR credential, no SSH_KEK and nothing of
# the registry. It is named by PANEL_SERVICE=signer, so SIGN_KEK in any other service (web, worker, beat, migrate, the
# ssh-worker) stops it at start, and the signer without SIGN_KEK does not start either.
SIGNER = PANEL_SERVICE == "signer"
SIGNER_NEVER = (*SSH_WORKER_NEVER, "SSH_KEK", "REGISTRY_MIRROR_HTPASSWD_HASH")
if SIGN_KEK and not SIGNER:
    raise ImproperlyConfigured("only the signer (PANEL_SERVICE=signer) may have: SIGN_KEK")
if SIGNER:
    if parse_kek(SIGN_KEK, "SIGN_KEK").startswith(b"dev-only"):
        raise ImproperlyConfigured("SIGN_KEK must not use a dev placeholder")
    _held = [name for name in SIGNER_NEVER if os.environ.get(name)]
    if _held:
        raise ImproperlyConfigured(f"the signer (SIGN_KEK set) must not have: {', '.join(_held)}")
    SECRET_KEY = secrets.token_urlsafe(64)
if not 60 <= FEATURES_HOLD_MINUTES <= 24 * 60:
    raise ImproperlyConfigured("FEATURES_HOLD_MINUTES must be from 60 to 1440 in production (design/signer.md §5)")
if not 15 <= FEATURES_SUSPEND_HOLD_MINUTES <= 24 * 60:
    raise ImproperlyConfigured(
        "FEATURES_SUSPEND_HOLD_MINUTES must be from 15 to 1440 in production (design/signer.md §5)"
    )
_mirror_held = [name for name in MIRROR_CREDENTIALS if os.environ.get(name)]
if _mirror_held and not SSH_WORKER and not SIGNER and PANEL_SERVICE != "worker":
    raise ImproperlyConfigured(f"only the worker (PANEL_SERVICE=worker) may have: {', '.join(_mirror_held)}")
# W-2 (onboarding.brand_edits): the brand-edit bot's token can write to the platform repository. Only the default
# worker runs the bot (releases.tasks.brand_edit_tick), so only it may hold the token; a compose edit that hands it to
# web, beat, migrate, the signer or the ssh-worker stops that service at start.
if os.environ.get("BRAND_EDIT_GITHUB_TOKEN") and (SSH_WORKER or SIGNER or PANEL_SERVICE != "worker"):
    raise ImproperlyConfigured("only the worker (PANEL_SERVICE=worker) may have: BRAND_EDIT_GITHUB_TOKEN")
# Contabo (decision 49; monitoring.contabo): the API user's four credentials are the default worker's only. web reads
# the snapshot the worker writes, so a compose edit that hands a credential to any other service stops it at start.
_contabo_held = [
    name
    for name in ("CONTABO_CLIENT_ID", "CONTABO_CLIENT_SECRET", "CONTABO_API_USER", "CONTABO_API_PASSWORD")
    if os.environ.get(name)
]
if _contabo_held and (SSH_WORKER or SIGNER or PANEL_SERVICE != "worker"):
    raise ImproperlyConfigured(f"only the worker (PANEL_SERVICE=worker) may have: {', '.join(_contabo_held)}")
# Decision 52: only web calls the AI Speaking Reviewer (a new client key passes straight to the person who asked, so no
# task carries it). The ssh-worker and the signer refuse its credential above; the default worker here.
if os.environ.get("AI_REVIEWER_ADMIN_KEY") and PANEL_SERVICE == "worker":
    raise ImproperlyConfigured("only web may have: AI_REVIEWER_ADMIN_KEY")
# The video service's read-only credential (scope analytics:read; video.usage_client): the hourly command runs in web.
# The ssh-worker and the signer refuse it above, the default worker here. beat and migrate cannot be told from web by a
# setting: compose hands it to neither, and a test reads the compose files.
if os.environ.get("VSTREAM_ACCOUNT_KEY") and PANEL_SERVICE == "worker":
    raise ImproperlyConfigured("only web may have: VSTREAM_ACCOUNT_KEY")
# decision 50: the Cloudflare API token is the default worker's alone
if os.environ.get("CLOUDFLARE_API_TOKEN") and (SSH_WORKER or SIGNER or PANEL_SERVICE != "worker"):
    raise ImproperlyConfigured("only the worker (PANEL_SERVICE=worker) may have: CLOUDFLARE_API_TOKEN")
# The video service's account credential can delete every client's library: the ssh-worker's alone (remote.vstream). A
# compose edit that hands it to web, the default worker, beat, migrate or the signer stops that service at start.
if os.environ.get("VSTREAM_ADMIN_KEY") and not SSH_WORKER:
    raise ImproperlyConfigured("only the ssh-worker (SSH_KEK set) may have: VSTREAM_ADMIN_KEY")
if os.environ.get("REGISTRY_MIRROR_HTPASSWD_HASH") and not SSH_WORKER:
    raise ImproperlyConfigured("REGISTRY_MIRROR_HTPASSWD_HASH is for the ssh-worker (SSH_KEK set) only")
if SSH_WORKER:
    _ssh_kek = parse_kek(SSH_KEK, "SSH_KEK")
    if _ssh_kek.startswith(b"dev-only"):
        raise ImproperlyConfigured("SSH_KEK must not use a dev placeholder")
    _held = [name for name in SSH_WORKER_NEVER if os.environ.get(name)]
    if _held:
        raise ImproperlyConfigured(f"the ssh-worker (SSH_KEK set) must not have: {', '.join(_held)}")
    SECRET_KEY = secrets.token_urlsafe(64)
elif not SIGNER:
    if len(SECRET_KEY) < 50 or SECRET_KEY.lower().startswith(("change-me", "placeholder", "django-insecure")):
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is missing, too short or a placeholder")
    if any(key.startswith(b"dev-only") for key in parse_ring(DATA_KEK_ID, DATA_KEK, DATA_KEK_RETIRED).values()):
        raise ImproperlyConfigured("DATA_KEK must not use a dev placeholder")
if REMOTE_ALLOW_PRIVATE_ADDRESSES:
    raise ImproperlyConfigured("REMOTE_ALLOW_PRIVATE_ADDRESSES is for the throwaway-container test only")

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
# The ssh-worker and the signer send nothing (they have no bot): the default worker opens their alerts.
if not SSH_WORKER and not SIGNER and not telegram.TOKEN_PATTERN.fullmatch(os.environ.get(telegram.TOKEN_ENV, "")):
    raise ImproperlyConfigured(f"{telegram.TOKEN_ENV} is required in production (the bot token, <digits>:<secret>)")
if not SSH_WORKER and not SIGNER and not telegram.CHAT_PATTERN.fullmatch(os.environ.get(telegram.CHAT_ENV, "")):
    raise ImproperlyConfigured(f"{telegram.CHAT_ENV} is required in production (a chat id, or @channel)")
