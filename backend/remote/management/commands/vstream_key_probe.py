"""``vstream_key_probe``: proves, once, how the hosted-video service gives a credential of ONE library (Quick-Connect).
An Owner runs it in the ssh-worker, the one container with the account's credential:

    docker compose -f deploy/compose.prod.yml exec ssh-worker python manage.py vstream_key_probe \\
        --library <uuid of the TEST library> --other <uuid of any other library> --site https://<a site of the test> \\
        --make-one-key

It prints the names of the fields that came back, their kinds and lengths, and the words that say what the credential
may do. **No value of a secret is printed, stored or logged**, but for the last 4 characters of the key it made: the
service has no call that deletes a key, so a person has to find and delete this one in the service's dashboard. A
library that is linked to a client is refused."""

from __future__ import annotations

import re
import uuid

from django.core.management.base import BaseCommand, CommandError

from video import services as video

from ... import vstream

# A field's name is shown only when every part of it is one of these words: a service could use a secret as a name. Any
# other is told by its length, and its word is added here when it matters.
_WORDS = frozenset(
    [
        "abilities",
        "access",
        "account",
        "active",
        "add",
        "allowed",
        "api",
        "at",
        "auto",
        "base",
        "bearer",
        "client",
        "code",
        "connect",
        "connected",
        "count",
        "created",
        "credential",
        "credentials",
        "current",
        "data",
        "default",
        "display",
        "domain",
        "domains",
        "drm",
        "embed",
        "enabled",
        "endpoint",
        "error",
        "errors",
        "events",
        "expires",
        "expiry",
        "exchange",
        "hash",
        "hook",
        "host",
        "id",
        "ids",
        "in",
        "integration",
        "is",
        "key",
        "keys",
        "kind",
        "label",
        "last",
        "level",
        "libraries",
        "library",
        "limit",
        "list",
        "live",
        "masked",
        "message",
        "meta",
        "mode",
        "name",
        "origin",
        "owner",
        "permission",
        "permissions",
        "plain",
        "plan",
        "playback",
        "player",
        "policy",
        "prefix",
        "preset",
        "primary",
        "project",
        "public",
        "read",
        "redeemed",
        "ref",
        "refresh",
        "require",
        "required",
        "role",
        "root",
        "scope",
        "scopes",
        "secret",
        "secrets",
        "selected",
        "session",
        "settings",
        "signed",
        "signing",
        "site",
        "sites",
        "status",
        "success",
        "sync",
        "target",
        "team",
        "text",
        "title",
        "token",
        "tokens",
        "ttl",
        "type",
        "updated",
        "url",
        "urls",
        "usage",
        "used",
        "user",
        "uuid",
        "uuids",
        "value",
        "vendor",
        "version",
        "video",
        "videos",
        "webhook",
        "webhooks",
        "wordpress",
        "workspace",
        "write",
    ]
)
_PART = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])")
_DEEPEST = 12
_SITE = re.compile(r"https://[a-z0-9.-]{1,253}")
# the fields whose words may be shown, and what such a word looks like: long or mixed text could be a secret
_SAID = re.compile(r"(scopes?|abilities|permissions|library_access_mode|expires_at|expires_in|key_type)$")
_WORD = re.compile(r"[a-z_*]{1,20}([:.][a-z_*]{1,20})?|\d{4}-\d\d-\d\d[T ][\d:.]{5,16}(Z|[+-]\d\d:\d\d)?")
_KEY = re.compile(r"vsk_[\x21-\x7e]{12,250}")
_SHOWN_ITEMS = 20


def _kind(name: str, value) -> str:
    if value is None or isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int | float):
        return "number"
    if _SAID.search(name) and _WORD.fullmatch(value):
        return f'"{value}"'
    return f"text of {len(value)} characters"


def _name(name: str) -> str:
    parts = _PART.findall(name)
    plain = "".join(parts) == name.replace("_", "") and all(part.lower() in _WORDS for part in parts)
    return name if parts and plain and len(name) <= 64 else f"<a name of {len(name)} characters>"


