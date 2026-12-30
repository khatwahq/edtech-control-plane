"""The Brand step's form, and its check (INBOX_CP 15:25: validate as the platform's checker does).

The draft is flat, plain text (``FIELDS``). ``build`` turns it into the brand.json (edtech-brand/1, ``apiOrigin`` null:
no server yet) and ``problems`` runs the platform's own checker (``brand_rules.Checker`` on the copied schema) plus the
colour contrast of the preview's header, mapping every problem back to the form field it belongs to, in plain words.
Nothing here shows a path, a schema or JSON to the person.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache

from . import brand_rules

SCHEMA = "edtech-brand/1"

# field -> (default shown for a new draft). A field not listed here has no default ("").
FIELDS: dict[str, str] = {
    "name_primary": "",
    "name_accent": "",
    "legal_name": "",
    "legal_name_en": "",
    "color_primary": "#1f3a8a",
    "color_secondary": "#3b5bdb",
    "color_accent": "#f2b01e",
    "font_body": "Cairo",
    "font_display": "Cairo",
    "phone": "",
    "whatsapp": "",
    "email": "",
    "address": "",
    "address_en": "",
    "support_url": "",
    "facebook": "",
    "instagram": "",
    "youtube": "",
    "tiktok": "",
    "meta_title": "",
    "meta_description": "",
    "admin_title": "",
    "lang": "ar",
    "currency_code": "EGP",
    "currency_symbol": "ج.م",
    "jurisdiction": "",
    "jurisdiction_en": "",
    "effective_date": "",
    "team_name": "",
    "rights_year": "",
}
MAX_VALUE = 400  # a draft value is plain text of at most this length (the schema's own caps are lower)

# The labels the person sees in a message ("Brand name"): the form shows the same words.
LABELS = {
    "name_primary": "Brand name",
    "name_accent": "Second part of the name",
    "legal_name": "Company name",
    "legal_name_en": "Company name in English",
    "color_primary": "Main colour",
    "color_secondary": "Second colour",
    "color_accent": "Accent colour",
    "font_body": "Text font",
    "font_display": "Headline font",
    "phone": "Phone",
    "whatsapp": "WhatsApp",
    "email": "Email",
    "address": "Address",
    "address_en": "Address in English",
    "support_url": "Support link",
    "facebook": "Facebook link",
    "instagram": "Instagram link",
    "youtube": "YouTube link",
    "tiktok": "TikTok link",
    "meta_title": "Page title",
    "meta_description": "Page description",
    "admin_title": "Staff area title",
    "lang": "Language",
    "currency_code": "Currency code",
    "currency_symbol": "Currency symbol",
    "jurisdiction": "Governing law",
    "jurisdiction_en": "Governing law in English",
    "effective_date": "Legal texts date",
    "team_name": "Team name",
    "rights_year": "Copyright year",
    "logo": "Logo",
    "iconmark": "Small mark",
    "favicon": "Favicon",
}

# the brand.json path (as the checker writes it, "$.a.b") -> the form field
PATHS = {
    "$.name.primary": "name_primary",
    "$.name.accent": "name_accent",
    "$.legalName": "legal_name",
    "$.legalNameEn": "legal_name_en",
    "$.colors.primary": "color_primary",
    "$.colors.secondary": "color_secondary",
    "$.colors.accent": "color_accent",
    "$.fonts.body": "font_body",
    "$.fonts.display": "font_display",
    "$.fonts.googleFontsHref": "font_body",
    "$.contact.phone": "phone",
    "$.contact.whatsapp": "whatsapp",
    "$.contact.email": "email",
    "$.contact.address": "address",
    "$.contact.addressEn": "address_en",
    "$.supportUrl": "support_url",
    "$.social.facebook": "facebook",
    "$.social.instagram": "instagram",
    "$.social.youtube": "youtube",
    "$.social.tiktok": "tiktok",
    "$.meta.title": "meta_title",
    "$.meta.description": "meta_description",
    "$.meta.adminTitle": "admin_title",
    "$.meta.lang": "lang",
    "$.meta.dir": "lang",
    "$.currency.code": "currency_code",
    "$.currency.symbolAr": "currency_symbol",
    "$.legal.jurisdiction": "jurisdiction",
    "$.legal.jurisdictionEn": "jurisdiction_en",
    "$.legal.effectiveDate": "effective_date",
    "$.copy.teamName": "team_name",
    "$.copy.rightsYear": "rights_year",
    "$.assets.logoDark": "logo",
    "$.assets.iconmark": "iconmark",
    "$.assets.favicon": "favicon",
}

# What a refused value should look like, per field, when the checker says only "form or character not allowed".
FORMAT_HINTS = {
    "color_primary": "Use a colour like #1f3a8a (a # and 3 or 6 letters or digits).",
    "color_secondary": "Use a colour like #3b5bdb (a # and 3 or 6 letters or digits).",
    "color_accent": "Use a colour like #f2b01e (a # and 3 or 6 letters or digits).",
    "font_body": "Use the name of a Google font, such as Cairo (letters, digits, spaces and hyphens only).",
    "font_display": "Use the name of a Google font, such as Cairo (letters, digits, spaces and hyphens only).",
    "phone": "Use digits and spaces, with an optional + at the start (8 to 20 characters).",
    "whatsapp": "Use digits and spaces, with an optional + at the start (8 to 20 characters).",
    "email": "Use an email address like name@example.com.",
    "effective_date": "Use year and month, like 2026-12.",
    "currency_code": "Use three capital letters, like EGP.",
    "support_url": "Use a full link that starts with https:// and has a real website name.",
    "facebook": "Use a full link that starts with https:// and has a real website name.",
    "instagram": "Use a full link that starts with https:// and has a real website name.",
    "youtube": "Use a full link that starts with https:// and has a real website name.",
    "tiktok": "Use a full link that starts with https:// and has a real website name.",
}
PLAIN_TEXT_HINT = 'Plain text only: no quotes ("), angle brackets (< >), backticks or ${ }.'

FONT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 -]*$")

# Colours used by the preview (frontend/features/onboarding/BrandPreview): the pairs whose contrast is checked.
HEADER_TEXT = "#ffffff"
DARK_SURFACE = "#111827"
LIGHT_SURFACE = "#ffffff"
# (text, background, ratio needed, field that fixes it, plain description). The wordmark's main part is the largest
# text on the header (7:1, like the platform's "ink" rule); the rest is 4.5:1 (the platform's "body" rule).
CONTRAST_RULES = (
    (
        "header_text",
        "primary",
        7.0,
        "color_primary",
        "The brand name on the student header (white on your main colour)",
    ),
    (
        "accent",
        "primary",
        4.5,
        "color_accent",
        "The accent part of the name on the student header (accent on main colour)",
    ),
    (
        "primary",
        "light_surface",
        4.5,
        "color_primary",
        "The brand name on the light staff header (main colour on white)",
    ),
    (
        "accent",
        "dark_surface",
        4.5,
        "color_accent",
        "The accent part of the name on the dark headers (accent colour on dark grey)",
    ),
)


@lru_cache(maxsize=1)
def _checker() -> brand_rules.Checker:
    return brand_rules.Checker(json.loads(brand_rules.SCHEMA_PATH.read_text(encoding="utf-8")))


def clean(values: dict | None) -> dict[str, str]:
    """The draft as plain strings, only the known fields (a stored draft from an older form keeps working)."""
    values = values or {}
    out = {}
    for name, default in FIELDS.items():
        value = values.get(name)
        out[name] = (default if value is None else str(value)).strip()[:MAX_VALUE]
    return out


def defaults() -> dict[str, str]:
    return dict(FIELDS)


def asset_name(role: str, suffix: str) -> str:
    return {"logo": "logo", "iconmark": "iconmark", "favicon": "favicon"}[role] + suffix


def _fonts_href(draft: dict) -> str | None:
    families = []
    for key in ("font_body", "font_display"):
        family = draft[key]
        if FONT_NAME.match(family) and family not in families:
            families.append(family)
    if not families:
        return None
    query = "&".join(f"family={f.replace(' ', '+')}:wght@400;600;700" for f in families)
    return f"https://fonts.googleapis.com/css2?{query}&display=swap"


def build(slug: str, draft: dict, assets: dict[str, str]) -> dict:
    """The brand.json for this draft. ``assets`` is role -> file name (``logo.png``) of what has been uploaded; a role
    that is missing is named anyway, so the checker reports the missing file as the field's problem."""
    d = clean(draft)

    def opt(obj: dict, key: str, value: str) -> None:
        if value:
            obj[key] = value

    def stack(family: str) -> str:
        return f'"{family}", sans-serif' if FONT_NAME.match(family) else family

    names = {role: f"/{assets[role]}" for role in assets}
    fallback = names.get("logo", "/logo.png")
    contact: dict = {"phone": d["phone"], "email": d["email"], "address": d["address"]}
    opt(contact, "addressEn", d["address_en"])
    opt(contact, "whatsapp", d["whatsapp"])
    social: dict = {}
    for key in ("facebook", "instagram", "youtube", "tiktok"):
        opt(social, key, d[key])
    fonts: dict = {"body": stack(d["font_body"]), "display": stack(d["font_display"])}
    href = _fonts_href(d)
    if href:
        fonts["googleFontsHref"] = href
    legal: dict = {"jurisdiction": d["jurisdiction"], "effectiveDate": d["effective_date"]}
    opt(legal, "jurisdictionEn", d["jurisdiction_en"])
    brand: dict = {
        "schema": SCHEMA,
        "slug": slug,
        "name": {"primary": d["name_primary"], "accent": d["name_accent"]},
        "legalName": d["legal_name"],
    }
    opt(brand, "legalNameEn", d["legal_name_en"])
    brand["contact"] = contact
    brand["social"] = social
    opt(brand, "supportUrl", d["support_url"])
    brand["meta"] = {
        "title": d["meta_title"],
        "description": d["meta_description"],
        "adminTitle": d["admin_title"],
        "lang": d["lang"],
        "dir": "rtl" if d["lang"] == "ar" else "ltr",
    }
    brand["assets"] = {
        "logoDark": names.get("logo", fallback),
        "iconmark": names.get("iconmark", names.get("logo", fallback)),
        "favicon": names.get("favicon", "/favicon.ico"),
    }
    brand["colors"] = {"primary": d["color_primary"], "secondary": d["color_secondary"], "accent": d["color_accent"]}
    brand["fonts"] = fonts
    brand["currency"] = {"code": d["currency_code"], "symbolAr": d["currency_symbol"]}
    brand["legal"] = legal
    year = d["rights_year"]
    brand["copy"] = {"teamName": d["team_name"], "rightsYear": int(year) if year.isdigit() else year}
    brand["apiOrigin"] = None
    return brand


