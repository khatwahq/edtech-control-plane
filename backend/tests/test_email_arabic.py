"""Staff mail in Arabic (owner, 23 Dec): the default language, the person's own choice, the alert's what-to-do line,
the severity on the card, and the documents. Who receives a mail is decided where it was before and is not tested
here."""

import ast
from pathlib import Path

import pytest
from django.core import mail

from accounts import notify
from accounts.models import StaffUser
from core import email as layout
from core import mail_ar
from core.mail_ar import Ar
from monitoring import rules
from notifications import services as notifications
from notifications.models import Notification

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def arabic(settings):
    settings.MAIL_DEFAULT_LANGUAGE = "ar"
    settings.PUBLIC_BASE_URL = "https://panel.example.test"


def test_arabic_is_the_shipped_default():
    base = (BACKEND / "config" / "settings" / "base.py").read_text()
    assert 'MAIL_DEFAULT_LANGUAGE = "ar"' in base


def test_every_monitoring_rule_and_every_named_alert_kind_has_its_arabic():
    assert set(rules.KINDS) <= set(mail_ar.ALERTS)
    named = set()
    for path in BACKEND.rglob("*.py"):
        if path.relative_to(BACKEND).parts[0] in ("tests", ".venv") or "migrations" in path.parts:
            continue
        for node in ast.parse(path.read_text()).body:
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                pairs = (
                    zip(target.elts, node.value.elts, strict=False)
                    if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple)
                    else [(target, node.value)]
                )
                for name, value in pairs:
                    kind = value.value if isinstance(value, ast.Constant) else None
                    if isinstance(name, ast.Name) and "ALERT" in name.id and isinstance(kind, str) and "." in kind:
                        named.add(kind)
    assert len(named) > 10 and named <= set(mail_ar.ALERTS), named - set(mail_ar.ALERTS)


@pytest.mark.parametrize(("chosen", "lang"), [("", "ar"), ("ar", "ar"), ("en", "en")])
def test_a_persons_own_language_wins_over_the_default(db, arabic, chosen, lang):
    user = StaffUser.objects.create(email="one@example.test", name="One")
    user.language = chosen
    assert notify.email_user(user, "New sign-in", "English body.", ar=Ar("تسجيل دخول جديد", "نص عربي."))
    (message,) = mail.outbox
    html = message.alternatives[0][0]
    assert f'<html lang="{lang}"' in html
    if lang == "ar":
        assert message.subject == "[Control Plane] تسجيل دخول جديد" and message.body == "نص عربي."
        assert 'dir="rtl"' in html and "إشعار للفريق" in html and "Staff notice".upper() not in html
    else:
        assert message.subject == "[Control Plane] New sign-in" and message.body == "English body."


def test_an_alert_mail_says_what_happened_and_what_to_do_in_arabic_only(db, arabic, django_capture_on_commit_callbacks):
    owner = StaffUser.objects.create(email="owner@example.test", name="Owner")
    text = "The nightly backup of server web-1 failed."
    with django_capture_on_commit_callbacks(execute=False):
        alert = notifications.open_alert("backup.failed", "critical", subject_type="panel", text=text)
    subject, body = notifications._message(alert, "opened", owner)
    what, do = mail_ar.ALERTS["backup.failed"]
    assert subject == f"[حرج] {what}"
    assert body.startswith(what) and f"المطلوب: {do}" in body
    assert text not in body and "backup.failed" not in body  # the English stays in the panel
    assert "افتح في اللوحة: https://panel.example.test/alerts" in body
    resolved_subject, resolved = notifications._message(alert, "resolved", owner)
    assert "اتحل" in resolved_subject and mail_ar.NOTHING_TO_DO in resolved
    row = Notification(
        subject=subject, body=body, severity="critical", event="opened", channel="email", recipient=owner
    )
    notifications._send(row)
    html = mail.outbox[0].alternatives[0][0]
    assert layout.SEVERITY_COLORS["critical"][0] in html and ">افتح في اللوحة <span" in html
    assert html.count("<a ") == 1 and "Deployment" not in html and "backup.failed" not in html
    assert 'src="https://panel.example.test/email/khatwa-wordmark-carbon.png"' in html and 'alt="Khatwa"' in html
    assert "fonts.googleapis.com" in html and "بدعم من خطوة" in html


def test_the_telegram_chat_stays_in_english(db, arabic, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=False):
        alert = notifications.open_alert("health.down", "critical", subject_type="panel", text="Server is down.")
    subject, body = notifications._message(alert, "opened", None)
    assert not mail_ar.is_arabic(subject + body)


def test_an_unknown_kind_still_gets_an_arabic_line():
    assert mail_ar.alert("something.new") == mail_ar.UNKNOWN_ALERT


def test_the_invoice_is_arabic_and_right_to_left(arabic):
    from finance import delivery

    snapshot = (
        '{"number":"INV-1","currency":"EGP","exponent":2,"due_on":"2026-12-10","issued_on":"2026-12-01",'
        '"period_start":"2026-11-01","period_end":"2026-11-30","client":{"name":"Example"},'
        '"lines":[{"description":"Base fee, 2026-11-01 to 2026-11-30","amount_minor":150000}],"total_minor":150000}'
    )
    email = delivery.render_invoice(snapshot, "Seller")
    assert email.subject == "فاتورة INV-1 من Seller"
    assert 'dir="rtl"' in email.html and "الإجمالي" in email.html and "10 ديسمبر 2026" in email.text
    assert "1 نوفمبر 2026 إلى 30 نوفمبر 2026" in email.html and "<a" not in email.html and "<img" not in email.html


def test_the_logo_files_are_in_the_panels_static_folder():
    public = BACKEND.parent / "frontend" / "public"
    if not public.exists():  # a backend-only checkout
        pytest.skip("frontend/public not in this checkout")
    for name in ("carbon", "white"):
        assert (public / layout.LOGO_PATH.format(name).lstrip("/")).read_bytes().startswith(b"\x89PNG")
