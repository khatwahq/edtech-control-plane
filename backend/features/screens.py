"""Features that need the platform's screens (docs/design/observability.md §5.3): a feature whose screens are off on a
client's server is refused when it is being turned on for that client.

``models.NEEDS_SCREENS`` is the whole table: a catalog key and the screen flags of the agent's report (``release.ui``)
it needs. AI speaking has no screens while the student's or the staff's new ones are off.

**Turning on only.** A key the client's newest features file already has is never refused here, so a renewal, a
suspension, an un-suspension or a key rotation of such a client never waits for a report (a missing report must never
let a file expire). The callers: ``features.services`` (choosing and re-applying a package, a custom set),
``features.signing`` (asking for a file; the move from the Mac key, whose file turns on every released module),
``features.signer`` just before it signs, since the choice and the request may be old.

**A suspension is never refused or delayed by this rule.** A suspend or un-suspend of a client with no file yet makes
its first file from the chosen package: every feature that needs screens is left out of it (``without``), whatever the
reports say, so web and the signer always agree and nothing can change in between. Turning it on stays a normal request.

This app may not read ``monitoring`` (import-linter), so ``monitoring`` registers the reader at startup
(``register_reader``, as the wizard's checks do). With none registered, every screen counts as not reported.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from . import catalog
from .exceptions import Conflict
from .models import NEEDS_SCREENS, SCREEN_NAMES, newest_features

CODE = "screens_not_on"

# client id -> one entry per server of the client in service: its reported flags, or None when they are not known
Reader = Callable[[object], list[dict | None]]
_readers: dict[str, Reader] = {}


def register_reader(reader: Reader) -> None:
    _readers["reports"] = reader


def needing(keys: Iterable[str]) -> list[str]:
    """The keys of ``keys`` that need screens."""
    return [key for key in keys if key in NEEDS_SCREENS]


def without(keys: Iterable[str]) -> list[str]:
    """``keys`` without the features that need screens, and without those that require one of them. Never empty for a
    valid set, and never missing a core feature: each feature of the table requires one that needs no screens, and
    none is core (tests/features/test_screens.py holds the table to that)."""
    keys, known = list(keys), catalog.by_key()
    out = set(needing(keys))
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


def check(client, features: Iterable[str], *, already: Iterable[str] = ()) -> None:
    """Refuses (``Conflict``, ``CODE``) a set that would turn on, for ``client``, a feature whose screens are not on.
    What its newest file has (or ``already``: what its servers are known to run) is not being turned on."""
    wanted = needing(features)
    if not wanted:
        return
    have = {*newest_features(client.pk), *already}
    turned_on = [key for key in wanted if key not in have]
    if why := problem(client.pk, turned_on):
        raise Conflict(
            f"{', '.join(turned_on)} needs screens that are not on for this client. {why} Turn them on on every "
            "server of the client in service, wait for its next report, then try again.",
            CODE,
        )
