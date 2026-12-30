"""The Cloudflare API client (decision 50). One fixed host, HTTPS with verification, no redirect, capped bodies, one
attempt. The scoped token (``CLOUDFLARE_API_TOKEN``) is read from the worker's environment when the client is made,
used in the Authorization header of requests to this host only, and never stored, logged, returned or put in an error.

**There is no delete method**, on purpose: the panel never deletes a zone, a record or a rule.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import ssl
from urllib.parse import urlencode

from django.utils.crypto import salted_hmac

HOST = "api.cloudflare.com"
PORT = 443
BASE = "/client/v4"
TIMEOUT_SECONDS = 15
MAX_BODY = 1024 * 1024
TOKEN_ENV = "CLOUDFLARE_API_TOKEN"  # noqa: S105 (the variable's name, not a token)
# applied with fullmatch, so a newline can never reach http.client (whose error would quote the header)
_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,255}")
_ID = re.compile(r"[0-9a-f]{32}")
PHASE = "http_request_cache_settings"


class ApiError(Exception):
    """A failed call: a fixed ``code`` and Cloudflare's numeric error codes, never a message or a body."""

    def __init__(self, code: str, numbers: tuple[int, ...] = ()):
        super().__init__(code)
        self.code = code
        self.numbers = list(numbers)[:5]


def _id(value) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ApiError("bad_response")
    return value


def setup_mark(account: str) -> str:
    """A keyed fingerprint of this process's token and account: it tells that either was replaced, and nothing else of
    them. Only the worker can make it (the web side has no token)."""
    return salted_hmac(
        "cloudflare.setup", f"{os.environ.get(TOKEN_ENV, '')}\n{account}", algorithm="sha256"
    ).hexdigest()


