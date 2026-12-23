"""Shared HTML for control-plane mail. Callers supply plain text separately and own the mail envelope."""

from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import urlsplit

from django.conf import settings
from django.utils.html import escape

# Kept in sync with frontend/src/lib/brand.ts.
PRODUCT_LABEL = "Khatwa Control"

# brand-v1: Carbon text and buttons, Paper behind the card, Electric Blue as the one accent (the mark and its tints).
# Blue is text-safe only as the strong shade (BLUE_TEXT, 4.84:1 on TINT); the raw blue sits under white 21px/23px bold
# text only (4.31:1, the large-text minimum is 3:1).
BLUE = "#1476ef"
BLUE_TEXT = "#1164cb"
ACTION = "#101217"
WHITE = "#ffffff"
PAGE = "#f4f5f7"
HEADER = "#f1f7fe"
PANEL = "#f4f5f7"
TINT = "#e4eefc"
MONO_TINT = "#eceef1"
LINE = "#dde2ea"
INK = "#101217"
MUTED = "#4b5160"
FONT = "-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
# The panel's Arabic face first; mail clients that hold neither fall back to their own Arabic fonts.
RTL_FONT = (
    "Alexandria,'IBM Plex Sans Arabic',-apple-system,'Segoe UI',Roboto,'Noto Sans Arabic',Tahoma,Helvetica,Arial,"
    "sans-serif"
)
# A staff mail's severity: the stripe over the card and the pill. White text reads on each (4.3:1 or more).
SEVERITY_COLORS = {"info": BLUE, "warning": "#9a5b06", "critical": "#b42318"}

# Inline colors are the fallback. Clients that honor the media query get explicit foreground/background pairs.
_DARK_COMMON = """
  .mail-page { background-color:#0e0e10 !important; }
  .mail-card, .mail-body { background-color:#171a21 !important; }
  .mail-card { box-shadow:none !important; }
  .mail-header, .mail-panel { background-color:#1f232c !important; }
  .mail-ink { color:#f2f4f7 !important; }
  .mail-muted { color:#b8bfcc !important; }
  .mail-rule { border-color:#343b49 !important; }
  .mail-primary, .mail-mono { background-color:#edeff3 !important; color:#101217 !important; }
  .mail-primary a { color:#101217 !important; }
"""
_DARK_STAFF = """
  .mail-pill, .mail-tile, .mail-total { background-color:#1e3a63 !important; color:#cfe3ff !important; }
  .mail-pixel-1 { background-color:#1b2a42 !important; }
  .mail-pixel-2 { background-color:#23406b !important; }
  .mail-pixel-3 { background-color:#2f5c9c !important; }
"""
_DARK_MONO = """
  .mail-pill, .mail-tile, .mail-total { background-color:#30343c !important; color:#f2f4f7 !important; }
  .mail-pixel-1 { background-color:#292d35 !important; }
  .mail-pixel-2 { background-color:#373c46 !important; }
  .mail-pixel-3 { background-color:#484e59 !important; }
"""
_MOBILE = """
@media (max-width: 480px) {
  .mail-brand { font-size:19px !important; }
  .mail-accent { width:26% !important; }
  .mail-accent td { height:5px !important; }
  .mail-title { font-size:30px !important; }
  .mail-detail-icon { width:32px !important; }
  .mail-detail-label { width:34% !important; padding-left:8px !important; font-size:14px !important; }
  .mail-detail-value { font-size:15px !important; }
  .mail-amount { width:42% !important; }
  .mail-total { font-size:16px !important; }
}
@media (max-width: 340px) {
  .mail-accent td { height:3px !important; }
  .mail-detail-label { font-size:13px !important; }
}
"""

_TABLE = 'role="presentation" cellpadding="0" cellspacing="0" border="0"'
_WRAP = "overflow-wrap:anywhere;word-wrap:break-word"
_LINK_LINE = re.compile(r"""^\s*(?:(?P<label>[^:\n]{1,60}):\s+)?(?P<url>https://\S+?)[.,;:!?)\]'"]*\s*$""")

