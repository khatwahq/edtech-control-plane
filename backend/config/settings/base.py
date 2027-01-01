"""Settings shared by every environment. Secure by default; dev.py and test.py relax only what they must.

Security baseline: docs/SECURITY_AND_PERMISSIONS.md §2 (decision 9).
"""

import tempfile
from pathlib import Path

from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

from config.env import checked_hosts, env_bool, env_int, env_list, env_str

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# The ssh-worker (the one process with SSH_KEK) and the signer (the one with SIGN_KEK; ARCHITECTURE.md §9) run without a
# Django secret key and without DATA_KEK: prod.py refuses them either, and gives each a random secret key per start.
_KEK_WORKER = bool(env_str("SSH_KEK", "") or env_str("SIGN_KEK", "") or env_str("PANEL_SERVICE", "") == "signer")
SECRET_KEY = env_str("DJANGO_SECRET_KEY", "") if _KEK_WORKER else env_str("DJANGO_SECRET_KEY")
DEBUG = env_bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = checked_hosts(env_list("DJANGO_ALLOWED_HOSTS"))

# Only what Phase 1 needs. No django.contrib.admin, no CORS app: the SPA and /api/ share one origin.
# No django.contrib.sessions: sessions are accounts.UserSession rows (server-side, revocable, SECURITY §5).
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "rest_framework",
    "core",
    "accounts",
    "rbac",
    "audit",
    "vault",
    "fleet",
    "releases",
    "notifications",
    "monitoring",
    "remote",
    "features",
    "deployments",
    "crm",
    "onboarding",
    "aireviewer",
    "finance",
    "expenses",
    "envbackup",
    "cloudflare",
    "selfupdate",
    "exports",
    "clientlist",
    "reports",
    "catalogs",
    "learning",
    "video",
]

MIDDLEWARE = [
    "core.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.ContentSecurityPolicyMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    # Replaces Django's session and authentication middleware: request.user comes from a live, full UserSession.
    "accounts.middleware.StaffSessionMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env_str("POSTGRES_DB", "control_plane"),
        "USER": env_str("POSTGRES_USER", "control_plane"),
        "PASSWORD": env_str("POSTGRES_PASSWORD"),
        "HOST": env_str("POSTGRES_HOST", "localhost"),
        "PORT": env_str("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REDIS_URL = env_str("REDIS_URL", "redis://localhost:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }
}

# --- Accounts (SECURITY_AND_PERMISSIONS.md §5) -------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.StaffUser"
AUTHENTICATION_BACKENDS: list[str] = []  # no Django login(): accounts.services authenticates and creates sessions
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]  # argon2id

# Key-encryption key for TOTP seeds and the peppers derived from it (SECURITY_AND_PERMISSIONS.md §3).
DATA_KEK = env_str("DATA_KEK", "")  # empty in the ssh-worker; vault.E001 and prod.py refuse it empty elsewhere
try:
    DATA_KEK_ID = env_int("DATA_KEK_ID", 1)
except ImproperlyConfigured:
    DATA_KEK_ID = None  # vault.E001 reports malformed IDs without exposing the input.
