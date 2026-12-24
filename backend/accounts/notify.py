"""Notifications for accounts (ARCHITECTURE.md §2). A deliberately small interface, so the notifications app can
replace the body of these three functions without touching callers. Since phase 3 PR 3a ``telegram()`` sends through
the notifications app; the other two are still as they were:

- ``email_user(user, subject, body, ar=Ar(...))``: email through Django's email backend (SMTP from the environment;
  the console in development, so links are printed there and only there);
- ``owners(subject, body, exclude=None)``: every active Owner by email, plus an in-app notice (logged for now);
- ``telegram(severity, text)``: queued as a Telegram message in the notifications outbox (sent by the worker, retried,
  a failure reported as an alert), in the caller's transaction: a change that rolls back sends nothing.

Bodies may carry a single-use link for the recipient only; callers never put a secret in a subject, in ``owners()`` or
in ``telegram()``. Nothing here logs a body.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives

from core import mail_ar
from core.email import attach_html, staff_html
from core.mail_ar import Ar

from .models import StaffUser

logger = logging.getLogger("accounts.notify")


def email_user(
    user: StaffUser,
    subject: str,
    body: str,
    *,
    ar: Ar,
    kind: str = "Staff notice",
    expires_in: str = "",
) -> bool:
    """True once the mail backend accepted the message. Plain text with the panel's HTML layout as the alternative
    (core/email.py), in the person's language: ``subject`` and ``body`` in English, ``ar`` the same in Arabic."""
    lang = mail_ar.language(user)
    if lang == "ar":
        subject, body = ar
        kind = mail_ar.NOTICE_LABEL
        expires_in = mail_ar.EXPIRES.get(expires_in, expires_in)
    try:
        message = EmailMultiAlternatives(
            f"{mail_ar.prefix(lang)} {subject}", body, settings.DEFAULT_FROM_EMAIL, [user.email]
        )
        html = staff_html(
            subject,
            body,
            lang=lang,
            kind=kind,
            access_email=user.email if expires_in else "",
            expires_in=expires_in,
        )
        attach_html(message, html)
        message.send()
    except Exception:  # an email outage must not break a login or a recovery; it is logged without the body
        logger.error("email to user %s failed: %s", user.pk, subject)
        return False
    return True


def owners(subject: str, body: str, *, ar: Ar, exclude: StaffUser | None = None) -> None:
    # guard: unscoped-ok: system notice to every active Owner, not a list shown to a user
    recipients = StaffUser.objects.filter(rbac_roles__role__is_system=True, is_active=True).distinct()
    if exclude is not None:
        recipients = recipients.exclude(pk=exclude.pk)
    # the Arabic mail has one button into the panel; the person's account mails carry their own one-time link instead
    ar = Ar(ar.subject, f"{ar.body}\n\n{mail_ar.OPEN_IN_PANEL}: {settings.PUBLIC_BASE_URL}")
    for owner in recipients:
        email_user(owner, subject, body, ar=ar)
        logger.info("in-app notice (pending the notifications app) to owner %s: %s", owner.pk, subject)


def telegram(severity: str, text: str) -> None:
    from notifications import services as notifications  # here: notifications imports accounts.models

    logger.warning("telegram %s: %s", severity, text)
    notifications.send_message(severity, text, text)
