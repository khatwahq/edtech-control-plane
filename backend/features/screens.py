"""Features that need the platform's screens (docs/design/observability.md §5.3): a feature whose screens are off on a
client's server is refused when it is being turned on for that client.

``models.NEEDS_SCREENS`` is the whole table: a catalog key and the screen flags of the agent's report (``release.ui``)
it needs. AI speaking has no screens while the student's or the staff's new ones are off.

**Turning on only.** A key that the newest features file a server of the client may hold (``models.held_file``) already
has is never refused here; a file that failed on every server, expired undelivered, or is confirmed only on servers
that left service does not count. A renewal and a key rotation re-sign what the client has and never ask: a missing
report must never let a file expire. The callers:
``features.services`` (choosing and re-applying a package, a custom set), ``features.signing`` (asking for a file; the
move from the Mac key, whose file never turns one on by itself: ``signer.every_module``), ``features.signer`` just
before it signs, since the choice and the request may be old.

**A suspension is never refused or delayed by this rule.** A suspend or un-suspend signs the client's latest intent (its
newest file, else its chosen package) without the features that need screens, that no server may hold and that its
newest confirmed file does not have (``without``, ``models.had_features``), whatever the reports say. Turning one on
stays a normal request.

This app may not read ``monitoring`` (import-linter), so ``monitoring`` registers the reader at startup
(``register_reader``, as the wizard's checks do). With none registered, every screen counts as not reported.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from . import catalog
from .exceptions import Conflict
from .models import NEEDS_SCREENS, SCREEN_NAMES, held_features

CODE = "screens_not_on"

# client id -> one entry per server of the client in service: its reported flags, or None when they are not known
Reader = Callable[[object], list[dict | None]]
_readers: dict[str, Reader] = {}


def register_reader(reader: Reader) -> None:
    _readers["reports"] = reader


def needing(keys: Iterable[str]) -> list[str]:
    """The keys of ``keys`` that need screens."""
    return [key for key in keys if key in NEEDS_SCREENS]


def without(keys: Iterable[str], held: Iterable[str] = ()) -> list[str]:
    """``keys`` without the features that need screens and are not in ``held`` (what the client's servers may already
    have, ``models.held_features``), and without those that require one of the left-out ones. Never empty for a
    valid set, and never missing a core feature: each feature of the table requires one that needs no screens, and
    none is core (tests/features/test_screens.py holds the table to that)."""
    keys, known = list(keys), catalog.by_key()
    out = set(needing(keys)) - set(held)
    while more := {key for key in keys if key not in out and key in known and out & set(known[key].requires)}:
        out |= more
    return [key for key in keys if key not in out]


def problem(client_id, turned_on: Iterable[str]) -> str:
    """Why the keys being turned on cannot be yet, in one sentence that names no server; empty when nothing is wrong:
    none of them needs a screen, or every server of the client in service reports every screen needed on."""
    needed = [flag for flag in SCREEN_NAMES if any(flag in NEEDS_SCREENS[key] for key in needing(turned_on))]
    if not needed:
        return ""
    reader = _readers.get("reports")
    servers = reader(client_id) if reader else [None]
    if not servers:
        return "It has no server in service."
    off = [flag for flag in needed if any(flags is not None and flags.get(flag) is False for flags in servers)]
    unknown = [
        flag
        for flag in needed
        if flag not in off and any(flags is None or flags.get(flag) is not True for flags in servers)
    ]
    parts = [(off, "Off"), (unknown, "Not reported lately")]
    return " ".join(f"{word}: {', '.join(SCREEN_NAMES[flag] for flag in flags)}." for flags, word in parts if flags)


def check(client, features: Iterable[str]) -> None:
    """Refuses (``Conflict``, ``CODE``) a set that would turn on, for ``client``, a feature whose screens are not on.
    What the newest file its servers may hold has is not being turned on."""
    wanted = needing(features)
    if not wanted:
        return
    have = set(held_features(client.pk))
    turned_on = [key for key in wanted if key not in have]
    if why := problem(client.pk, turned_on):
        labels = " and ".join(catalog.by_key()[key].label for key in turned_on)
        raise Conflict(
            f"{labels} needs screens that are not on for this client. {why} Turn them on on every "
            "server of the client in service, wait for its next report, then try again.",
            CODE,
        )