DATA_KEK_RETIRED = env_str("DATA_KEK_RETIRED", "")
# Key-encryption key for the per-server SSH private keys (fleet.ServerCredential; decision 25, design/phase-3.md §2).
# Only the ssh-worker gets it (deploy/compose.prod.yml); in web, worker and beat it is empty, and every use of an SSH
# key there fails (vault.SshKekMissing). vault.E002 checks its form where it is set; prod.py refuses a placeholder.
SSH_KEK = env_str("SSH_KEK", "")
# Key-encryption key of the features signing key (features.SigningKey; decision 36, design/signer.md §3). Only the
# signer service gets it (deploy/compose.prod.yml); everywhere else it is empty, prod.py refuses it outside the signer,
# and features.signer (the one module that reads it) refuses to sign or generate without it.
SIGN_KEK = env_str("SIGN_KEK", "")
# The onboarding wizard's "Create brand request" (opens the platform's pull request): OFF, and no setting turns it on in
# W-1. It needs a GitHub token only the owner can make (INBOX_CP, QUESTIONS); nothing here reads or stores one.
ONBOARDING_BRAND_REQUEST = False
# W-2, editing an EXISTING client's brand (owner 16 Dec 17:11): the panel's bot pushes one commit to the platform
# repository, opens the pull request and merges it once the platform's guard (client-onboard-guard, platform #220)
# has passed it. OFF unless set: it needs the bot's GitHub token, which only the owner creates and holds
# (BRAND_EDIT_GITHUB_TOKEN, read by releases.github at call time, never stored). While off, nothing reaches GitHub.
CLIENT_BRAND_EDIT = env_bool("CLIENT_BRAND_EDIT", default=False)
# How long a brand edit waits for the guard and the platform's checks before it stops and waits for a person.
CLIENT_BRAND_EDIT_WAIT_MINUTES = env_int("CLIENT_BRAND_EDIT_WAIT_MINUTES", 60)
# Panel self-update, the panel's side (R1, decision 53; backend/selfupdate). OFF unless true, and only after the owner's
# OK: then Owners can check for, ask for and approve an update, and the default worker (never web) uses the host's
# request folders, which deploy/compose.selfupdate.yml mounts into it.
PANEL_SELF_UPDATE = env_bool("PANEL_SELF_UPDATE", default=False)
PANEL_SELF_UPDATE_DIR = "/var/lib/cp-update"
# Cloudflare for client domains (decision 50; backend/cloudflare). OFF unless the account id and the panel host's own
# public addresses are set. The API token (CLOUDFLARE_API_TOKEN) is read by cloudflare.api from the default worker's
# environment only, never a Django setting.
CLOUDFLARE_ACCOUNT_ID = env_str("CLOUDFLARE_ACCOUNT_ID", "")
CLOUDFLARE_PANEL_ADDRESSES = env_list("CLOUDFLARE_PANEL_ADDRESSES")  # addresses or CIDR ranges of the panel's host
# The first platform release whose nginx takes the visitor's address from CF-Connecting-IP; empty: proxying is refused.
CLOUDFLARE_MIN_RELEASE = env_str("CLOUDFLARE_MIN_RELEASE", "")
# design/signer.md §5: a risky features file (a removal, a rotation) waits this long, timed by the signer from its own
# clock. 60 minutes unless set; never less than 60 in production (prod.py).
FEATURES_HOLD_MINUTES = env_int("FEATURES_HOLD_MINUTES", 60)
# design/signer.md §5 (owner, 17 Dec): a SUSPEND waits this long instead, and a second Owner (never the requester) may
# approve it sooner. An un-suspend is not held. 15 minutes unless set; production accepts 15 to 1440 (prod.py).
FEATURES_SUSPEND_HOLD_MINUTES = env_int("FEATURES_SUSPEND_HOLD_MINUTES", 15)
# finance (design/finance.md §4.2, §11.3; PR F5a): issuing invoices and credit notes is on. Off only if the accountant
# later asks for it: issuing then answers 409 issuing_disabled. A switch, never a number: no rate lives in settings.
FINANCE_ISSUING_ENABLED = env_bool("FINANCE_ISSUING_ENABLED", default=True)
# The platform's signed sales events (/hooks/sales/, finance.sales): OFF by default (410 sales_disabled), as the
# platform's sender is. Batches per server per hour (the sender sends about one every 10 s while it has events).
SALES_RECEIVER_ENABLED = env_bool("SALES_RECEIVER_ENABLED", default=False)
SALES_BATCHES_PER_HOUR = env_int("SALES_BATCHES_PER_HOUR", default=600)

# The platforms' daily learning documents (edtech-learning/1; docs/design/DATA_LAYER.md §13): off by default, and then
# taken only for the clients a person switched on (learning.LearningCollection). The rate is per server: 31 days are
# sent again in one night at most.
LEARNING_RECEIVER_ENABLED = env_bool("LEARNING_RECEIVER_ENABLED", default=False)
LEARNING_DOCUMENTS_PER_HOUR = env_int("LEARNING_DOCUMENTS_PER_HOUR", default=120)