# Shades simulate opacity against the header with solid cell colors.
_PIXELS = (
    "...........2333.",
    ".......1.2.12333",
    ".....2..1.232223",
    "..1.2..1.1223322",
    "1..2..2..11233..",
)
_PIXEL_COLORS = {"1": "#e1edfc", "2": "#cfe2fb", "3": "#b4d3f9"}
_MONO_PIXEL_COLORS = {"1": "#eceef1", "2": "#dcdfe4", "3": "#c3c7ce"}


def _arabic(lang: str) -> bool:
    return lang.split("-")[0].lower() == "ar"


def direction(lang: str) -> str:
    return "rtl" if lang.split("-")[0].lower() in {"ar", "fa", "he", "ur"} else "ltr"


def _mark(name: str, *, mono: bool, logo: str = "") -> str:
    """The k tile (the app icon: a white k on Electric Blue, drawn as text: a mail carries no image) and the name.
    A document issued for a client is monochrome: the same tile in Carbon, never the Khatwa blue."""
    tile, cls = (ACTION, "mail-mono") if mono else (BLUE, "mail-mark")
    if logo:  # staff mail only: the panel's own hosted icon, with its name as the text if images are off
        mark = (
            f'<td width="37" height="37"><img src="{escape(logo)}" width="37" height="37" alt="k" '
            'style="display:block;border:0;border-radius:10px"></td>'
        )
    else:
        mark = (
            f'<td class="{cls}" width="37" height="37" bgcolor="{tile}" align="center" '
            f'style="border-radius:10px;background-color:{tile};color:{WHITE};font-size:25px;font-weight:bold;'
            'line-height:35px;min-width:37px">k</td>'
        )
    return (
        f"<table {_TABLE}><tr>"
        f"{mark}"
        f'<td class="mail-brand mail-ink" style="padding:0 12px;color:{INK};font-size:22px;font-weight:bold;'
        f'line-height:1.15;{_WRAP}">{escape(name)}</td></tr></table>'
    )


def _pixels(dir_: str, *, mono: bool) -> str:
    palette = _MONO_PIXEL_COLORS if mono else _PIXEL_COLORS
    rows = []
    for row in _PIXELS:
        cells = []
        for shade in row:
            if shade == ".":
                cells.append('<td height="10" style="font-size:0;line-height:0">&nbsp;</td>')
                continue
            color = palette[shade]
            cells.append(
                f'<td class="mail-pixel-{shade}" bgcolor="{color}" height="10" '
                f'style="background-color:{color};font-size:0;line-height:0">&nbsp;</td>'
            )
        rows.append(f"<tr>{''.join(cells)}</tr>")
    return (
        f'<table role="presentation" aria-hidden="true" width="100%" dir="{dir_}" cellpadding="0" cellspacing="2" '
        f'style="table-layout:fixed">{"".join(rows)}</table>'
    )


