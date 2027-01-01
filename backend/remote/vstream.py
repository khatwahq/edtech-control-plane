"""The network code of the hosted-video service's library API, and nothing else. Only the ssh-worker runs it
(``remote.video_jobs``): it alone has the account's credential.

- One fixed host, with certificate and host-name verification. Redirects are never followed. One attempt: no retry.
- ``VSTREAM_ADMIN_KEY`` is read from the environment at call time and goes into the ``Authorization`` header of requests
  to that host and nowhere else: never stored, logged, audited, returned or put in an error. Unless it is usable
  nothing is sent.
- **There is no way to delete here**: the credential could delete every client's library, so this module can only list,
  read, create and change one, and a test says so.
- Answers are capped and parsed strictly into the fields the panel uses. No answer is ever logged or put in an error.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import ssl
import uuid
from contextlib import suppress
from dataclasses import dataclass

from core.security import constant_time_equals
from video import services as video

HOST = "api.v-stream.net"
LIBRARIES = "/api/v1/libraries"
CONNECT = "/api/v1/integrations/wordpress/connect-sessions"
KEY_ENV = "VSTREAM_ADMIN_KEY"
TIMEOUT_SECONDS = 8
MAX_BODY = 1024 * 1024
MAX_PAGES = 40  # the list has 15 libraries on a page unless told otherwise
MAX_DOMAINS = 200
MAX_EVENTS = 50
MAX_NUMBER = 86_400  # of a number among the options, such as seconds
# printable ASCII without spaces: anything else is refused BEFORE http.client, whose header check quotes the value
_ADMIN_KEY = re.compile(r"[\x21-\x7e]{16,255}")
_WORD = re.compile(r"[a-z0-9_]{1,64}")
_DOMAIN = re.compile(r"[\x21-\x7e]{1,253}")
_URL = re.compile(r"[\x21-\x7e]{0,500}")
_EVENT = re.compile(r"[a-z_.]{1,64}")

NOT_CONFIGURED, NETWORK, UNAUTHORIZED, NOT_FOUND, REJECTED, TOO_SOON, BAD_RESPONSE = (
    "not_configured",
    "network",
    "unauthorized",
    "not_found",
    "rejected",
    "too_soon",
    "bad_response",
)


ANONYMOUS = object()


class ServiceError(Exception):
    """A failed call. Its text is the fixed code only. ``unsure``: the request was sent and nothing says it was
    refused, so a create or a change may have been made."""

    def __init__(self, code: str, *, unsure: bool = False):
        super().__init__(code)
        self.code = code
        self.unsure = unsure


@dataclass(frozen=True)
class Library:
    id: uuid.UUID
    name: str
    settings: dict  # only the settings the answer held


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _request(method: str, path: str, body: dict | None = None, *, expect: int = 200, read: bool = True, key=None):
    """``read`` False: the status is the whole answer, and the body is not looked at. ``key``: another credential than
    the account's; ``ANONYMOUS``: none, for the one call that is made without."""
    headers = {"Accept": "application/json", "User-Agent": "control-plane"}
    if key is not ANONYMOUS:
        used = os.environ.get(KEY_ENV, "") if key is None else key
        if not _ADMIN_KEY.fullmatch(used):
            raise ServiceError(NOT_CONFIGURED)
        headers["Authorization"] = f"Bearer {used}"
    payload = None
    if body is not None:
        payload = json.dumps(body).encode("ascii")
        headers["Content-Type"] = "application/json"
    connection = http.client.HTTPSConnection(HOST, 443, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
    connected = False
    try:
        connection.connect()
        connected = True
        connection.request(method, path, body=payload, headers=headers)
        response = connection.getresponse()
        data = response.read(MAX_BODY + 1)
        status = response.status
    except (OSError, http.client.HTTPException, ValueError):  # ValueError's text may quote a header: dropped
        raise ServiceError(NETWORK, unsure=connected) from None
    finally:
        connection.close()
    if status in (401, 403):
        raise ServiceError(UNAUTHORIZED)
    if status == 404:
        raise ServiceError(NOT_FOUND)
    if status == 429:
        raise ServiceError(TOO_SOON)
    if 400 <= status < 500 and status != 408:
        raise ServiceError(REJECTED)
    if status != expect or len(data) > MAX_BODY:
        raise ServiceError(BAD_RESPONSE, unsure=True)  # a redirect included: it is never followed
    if not read:
        return None
    try:
        return json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ServiceError(BAD_RESPONSE, unsure=True) from None


# --- strict parsing -------------------------------------------------------------------------------------------------


def _text(value, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("text")
    return value


def _yes_no(value) -> bool:
    if type(value) is not bool:
        raise ValueError("boolean")
    return value


def _word(value) -> str:
    if not isinstance(value, str) or not _WORD.fullmatch(value):
        raise ValueError("word")
    return value


def _domains(value) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_DOMAINS:
        raise ValueError("domains")
    if not all(isinstance(item, str) and _DOMAIN.fullmatch(item) for item in value):
        raise ValueError("domain")
    return value


def _url(value) -> str:
    if not isinstance(value, str) or not _URL.fullmatch(value):
        raise ValueError("url")
    return value


def _events(value) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_EVENTS or not all(map(_is_event, value)):
        raise ValueError("events")
    return value


def _is_event(value) -> bool:
    return isinstance(value, str) and _EVENT.fullmatch(value) is not None


def _player(value) -> dict:
    """The options the panel sets, and no other: a logo's address or a new option is not its business."""
    wanted = video.library_jobs.player("")["player_settings"]
    if not isinstance(value, dict) or not isinstance(value.get("features", {}), dict):
        raise ValueError("player")
    found = {}
    for name, like in wanted.items():
        if name in value and name != "features":
            found[name] = _like(value[name], like)
    features = value.get("features", {})
    found["features"] = {name: _yes_no(features[name]) for name in wanted["features"] if name in features}
    return found


def _watermark(value) -> dict:
    """As ``_player``: the options the panel sets, and no other."""
    if not isinstance(value, dict):
        raise ValueError("watermark")
    return {name: _like(value[name], like) for name, like in video.library_jobs.WATERMARK.items() if name in value}


def _like(value, like):
    if isinstance(like, bool):
        return _yes_no(value)
    if isinstance(like, int | float):
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= MAX_NUMBER:
            raise ValueError("number")
        return value
    if isinstance(like, list):
        if not isinstance(value, list) or len(value) > MAX_EVENTS:
            raise ValueError("list")
        return [_text(item, 64) for item in value]
    return _text(value, 64)


# The documentation names the two domain settings in no answer: one that is missing (or null) is left out, not guessed.
_SETTINGS = {
    "require_signed_urls": _yes_no,
    "allowed_domains_enabled": _yes_no,
    "allowed_domains": _domains,
    "drm_policy": _word,
    "basic_drm_enabled": _yes_no,
}
# In no documented answer either, and their shape in one is a guess: what cannot be read is left out too. A create whose
# library is there must not end as "not known" because of its player.
_LOOSE = {
    "player_settings_source": _word,
    "player_settings": _player,
    "watermark_enabled": _yes_no,
    "watermark_settings": _watermark,
    "webhook_url": _url,
    "webhook_enabled": _yes_no,
    "webhook_events": _events,
}


def _readable(row: dict) -> dict:
    found = {}
    for key, parse in _LOOSE.items():
        with suppress(ValueError):
            if row.get(key) is not None:
                found[key] = parse(row[key])
    return found


def _identity(row) -> tuple[uuid.UUID, str]:
    return uuid.UUID(_text(row["uuid"], 36)), _text(row["name"], 500)


def _library(data) -> Library:
    row = data["data"]
    library_id, name = _identity(row)
    found = {key: parse(row[key]) for key, parse in _SETTINGS.items() if row.get(key) is not None}
    return Library(library_id, name, {**found, **_readable(row)})


def _page(data) -> list[tuple[uuid.UUID, str]]:
    if not isinstance(data["data"], list):
        raise ValueError("list")
    return [_identity(row) for row in data["data"]]


def _parse(parse, data):
    try:
        return parse(data)
    except (KeyError, ValueError, TypeError, AttributeError):
        # from None: a parsing error's text can quote the value
        raise ServiceError(BAD_RESPONSE, unsure=True) from None


def _one(data, *, library_id: uuid.UUID | None = None, name: str | None = None) -> Library:
    """The library of an answer, which must be the one that was asked about."""
    library = _parse(_library, data)
    if (library_id is not None and library.id != library_id) or (name is not None and library.name != name):
        raise ServiceError(BAD_RESPONSE, unsure=True)
    return library


# --- the library routes ---------------------------------------------------------------------------------------------


def libraries_named(name: str) -> list[uuid.UUID]:
    """Every library with exactly this name."""
    return [library_id for library_id, given in _all_libraries() if given == name]


def _all_libraries() -> list[tuple[uuid.UUID, str]]:
    """The account's libraries. The whole list is read, page by page until an empty one, because how ``search``
    matches and what ``meta`` holds are undocumented. A list not read to its end is an error, not "none"."""
    found, seen = [], set()
    for page in range(1, MAX_PAGES + 1):
        rows = _parse(_page, _request("GET", f"{LIBRARIES}?page={page}"))
        if not rows:
            return found
        ids = {library_id for library_id, _ in rows}
        if ids <= seen:  # the same page again: the end cannot be told
            break
        found += [(library_id, given) for library_id, given in rows if library_id not in seen]
        seen |= ids
    raise ServiceError(BAD_RESPONSE)


def library(library_id: uuid.UUID) -> Library:
    return _one(_request("GET", f"{LIBRARIES}/{uuid.UUID(str(library_id))}"), library_id=library_id)


def create_library(name: str, settings: dict) -> Library:
    return _one(_request("POST", LIBRARIES, {"name": name, **settings}, expect=201), name=name)


def update_library(library_id: uuid.UUID, settings: dict) -> Library:
    """Changes the named settings. What the service does with one that is not named is undocumented."""
    path = f"{LIBRARIES}/{uuid.UUID(str(library_id))}"
    return _one(_request("PUT", path, settings), library_id=library_id)


def send_test_webhook(library_id: uuid.UUID) -> None:
    """The service sends a signed test message to the library's webhook. Whether it arrived is not in the answer."""
    _request("POST", f"{LIBRARIES}/{uuid.UUID(str(library_id))}/webhooks/test", {}, read=False)


# --- a credential of one library (Quick-Connect) --------------------------------------------------------------------
#
# The API makes no key of a library, except by the way its plugin takes: the account asks for a code that lives five
# minutes and is bound to one site, and the code is changed for credentials. Every answer here holds secrets: it goes
# to its caller as it came, and to nothing else.


def connect_code(library_id: uuid.UUID, site_url: str) -> dict:
    """Asks for a code for this library alone. The service must not add the site to the library's domains by itself:
    the panel sets those."""
    chosen = str(uuid.UUID(str(library_id)))
    body = {
        "site_url": site_url,
        "library_access_mode": "selected",
        "library_uuids": [chosen],
        "default_library_uuid": chosen,
        "auto_add_domain": False,
    }
    return _object(_request("POST", f"{CONNECT}", body, expect=201))


def redeem(code: str, site_url: str) -> dict:
    """The code for the credentials. The service takes it without a credential, once."""
    return _object(_request("POST", f"{CONNECT}/exchange", {"connect_code": code, "site_url": site_url}, key=ANONYMOUS))


def signing_credentials(library_id: uuid.UUID) -> dict:
    return _object(_request("GET", f"{LIBRARIES}/{uuid.UUID(str(library_id))}/signing-credentials"))


def reaches(library_id: uuid.UUID, key: str) -> bool:
    """Whether ``key`` can read this library: the test that a credential is of one library and no other."""
    try:
        _request("GET", f"{LIBRARIES}/{uuid.UUID(str(library_id))}", read=False, key=key)
    except ServiceError as exc:
        if exc.code in (UNAUTHORIZED, NOT_FOUND):
            return False
        raise
    return True


def narrow(library_id: uuid.UUID, key: str) -> bool | None:
    """Whether ``key`` opens this library and no other of the account. None: that cannot be told, because the account
    has no other library to try it on. One that is listed before and after was there when it refused, so the refusal is
    about the key; a library that was deleted meanwhile proves nothing."""
    others = [other for other, _ in _all_libraries() if other != library_id]
    if not others:
        return None
    if any(reaches(other, key) for other in others):
        return False
    return True if {other for other, _ in _all_libraries()} & set(others) else None


def is_the_accounts(text: str) -> bool:
    """Whether ``text`` is the account's own credential: one that an answer sends back is no new key."""
    own = os.environ.get(KEY_ENV, "")
    return bool(own) and constant_time_equals(own, text)


def _object(data) -> dict:
    if not isinstance(data, dict):
        raise ServiceError(BAD_RESPONSE, unsure=True)
    return data