# The hosted-video service's billing, client by client (backend/video): off by default, and then every /api/video/
# route answers 404. No price stands in a setting: rates and plans are typed in the panel. The credential the use is
# read with (VSTREAM_ACCOUNT_KEY) is never a Django setting: video.usage_client reads it from web's environment.
VIDEO_BILLING_ENABLED = env_bool("VIDEO_BILLING_ENABLED", default=False)
# Creating a client's library at that service and applying its settings (video.library_jobs): off by default, and it
# needs the switch above too. The service's account credential (VSTREAM_ADMIN_KEY) is never a Django setting:
# remote.vstream reads it from the ssh-worker's environment, and prod.py refuses it in every other service.
VIDEO_LIBRARY_ENABLED = env_bool("VIDEO_LIBRARY_ENABLED", default=False)

# remote (phase 3 PR 3e): the only code that opens SSH. It connects to a server's recorded address only when that is
# a public address; True lets it reach loopback and private addresses, for the throwaway-container test only.
# Never set in production (prod.py refuses it).
REMOTE_ALLOW_PRIVATE_ADDRESSES = False
# GAP 4 (docs/design/prepare-server.md): the panel's own address (or network), as edtech-ops-setup.sh --from writes it
# into the server's edtech-ops key line (from="..."): one or more IP addresses or CIDR networks, comma-separated. Empty:
# every "prepare a new server" is refused (not_configured). Read by web (the request) and the ssh-worker (the command).
REMOTE_PREPARE_FROM = env_str("REMOTE_PREPARE_FROM", "")
# GAP 15 (deployments.endpoints): the panel's OWN values that a client server must hold, sent by "Update panel
# endpoints" (never typed in the UI): the registry host servers pull from (their REGISTRY_HOST,
# <registry domain>/edtech) and the base URL their agent reports to (https://<hooks domain>).
# deploy/compose.prod.yml derives both from REGISTRY_DOMAIN and HOOKS_DOMAIN. Empty: every update is refused
# (not_configured). Read by web and the ssh-worker.
PANEL_REGISTRY_HOST = env_str("PANEL_REGISTRY_HOST", "")
PANEL_HOOKS_BASE_URL = env_str("PANEL_HOOKS_BASE_URL", "")

# The image registry (decision 34; design/registry.md; remote.registry). Set for the ssh-worker only, by
# deploy/compose.prod.yml; empty everywhere else, and then every registry call is refused:
#   REGISTRY_INTERNAL_URL  Zot's address on the deployment's internal network (http://zot:5000), for the login check
#                          after a password is set or revoked: a compose service name or loopback only, never public.
#   REGISTRY_AUTH_DIR      the zot-auth volume: htpasswd, Zot's generated config.json, the password ages, the lock.
#   REGISTRY_BASE_CONFIG   deploy/zot/config.json from git (mounted read-only): Zot's whole configuration but the
#                          generated access rules and tag retention.
REGISTRY_INTERNAL_URL = env_str("REGISTRY_INTERNAL_URL", "")
REGISTRY_AUTH_DIR = env_str("REGISTRY_AUTH_DIR", "")
REGISTRY_BASE_CONFIG = env_str("REGISTRY_BASE_CONFIG", "")

# The company address Let's Encrypt writes to about a client server's certificate ("Prepare server", the sites step;
# docs/design/prepare-server.md §9). Empty or out of form: a prepare that needs it is refused (no_contact_email).
ACME_CONTACT_EMAIL = env_str("ACME_CONTACT_EMAIL", "")

