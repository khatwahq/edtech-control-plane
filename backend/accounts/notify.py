"""Notifications for accounts, until the notifications app exists (ARCHITECTURE.md §2).

A deliberately small interface, so the notifications app can replace the body of these three functions without
touching callers:

- ``email_user(user, subject, body)``: email through Django's email backend (SMTP from the environment; the console
  in development, so links are printed there and only there);
- ``owners(subject, body, exclude=None)``: every active Owner by email, plus an in-app notice (logged for now);
- ``telegram(severity, text)``: logged for now.

Bodies may carry a single-use link for the recipient only; callers never put a secret in a subject, in ``owners()`` or
in ``telegram()``. Nothing here logs a body.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.mail import send_mail

from .models import StaffUser

logger = logging.getLogger("accounts.notify")


def email_user(user: StaffUser, subject: str, body: str) -> bool:
    """True once the mail backend accepted the message."""
    try:
        send_mail(f"[Control Plane] {subject}", body, settings.DEFAULT_FROM_EMAIL, [user.email])
    except Exception:  # an email outage must not break a login or a recovery; it is logged without the body
        logger.error("email to user %s failed: %s", user.pk, subject)
        return False
    return True


def owners(subject: str, body: str, *, exclude: StaffUser | None = None) -> None:
    # guard: unscoped-ok: system notice to every active Owner, not a list shown to a user
    recipients = StaffUser.objects.filter(rbac_roles__role__is_system=True, is_active=True).distinct()
    if exclude is not None:
        recipients = recipients.exclude(pk=exclude.pk)
    for owner in recipients:
        email_user(owner, subject, body)
        logger.info("in-app notice (pending the notifications app) to owner %s: %s", owner.pk, subject)


def telegram(severity: str, text: str) -> None:
    logger.warning("telegram %s (pending the notifications app): %s", severity, text)