def layout(
    title: str,
    content_html: str,
    *,
    footer: str,
    name: str = PRODUCT_LABEL,
    kind: str = "Staff notice",
    subtitle: str = "",
    lang: str = "en",
    mono: bool = False,
    severity: str = "",
    logo: str = "",
) -> str:
    """Wrap HTML built here. All other fields are plain text. `mono` leaves the Khatwa blue out (documents).
    ``severity`` colours a stripe and the pill; ``logo`` is the address of the panel's icon."""
    header = PAGE if mono else HEADER
    tint = MONO_TINT if mono else TINT
    dark_palette = _DARK_MONO if mono else _DARK_STAFF
    dir_ = direction(lang)
    align = "right" if dir_ == "rtl" else "left"
    font = RTL_FONT if dir_ == "rtl" else FONT
    # letter spacing breaks Arabic's joined letters
    pill_spacing, title_spacing = ("0", "0") if dir_ == "rtl" else ("2px", "-0.4px")
    colour = SEVERITY_COLORS.get(severity, "")
    pill_bg, pill_ink, pill_class = (colour, WHITE, "mail-severity") if colour else (tint, INK, "mail-pill")
    stripe = (
        f'<tr><td height="8" bgcolor="{colour}" style="background-color:{colour};font-size:0;line-height:0;'
        'border-radius:16px 16px 0 0">&nbsp;</td></tr>'
        if colour
        else ""
    )
    header_radius = "0" if colour else "16px 16px 0 0"
    mark_padding = "16px 5.35% 16px 0" if dir_ == "rtl" else "16px 0 16px 5.35%"
    subtitle_text = escape(subtitle).replace("\n", "<br>")
    subtitle_html = (
        f'<p class="mail-muted" style="margin:12px 0 0;color:{MUTED};font-size:17px;line-height:1.4;{_WRAP}">'
        f"{subtitle_text}</p>"
        if subtitle
        else ""
    )
    footer_html = (
        f'<tr><td class="mail-muted mail-rule" style="padding:20px 0 0;border-top:1px solid {LINE};'
        f'color:{MUTED};font-size:13px;line-height:1.4;{_WRAP}">{escape(footer)}</td></tr>'
        if footer
        else ""
    )
    return (
        f'<!DOCTYPE html><html lang="{escape(lang)}" dir="{dir_}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">'
        f"<title>{escape(title)}</title><style>"
        f"@media (prefers-color-scheme: dark) {{{_DARK_COMMON}{dark_palette}}}{_MOBILE}</style></head>"
        f'<body class="mail-page" style="margin:0;padding:0;background-color:{PAGE};color:{INK};font-family:{font};'
        f'font-size:15px;line-height:1.45;direction:{dir_};text-align:{align}">'
        f'<table {_TABLE} class="mail-page" width="100%" bgcolor="{PAGE}" style="background-color:{PAGE}">'
        '<tr><td align="center" style="padding:31px 12px">'
        f'<!--[if mso]><table {_TABLE} width="610" align="center"><tr><td><![endif]-->'
        f'<table {_TABLE} class="mail-card" width="100%" align="center" dir="{dir_}" bgcolor="{WHITE}" '
        f'style="width:100%;max-width:610px;background-color:{WHITE};border-radius:16px;'
        f'box-shadow:0 10px 24px #10121726;font-family:{font};text-align:{align}">'
        f"{stripe}"
        f'<tr><td class="mail-header" bgcolor="{header}" style="background-color:{header};'
        f'border-radius:{header_radius}">'
        f'<table {_TABLE} width="100%" dir="{dir_}"><tr>'
        f'<td style="padding:{mark_padding}">{_mark(name, mono=mono, logo=logo)}</td>'
        f'<td class="mail-accent" width="35%" valign="top">{_pixels(dir_, mono=mono)}</td></tr></table></td></tr>'
        f'<tr><td class="mail-body" bgcolor="{WHITE}" style="padding:24px 5.35% 34px;'
        f'background-color:{WHITE};border-radius:0 0 16px 16px">'
        f'<table {_TABLE} width="100%" dir="{dir_}"><tr><td>'
        f'<table {_TABLE}><tr><td class="{pill_class}" bgcolor="{pill_bg}" style="background-color:{pill_bg};'
        f"color:{pill_ink};border-radius:7px;padding:5px 14px;font-size:12px;line-height:16px;font-weight:bold;"
        f'letter-spacing:{pill_spacing}">{escape(kind.upper())}</td></tr></table>'
        f'<h1 class="mail-title mail-ink" style="margin:19px 0 0;color:{INK};font-size:33px;line-height:1.12;'
        f'font-weight:bold;letter-spacing:{title_spacing};{_WRAP}">{escape(title)}</h1>'
        f'{subtitle_html}</td></tr><tr><td style="padding:24px 0 0">{content_html}</td></tr>'
        f"{footer_html}</table></td></tr></table>"
        "<!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>"
    )