# The sealed env backup vault (R27, decision 51; envbackup). ENV_BACKUP_RECIPIENT: the company recovery key's PUBLIC
# half, one "ssh-ed25519 AAAA..." line (web only). Empty or not such a key: uploads are refused. The private half never
# comes near the panel. ENV_BACKUP_DRILL_DAYS: how often each copy's restore drill is due.
ENV_BACKUP_RECIPIENT = env_str("ENV_BACKUP_RECIPIENT", "")
ENV_BACKUP_DRILL_DAYS = env_int("ENV_BACKUP_DRILL_DAYS", 90)
if not 1 <= ENV_BACKUP_DRILL_DAYS <= 366:
    raise ImproperlyConfigured("ENV_BACKUP_DRILL_DAYS must be between 1 and 366")

ACCOUNTS = {
    "SESSION_IDLE_SECONDS": 60 * 60,  # 60 min idle (the owner, 22 Dec 2026)
    "SESSION_ABSOLUTE_SECONDS": 14 * 60 * 60,  # 14 h absolute (the owner, 22 Dec 2026)
    "MFA_PENDING_SECONDS": 5 * 60,
    "ENROLMENT_SECONDS": 15 * 60,
    "STEP_UP_SECONDS": 5 * 60,
    # "Keep me signed in on this device": the device re-creates a normal session with no password and no code for at
    # most this many days from the moment it was trusted; use never extends it (1-30; decision 48, the owner: 30).
    "TRUSTED_DEVICE_DAYS": env_int("TRUSTED_DEVICE_DAYS", 30),
    "LINK_SECONDS": 30 * 60,
    "MFA_MAX_FAILURES_PER_SESSION": 5,
    "LINK_MAX_ATTEMPTS": 5,  # credential checks one link allows, from any network; 5 failures burn it
    "LOCKOUT_THRESHOLD": 5,  # consecutive failures from one address before it is locked for the account
    "LOCKOUT_BASE_SECONDS": 60,  # doubles with each further failure
    "LOCKOUT_MAX_SECONDS": 15 * 60,
    "RECOVERY_CODE_SUSPENSION_HOURS": 24,
    "TOTP_RESET_WAIT_HOURS": env_int("TOTP_RESET_WAIT_HOURS", 48),  # 24-72 (SECURITY §5.3); checked below
    "LAST_SEEN_WRITE_SECONDS": 60,
}
if not 24 <= ACCOUNTS["TOTP_RESET_WAIT_HOURS"] <= 72:
    raise ImproperlyConfigured("TOTP_RESET_WAIT_HOURS must be between 24 and 72")
if not 1 <= ACCOUNTS["TRUSTED_DEVICE_DAYS"] <= 30:
    raise ImproperlyConfigured("TRUSTED_DEVICE_DAYS must be between 1 and 30")

# Roles and grants (SECURITY_AND_PERMISSIONS.md §6.1 rule 6): a dangerous grant takes effect this long after it is made.
RBAC = {"GRANT_DELAY_HOURS": 24}

# Links in emails and on the host terminal point here; the token travels in the URL fragment, never to a server.
PUBLIC_BASE_URL = env_str("PUBLIC_BASE_URL", "http://localhost:5173").rstrip("/")

# --- Email (accounts.notify). SMTP from the environment; no provider chosen yet. dev.py prints to the console. ---
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env_str("EMAIL_HOST", "localhost")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = env_str("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env_str("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", default=True)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env_str("DEFAULT_FROM_EMAIL", "control-plane@localhost")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Cairo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- Cookies (SECURITY_AND_PERMISSIONS.md §2) -------------------------------------------------------------------
# __Host- cookies: Secure, Path=/, no Domain. The session cookie is HttpOnly. The CSRF cookie is read by the SPA,
# which sends it back as X-CSRFToken, so it is not HttpOnly (Django's documented double-submit pattern).
SESSION_COOKIE_NAME = "__Host-cp_session"
TRUSTED_DEVICE_COOKIE_NAME = "__Host-cp_device"  # the trusted-device secret: Secure, HttpOnly, SameSite=Strict, Path=/
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
# Cookie lifetime only, NOT an absolute timeout: Django renews the expiry whenever the session is saved. The absolute
# 14 h and the 60 min idle timeout (SECURITY_AND_PERMISSIONS.md §5.1) are enforced server-side by accounts (PR 2).
SESSION_COOKIE_AGE = 14 * 60 * 60
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_COOKIE_NAME = "__Host-cp_csrftoken"
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = "Strict"
CSRF_HEADER_NAME = "HTTP_X_CSRFTOKEN"
CSRF_TRUSTED_ORIGINS: list[str] = []

# --- Security headers --------------------------------------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'"
)
# HSTS is set in two steps (SECURITY_AND_PERMISSIONS.md §2): prod.py starts short and is raised by configuration.
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

