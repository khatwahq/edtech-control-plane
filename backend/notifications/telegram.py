"""The Telegram channel: the second module of the project with network code (the first is ``releases.github``; an
import-linter contract and a guard test allow these two only). It sends one plain-text message to one chat.

- One fixed host, ``api.telegram.org``, over HTTPS on port 443 with certificate and host-name verification. Redirects
  are never followed. Short timeout, a small response cap, strict JSON.
- One attempt per call; the retries and the backoff belong to ``services.deliver``. A failure is a ``SendError``
  whose only content is a fixed code.
- The bot token (``TELEGRAM_BOT_TOKEN``) and the chat (``TELEGRAM_CHAT_ID``) are read from the environment at call
  time, with no default: missing or malformed is ``not_configured`` (production refuses to start without them,
  config/settings/prod.py). The token is part of the request path, as Telegram's API requires: it is never stored,
  logged, audited, returned or put in an error, and nothing here logs a path.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import ssl

HOST = "api.telegram.org"
PORT = 443
TIMEOUT_SECONDS = 10
MAX_RESPONSE = 64 * 1024
MAX_TEXT = 4096  # Telegram's limit for one message
TOKEN_ENV = "TELEGRAM_BOT_TOKEN"  # noqa: S105 (the variable's name, not a token)
CHAT_ENV = "TELEGRAM_CHAT_ID"
# A bot token is "<bot id>:<secret>". Anything else, a newline above all, is refused before it reaches http.client,
# whose own checks would quote the path (and so the token) in their error.
TOKEN_PATTERN = re.compile(r"^[0-9]{5,16}:[A-Za-z0-9_-]{30,64}$")
# A numeric chat id (groups and channels are negative) or a public channel's @name.
CHAT_PATTERN = re.compile(r"^(-?[0-9]{1,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$")

NETWORK, RATE_LIMITED, UNAUTHORIZED, BAD_REQUEST, BAD_RESPONSE, NOT_CONFIGURED = (
    "network",
    "rate_limited",
    "unauthorized",
    "bad_request",
    "bad_response",
    "not_configured",
)


class SendError(Exception):
    """A failed send. Its text is the fixed code only."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _settings() -> tuple[str, str]:
    token = os.environ.get(TOKEN_ENV, "")
    chat = os.environ.get(CHAT_ENV, "")
    if not TOKEN_PATTERN.fullmatch(token) or not CHAT_PATTERN.fullmatch(chat):
        raise SendError(NOT_CONFIGURED)  # never echoed: the code says only that a setting is missing or unusable
    return token, chat


def configured() -> bool:
    try:
        _settings()
    except SendError:
        return False
    return True


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def send(text: str) -> None:
    """Sends ``text`` (plain text, no markup, no link previews) to the configured chat, or raises SendError."""
    token, chat = _settings()
    body = json.dumps(
        {"chat_id": chat, "text": text[:MAX_TEXT], "disable_web_page_preview": True}, ensure_ascii=False
    ).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "control-plane-alerts"}
    connection = http.client.HTTPSConnection(HOST, PORT, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
    try:
        connection.request("POST", f"/bot{token}/sendMessage", body=body, headers=headers)
        response = connection.getresponse()
        status = response.status
        payload = response.read(MAX_RESPONSE + 1)
    except (OSError, http.client.HTTPException, ValueError):  # their text may quote the path: dropped
        raise SendError(NETWORK) from None
    finally:
        connection.close()
    if status == 429:
        raise SendError(RATE_LIMITED)
    if status in (401, 403, 404):  # a wrong token answers 401 or 404; a bot removed from the chat answers 403
        raise SendError(UNAUTHORIZED)
    if status == 400:
        raise SendError(BAD_REQUEST)  # for example an unknown chat
    if status != 200 or len(payload) > MAX_RESPONSE:
        raise SendError(BAD_RESPONSE)  # a redirect included: it is never followed
    try:
        data = json.loads(payload.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError):
        raise SendError(BAD_RESPONSE) from None
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise SendError(BAD_RESPONSE)
