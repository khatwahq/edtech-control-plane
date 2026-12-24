"""Celery tasks of accounts. Arguments are ids only (ARCHITECTURE.md §3)."""

from datetime import UTC

from celery import shared_task
from django.utils import timezone

from core import mail_ar
from core.mail_ar import Ar

from . import notify, services
from .models import UserSession


@shared_task(ignore_result=True)
def send_password_reset(user_id: str) -> None:
    """Creates the reset link and emails it. A random id (unknown email) does nothing, by design."""
    services.send_password_reset_email(user_id)


@shared_task(ignore_result=True)
def announce_returned_permissions() -> None:
    """Beat: tells the user and the Owners, once, when a dangerous-permission suspension has ended."""
    services.announce_returned_permissions()


@shared_task(ignore_result=True)
def send_new_session_email(session_id: str) -> None:
    # guard: unscoped-ok: committed sign-in task reads only its own session and recipient
    session = UserSession.objects.select_related("user").filter(pk=session_id).first()
    if session and session.mfa_at:
        sent = notify.email_user(
            session.user,
            "New sign-in",
            f"Time (UTC): {session.mfa_at.astimezone(UTC).isoformat()}\n"
            f"Network: {session.sign_in_network}\nUser agent: {session.user_agent[:200]}"
            + (
                "\nHow: kept signed in on a trusted device (no password or code). If this was not you, revoke the "
                "device in My account or ask an admin to."
                if session.device_id
                else ""
            ),
            ar=Ar(
                "تسجيل دخول جديد",
                f"الوقت (القاهرة): {mail_ar.ltr(f'{timezone.localtime(session.mfa_at):%Y-%m-%d %H:%M}')}\n"
                f"الشبكة: {session.sign_in_network}\nالمتصفح: {session.user_agent[:200]}"
                + (
                    "\nالطريقة: دخول محفوظ على جهاز موثوق (من غير كلمة سر أو كود). لو مش إنت، الغي الجهاز من صفحة "
                    "حسابي أو اطلب من المسؤول."
                    if session.device_id
                    else ""
                ),
            ),
        )
        if sent:
            services.record_new_session_email(session)