def _button(label: str, url: str, *, lang: str = "en") -> str:
    arrow = "←" if direction(lang) == "rtl" else "→"
    return (
        f'<table {_TABLE}><tr><td class="mail-primary" bgcolor="{ACTION}" style="background-color:{ACTION};'
        f'border-radius:12px;color:{WHITE};mso-padding-alt:13px 27px">'
        f'<a href="{escape(url)}" style="display:inline-block;padding:13px 27px;mso-padding-alt:0;'
        f'color:{WHITE};font-size:21px;line-height:1.25;font-weight:bold;text-decoration:none;{_WRAP}">'
        f'{escape(label)} <span aria-hidden="true" style="padding:0 5px">{arrow}</span></a></td></tr></table>'
    )


def _written_url(url: str) -> str:
    return (
        f'<table {_TABLE} width="100%" style="margin-top:18px;table-layout:fixed" dir="ltr">'
        f'<tr><td class="mail-panel mail-muted" bgcolor="{PANEL}" style="background-color:{PANEL};color:{MUTED};'
        "border-radius:9px;padding:8px 17px;font-size:16px;text-align:left;word-break:break-all;"
        f'{_WRAP}">{escape(url)}</td></tr></table>'
    )


def _panel_link(line: str, *, lang: str = "en") -> tuple[str, str] | None:
    """Recognize the existing URL-only or short 'Label: URL' formats for HTTPS panel links."""
    match = _LINK_LINE.match(line)
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    if match is None or not base.startswith("https://"):
        return None
    url = match.group("url")
    if not (url == base or url.startswith(base + "/")):
        return None
    label = (match.group("label") or "").strip()
    return (label or ("افتح الرابط" if _arabic(lang) else "Open the link"), url)


def _tile(icon: str, size: int, *, mono: bool = False) -> str:
    tint, accent = (MONO_TINT, INK) if mono else (TINT, BLUE_TEXT)
    return (
        f'<table {_TABLE} aria-hidden="true"><tr><td class="mail-tile" width="{size}" height="{size}" '
        f'bgcolor="{tint}" align="center" style="background-color:{tint};border-radius:9px;color:{accent};'
        f'font-size:{24 if size >= 44 else 20}px;line-height:{size}px;font-weight:bold">{icon}</td></tr></table>'
    )


def _note(text: str, icon: str, *, detail: str = "", lang: str = "en", mono: bool = False) -> str:
    border_side = "right" if direction(lang) == "rtl" else "left"
    tile_gap = "padding-left" if border_side == "right" else "padding-right"
    tile_size = 46 if detail else 56
    lines = f'<div class="mail-ink" style="color:{INK};{_WRAP}">{escape(text)}</div>'
    if detail:
        lines += f'<div class="mail-muted" style="color:{MUTED};font-size:14px;{_WRAP}">{escape(detail)}</div>'
    return (
        f'<table {_TABLE} width="100%" style="margin:28px 0 24px">'
        f'<tr><td class="mail-rule" style="border-top:1px solid {LINE};padding-top:22px">'
        f'<table {_TABLE}><tr><td style="{tile_gap}:18px">{_tile(icon, tile_size, mono=mono)}</td>'
        f'<td class="mail-rule" style="border-{border_side}:1px solid {LINE};padding:5px 0;'
        f'padding-{border_side}:19px;font-size:17px">{lines}</td></tr></table></td></tr></table>'
    )


