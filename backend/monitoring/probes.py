"""The outside probe (design/observability.md §2.1; decision 18): the third module of the project with network code
(after ``releases.github`` and ``notifications.telegram``; an import-linter contract and a guard test allow these
three only).

What it may reach, and how:

- Only the **IP address on a server's record**, port 443. No DNS lookup is made: a host name, or an address that is
  not public (loopback, private, link-local, …), is refused before any connection (``target`` codes).
- Only three fixed requests, built from the client's domain: ``GET https://api.<domain>/api/health/``,
  ``GET https://<domain>/`` and ``GET https://dashboard.<domain>/``. The name goes in the TLS SNI and the ``Host``
  header, and the certificate must verify for it (``ssl.create_default_context``: CA chain and host name).
- ``GET`` only, no credential of any kind (no token, cookie or authorization header), a redirect is a failure and is
  never followed, 10 s timeout, at most 4 KB of the answer read; the API answer must be ``{"status": "ok"}``.
- Every outcome is a fixed code; an exception's text (which may hold the address or the name) is never kept.

``tls_info`` reads the certificate of ``api.<domain>`` once a day (its expiry and the four names it must cover).
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

PORT = 443
TIMEOUT_SECONDS = 10
MAX_BODY = 4096
USER_AGENT = "control-plane-probe/1"
API, SITE, DASHBOARD = "api", "site", "dashboard"
# kind -> (host prefix, path). Fixed: nothing a user types or a server says ever becomes part of a request.
REQUESTS = {API: ("api.", "/api/health/"), SITE: ("", "/"), DASHBOARD: ("dashboard.", "/")}
KINDS = (API, SITE, DASHBOARD)
TLS_PREFIXES = ("", "www.", "dashboard.", "api.")  # one certificate covers the four (platform:SERVER_CONTRACT.md §3)
DOMAIN = re.compile(r"^[a-z0-9-]{1,63}(\.[a-z0-9-]{1,63})+$")

# Fixed outcome codes.
NO_IP, NO_DOMAIN, NOT_PUBLIC = "no_ip", "no_domain", "not_public"  # refused before any connection
CONNECT, TIMEOUT, TLS_NAME, TLS_VERIFY, TLS = "connect", "timeout", "tls_name", "tls_verify", "tls"
REDIRECT, STATUS, BODY, TOO_LARGE, PROTOCOL = "redirect", "status", "body", "too_large", "protocol"
TARGET_ERRORS = frozenset({NO_IP, NO_DOMAIN, NOT_PUBLIC})
_HOSTNAME_MISMATCH = 62  # X509_V_ERR_HOSTNAME_MISMATCH

# The two calls that touch the network, named so the tests can stand in for them (no real network in tests).
_create_connection = socket.create_connection


def _context() -> ssl.SSLContext:
    context = ssl.create_default_context()  # CERT_REQUIRED, check_hostname, the system CAs
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


_tls_context = _context


class TargetError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Result:
    ok: bool
    status: int | None = None
    ms: int = 0
    error: str = ""


@dataclass(frozen=True)
class TlsResult:
    ok: bool
    not_after: datetime | None = None
    missing: tuple[str, ...] = field(default_factory=tuple)  # the names the certificate does not cover
    error: str = ""


def target(address: str, domain: str) -> tuple[str, str]:
    """The checked (ip, domain) pair, or TargetError: a public IP literal, and the domain as the client validates it."""
    try:
        ip = ipaddress.ip_address((address or "").strip())
    except ValueError:
        raise TargetError(NO_IP) from None
    if not DOMAIN.fullmatch(domain or "") or len(domain) > 253:
        raise TargetError(NO_DOMAIN)
    if not ip.is_global:  # loopback, private, link-local, documentation, …: never a client server
        raise TargetError(NOT_PUBLIC)
    return str(ip), domain


def _classify(exc: BaseException) -> str:
    if isinstance(exc, ssl.SSLCertVerificationError):
        return TLS_NAME if getattr(exc, "verify_code", None) == _HOSTNAME_MISMATCH else TLS_VERIFY
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return TIMEOUT
    if isinstance(exc, ssl.SSLError):
        return TLS
    if isinstance(exc, (http.client.HTTPException, ValueError, UnicodeError)):
        return PROTOCOL
    return CONNECT  # OSError: refused, unreachable, reset


class _Watchdog:
    """A hard limit on the request after the handshake. The socket timeout bounds each read only, so a peer that sends a
    byte every few seconds could hold the headers or the body far longer; at the deadline this shuts the TLS socket's
    connection down, which ends any read in progress, and the result is ``timeout`` whatever the read then raised.
    It is armed on the socket ``wrap_socket`` returns (``wrap_socket`` detaches the raw socket, so a watchdog on that
    one would shut down nothing). The handshake itself needs none: with a socket timeout set, CPython's ``_ssl`` gives
    the whole handshake that timeout as one deadline."""

    def __init__(self, sock, seconds: float):
        self.fired = False
        self._sock = sock
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def _fire(self) -> None:
        self.fired = True
        with contextlib.suppress(OSError):  # already closed
            if isinstance(self._sock, socket.socket):
                # the plain socket's shutdown: SSLSocket.shutdown would also drop the TLS object a reader is using
                socket.socket.shutdown(self._sock, socket.SHUT_RDWR)
            else:
                self._sock.shutdown(socket.SHUT_RDWR)

    def cancel(self) -> None:
        self._timer.cancel()


def _left(started: float) -> float:
    return TIMEOUT_SECONDS - (time.monotonic() - started)


def _open(ip: str, host: str, started: float) -> tuple[ssl.SSLSocket, _Watchdog]:
    raw = _create_connection((ip, PORT), timeout=max(0.001, _left(started)))
    try:
        raw.settimeout(max(0.001, _left(started)))  # the handshake's one deadline (see _Watchdog)
        tls = _tls_context().wrap_socket(raw, server_hostname=host)
    except BaseException:
        raw.close()
        raise
    left = _left(started)
    if left <= 0:
        tls.close()
        raise TimeoutError("the total deadline passed during the TLS handshake")
    tls.settimeout(left)
    return tls, _Watchdog(tls, left)


def _request(host: str, path: str) -> bytes:
    lines = [
        f"GET {path} HTTP/1.1",
        f"Host: {host}",
        f"User-Agent: {USER_AGENT}",
        "Accept: application/json, text/html;q=0.9",
        "Connection: close",
    ]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")


def probe(address: str, domain: str, kind: str) -> Result:
    """One request of ``kind`` to the server at ``address`` for ``domain``. Never raises."""
    prefix, path = REQUESTS[kind]
    try:
        ip, domain = target(address, domain)
    except TargetError as exc:
        return Result(False, error=exc.code)
    host = prefix + domain
    started = time.monotonic()
    sock = watchdog = None
    try:
        sock, watchdog = _open(ip, host, started)
        sock.sendall(_request(host, path))
        response = http.client.HTTPResponse(sock, method="GET")
        response.begin()
        status = response.status
        body = response.read(MAX_BODY + 1)
    except Exception as exc:
        late = watchdog is not None and watchdog.fired
        return Result(False, ms=_ms(started), error=TIMEOUT if late else _classify(exc))
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if sock is not None:
            sock.close()
    ms = _ms(started)
    if ms > TIMEOUT_SECONDS * 1000 or watchdog.fired:
        return Result(False, status, ms, TIMEOUT)
    if 300 <= status < 400:
        return Result(False, status, ms, REDIRECT)  # never followed
    if status != 200:
        return Result(False, status, ms, STATUS)
    # Only the API's health answer is read and must be small; a site or dashboard page is up on a 200 whatever its size
    # (only the first MAX_BODY + 1 bytes are read; rehearsal BUG-6: Captain's 4,920-byte home page marked it down).
    if kind == API and len(body) > MAX_BODY:
        return Result(False, status, ms, TOO_LARGE)
    if kind == API and not _health_ok(body):
        return Result(False, status, ms, BODY)
    return Result(True, status, ms)


def _health_ok(body: bytes) -> bool:
    try:
        answer = json.loads(body.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, UnicodeError):
        return False
    return isinstance(answer, dict) and answer.get("status") == "ok"


def _no_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def tls_info(address: str, domain: str) -> TlsResult:
    """The certificate the server presents for ``api.<domain>``: its expiry and which of the four names it misses.
    Never raises."""
    try:
        ip, domain = target(address, domain)
    except TargetError as exc:
        return TlsResult(False, error=exc.code)
    sock = watchdog = None
    try:
        sock, watchdog = _open(ip, "api." + domain, time.monotonic())
        cert = sock.getpeercert() or {}
    except Exception as exc:
        return TlsResult(False, error=TIMEOUT if watchdog is not None and watchdog.fired else _classify(exc))
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if sock is not None:
            sock.close()
    try:
        not_after = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), tz=UTC)
    except (KeyError, ValueError, TypeError):
        return TlsResult(False, error=PROTOCOL)
    names = {value.lower() for kind, value in cert.get("subjectAltName", ()) if kind == "DNS"}
    missing = tuple(prefix + domain for prefix in TLS_PREFIXES if not _covered(prefix + domain, names))
    return TlsResult(True, not_after, missing)


def _covered(name: str, names: set[str]) -> bool:
    if name in names:
        return True
    _, _, rest = name.partition(".")
    return bool(rest) and rest.count(".") >= 1 and f"*.{rest}" in names
