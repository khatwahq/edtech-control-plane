"""The one email layout (core/email.py, FINISH_LIST CP 6): multipart kept, caller text escaped, a button only for the
panel's own address, no image/link/script anywhere a document goes, right-to-left by language, and the product label
equal to the frontend's."""

import re
from pathlib import Path

import pytest
from django.core import mail

from core import email as layout

FORBIDDEN_IN_DOCUMENTS = ("<img", "src=", "href", "http", "url(", "<script", "<link", "@import", "<iframe")


@pytest.fixture
def panel(settings):
    settings.PUBLIC_BASE_URL = "https://panel.example.test"
    return settings.PUBLIC_BASE_URL


def test_the_product_label_is_the_frontends():
    brand = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "brand.ts"
    if not brand.exists():  # a backend-only checkout
        pytest.skip("frontend/src/lib/brand.ts not in this checkout")
    match = re.search(r'PRODUCT_LABEL = "([^"]+)"', brand.read_text())
    assert match and match.group(1) == layout.PRODUCT_LABEL


def test_a_panel_link_becomes_a_button_with_the_address_written_under_it(panel):
    url = f"{panel}/reset-password#token=abc.def"
    html = layout.staff_html("Reset your password", f"Open this link within 30 minutes.\n\n{url}\n\nIgnore otherwise.")
    assert html.count("<a ") == 1 and f'href="{url}"' in html and ">Open the link <span" in html
    assert html.count(url) == 2  # the button and the written address
    assert "<h1" in html and "Reset your password" in html and "Open this link within 30 minutes." in html


def test_a_labelled_panel_link_uses_its_label(panel):
    html = layout.staff_html("[WARNING] Disk", f"An alert was opened.\n\nSee it in the panel: {panel}/alerts/7")
    assert ">See it in the panel <span" in html and f'href="{panel}/alerts/7"' in html


@pytest.mark.parametrize(
    "line",
    [
        "https://evil.example.test/reset#token=x",  # another host
        "https://panel.example.test.evil.example/x",  # a host that only starts like the panel's
        "Click https://panel.example.test/x now",  # not at the end of its line
        "http://panel.example.test/x",  # not https
        "https://panel.example.test@evil.example/x",  # userinfo: the host is evil.example
        "Click here https://panel.example.test/x",  # text before the URL without a "Label:" form
        "(https://panel.example.test/x)",  # in brackets
    ],
)
def test_any_other_address_stays_plain_text(panel, line):
    html = layout.staff_html("Notice", f"Text.\n{line}")
    assert "<a " not in html and "href" not in html


def test_caller_text_is_escaped_everywhere(panel):
    hostile = '<b>x</b><script>alert(1)</script>" onload="y'
    html = layout.staff_html(hostile, f"{hostile}\n\n{hostile}: {panel}/x")
    assert "<script>" not in html and "<b>x</b>" not in html and 'onload="y' not in html
    assert "&lt;script&gt;" in html
    document = layout.document_html(hostile, [(hostile, hostile)], [(hostile, hostile)], hostile, sender=hostile)
    assert "<script>" not in document and "<b>x</b>" not in document


def test_a_document_has_no_image_link_or_script_and_names_its_sender_not_the_product():
    html = layout.document_html(
        "Invoice INV-1", [("From", "Acme")], [("Fee", "EGP 1.00"), ("Total", "EGP 1.00")], "Please pay.", sender="Acme"
    )
    lowered = html.lower()
    for forbidden in FORBIDDEN_IN_DOCUMENTS:
        assert forbidden not in lowered, forbidden
    assert "Acme" in html and layout.PRODUCT_LABEL not in html
    assert "<a" not in html and "Pay" not in html
    assert ">MONTHLY INVOICE</td>" in html
    assert "font-weight:bold" in html.split("Total")[1][:400]  # the total line is strong


def test_arabic_is_right_to_left_and_amounts_sit_at_the_left():
    rows = [("الإجمالي", "EGP 1.00")]
    html = layout.document_html("فاتورة", [("من", "خطوة")], rows, "شكرا", sender="خطوة", lang="ar")
    assert '<html lang="ar" dir="rtl">' in html and "direction:rtl" in html and "text-align:left" in html
    english = layout.document_html("Invoice", [], [("Total", "EGP 1.00")], "Thanks", sender="Acme")
    assert 'dir="ltr"' in english and "text-align:right" in english
    assert layout.direction("ar-EG") == "rtl" and layout.direction("en") == "ltr"


def test_nothing_is_fetched_and_there_is_no_web_font():
    html = layout.staff_html("Notice", "Text only.")
    lowered = html.lower()
    for forbidden in ("<img", "src=", "url(", "@import", "<link", "<script", "@font-face", "<svg", "background-image"):
        assert forbidden not in lowered, forbidden
    assert 'name="color-scheme" content="light dark"' in html
    assert 'name="supported-color-schemes" content="light dark"' in html
    assert "@media (prefers-color-scheme: dark)" in html


@pytest.mark.django_db
def test_a_staff_email_is_multipart_with_the_text_unchanged(panel):
    from accounts import notify
    from accounts.models import StaffUser

    user = StaffUser.objects.create(email="someone@example.test")
    body = f"Line one\nLine two\n\n{panel}/enrol#token=a.b"
    assert notify.email_user(user, "Welcome", body)
    (message,) = mail.outbox
    assert message.subject == "[Control Plane] Welcome" and message.body == body and message.to == [user.email]
    ((html, kind),) = message.alternatives
    assert kind == "text/html" and "Line one<br>Line two" in html and f"{panel}/enrol#token=a.b" in html


def test_trailing_punctuation_is_not_part_of_the_link(panel):
    html = layout.staff_html("Notice", f"Open it: {panel}/x.")
    assert f'href="{panel}/x"' in html and ">Open it <span" in html


def test_a_long_or_colon_label_is_not_a_button(panel):
    long_label = "x" * 61
    assert "<a " not in layout.staff_html("Notice", f"{long_label}: {panel}/x")
    assert "<a " not in layout.staff_html("Notice", f"Kind: a: {panel}/x")
