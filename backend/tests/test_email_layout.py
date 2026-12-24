"""The one email layout (core/email.py, FINISH_LIST CP 6): multipart kept, caller text escaped, a button only for the
panel's own address, no image/link/script anywhere a document goes, right-to-left by language, and the product label
equal to the frontend's."""

import re
from pathlib import Path

import pytest
from django.core import mail
from django.utils.html import escape

from core import email as layout
from core.mail_ar import Ar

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
    assert "<a " not in html and re.findall(r'href="([^"]+)"', html) == [escape(layout.FONT_CSS)]  # the fonts only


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


def test_a_staff_mail_fetches_only_the_wordmark_and_the_brand_fonts(panel):
    html = layout.staff_html("Notice", "Text only.")
    assert re.findall(r'src="([^"]+)"', html) == [f"cid:wordmark-{n}@khatwa" for n in ("carbon", "white")]  # attached
    assert re.findall(r'href="([^"]+)"', html) == [escape(layout.FONT_CSS)]
    lowered = html.lower()
    for forbidden in ("url(", "@import", "<script", "<svg", "background-image"):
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
    assert notify.email_user(user, "Welcome", body, ar=Ar("أهلا", body))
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


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    x, y = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


@pytest.mark.parametrize(
    ("foreground", "background", "minimum"),
    [
        (layout.INK, layout.WHITE, 4.5),
        (layout.INK, layout.PAGE, 4.5),
        (layout.INK, layout.TINT, 4.5),
        (layout.MUTED, layout.WHITE, 4.5),
        (layout.MUTED, layout.HEADER, 4.5),
        (layout.MUTED, layout.PANEL, 4.5),
        (layout.BLUE_TEXT, layout.TINT, 4.5),  # the total line: blue text only in the strong shade
        (layout.BLUE_TEXT, layout.WHITE, 4.5),
        (layout.WHITE, layout.ACTION, 4.5),  # the button
        (layout.WHITE, layout.BLUE_TEXT, 4.5),  # the info pill
        (layout.INK, "#f59e0b", 4.5),  # the warning pill
        (layout.WHITE, "#dc2626", 4.5),  # the critical pill
    ],
)
def test_the_email_colours_meet_aa(foreground, background, minimum):
    assert _contrast(foreground, background) >= minimum


def test_the_brand_v1_palette_leaves_no_indigo_or_violet():
    source = Path(layout.__file__).read_text().lower()
    for old in ("#431bd9", "#3511a6", "#ebe7fa", "#f1edfc", "#e9e2fa", "#6136df", "#43325f", "indigo"):
        assert old not in source, old
    assert layout.BLUE == "#1476ef" and layout.ACTION == layout.INK == "#101217" and layout.PAGE == "#f4f5f7"


def test_the_header_is_the_wordmark_or_its_name_in_text_and_the_button_is_carbon(panel, settings):
    hosted = layout.staff_html("Reset", f"Open it.\n\n{panel}/reset")
    assert 'alt="Khatwa"' in hosted and f'class="mail-primary" bgcolor="{layout.ACTION}"' in hosted
    settings.PUBLIC_BASE_URL = "http://localhost:8000"  # the logo is attached, so the address does not matter
    assert "cid:wordmark-carbon@khatwa" in layout.staff_html("Reset", "Open it.")
    plain = layout.layout("Reset", "", footer="")
    assert "<img" not in plain and ">Khatwa</div>" in plain


def _is_blue_family(hex_colour: str) -> bool:
    rgb = hex_colour[:3] if len(hex_colour) in (3, 4) else hex_colour[:6]
    if len(rgb) == 3:
        rgb = "".join(channel * 2 for channel in rgb)
    red, green, blue = (int(rgb[i : i + 2], 16) for i in (0, 2, 4))
    return blue > red + 24 and blue > green + 8


def test_a_document_is_monochrome_with_no_khatwa_blue():
    rows = [("Fee", "EGP 1.00"), ("Total", "EGP 1.00")]
    html = layout.document_html("Invoice", [("From", "Acme")], rows, "Pay.", sender="Acme")
    lower_html = html.lower()
    banned = ("1476ef", "1164cb", "e1edfc", "cfe2fb", "b4d3f9", "f1f7fe", "e4eefc", "1e3a63", "2f5c9c")
    assert not {colour for colour in banned if f"#{colour}" in lower_html}
    hex_colours = re.findall(r"#([0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})\b", lower_html)
    assert not {colour for colour in hex_colours if _is_blue_family(colour)}