def shape(answer, at: str = "", deep: int = 0) -> list[str]:
    """One line for each field of an answer: its place, and its kind or length."""
    if deep > _DEEPEST:
        return [f"{at}: deeper than is shown"]
    if isinstance(answer, dict):
        lines = []
        for name, value in answer.items():
            told = _name(name)
            lines += shape(value, f"{at}.{told}" if at else told, deep + 1)
        return lines or [f"{at}: empty"]
    if isinstance(answer, list):
        lines = [line for value in answer[:_SHOWN_ITEMS] for line in shape(value, f"{at}[]", deep + 1)]
        return [f"{at}: a list of {len(answer)}", *dict.fromkeys(lines)]
    return [f"{at}: {_kind(at.removesuffix('[]'), answer)}"]


def texts(answer, deep: int = 0) -> list[str]:
    if deep > _DEEPEST:
        return []
    if isinstance(answer, dict):
        return [text for value in answer.values() for text in texts(value, deep + 1)]
    if isinstance(answer, list):
        return [text for value in answer for text in texts(value, deep + 1)]
    return [answer] if isinstance(answer, str) else []


def _library(text: str) -> uuid.UUID:
    try:
        return uuid.UUID(text)
    except ValueError:
        raise CommandError("a library is named by its uuid") from None


class Command(BaseCommand):
    help = "Show what the video service gives for one library: names, lengths and scopes, never a secret."

    def add_arguments(self, parser):
        parser.add_argument("--library", required=True, help="the uuid of the TEST library")
        parser.add_argument("--other", help="the uuid of another library, which the new key must not reach")
        parser.add_argument("--site", required=True, help="https://<host>, a site of the test library")
        parser.add_argument("--make-one-key", action="store_true", help="yes, make one key that I will delete by hand")

    def handle(self, *args, library, other, site, make_one_key, **options):
        chosen, stranger = _library(library), _library(other) if other else None
        if not _SITE.fullmatch(site):
            raise CommandError("the site is https://<host> and nothing more")
        if video.library_is_a_clients(chosen):
            raise CommandError("this library is a client's: use the test library")
        if chosen == stranger:
            raise CommandError("the other library must be another one")
        self.made, self.asked = None, False
        try:
            self._run(chosen, stranger, site, make_one_key)
        except vstream.ServiceError as exc:
            self.stdout.write(f"stopped: {exc.code}")
            raise CommandError(f"the service did not go along ({exc.code})") from None
        finally:
            if self.made is not None:
                self.stdout.write(
                    f"DELETE BY HAND: this made one key in the test library; its last 4 characters are "
                    f"{self.made[-4:]}. The service has no call that deletes it."
                )
            elif self.asked:
                self.stdout.write("LOOK IN THE DASHBOARD: a key may have been made, and the answer did not show it.")

    def _show(self, title: str, answer: dict) -> None:
        self.stdout.write(title)
        for line in shape(answer):
            self.stdout.write(f"  {line}")

    def _run(self, chosen, stranger, site, make_one_key) -> None:
        before = vstream.library(chosen).settings
        self._show("signing-credentials", vstream.signing_credentials(chosen))
        if not make_one_key:
            self.stdout.write("no key was made: add --make-one-key for the rest")
            return
        asked = vstream.connect_code(chosen, site)
        self._show("connect-sessions", asked)
        codes = [text for text in texts(asked) if re.fullmatch(r"vswp_[\x21-\x7e]{8,250}", text)]
        if len(codes) != 1:
            raise CommandError(f"found {len(codes)} codes in the answer, expected one: nothing more was sent")
        self.asked = True
        given = vstream.redeem(codes[0], site)
        found = dict.fromkeys(text for text in texts(given) if _KEY.fullmatch(text))
        keys = [text for text in found if not vstream.is_the_accounts(text)]
        if len(keys) < len(found):
            self.stdout.write("THE ACCOUNT'S OWN KEY IS IN THE ANSWER: this way is not safe to use")
        self.made = keys[0] if keys else None
        self._show("exchange", given)
        self.stdout.write(f"keys in the answer: {len(keys)}")
        for key in keys:
            self.stdout.write(f"  this library: {'reached' if vstream.reaches(chosen, key) else 'NOT reached'}")
            if stranger is not None:
                word = (
                    "REACHED: it is no key of one library" if vstream.reaches(stranger, key) else "not reached, right"
                )
                self.stdout.write(f"  the other library: {word}")
        same = vstream.library(chosen).settings == before
        self.stdout.write(f"the library's settings: {'unchanged' if same else 'CHANGED by the exchange'}")
