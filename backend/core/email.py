"""One HTML layout for every email the panel sends (FINISH_LIST CP 6): the Khatwa mark, the staff dashboard v2 colours,
right-to-left or left-to-right, an optional button, a footer. Each email stays multipart: the plain-text part is exactly
the text the caller wrote (unchanged by this module), the HTML part is rendered from it here.

**Nothing is fetched and nothing tracks.** Inline styles only: no image (the mark is a coloured box with a letter, not
a picture), no web font (the font stack falls back to the reader's), no script, no pixel. A document email (an invoice,
a credit note: ``document_html``) has no link at all, as finance/delivery.py requires (design/finance.md §4.4; no
attachment: decision 22). A staff email
(``staff_html``) turns a link into the panel's own address (``PUBLIC_BASE_URL``) into a button, the address still
written under it; any other address stays plain text, never a link.

**Caller text is data.** Every piece of it is escaped; a caller cannot add markup, a link or a style.

Colours: the platform's staff dashboard v2 tokens (dashboard/src/styles/tokens.css: neutrals, ink, lines, radii), with
Khatwa's own primary from its mark (frontend/src/assets/brand/khatwa-k.svg) in the brand slot. Contrast (WCAG): white
on the primary 7.3:1, the soft ink on the card 7.6:1, the muted footer ink on the page 4.6:1 and on the card 5.5:1.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from django.conf import settings
from django.utils.html import escape

# The product label, as frontend/src/lib/brand.ts (PROPOSED there; docs/BRAND.md). A test keeps the two equal.
PRODUCT_LABEL = "Khatwa Control"

PRIMARY = "#4f36db"  # Khatwa's mark
ON_PRIMARY = "#ffffff"
PAGE = "#eaeaf9"  # --ui-surface-page: 7 % of the primary over --ui-neutral-50
CARD = "#ffffff"  # --ui-surface-card
TINT = "#edebfb"  # --ui-tint-primary: 10 % of the primary over the card
LINE = "#e2e8f0"  # --ui-line-strong
INK = "#0f172a"  # --ui-ink
INK_SOFT = "#475569"  # --ui-ink-soft
INK_MUTED = "#5b6a7e"  # --ui-ink-muted
FONT = "'IBM Plex Sans Arabic','Segoe UI',Tahoma,Arial,sans-serif"  # --ui-font-body, then system fonts

# a panel link line: the URL alone, or "Label: URL" (a short label without a colon); anything else stays plain text
_LINK_LINE = re.compile(r"^\s*(?:(?P<label>[^:\n]{1,60}):\s+)?(?P<url>https://\S+?)[.,;:!?)\]'\"]*\s*$")


def direction(lang: str) -> str:
    return "rtl" if lang.split("-")[0].lower() in {"ar", "fa", "he", "ur"} else "ltr"


def _mark(name: str) -> str:
    """The K mark and a name, as text in a table (no image: see the module's docstring)."""
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:collapse"><tr>'
        f'<td style="width:32px;height:32px;background:{PRIMARY};border-radius:9px;color:{ON_PRIMARY};'
        'font-weight:bold;font-size:18px;line-height:32px;text-align:center">K</td>'
        f'<td style="padding:0 10px;font-weight:bold;font-size:16px;color:{INK}">{escape(name)}</td>'
        "</tr></table>"
    )


def layout(title: str, content_html: str, *, footer: str, name: str = PRODUCT_LABEL, lang: str = "en") -> str:
    """The whole document around ``content_html`` (already safe HTML from this module). ``title``, ``footer`` and the
    ``name`` next to the mark are caller text (escaped)."""
    dir_ = direction(lang)
    align = "right" if dir_ == "rtl" else "left"
    return (
        f'<!DOCTYPE html><html lang="{escape(lang)}" dir="{dir_}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">'
        f"<title>{escape(title)}</title></head>"
        f'<body style="margin:0;padding:0;background:{PAGE};color:{INK};font-family:{FONT};font-size:15px;'
        f'line-height:1.6;direction:{dir_};text-align:{align}">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{PAGE}">'
        '<tr><td style="padding:28px 12px">'
        '<table role="presentation" width="600" align="center" cellpadding="0" cellspacing="0" '
        'style="width:100%;max-width:600px;margin:0 auto">'
        f'<tr><td style="padding:0 4px 16px">{_mark(name)}</td></tr>'
        f'<tr><td style="background:{CARD};border:1px solid {LINE};border-radius:16px;padding:28px 24px">'
        f'<h1 style="margin:0 0 16px;font-size:20px;line-height:1.35;color:{INK}">{escape(title)}</h1>'
        f"{content_html}"
        "</td></tr>"
        f'<tr><td style="padding:16px 4px 0;font-size:12px;color:{INK_MUTED}">{escape(footer)}</td></tr>'
        "</table></td></tr></table></body></html>"
    )


