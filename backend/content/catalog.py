"""What a platform release offers for editing: ``content-catalog.json`` (docs/design/client-content.md §1.1, the shape
in full). Pure, but for ``of_client``. The reader is strict: anything it does not know refuses the whole catalog, so a
newer shape is never half understood.

**No release publishes a catalog yet**, so ``of_client`` answers None for every client: see there."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from fleet.models import Client

from .payload import RELEASE

FORMAT = "edtech-content-catalog/1"
MAX_BYTES = 1024 * 1024
LANGUAGES = ("ar", "en")
FILE_TYPES = ("png", "jpeg", "webp")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*")  # of a word, a slot, a template or a field
NAME_MAX = 120
FIELD = re.compile(r"[a-z][A-Za-z0-9_]{0,39}")
TEXT_MAX = 5000
SIDE_MAX = 4096
LIST_MAX = 50
DEPTH_MAX = 6
# The keys of each kind of landing field, beside ``kind`` and ``required``
KINDS = {
    "text": {"max"},
    "link": set(),
    "color": set(),
    "flag": set(),
    "choice": {"options"},
    "object": {"fields"},
    "list": {"item", "max"},
}


class BadCatalog(ValueError):
    """The catalog is not of the agreed shape. The text is for the log of whoever fetches it."""


@dataclass(frozen=True)
class Word:
    ar: str  # the built-in words
    en: str
    max: int
    since: str


@dataclass(frozen=True)
class Slot:
    types: tuple[str, ...]
    max_width: int
    max_height: int
    since: str


@dataclass(frozen=True)
class Template:
    fields: dict[str, dict]
    since: str


@dataclass(frozen=True)
class Catalog:
    since: str  # the first release that reads a content file
    strings: dict[str, Word]
    slots: dict[str, Slot]
    templates: dict[str, Template]


def of_client(client: Client) -> Catalog | None:
    """The catalog of the client's running release; None: **this release has no catalog**.

    Always None today: the platform does not publish ``content-catalog.json`` yet, and the panel fetches a release's
    listed files only in a worker, to send them to a server, and keeps none. The PR that stores the checked file next
    to the release (``parse`` reads it) changes this function and nothing else here."""
    return None


def release_order(tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in RELEASE.fullmatch(tag).groups())


def _need(condition, where: str) -> None:
    if not condition:
        raise BadCatalog(f"{where}: not of the agreed shape")


def _object(value, keys: set[str], where: str, optional: frozenset[str] = frozenset()) -> dict:
    _need(isinstance(value, dict) and keys <= set(value) <= keys | optional, where)
    return value


def _whole(value, most: int, where: str) -> int:
    _need(type(value) is int and 1 <= value <= most, where)
    return value


def _release(value, where: str) -> str:
    _need(isinstance(value, str) and RELEASE.fullmatch(value), where)
    return value


def _named(value, where: str) -> dict:
    _need(isinstance(value, dict), where)
    for name in value:
        _need(len(name) <= NAME_MAX and NAME.fullmatch(name), f"{where}: a name")
    return value


def _choices(value, allowed, where: str) -> tuple[str, ...]:
    _need(isinstance(value, list) and value and all(isinstance(item, str) for item in value), where)
    _need(len(set(value)) == len(value) and all(allowed(item) for item in value), where)
    return tuple(value)


def _fields(value, where: str, depth: int) -> dict[str, dict]:
    _need(isinstance(value, dict) and value and depth <= DEPTH_MAX, where)
    for name, spec in value.items():
        _need(FIELD.fullmatch(name) and name not in ("template",), f"{where}: a field name")
        _field(spec, f"{where}.{name}", depth)
    return value


def _field(spec, where: str, depth: int, *, item: bool = False) -> None:
    _need(isinstance(spec, dict) and isinstance(spec.get("kind"), str) and spec["kind"] in KINDS, where)
    kind = spec["kind"]
    _object(spec, {"kind"} | KINDS[kind], where, frozenset() if item else frozenset({"required"}))
    _need(isinstance(spec.get("required", False), bool), where)
    if kind == "text":
        _whole(spec["max"], TEXT_MAX, where)
    elif kind == "choice":
        _choices(spec["options"], lambda option: len(option) <= NAME_MAX and NAME.fullmatch(option), where)
    elif kind == "object":
        _fields(spec["fields"], where, depth + 1)
    elif kind == "list":
        _whole(spec["max"], LIST_MAX, where)
        _need(depth <= DEPTH_MAX, where)
        _field(spec["item"], f"{where}[]", depth + 1, item=True)


def _once(pairs: list[tuple[str, object]]) -> dict:
    found = dict(pairs)
    _need(len(found) == len(pairs), "a key given twice")
    return found


def _word(value, where: str) -> Word:
    value = _object(value, {"ar", "en", "max", "since"}, where)
    _need(all(isinstance(value[language], str) for language in LANGUAGES), where)
    return Word(value["ar"], value["en"], _whole(value["max"], TEXT_MAX, where), _release(value["since"], where))


def _slot(value, where: str) -> Slot:
    value = _object(value, {"types", "max_width", "max_height", "since"}, where)
    return Slot(
        _choices(value["types"], lambda item: item in FILE_TYPES, where),
        _whole(value["max_width"], SIDE_MAX, where),
        _whole(value["max_height"], SIDE_MAX, where),
        _release(value["since"], where),
    )


def _template(value, where: str) -> Template:
    value = _object(value, {"fields", "since"}, where)
    return Template(_fields(value["fields"], where, 1), _release(value["since"], where))


def parse(raw: bytes) -> Catalog:
    """A ``content-catalog.json`` whose sha256 the caller already checked against the signed release."""
    _need(len(raw) <= MAX_BYTES, "the file: above 1 MB")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_once)
    except BadCatalog:
        raise
    except (ValueError, RecursionError):
        raise BadCatalog("the file: not JSON") from None
    data = _object(data, {"format", "since", "strings", "slots", "templates"}, "the file")
    _need(data["format"] in (FORMAT,), "format")
    return Catalog(
        since=_release(data["since"], "since"),
        strings={name: _word(value, f"strings.{name}") for name, value in _named(data["strings"], "strings").items()},
        slots={name: _slot(value, f"slots.{name}") for name, value in _named(data["slots"], "slots").items()},
        templates={
            name: _template(value, f"templates.{name}")
            for name, value in _named(data["templates"], "templates").items()
        },
    )