def _access_details(email: str, expires_in: str, *, lang: str = "en") -> str:
    environment = urlsplit(settings.PUBLIC_BASE_URL).netloc
    labels = ("البريد", "صالح لمدة", "البيئة") if _arabic(lang) else ("Email address", "Expires in", "Environment")
    facts = tuple(zip(("✉︎", "◷", "◈"), labels, (email, expires_in, environment), strict=True))
    gap = "padding-right" if direction(lang) == "rtl" else "padding-left"
    rows = []
    for index, (icon, label, value) in enumerate(facts):
        line = f"border-top:1px solid {LINE};" if index else ""
        rows.append(
            f'<tr><td class="mail-detail-icon mail-rule" width="34" style="{line}padding:8px 0">'
            f"{_tile(icon, 34)}</td>"
            f'<td class="mail-detail-label mail-muted mail-rule" width="29%" style="{line}padding:8px;{gap}:14px;'
            f'color:{MUTED};font-weight:bold;{_WRAP}">{escape(label)}</td>'
            f'<td class="mail-detail-value mail-ink mail-rule" style="{line}padding:8px 0;color:{INK};font-size:17px;'
            f'font-weight:bold;{_WRAP}">{escape(value)}</td></tr>'
        )
    return (
        f'<table {_TABLE} width="100%" style="margin-bottom:27px"><tr><td class="mail-panel" bgcolor="{PANEL}" '
        f'style="background-color:{PANEL};border-radius:11px;padding:9px 4.3%">'
        f'<table {_TABLE} width="100%" style="table-layout:fixed">{"".join(rows)}</table></td></tr></table>'
    )


def staff_html(
    subject: str,
    body: str,
    *,
    lang: str = "en",
    kind: str = "Staff notice",
    access_email: str = "",
    expires_in: str = "",
    severity: str = "",
) -> str:
    """Use the first text block as a subtitle and render any recognized panel link as a button."""
    blocks: list[str | tuple[str, str]] = []
    for paragraph in re.split(r"\n\s*\n", body.strip()):
        texts: list[str] = []
        for line in paragraph.split("\n"):
            link = _panel_link(line, lang=lang)
            if link is None:
                texts.append(line)
            else:
                if texts:
                    blocks.append("\n".join(texts))
                    texts = []
                blocks.append(link)
        if texts:
            blocks.append("\n".join(texts))

    subtitle = blocks.pop(0) if blocks and isinstance(blocks[0], str) else ""
    if subject == subtitle or subject.startswith(f"{subtitle} — "):  # an alert: its headline is the first line too
        subtitle = ""
    content = [_access_details(access_email, expires_in, lang=lang)] if access_email else []
    note = ""
    if access_email and len(blocks) >= 2 and isinstance(blocks[-1], str) and isinstance(blocks[-2], tuple):
        note = blocks.pop()
    for block in blocks:
        if isinstance(block, tuple):
            content.append(
                f'<table {_TABLE} width="100%"><tr><td style="padding-bottom:6px">'
                f"{_button(*block, lang=lang)}{_written_url(block[1])}</td></tr></table>"
            )
        else:
            paragraph = escape(block).replace("\n", "<br>")
            # dir=auto: an English detail quoted in an Arabic mail keeps its own direction
            content.append(
                f'<p class="mail-muted" dir="auto" style="margin:0 0 15px;color:{MUTED};{_WRAP}">{paragraph}</p>'
            )
    footer = (
        f"{PRODUCT_LABEL}: رسالة تلقائية لفريق العمل. ما تردش على الإيميل ده."
        if _arabic(lang)
        else f"{PRODUCT_LABEL}: an automatic message to staff. Do not reply to this email."
    )
    if note:
        content.append(_note(note, "⛨", lang=lang))
    elif content:
        content.append(
            f'<table {_TABLE} aria-hidden="true"><tr><td height="23" style="font-size:0">&nbsp;</td></tr></table>'
        )
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    logo = f"{base}/icon-192.png" if base.startswith("https://") else ""
    return layout(
        subject,
        "".join(content),
        footer=footer,
        kind=kind,
        subtitle=subtitle,
        lang=lang,
        severity=severity,
        logo=logo,
    )


def facts_html(facts: Sequence[tuple[str, str]], *, lang: str = "en") -> str:
    gap = "padding-left" if direction(lang) == "rtl" else "padding-right"
    rows = []
    for index, (label, value) in enumerate(facts):
        weight = "font-weight:bold;" if index < 2 else ""
        rows.append(
            f'<tr><td class="mail-muted" width="26%" valign="top" style="padding:2px 0;{gap}:12px;'
            f'color:{MUTED};{_WRAP}">{escape(label)}</td>'
            f'<td class="mail-ink" style="padding:2px 0;color:{INK};{weight}{_WRAP}">{escape(value)}</td></tr>'
        )
    return (
        f'<table {_TABLE} width="100%" style="margin-bottom:14px"><tr><td class="mail-rule" '
        f'style="border-top:1px solid {LINE};border-bottom:1px solid {LINE};padding:12px 0 15px">'
        f'<table {_TABLE} width="100%">{"".join(rows)}</table></td></tr></table>'
    )


