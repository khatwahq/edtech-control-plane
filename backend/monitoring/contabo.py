"""The Contabo API client (decision 49): READ ONLY, and one of the project's few network modules.

What it can send, and nothing else (a guard test reads this file, a runtime test reads the requests):

- ``POST https://auth.contabo.com/auth/realms/contabo/protocol/openid-connect/token``: the password grant that
  exchanges the four credentials for a short-lived access token.
- ``GET https://api.contabo.com`` on the three paths of ``READ_PATHS``: the tags, one tag's assignments, and the list
  of instances by id.

There is no code to create, order, upgrade, cancel, reinstall, start, stop or restart a server, or to read or write a
stored secret. Only instances carrying the tag ``CONTABO_TAG`` are asked for.

The four credentials and the tag are read from the environment at call time (the ``worker`` only). None of them, nor
the token or a response body, is ever stored, logged, returned or put in an error: a failure is a ``ProviderError``
whose only content is a fixed reason. The token is cached in this process's memory only, for minutes. TLS is verified,
redirects are never followed, every call has a timeout and a size cap, and nothing is retried.

Endpoint shapes: the OpenAPI document published at https://api.contabo.com/ (read 2026-12-22). Not stated there, so
assumed: the token answer's ``expires_in`` (standard OpenID Connect) and any numeric rate limit.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import ssl
import threading
import time
import uuid
from dataclasses import dataclass
from urllib.parse import urlencode

AUTH_HOST = "auth.contabo.com"
API_HOST = "api.contabo.com"
PORT = 443
TOKEN_PATH = "/auth/realms/contabo/protocol/openid-connect/token"  # noqa: S105 (a URL path)
READ_PATHS = (
    re.compile(r"/v1/tags"),
    re.compile(r"/v1/tags/[0-9]{1,19}/assignments"),
    re.compile(r"/v1/compute/instances"),
)
TIMEOUT_SECONDS = 10
MAX_BODY = 1024 * 1024
PER_PAGE = 100
MAX_PAGES = 5  # per list: at most 500 tags or tagged instances; more is refused, never cut
IDS_PER_CALL = 50
TOKEN_MAX_SECONDS = 240  # never cached longer, whatever the answer says
TOKEN_DEFAULT_SECONDS = 60  # when the answer does not say
TOKEN_SKEW_SECONDS = 30

CREDENTIAL_ENVS = ("CONTABO_CLIENT_ID", "CONTABO_CLIENT_SECRET", "CONTABO_API_USER", "CONTABO_API_PASSWORD")
TAG_ENV = "CONTABO_TAG"

NOT_CONFIGURED, NETWORK, UNAUTHORIZED, RATE_LIMITED, BAD_RESPONSE, TAG_NOT_FOUND = (
    "not_configured",
    "network",
    "unauthorized",
    "rate_limited",
    "bad_response",
    "tag_not_found",
)

_ACCESS_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{1,8192}")
_STATUS = re.compile(r"[a-z_]{1,30}")
_lock = threading.Lock()
_token: tuple[str, float] | None = None  # (access token, monotonic expiry): this process's memory only


class ProviderError(Exception):
    """A failed read. Its text is the fixed reason only."""

    def __init__(self, reason: str, retry_after: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after  # seconds, from a 429 that says so


@dataclass(frozen=True)
class Instance:
    instance_id: int
    name: str
    display_name: str
    status: str
    region: str
    region_name: str
    data_center: str
    product_id: str
    product_name: str
    os_type: str
    vcpu: int | None
    ram_mb: int | None
    disk_mb: int | None
    ipv4: str
    ipv6: str
    additional_ips: tuple[str, ...]
    created_date: str
    cancel_date: str


def configured() -> bool:
    return all(os.environ.get(name, "").strip() for name in (*CREDENTIAL_ENVS, TAG_ENV))


def forget_token() -> None:
    global _token
    with _lock:
        _token = None


def _send(connection, send) -> tuple[int, bytes, str | None]:
    try:
        send(connection)
        response = connection.getresponse()
        body = response.read(MAX_BODY + 1)
        return response.status, body, response.getheader("Retry-After")
    except (OSError, http.client.HTTPException, ValueError):  # ValueError's text may quote a header: dropped
        raise ProviderError(NETWORK) from None
    finally:
        connection.close()


def _json(status: int, body: bytes, retry_after: str | None) -> dict:
    if status == 429:
        seconds = int(retry_after) if retry_after and re.fullmatch(r"[0-9]{1,6}", retry_after) else None
        raise ProviderError(RATE_LIMITED, seconds)
    if status in (401, 403):
        raise ProviderError(UNAUTHORIZED)
    if status != 200 or len(body) > MAX_BODY:
        raise ProviderError(BAD_RESPONSE)  # a redirect included: it is never followed
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ProviderError(BAD_RESPONSE) from None
    if not isinstance(data, dict):
        raise ProviderError(BAD_RESPONSE)
    return data


def _request_token() -> tuple[str, float]:
    if not configured():
        raise ProviderError(NOT_CONFIGURED)
    client_id, client_secret, user, password = (os.environ[name].strip() for name in CREDENTIAL_ENVS)
    form = urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "username": user,
            "password": password,
            "grant_type": "password",
        }
    )
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    connection = http.client.HTTPSConnection(
        AUTH_HOST, PORT, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context()
    )
    status, body, retry_after = _send(connection, lambda c: c.request("POST", TOKEN_PATH, body=form, headers=headers))
    if status == 400:  # the grant was refused (a wrong password answers 400 or 401)
        raise ProviderError(UNAUTHORIZED)
    data = _json(status, body, retry_after)
    token, expires = data.get("access_token"), data.get("expires_in")
    if not isinstance(token, str) or not _ACCESS_TOKEN.fullmatch(token):
        raise ProviderError(BAD_RESPONSE)
    seconds = expires - TOKEN_SKEW_SECONDS if type(expires) is int else TOKEN_DEFAULT_SECONDS
    return token, time.monotonic() + max(0, min(seconds, TOKEN_MAX_SECONDS))


def _access_token() -> str:
    global _token
    with _lock:
        if _token is None or time.monotonic() >= _token[1]:
            _token = _request_token()
        return _token[0]


def _get(path: str, params: dict) -> dict:
    """One GET of ``path`` on the API host; refused before any connection unless the path is one of ``READ_PATHS``."""
    if not any(pattern.fullmatch(path) for pattern in READ_PATHS):
        raise ProviderError(BAD_RESPONSE)
    headers = {
        "Authorization": f"Bearer {_access_token()}",
        "Accept": "application/json",
        "x-request-id": str(uuid.uuid4()),  # required by the API
    }
    target = f"{path}?{urlencode(params)}"
    connection = http.client.HTTPSConnection(
        API_HOST, PORT, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context()
    )
    status, body, retry_after = _send(connection, lambda c: c.request("GET", target, headers=headers))
    if status == 401:
        forget_token()
    return _json(status, body, retry_after)


def _list(path: str, params: dict) -> list[dict]:
    items: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        data = _get(path, {**params, "size": PER_PAGE, "page": page})
        chunk, pagination = data.get("data"), data.get("_pagination")
        total = pagination.get("totalPages") if isinstance(pagination, dict) else None
        if not isinstance(chunk, list) or not all(isinstance(item, dict) for item in chunk):
            raise ProviderError(BAD_RESPONSE)
        if type(total) not in (int, float):
            raise ProviderError(BAD_RESPONSE)
        items += chunk
        if page >= total:
            return items
    raise ProviderError(BAD_RESPONSE)  # never a partial list: a server left out would read as gone


def _text(value, limit: int = 100) -> str:
    return "".join(c for c in value if c.isprintable())[:limit] if isinstance(value, str) else ""


def _count(value, limit: int) -> int | None:
    if type(value) not in (int, float) or not 0 <= value <= limit:
        return None
    return int(value)


def _ip(config, version: str) -> str:
    entry = config.get(version) if isinstance(config, dict) else None
    value = entry.get("ip") if isinstance(entry, dict) else None
    try:
        return str(ipaddress.ip_address(value)) if isinstance(value, str) else ""
    except ValueError:
        return ""


def _instance(item: dict) -> Instance:
    instance_id = item.get("instanceId")
    if type(instance_id) is not int or not 0 < instance_id < 2**63:
        raise ProviderError(BAD_RESPONSE)
    status = item.get("status")
    extra = item.get("additionalIps")
    additional = [_ip(entry, "v4") for entry in extra[:32]] if isinstance(extra, list) else []
    return Instance(
        instance_id=instance_id,
        name=_text(item.get("name")),
        display_name=_text(item.get("displayName"), 255),
        status=status if isinstance(status, str) and _STATUS.fullmatch(status) else "unknown",
        region=_text(item.get("region")),
        region_name=_text(item.get("regionName")),
        data_center=_text(item.get("dataCenter")),
        product_id=_text(item.get("productId")),
        product_name=_text(item.get("productName")),
        os_type=_text(item.get("osType")),
        vcpu=_count(item.get("cpuCores"), 10_000),
        ram_mb=_count(item.get("ramMb"), 2**31 - 1),
        disk_mb=_count(item.get("diskMb"), 2**31 - 1),
        ipv4=_ip(item.get("ipConfig"), "v4"),
        ipv6=_ip(item.get("ipConfig"), "v6"),
        additional_ips=tuple(ip for ip in additional if ip),
        created_date=_text(item.get("createdDate"), 40),
        cancel_date=_text(item.get("cancelDate"), 40),
    )


def _tag_id(name: str) -> int:
    # the API's name filter matches a substring: only the exact name counts
    found = [tag.get("tagId") for tag in _list("/v1/tags", {"name": name}) if tag.get("name") == name]
    if not found:
        raise ProviderError(TAG_NOT_FOUND)
    if len(found) != 1 or type(found[0]) is not int or found[0] < 0:
        raise ProviderError(BAD_RESPONSE)
    return found[0]


def tagged_instances() -> list[Instance]:
    """Every instance that carries ``CONTABO_TAG``; never another one, and never part of them."""
    name = os.environ.get(TAG_ENV, "").strip()
    if not configured():
        raise ProviderError(NOT_CONFIGURED)
    ids: set[int] = set()
    for row in _list(f"/v1/tags/{_tag_id(name)}/assignments", {"resourceType": "instance"}):
        resource = row.get("resourceId")
        if row.get("resourceType") != "instance":
            continue
        if not isinstance(resource, str) or not re.fullmatch(r"[0-9]{1,18}", resource):
            raise ProviderError(BAD_RESPONSE)
        ids.add(int(resource))
    wanted = sorted(ids)
    found: dict[int, Instance] = {}
    for start in range(0, len(wanted), IDS_PER_CALL):
        chunk = wanted[start : start + IDS_PER_CALL]
        for item in _list("/v1/compute/instances", {"instanceIds": ",".join(map(str, chunk))}):
            instance = _instance(item)
            if instance.instance_id in ids:  # an answer that ignored the filter adds nothing
                found[instance.instance_id] = instance
    return [found[key] for key in sorted(found)]
