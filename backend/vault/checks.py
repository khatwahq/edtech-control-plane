"""System checks: DATA_KEK is a well-formed key, in every environment; SSH_KEK too, where it is set.

Without it, a placeholder or malformed DATA_KEK only shows up at the first sign-in, as a 500. ``runserver``,
``migrate`` and ``check`` run this check, so the problem is reported at startup instead. The message never contains
the value. (Production settings also refuse the dev placeholder at import: config/settings/prod.py.)
"""

from django.conf import settings
from django.core import checks
from django.core.exceptions import ImproperlyConfigured

from .services import parse_kek, parse_ring

GENERATE_HINT = (
    "Set DATA_KEK in your environment (.env) to 32 random bytes, urlsafe base64. Generate one with: "
    'python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"'
)


@checks.register()
def check_data_kek(app_configs=None, **kwargs):
    if getattr(settings, "SSH_KEK", "") and not settings.DATA_KEK:
        return []  # the ssh-worker: it holds SSH_KEK and never DATA_KEK (ARCHITECTURE.md §9)
    try:
        parse_ring(settings.DATA_KEK_ID, settings.DATA_KEK, settings.DATA_KEK_RETIRED)
    except ImproperlyConfigured as exc:
        return [checks.Error(f"DATA_KEK is not a valid key: {exc}.", hint=GENERATE_HINT, id="vault.E001")]
    return []


@checks.register()
def check_ssh_kek(app_configs=None, **kwargs):
    """SSH_KEK is optional (only the ssh-worker holds it); when it is set it must be a well-formed key."""
    value = getattr(settings, "SSH_KEK", "")
    if not value:
        return []
    try:
        parse_kek(value, "SSH_KEK")
    except ImproperlyConfigured as exc:
        hint = GENERATE_HINT.replace("DATA_KEK", "SSH_KEK")
        return [checks.Error(f"SSH_KEK is not a valid key: {exc}.", hint=hint, id="vault.E002")]
    return []