class Cloudflare:
    def __init__(self):
        token = os.environ.get(TOKEN_ENV, "")
        if not _TOKEN.fullmatch(token):
            raise ApiError("not_configured")
        self._auth = f"Bearer {token}"

    def __repr__(self) -> str:
        return "Cloudflare()"

    def _call(self, method: str, path: str, body=None, *, absent_ok: bool = False):
        headers = {"Authorization": self._auth, "Accept": "application/json", "User-Agent": "control-plane-domains"}
        payload = None
        if body is not None:
            payload = json.dumps(body, separators=(",", ":")).encode()
            headers["Content-Type"] = "application/json"
        connection = http.client.HTTPSConnection(
            HOST, PORT, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context()
        )
        try:
            connection.request(method, BASE + path, body=payload, headers=headers)
            response = connection.getresponse()
            raw = response.read(MAX_BODY + 1)
            status = response.status
        except (OSError, http.client.HTTPException, ValueError):
            raise ApiError("network") from None
        finally:
            connection.close()
        if status == 404 and absent_ok:
            return None
        if status == 429:
            raise ApiError("rate_limited")
        try:
            data = json.loads(raw.decode()) if len(raw) <= MAX_BODY else None
        except (UnicodeDecodeError, ValueError, RecursionError):  # the last: nested too deeply to read
            data = None
        numbers = ()
        if isinstance(data, dict) and isinstance(data.get("errors"), list):
            numbers = tuple(e["code"] for e in data["errors"] if isinstance(e, dict) and type(e.get("code")) is int)
        if status in (401, 403):
            raise ApiError("unauthorized", numbers)
        if 400 <= status < 500:
            raise ApiError("rejected", numbers)
        if status != 200 or not isinstance(data, dict) or data.get("success") is not True:
            raise ApiError("bad_response", numbers)  # a redirect included: it is never followed
        return data.get("result")

    def _object(self, method, path, body=None) -> dict:
        result = self._call(method, path, body)
        if not isinstance(result, dict):
            raise ApiError("bad_response")
        return result

    def _list(self, path) -> list[dict]:
        result = self._call("GET", path)
        if not isinstance(result, list) or not all(isinstance(item, dict) for item in result):
            raise ApiError("bad_response")
        return result

    # --- the token itself: reads only ------------------------------------------------------------------------------

    def verify_token(self, account: str) -> str:
        """Cloudflare's word for the token ("active", "disabled", "expired"). A token belongs to a user or to the
        account, and each kind is verified at its own address: a refusal at the first is asked again at the second."""
        try:
            data = self._object("GET", "/user/tokens/verify")
        except ApiError as exc:
            refusal = exc.code
            if refusal not in ("unauthorized", "rejected") or not _ID.fullmatch(account):
                raise
            data = self._object("GET", f"/accounts/{account}/tokens/verify")
        return str(data.get("status", ""))[:20]

    def any_zone(self, account: str) -> str | None:
        """The id of one zone of the account, or None when it has none."""
        found = self._list("/zones?" + urlencode({"account.id": account, "per_page": 5}))
        return _id(found[0].get("id")) if found else None

    def read_dns(self, zone: str) -> None:
        """Only whether the zone's DNS records may be read: nothing of the answer is kept."""
        self._list(f"/zones/{_id(zone)}/dns_records?" + urlencode({"per_page": 5}))

    # --- zones ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _zone(data: dict) -> dict:
        servers = data.get("name_servers") or []
        if not isinstance(servers, list) or not all(isinstance(s, str) and len(s) <= 253 for s in servers):
            raise ApiError("bad_response")
        return {"id": _id(data.get("id")), "status": str(data.get("status", ""))[:20], "name_servers": servers[:4]}

    def find_zone(self, name: str, account: str) -> dict | None:
        found = self._list("/zones?" + urlencode({"name": name, "account.id": account}))
        exact = [z for z in found if z.get("name") == name]
        return self._zone(exact[0]) if exact else None

    def create_zone(self, name: str, account: str) -> dict:
        return self._zone(self._object("POST", "/zones", {"name": name, "account": {"id": account}, "type": "full"}))

    def get_zone(self, zone: str) -> dict:
        return self._zone(self._object("GET", f"/zones/{_id(zone)}"))

    # --- DNS -----------------------------------------------------------------------------------------------------

    def records(self, zone: str, name: str) -> list[dict]:
        found = self._list(f"/zones/{_id(zone)}/dns_records?" + urlencode({"name.exact": name, "per_page": 100}))
        return [
            {
                "id": _id(r.get("id")),
                "type": str(r.get("type", ""))[:10],
                "name": str(r.get("name", ""))[:253],
                "content": str(r.get("content", ""))[:253],
                "proxied": r.get("proxied") is True,
                "comment": str(r.get("comment") or "")[:100],
            }
            for r in found
        ]

    def create_record(self, zone: str, body: dict) -> str:
        return _id(self._object("POST", f"/zones/{_id(zone)}/dns_records", body).get("id"))

    def update_record(self, zone: str, record: str, body: dict) -> None:
        self._object("PATCH", f"/zones/{_id(zone)}/dns_records/{_id(record)}", body)

    # --- SSL mode and cache rules ---------------------------------------------------------------------------------

    def ssl_mode(self, zone: str) -> str:
        return str(self._object("GET", f"/zones/{_id(zone)}/settings/ssl").get("value", ""))

    def set_ssl_strict(self, zone: str) -> None:
        self._object("PATCH", f"/zones/{_id(zone)}/settings/ssl", {"value": "strict"})

    def cache_ruleset(self, zone: str) -> dict | None:
        """The zone's cache-rules entry point, or None when it has none yet."""
        result = self._call("GET", f"/zones/{_id(zone)}/rulesets/phases/{PHASE}/entrypoint", absent_ok=True)
        if result is None:
            return None
        rules = result.get("rules", []) if isinstance(result, dict) else None
        if not isinstance(rules, list) or not all(isinstance(r, dict) for r in rules):
            raise ApiError("bad_response")
        return {"id": _id(result.get("id")), "rules": rules}

    def create_cache_ruleset(self, zone: str, rule: dict) -> None:
        """Only for a zone with NO entry point: a PUT replaces every rule of an existing one."""
        self._object("PUT", f"/zones/{_id(zone)}/rulesets/phases/{PHASE}/entrypoint", {"rules": [rule]})

    def add_rule(self, zone: str, ruleset: str, rule: dict) -> None:
        self._object("POST", f"/zones/{_id(zone)}/rulesets/{_id(ruleset)}/rules", rule)

    def update_rule(self, zone: str, ruleset: str, rule_id: str, body: dict) -> None:
        self._object("PATCH", f"/zones/{_id(zone)}/rulesets/{_id(ruleset)}/rules/{_id(rule_id)}", body)