def _plain(path: str, message: str, field: str, value: str, limit: int | None) -> str:
    label = LABELS.get(field, "This field")
    if value == "" and field in FIELDS:
        return "Fill this in."
    if "missing" in message or "empty or too short" in message:
        return "Fill this in."
    if "line break" in message:
        return "Keep this on one line."
    if "longer than" in message:
        return f"Too long: at most {message.rsplit(' ', 2)[-2]} characters."
    if "out of range" in message:
        return "This year is out of range (2020 to 2100)."
    if "must be integer" in message:
        return "Use a year like 2026."
    if "must be one of" in message:
        return "Choose one of the listed options."
    if "not allowed" in message or "form" in message:
        if field in FORMAT_HINTS:
            return FORMAT_HINTS[field]
        return PLAIN_TEXT_HINT
    return f"{label} is not valid."


def _luminance_ratio(a: str, b: str) -> float:
    def expand(colour: str) -> str:
        return "#" + "".join(c * 2 for c in colour[1:]) if len(colour) == 4 else colour

    return brand_rules.contrast(expand(a), expand(b))


def _mix(colour: str, toward: str, amount: float) -> str:
    out = "#"
    for i in (1, 3, 5):
        a, b = int(colour[i : i + 2], 16), int(toward[i : i + 2], 16)
        out += f"{int(a + (b - a) * amount + 0.5):02x}"
    return out