def rows_html(
    rows: Sequence[tuple[str, str]],
    *,
    strong_last: bool = False,
    lang: str = "en",
    periods: Sequence[str] = (),
    mono: bool = False,
) -> str:
    """List items with optional periods, plus a highlighted total for documents (Carbon, not blue, when `mono`)."""
    rtl = direction(lang) == "rtl"
    end = "left" if rtl else "right"
    start_radius, end_radius = ("0 7px 7px 0", "7px 0 0 7px") if rtl else ("7px 0 0 7px", "0 7px 7px 0")
    is_arabic = lang.split("-")[0].lower() == "ar"
    item, amount = ("البند", "المبلغ") if is_arabic else ("Item", "Amount")
    tint = MONO_TINT if mono else TINT

    def bar(label: str, value: str, *, total: bool = False) -> str:
        cls, color = ("mail-total", INK if mono else BLUE_TEXT) if total else ("mail-panel mail-muted", MUTED)
        size, padding = (19, 10) if total else (14, 5)
        style = f"background-color:{tint};color:{color};font-weight:bold;font-size:{size}px;padding:{padding}px 13px;"
        return (
            f'<tr><td class="{cls}" bgcolor="{tint}" style="{style}border-radius:{start_radius};{_WRAP}">'
            f'{escape(label)}</td><td class="mail-amount {cls}" width="34%" bgcolor="{tint}" '
            f'style="{style}border-radius:{end_radius};text-align:{end};{_WRAP}">'
            f'<span dir="{"ltr" if total else direction(lang)}">{escape(value)}</span></td></tr>'
        )

    cells = [bar(item, amount)]
    for index, (label, value) in enumerate(rows):
        if strong_last and index == len(rows) - 1:
            cells.append(bar(label, value, total=True))
        else:
            period = periods[index] if index < len(periods) else ""
            subline = (
                f'<div class="mail-muted" style="color:{MUTED};font-size:13px">{escape(period)}</div>' if period else ""
            )
            line = f"border-top:1px solid {LINE};" if index else ""
            cells.append(
                f'<tr><td class="mail-ink mail-rule" style="{line}padding:7px 13px;color:{INK};{_WRAP}">'
                f"<strong>{escape(label)}</strong>{subline}</td>"
                f'<td class="mail-ink mail-rule" width="34%" style="{line}padding:7px 13px;color:{INK};'
                f'text-align:{end};{_WRAP}"><span dir="ltr">{escape(value)}</span></td></tr>'
            )
    return f'<table {_TABLE} width="100%" style="table-layout:fixed">{"".join(cells)}</table>'


def document_html(
    title: str,
    facts: Sequence[tuple[str, str]],
    rows: Sequence[tuple[str, str]],
    closing: str,
    *,
    sender: str,
    lang: str = "en",
    kind: str = "Monthly invoice",
    subtitle: str = "",
    periods: Sequence[str] = (),
    closing_detail: str = "",
    pay_url: str | None = None,
) -> str:
    """An issued document. The optional payment slot is empty unless supplied with an HTTPS URL."""
    content = facts_html(facts, lang=lang) + rows_html(rows, strong_last=True, lang=lang, periods=periods, mono=True)
    if pay_url and pay_url.startswith("https://"):
        button = _button("Pay now", pay_url, lang=lang)
        content += f'<table {_TABLE} style="margin-top:20px"><tr><td>{button}</td></tr></table>'
    content += _note(closing, "▦", detail=closing_detail, lang=lang, mono=True)
    return layout(title, content, footer=sender, name=sender, kind=kind, subtitle=subtitle, lang=lang, mono=True)
