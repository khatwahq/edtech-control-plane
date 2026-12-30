"""Every rule on a client's content (docs/design/client-content.md §2), in one place and used for every save and again
when a version is frozen. The platform's installer and loader check the same rules, so they are kept simple enough to
write twice. Pure: no database, no network.

A problem names the place (``strings.ar.home.title``) and a fixed code, **never the text that was refused**. A name the
caller made up is given back only when it is made of plain letters."""

from __future__ import annotations

import re
import unicodedata

from .catalog import LANGUAGES, NAME, NAME_MAX, Catalog
from .payload import MAX_DOCUMENT_BYTES, canonical

MAX_PROBLEMS = 50
MAX_PICTURES_BYTES = 25_000_000
PAGE_FIELDS = {"title": 120, "description": 320}
ADDRESS_MAX = 300
LINK_MAX = 500

# --- plain text -----------------------------------------------------------------------------------------------------

# Format characters that Arabic and emoji need: the two joiners and the three direction MARKS (they affect only
# themselves). Every other one is refused, the direction overrides, embeddings and isolates first of all.
_FORMAT_ALLOWED = frozenset("\u200c\u200d\u200e\u200f\u061c")
# Control, surrogate, private use, line separator, paragraph separator
_REFUSED_CATEGORIES = frozenset({"Cc", "Cs", "Co", "Zl", "Zp"})
_ENTITY = re.compile(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")
_MARKDOWN = re.compile(r"`|\*\*|__|~~|\]\(|\]\[|\A\s*(#{1,6}|[-*+])\s")
_PLACEHOLDER = re.compile(r"\{\{([^{}]*)\}\}")


def _hidden(text: str) -> bool:
    for char in text:
        category = unicodedata.category(char)
        if category in _REFUSED_CATEGORIES or (category in ("Cf",) and char not in _FORMAT_ALLOWED):
            return True
    return False


def placeholders(text: str) -> set[str]:
    return {name.strip() for name in _PLACEHOLDER.findall(text)}


def text_problem(value, most: int, built_in: str = "") -> str | None:
    """Why ``value`` is not plain text of at most ``most`` characters with the placeholders of ``built_in``."""
    if not isinstance(value, str):
        return "not_text"
    if not value.strip():
        return "empty"
    if len(value) > most:
        return "too_long"
    if _hidden(value):
        return "hidden_characters"
    if "<" in value or ">" in value or _ENTITY.search(value):
        return "html"
    if _MARKDOWN.search(value):
        return "markdown"
    rest = _PLACEHOLDER.sub("", value)
    # "$t(" is how the platform's translation library calls another key from inside a text
    if "{{" in rest or "}}" in rest or "$t(" in value or placeholders(value) != placeholders(built_in):
        return "placeholders"
    return None


# --- links and contacts ---------------------------------------------------------------------------------------------

_HOST = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])"
_TAIL = r"(?:%[0-9A-Fa-f]{2}|[A-Za-z0-9._~/?#=&+,:@!$()*;-])*"  # no quote, space or backslash; the rest %-encoded
_HTTPS = re.compile(rf"https://({_HOST})(?:[/?#]{_TAIL})?")
_PATH = re.compile(rf"/(?!/){_TAIL}")
_DOTS = re.compile(r"(?:^|/)(?:\.|%2[eE]){1,2}(?=$|[/?#])")
_PHONE = re.compile(r"\+[1-9][0-9]{7,14}")
_EMAIL = re.compile(rf"[A-Za-z0-9](?:[A-Za-z0-9_+-]|\.(?!\.))*(?<!\.)@{_HOST}")
_COLOR = re.compile(r"#[0-9a-f]{6}")
SOCIAL = {
    "facebook": ("facebook.com", "www.facebook.com"),
    "instagram": ("instagram.com", "www.instagram.com"),
    "youtube": ("youtube.com", "www.youtube.com"),
    "tiktok": ("tiktok.com", "www.tiktok.com"),
    "x": ("x.com", "twitter.com"),
    "telegram": ("t.me",),
    "linkedin": ("linkedin.com", "www.linkedin.com"),
}
CONTACT_FIELDS = ("phone", "whatsapp", "email", "address", *SOCIAL)


def link_problem(value, hosts: tuple[str, ...] | None = None) -> str | None:
    """An ``https`` address with a domain name (no user, no port, no bare IP), or a path of the site. With ``hosts``:
    an ``https`` address on one of them."""
    if not isinstance(value, str):
        return "not_text"
    if len(value) > LINK_MAX:
        return "too_long"
    outside = _HTTPS.fullmatch(value)
    if hosts is not None:
        return None if outside and outside.group(1) in hosts else "link"
    if outside or (_PATH.fullmatch(value) and not _DOTS.search(value)):
        return None
    return "link"


