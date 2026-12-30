"""The two forms of a client's content. Pure.

- The **draft document** always has the five parts: ``strings`` and ``page`` by language, ``contacts``, ``landing``
  (null: the built-in page) and ``assets`` as ``{slot: sha256}``.
- The **published document** is the content of the signed payload (design §2): an empty part is left out, and
  ``assets`` is a list, by slot, with each picture's size.
"""

from __future__ import annotations

from .catalog import LANGUAGES, Catalog, release_order
from .checks import place

BY_LANGUAGE = ("strings", "page")


def empty() -> dict:
    return {
        "strings": {language: {} for language in LANGUAGES},
        "contacts": {},
        "page": {language: {} for language in LANGUAGES},
        "landing": None,
        "assets": {},
    }


def _merge(current: dict, changes: dict) -> dict:
    merged = {**current, **changes}
    return {name: value for name, value in merged.items() if value is not None}


def merged(document: dict, patch: dict) -> tuple[dict, list[dict]]:
    """The draft with a patch applied, and the parts of the patch of a wrong shape. A null takes a value away (the
    built-in one shows again); ``landing`` is replaced whole; what the patch does not name stays."""
    result, problems = dict(document), []
    for part, value in patch.items():
        if part in ("landing",):
            result[part] = value
        elif part not in BY_LANGUAGE:
            result[part] = _merge(document[part], value)
        else:
            result[part] = dict(document[part])
            for language, changes in value.items():
                if language not in LANGUAGES or not isinstance(changes, dict):
                    wrong = "unknown_key" if language not in LANGUAGES else "not_an_object"
                    problems.append({"key": place(part, language), "code": wrong})
                else:
                    result[part][language] = _merge(document[part][language], changes)
    return result, problems


def without_built_in(document: dict, catalog: Catalog) -> dict:
    """The file carries only what differs from the platform's own words."""
    strings = {
        language: {
            name: text
            for name, text in words.items()
            if name not in catalog.strings or text != getattr(catalog.strings[name], language)
        }
        for language, words in document["strings"].items()
    }
    return {**document, "strings": strings}


def _picture(slot: str, picture) -> dict:
    return {
        "slot": slot,
        "sha256": picture.sha256,
        "bytes": picture.size,
        "type": picture.file_type,
        "width": picture.width,
        "height": picture.height,
    }


def published(document: dict, pictures: dict) -> dict:
    """The published form of a draft document that passed the checks. ``pictures``: the client's, by sha256."""
    assets = document["assets"]
    found = {
        "strings": {language: words for language, words in document["strings"].items() if words},
        "contacts": document["contacts"],
        "page": {language: fields for language, fields in document["page"].items() if fields},
        "landing": document["landing"],
        "assets": [_picture(slot, pictures[assets[slot]]) for slot in sorted(assets)],
    }
    return {part: value for part, value in found.items() if value}


def min_platform(document: dict, catalog: Catalog) -> str:
    """The lowest release that knows every key used, by the ``since`` of each in the catalog."""
    since = [catalog.since]
    since += [catalog.strings[name].since for words in document["strings"].values() for name in words]
    since += [catalog.slots[name].since for name in document["assets"]]
    if document["landing"] is not None:
        since.append(catalog.templates[document["landing"]["template"]].since)
    return max(since, key=release_order)


# --- what changed ---------------------------------------------------------------------------------------------------


def _leaves(value, where: tuple) -> dict[str, object]:
    children = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else None
    if not children:
        return {place(*where): value}
    found: dict[str, object] = {}
    for name, child in children:
        found.update(_leaves(child, (*where, name)))
    return found


def _flat(part: str, value) -> dict[str, object]:
    if not value:
        return {}
    if part in ("assets",) and isinstance(value, list):  # the published form
        value = {row["slot"]: row["sha256"] for row in value}
    return {name: leaf for name, leaf in _leaves(value, (part,)).items() if leaf not in ({}, [])}


def changes(before: dict, after: dict) -> dict[str, list[dict]]:
    """``{part: [{key, before, after}]}`` between two documents of either form. Contacts are a part of their own, so
    a changed phone number is never lost among the words."""
    found = {}
    for part in ("contacts", "strings", "page", "landing", "assets"):
        old, new = _flat(part, before.get(part)), _flat(part, after.get(part))
        found[part] = [
            {"key": name, "before": old.get(name), "after": new.get(name)}
            for name in sorted(set(old) | set(new))
            if old.get(name) != new.get(name)
        ]
    return found
