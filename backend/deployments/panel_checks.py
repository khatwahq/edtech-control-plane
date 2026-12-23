"""The wizard's panel-wide checks: is this panel set up for the steps that need something outside the client's records?

Reads settings and stored state only: no outbound call, no write. The answer holds fixed codes, never a setting's value,
a release's tag or an error's text. The web process holds neither the Cloudflare nor the Contabo secrets, so ``ok`` says
the settings it can see are there (Contabo: the worker's last read), not that a token works.

``step`` is the wizard step (``onboarding.readiness``) that the check belongs to; statuses mean the same there.
``off``: an optional part whose settings are unset.

It lives here because ``onboarding`` may import neither ``deployments`` nor ``monitoring``.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from cloudflare import services as cloudflare
from envbackup import services as envbackup
from monitoring.models import ProviderSync

from . import provisioning

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"

SYNC_OK = "ok"  # ProviderSync.outcome of a read that worked (monitoring.provider_sync), not a check status
# the worker reads Contabo every 15 minutes; older than this means reads stopped
CONTABO_FRESH = timedelta(hours=1)


def _prepare_address() -> tuple[str, str]:
    # unset is not "off": every Prepare is refused without it
    return ("address_set", OK) if provisioning.configured_from() else ("address_missing", BLOCKED)


def _prepare_release() -> tuple[str, str]:
    return ("release_available", OK) if provisioning.has_usable_release() else ("no_usable_release", BLOCKED)


def _recovery_key() -> tuple[str, str]:
    if envbackup.configured_tag():
        return "recovery_key_set", OK
    if settings.ENV_BACKUP_RECIPIENT.strip():
        return "recovery_key_invalid", WARN
    return "not_configured", OFF


def _cloudflare() -> tuple[str, str]:
    if cloudflare.enabled():
        return "cloudflare_set", OK
    if settings.CLOUDFLARE_ACCOUNT_ID or settings.CLOUDFLARE_PANEL_ADDRESSES:
        return "cloudflare_incomplete", WARN  # one of the two is missing, or an address cannot be read
    return "not_configured", OFF


def _contabo() -> tuple[str, str]:
    # guard: unscoped-ok: the system's own single state row; only its outcome word and time are used
    state = ProviderSync.objects.filter(pk=1).first()
    if state is None or not state.outcome:
        return "contabo_never_read", WARN
    if state.outcome == "not_configured":
        return "not_configured", OFF
    if state.outcome != SYNC_OK:
        return "contabo_read_failed", WARN
    if state.succeeded_at is None or timezone.now() - state.succeeded_at > CONTABO_FRESH:
        return "contabo_read_old", WARN
    return "contabo_read", OK


CHECKS = (
    ("prepare_address", "prepare", _prepare_address),
    ("prepare_release", "prepare", _prepare_release),
    ("recovery_key", "recovery_key", _recovery_key),
    ("cloudflare", "domain", _cloudflare),
    ("contabo", "server_setup", _contabo),
)


def results() -> list[dict]:
    """One ``{check, step, code, status}`` per panel check, in a fixed order."""
    out = []
    for check, step, run in CHECKS:
        code, status = run()
        out.append({"check": check, "step": step, "code": code, "status": status})
    return out