def on_dark_bar(colour: str) -> str:
    """The nearest shade that is seen on a video player's dark bar and carries its white icons, 3:1 each. The same rule
    as the platform's players (``onDarkBar`` there), so that both choose the same shade."""
    colour = "#" + (colour[1:] if len(colour) == 7 else "".join(c * 2 for c in colour[1:])).lower()
    shade = colour
    for toward, against in (("#ffffff", "#000000"), ("#000000", "#ffffff")):
        for step in range(1, 21):
            if brand_rules.contrast(shade, against) >= 3:
                break
            shade = _mix(colour, toward, step / 20)
    return shade


def contrast_problems(draft: dict) -> dict[str, list[str]]:
    d = clean(draft)
    colours = {
        "primary": d["color_primary"],
        "accent": d["color_accent"],
        "header_text": HEADER_TEXT,
        "light_surface": LIGHT_SURFACE,
        "dark_surface": DARK_SURFACE,
    }
    out: dict[str, list[str]] = {}
    hexed = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
    for fg, bg, need, field, what in CONTRAST_RULES:
        if not (hexed.match(colours[fg]) and hexed.match(colours[bg])):
            continue  # the colour itself is refused already
        ratio = _luminance_ratio(colours[fg], colours[bg])
        if ratio < need:
            out.setdefault(field, []).append(
                f"{what} is too faint to read: {ratio:.1f} to 1, it needs {need:g} to 1. Pick a different colour."
            )
    return out


def problems(slug: str, draft: dict, assets: dict[str, str], files: dict[str, str | None]) -> dict[str, list[str]]:
    """Field -> plain sentences. ``files`` is role -> why the stored file is refused (None = fine); a role without an
    upload is reported by the checker's own rule only for the two that are required (logo, favicon)."""
    checker = _checker()
    brand = build(slug, draft, assets)
    found: dict[str, list[str]] = {}

    def add(field: str, text: str) -> None:
        if text not in found.setdefault(field, []):
            found[field].append(text)

    d = clean(draft)
    for error in checker.errors(checker.root, brand):
        path, _, message = error.partition(": ")
        field = PATHS.get(re.sub(r"\[\d+\]", "", path))
        if field in ("logo", "iconmark", "favicon"):
            continue  # reported below, from the uploads
        if field is None:
            if "unknown field" in message or path == "$":
                continue
            field = "_form"
        add(field, _plain(path, message, field, d.get(field, ""), None))
    for role in ("logo", "favicon"):
        if role not in assets:
            add(role, "Upload a file.")
        elif files.get(role):
            add(role, f"This file cannot be used ({files[role]}). Upload another.")
    if "iconmark" in assets and files.get("iconmark"):
        add("iconmark", f"This file cannot be used ({files['iconmark']}). Upload another.")
    for field, texts in contrast_problems(draft).items():
        for text in texts:
            add(field, text)
    return found