def _button(label: str, url: str) -> str:
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin:8px 0 6px">'
        f'<tr><td style="background:{PRIMARY};border-radius:10px;padding:11px 22px">'
        f'<a href="{escape(url)}" style="display:inline-block;color:{ON_PRIMARY};'
        f'font-weight:bold;text-decoration:none">{escape(label)}</a></td></tr></table>'
        f'<p style="margin:0 0 14px;font-size:12px;color:{INK_MUTED};word-break:break-all">{escape(url)}</p>'
    )


def _panel_link(line: str) -> tuple[str, str] | None:
    """(label, url) when the line is a link into the panel, alone or as "Label: URL", else None. Trailing punctuation
    is not part of the URL."""
    match = _LINK_LINE.match(line)
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    if match is None or not base.startswith("https://"):
        return None
    url = match.group("url")
    if not (url == base or url.startswith(base + "/")):
        return None
    label = (match.group("label") or "").strip()
    return (label or "Open the link", url)


def staff_html(subject: str, body: str, *, lang: str = "en") -> str:
    """The HTML part of a staff email from its plain-text body: paragraphs at blank lines, line breaks kept, a line that
    is a panel link (alone, or after a label and a colon) as a button. The subject is the title."""
    blocks = []
    for paragraph in re.split(r"\n\s*\n", body.strip()):
        lines = paragraph.split("\n")
        texts: list[str] = []
        for line in lines:
            link = _panel_link(line)
            if link is None:
                texts.append(escape(line))
                continue
            if texts:
                blocks.append(f'<p style="margin:0 0 14px">{"<br>".join(texts)}</p>')
                texts = []
            blocks.append(_button(*link))
        if texts:
            blocks.append(f'<p style="margin:0 0 14px">{"<br>".join(texts)}</p>')
    footer = f"{PRODUCT_LABEL}: an automatic message to staff. Do not reply to this email."
    return layout(subject, "".join(blocks), footer=footer, lang=lang)


def facts_html(facts: Sequence[tuple[str, str]], *, lang: str = "en") -> str:
    gap = "padding-left" if direction(lang) == "rtl" else "padding-right"  # physical sides: Outlook has no inline-end
    rows = "".join(
        f'<tr><td style="padding:3px 0;{gap}:16px;color:{INK_SOFT};white-space:nowrap;vertical-align:top">'
        f'{escape(label)}</td><td style="padding:3px 0">{escape(value)}</td></tr>'
        for label, value in facts
    )
    return f'<table role="presentation" style="border-collapse:collapse;margin:0 0 20px">{rows}</table>'


def rows_html(rows: Sequence[tuple[str, str]], *, strong_last: bool = False, lang: str = "en") -> str:
    """Amount lines: the label, and the value at the far end (right in English, left in Arabic)."""
    end = "left" if direction(lang) == "rtl" else "right"
    cells = []
    for index, (label, value) in enumerate(rows):
        last = strong_last and index == len(rows) - 1
        weight = "font-weight:bold;" if last else ""
        background = f"background:{TINT};" if last else ""
        cells.append(
            f'<tr style="{background}"><td style="padding:8px 10px;border-bottom:1px solid {LINE};{weight}">'
            f"{escape(label)}</td>"
            f'<td style="padding:8px 10px;border-bottom:1px solid {LINE};text-align:{end};white-space:nowrap;{weight}">'
            f"{escape(value)}</td></tr>"
        )
    return (
        f'<table role="presentation" width="100%" style="border-collapse:collapse;font-size:14px;'
        f'border-top:1px solid {LINE}">' + "".join(cells) + "</table>"
    )


def document_html(
    title: str,
    facts: Sequence[tuple[str, str]],
    rows: Sequence[tuple[str, str]],
    closing: str,
    *,
    sender: str,
    lang: str = "en",
) -> str:
    """An invoice or a credit note: facts, amount lines (the last one strong), a closing line. No link, no button, no
    image. The mark carries the sender's name (the company of the finance Settings), not the product label: a client
    reads it."""
    content = (
        facts_html(facts, lang=lang)
        + rows_html(rows, strong_last=True, lang=lang)
        + f'<p style="margin:20px 0 0;color:{INK_SOFT}">{escape(closing)}</p>'
    )
    return layout(title, content, footer=sender, name=sender, lang=lang)