# --- DRF: deny by default, throttled, JSON only ------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.authentication.StaffSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env_str("API_THROTTLE_ANON", "60/min"),
        "user": env_str("API_THROTTLE_USER", "600/min"),
        # SECURITY_AND_PERMISSIONS.md §2
        "login_ip": "5/min",
        "login_account": "10/hour",
        "mfa_session": "5/min",
        "link_ip": "5/min",
        "reset_account": "3/hour",
        "step_up_session": "5/min",
        # phase 1 PR 3d: invitations, resends and re-invitations per actor (each sends an email)
        "invitation_actor": "10/hour",
        # docs/design/crm.md §2.6, §9.2 (crm.throttles), per user: a prospect contact's reveal and the lookup; and the
        # duplicate check of a create or edit that sets a contact (one per save)
        "crm_contact_reveal": env_str("CRM_CONTACT_REVEAL_RATE", "120/hour"),
        "crm_contact_dupcheck": env_str("CRM_CONTACT_DUPCHECK_RATE", "600/hour"),
        # decision 56: export attempts per user (an export that first has to ask for the code is two)
        "export_user": "10/hour",
    },
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "core.exceptions.api_exception_handler",
    # Client address for throttling. 0 = no proxy: always REMOTE_ADDR, X-Forwarded-For is ignored (local dev, tests).
    # prod.py sets 1 or 2 (DJANGO_NUM_PROXIES): the Caddy edge alone, or host nginx then the edge (proxy mode). Each
    # proxy writes the address it saw itself, so the entry DRF reads was written by a proxy, never by the client.
    "NUM_PROXIES": 0,
    "UNAUTHENTICATED_USER": "django.contrib.auth.models.AnonymousUser",
}