def contact_problem(name: str, value) -> str | None:
    if name in SOCIAL:
        return link_problem(value, SOCIAL[name])
    if name in ("address",):
        return text_problem(value, ADDRESS_MAX)
    if not isinstance(value, str):
        return "not_text"
    if name in ("email",):
        local = value.split("@")[0]
        return None if len(value) <= 254 and len(local) <= 64 and _EMAIL.fullmatch(value) else "email"
    return None if _PHONE.fullmatch(value) else "phone"  # phone and whatsapp: +, the country, the number, no spaces


# --- the document ---------------------------------------------------------------------------------------------------


def place(*parts) -> str:
    """The name of a place in the document, safe to show and to log."""
    return ".".join(
        str(part) if isinstance(part, int) or (len(part) <= NAME_MAX and NAME.fullmatch(part)) else "?"
        for part in parts
    )


class Problems:
    """The first ``MAX_PROBLEMS`` problems found."""

    def __init__(self):
        self.found: list[dict] = []

    def add(self, where: str, problem: str | None) -> None:
        if problem is not None and len(self.found) < MAX_PROBLEMS:
            self.found.append({"key": where, "code": problem})


def _landing_value(out: Problems, spec: dict, value, *where) -> None:
    kind = spec["kind"]
    if kind == "text":
        if not isinstance(value, dict) or set(value) != set(LANGUAGES):
            out.add(place(*where), "both_languages")
            return
        for language in LANGUAGES:
            out.add(place(*where, language), text_problem(value[language], spec["max"]))
    elif kind == "link":
        out.add(place(*where), link_problem(value))
    elif kind == "color":
        out.add(place(*where), None if isinstance(value, str) and _COLOR.fullmatch(value) else "color")
    elif kind == "flag":
        out.add(place(*where), None if isinstance(value, bool) else "flag")
    elif kind == "choice":
        out.add(place(*where), None if isinstance(value, str) and value in spec["options"] else "choice")
    elif kind == "object":
        _landing_fields(out, spec["fields"], value, *where)
    elif not isinstance(value, list):  # a list
        out.add(place(*where), "not_a_list")
    elif len(value) > spec["max"]:
        out.add(place(*where), "too_many")
    else:
        for index, item in enumerate(value):
            _landing_value(out, spec["item"], item, *where, index)


def _landing_fields(out: Problems, fields: dict, value, *where) -> None:
    if not isinstance(value, dict):
        out.add(place(*where), "not_an_object")
        return
    for name in value:
        if name not in fields:
            out.add(place(*where, name), "unknown_key")
        else:
            _landing_value(out, fields[name], value[name], *where, name)
    for name, spec in fields.items():
        if spec.get("required") and name not in value:
            out.add(place(*where, name), "required")


def _landing(out: Problems, landing: dict, catalog: Catalog) -> None:
    template = landing.get("template")
    if not isinstance(template, str) or template not in catalog.templates:
        out.add("landing.template", "unknown_template")
        return
    fields = {name: value for name, value in landing.items() if name not in ("template",)}
    _landing_fields(out, catalog.templates[template].fields, fields, "landing")


def _assets(out: Problems, assets: dict, catalog: Catalog, pictures: dict) -> None:
    for name, digest in assets.items():
        slot = catalog.slots.get(name)
        picture = pictures.get(digest) if isinstance(digest, str) else None
        problem = None
        if slot is None:
            problem = "unknown_key"
        elif picture is None:
            problem = "unknown_picture"
        elif picture.file_type not in slot.types:
            problem = "picture_type"
        elif picture.width > slot.max_width or picture.height > slot.max_height:
            problem = "picture_dimensions"
        out.add(place("assets", name), problem)
    # by slot, as they are sent: a picture in two slots weighs twice
    used = [digest for digest in assets.values() if isinstance(digest, str) and digest in pictures]
    if sum(pictures[digest].size for digest in used) > MAX_PICTURES_BYTES:
        out.add("assets", "too_big")


def problems(document: dict, catalog: Catalog, pictures: dict) -> list[dict]:
    """Every problem of a whole draft document (``content.documents``). ``pictures``: the client's, by sha256."""
    out = Problems()
    for language, words in document["strings"].items():
        for name, text in words.items():
            word = catalog.strings.get(name)
            if word is None:
                out.add(place("strings", language, name), "unknown_key")
            else:
                out.add(place("strings", language, name), text_problem(text, word.max, getattr(word, language)))
    for name, value in document["contacts"].items():
        known = name in CONTACT_FIELDS
        out.add(place("contacts", name), contact_problem(name, value) if known else "unknown_key")
    for language, fields in document["page"].items():
        for name, text in fields.items():
            known = name in PAGE_FIELDS
            out.add(place("page", language, name), text_problem(text, PAGE_FIELDS[name]) if known else "unknown_key")
    if document["landing"] is not None:
        _landing(out, document["landing"], catalog)
    _assets(out, document["assets"], catalog, pictures)
    return out.found


def size_problem(published: dict) -> list[dict]:
    """Of the published form, which is what the file carries."""
    return [{"key": "document", "code": "too_big"}] if len(canonical(published)) > MAX_DOCUMENT_BYTES else []