# --- Celery (JSON only; config/celery.py enforces it again) ------------------------------------------------------
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = None
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_TIME_LIMIT = env_int("CELERY_TASK_TIME_LIMIT", 30 * 60)
# beat's schedule file: in the system temp directory, never in the working directory (in the dev container that is
# the backend source tree). Losing it only restarts the intervals, which the idempotent sweeps allow.
CELERY_BEAT_SCHEDULE_FILENAME = str(Path(tempfile.gettempdir()) / "celerybeat-schedule")
# beat (ARCHITECTURE.md §1): small idempotent sweeps; each claims its rows with a conditional update.
CELERY_BEAT_SCHEDULE = {
    # panel self-update (decision 53), on the default worker: hands approved requests to the host and reads its
    # answers. Does nothing while PANEL_SELF_UPDATE is off.
    "selfupdate-tick": {"task": "selfupdate.tasks.tick", "schedule": 20, "options": {"expires": 18}},
    # the sealed env backup vault (R27): opens or closes each copy's "restore drill overdue" alert
    "envbackup-drill-check": {"task": "envbackup.tasks.check_drills", "schedule": crontab(hour=6, minute=0)},
    "rbac-record-effective-grants": {"task": "rbac.tasks.record_effective_grants", "schedule": 5 * 60},
    "releases-poll": {"task": "releases.tasks.poll_releases", "schedule": 24 * 60 * 60},
    # the GHCR mirror (decision 34): a run the hard time limit killed (its own ending never ran) is failed with the
    # warning alert, and the run directories it left on the worker's tmpfs are removed
    "releases-mirror-sweep": {"task": "releases.tasks.mirror_sweep", "schedule": 5 * 60},
    # the end of the token that reads the platform's images: an alert 14 and 3 days before (releases.token_expiry)
    "releases-token-expiry": {"task": "releases.tasks.check_token_expiry", "schedule": crontab(hour=6, minute=10)},
    "accounts-announce-returned-permissions": {
        "task": "accounts.tasks.announce_returned_permissions",
        "schedule": 5 * 60,
    },
    # alerts (phase 3 PR 3a): the outbox sweep (new messages whose task was lost, and retries), and the daily audit
    # anchor to Telegram at a fixed time (a crontab, so a beat restart cannot keep postponing it; once per day).
    "notifications-deliver-due": {"task": "notifications.tasks.deliver_due", "schedule": 60},
    "notifications-audit-anchor": {
        "task": "notifications.tasks.send_audit_anchor",
        "schedule": crontab(hour=5, minute=0),
    },
    # the monitoring base (observability O1): the outside probe of every watched server, the end of expired
    # maintenance windows, and the daily cleanup of old revoked report tokens.
    "monitoring-probe-cycle": {"task": "monitoring.tasks.probe_cycle", "schedule": 60},
    "fleet-maintenance-expiry": {"task": "fleet.tasks.end_expired_maintenance", "schedule": 60},
    # O5 follow-up: a client with exactly one server in service and no business source gets it (also the backfill
    # of rows written before the rule), and a retired source is cleared; audited as the system
    "fleet-business-sources": {"task": "fleet.tasks.settle_business_sources", "schedule": 5 * 60},
    "monitoring-prune": {"task": "monitoring.tasks.prune", "schedule": crontab(hour=4, minute=30)},
    # Contabo, read only (decision 49): the tick only checks whether a read is due (every 15 minutes, or on request);
    # with the CONTABO_* settings unset it sends nothing.
    "monitoring-provider-read": {"task": "monitoring.tasks.read_provider", "schedule": 60, "options": {"expires": 55}},
    # O2: the hourly and daily summaries of the agent's reports (the last hours are rebuilt, so late reports count)
    "monitoring-rollup": {"task": "monitoring.tasks.rollup", "schedule": crontab(minute=5)},
    # Cloudflare (decision 50): poll zones waiting for their nameservers, re-send lost steps, end stuck ones. Does
    # nothing while Cloudflare is not set up.
    "cloudflare-tick": {"task": "cloudflare.tasks.tick", "schedule": 5 * 60, "options": {"expires": 240}},
    # phase 3 PR 3e: what the ssh-worker did (fleet.models.SshEvent) becomes audit events, the critical host-key alert
    # and the Owner notices here, in the default worker: the ssh-worker has no DATA_KEK, SMTP or Telegram.
    "fleet-chain-ssh-events": {"task": "fleet.tasks.chain_ssh_events", "schedule": 60},
    # phase 3 PR 3e: a one-time bootstrap SSH key is destroyed 24 h after it was issued, whatever happened (WORKFLOWS.md
    # §4). On the default worker on purpose: destroying needs no SSH_KEK and must not wait for the ssh-worker.
    "fleet-bootstrap-key-expiry": {"task": "fleet.tasks.destroy_expired_bootstrap_keys", "schedule": 5 * 60},
    # the registry (decision 34), on the ssh-worker's queue: a per-deploy pull password left behind by a crash is
    # revoked once past design/phase-3.md §5.2's deadline; the access rules and tag retention follow the clients (also
    # sent at once when a client is added, archived or restored). Both do nothing where the registry is not configured.
    # ``expires``: the ssh-worker runs one task at a time, so a sweep queued behind a 25-minute deploy is dropped, not
    # piled up (the next minute's runs after it; review note on PR #53).
    "remote-registry-sweep": {"task": "remote.tasks.registry_sweep", "schedule": 60, "options": {"expires": 55}},
    "remote-registry-sync": {"task": "remote.tasks.registry_sync", "schedule": 10 * 60},
    # the features signer (decision 36; design/signer.md): on the signer's queue, held requests whose hold has ended
    # (and requests whose task was lost) are signed, and files with 10 days left are renewed. On the default worker,
    # what the signer did (features.SignEvent) becomes audit events, the hold alerts and the Owner notices.
    "features-sign-due": {"task": "features.sign_due", "schedule": 60},
    "features-renew-due": {"task": "features.renew_due", "schedule": 60 * 60},
    "features-chain-sign-events": {"task": "features.chain_sign_events", "schedule": 60},
    # the deploy engine (PR 3f), on the default worker: the ssh-worker's deploy events become audit events and alerts;
    # unconfirmed deployments expire; finished runs are verified against the reported version; unknown ones observed.
    "deployments-tick": {"task": "deployments.tasks.tick", "schedule": 60},
    # W-2, a client's brand edit (onboarding.brand_edits): reads the client's brand from the platform, pushes the
    # confirmed edit, follows the guard and merges. Does nothing while CLIENT_BRAND_EDIT is off (no GitHub call).
    "releases-brand-edit-tick": {"task": "releases.tasks.brand_edit_tick", "schedule": 60, "options": {"expires": 55}},
    # GAP 4, prepare a new server (docs/design/prepare-server.md): a step past its deadline ends (timeout, or key_left
    # for the key removal); a prepare whose root key was left is followed until the key is gone.
    "deployments-prepare-tick": {"task": "deployments.tasks.prepare_tick", "schedule": 60},
    # GAP 15, panel endpoints (deployments.endpoints): a show or set job past its deadline ends (timeout).
    "deployments-endpoints-tick": {"task": "deployments.tasks.endpoints_tick", "schedule": 60},
    # a site's contact and payment values (deployments.site_settings): a read past its deadline ends (no_answer).
    "deployments-site-settings-tick": {"task": "deployments.tasks.site_settings_tick", "schedule": 60},
    # whose SSH key may log in to a server (deployments.server_logins): deadlines, lost answers, the audit of the ends.
    "deployments-server-logins-tick": {"task": "deployments.tasks.server_logins_tick", "schedule": 60},
    # the sealed env files of each server, fetched into the vault (deployments.env_copies): who is due, and the warning.
    "deployments-env-copies-tick": {"task": "deployments.tasks.env_copies_tick", "schedule": 60},
    # a client's library at the video service (video.library_jobs): a job past its deadline ends, and every ended one
    # goes into the audit log, which the ssh-worker cannot write. Then the alerts about libraries nobody reads.
    "video-library-tick": {"task": "video.tasks.library_tick", "schedule": 60},
    # features delivery (PR 3h), on the default worker: the ssh-worker's delivery events become audit events and
    # alerts; renewals and files signed after their hold are delivered (a renewal not confirmed again every hour);
    # lost deliveries are confirmed from the server's report; the renewal alerts (10 days, 3 days, expired).
    "deployments-purge-tick": {"task": "deployments.tasks.purge_tick", "schedule": 60},
    "deployments-features-tick": {"task": "deployments.tasks.features_tick", "schedule": 60},
    # finance (design/finance.md §2.5, PR F2): from the 3rd (Cairo), a client whose last month's report has not arrived
    # gets the "monthly report missing" warning, for finance readers and Owners only. Hourly and idempotent.
    "finance-check-monthly-reports": {"task": "finance.tasks.check_monthly_reports", "schedule": crontab(minute=20)},
    # finance (design/finance.md §1.6, PR F3): every server's cost for the month that just closed, on the 2nd at 01:00
    # (beat's crontabs follow TIME_ZONE, Africa/Cairo). A re-run replaces the month's rows.
    "finance-server-cost-months": {
        "task": "finance.tasks.compute_server_cost_months",
        "schedule": crontab(minute=0, hour=1, day_of_month=2),
    },
    # finance (design/finance.md §4.1, PR F5a): the month's invoice drafts on the 3rd at 06:00 (Cairo), after the
    # monthly report is due; never issued by the job. Then daily: issued invoices past their due date become overdue.
    "finance-invoice-drafts": {
        "task": "finance.tasks.generate_invoice_drafts",
        "schedule": crontab(minute=0, hour=6, day_of_month=3),
    },
    "finance-reconcile-sales": {"task": "finance.tasks.reconcile_sales", "schedule": 5 * 60},
    # finance (design/finance.md §2.4): issued invoices whose month's sales or orders changed since. Finds, never fixes.
    "finance-invoice-corrections": {
        "task": "finance.tasks.check_invoice_corrections",
        "schedule": 15 * 60,
        "options": {"expires": 600},
    },
    "finance-overdue-invoices": {
        "task": "finance.tasks.sweep_overdue_invoices",
        "schedule": crontab(minute=30, hour=6),
    },
    # finance (design/finance.md §4.6): service charges that wait for a contract, daily at 06:45 (Cairo)
    "finance-waiting-charges": {
        "task": "finance.tasks.sweep_waiting_charges",
        "schedule": crontab(minute=45, hour=6),
    },
    # expenses: the reminders before each vendor's due date, and the overdue one after it (Cairo; idempotent)
    "expenses-vendor-reminders": {
        "task": "expenses.tasks.remind_vendor_due",
        "schedule": crontab(minute=0, hour=7),
    },
}
# The ssh-worker (ARCHITECTURE.md §1, §3) consumes only the "ssh" queue, and every task of remote goes there; the other
# workers consume only the default queue, so an SSH task can never run in a process without SSH_KEK by mistake.
SSH_QUEUE = "ssh"
# The signer (decision 36) consumes only the "sign" queue, one task at a time; only its three tasks go there.
SIGN_QUEUE = "sign"
CELERY_TASK_ROUTES = {
    "remote.tasks.*": {"queue": SSH_QUEUE},
    "remote.deploy_jobs.*": {"queue": SSH_QUEUE},  # the deploy engine's dry-run and run (PR 3f)
    "remote.feature_jobs.*": {"queue": SSH_QUEUE},  # features delivery: features install (PR 3h)
    "remote.prepare_jobs.*": {"queue": SSH_QUEUE},  # GAP 4: prepare a new server (scan, setup as root, key removal)
    "remote.endpoint_jobs.*": {"queue": SSH_QUEUE},  # GAP 15: panel-endpoints show and set
    "remote.purge_jobs.*": {"queue": SSH_QUEUE},  # go-live: the demo purge
    "remote.env_copy_jobs.*": {"queue": SSH_QUEUE},  # a server's sealed env files, fetched
    "remote.server_login_jobs.*": {"queue": SSH_QUEUE},  # whose SSH key may log in to a server
    "remote.site_settings_jobs.*": {"queue": SSH_QUEUE},  # a site's contact and payment values, read
    "remote.video_jobs.*": {"queue": SSH_QUEUE},  # a client's library at the video service: the credential is there
    "features.sign": {"queue": SIGN_QUEUE},
    "features.sign_due": {"queue": SIGN_QUEUE},
    "features.renew_due": {"queue": SIGN_QUEUE},
}
# The ssh-worker's deploy tasks are not in a ``tasks`` module (import-linter keeps remote.tasks away from the SSH
# client), so Celery imports them here; web sends them by name.
CELERY_INCLUDE = [
    "remote.deploy_jobs",
    "remote.feature_jobs",
    "remote.prepare_jobs",
    "remote.endpoint_jobs",
    "remote.video_jobs",
    "remote.purge_jobs",
    "remote.env_copy_jobs",
    "remote.server_login_jobs",
    "remote.site_settings_jobs",
]
# The Telegram channel (notifications.telegram) reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from the environment when
# it sends, with no default; prod.py refuses to start without them. They are never Django settings.

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env_str("DJANGO_LOG_LEVEL", "INFO")},
    # audit.record() writes here until the AuditEvent table arrives (PR 4); never below INFO.
    "loggers": {"audit": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}
