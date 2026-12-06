"""Fakes for the monitoring tests. The probe's two network calls (``probes._create_connection`` and
``probes._tls_context``) are replaced: no test opens a socket. Addresses are public-looking literals that are never
contacted; names are under ``example.test``."""

from __future__ import annotations

import io
import json
import ssl
import threading
from datetime import UTC, datetime, timedelta

import pytest

from monitoring import probes
from tests.accounts.conftest import clock  # noqa: F401  (a fixture, re-exported)
from tests.fleet.conftest import make_client, make_server  # noqa: F401
from tests.rbac.conftest import owner, sign_in  # noqa: F401

IP = "11.0.0.1"  # public (is_global), never contacted: the network is faked
DOMAIN = "client-a.example.test"
OK_HEALTH = json.dumps({"status": "ok"}).encode()


def cert(domain: str, days: float = 60, names: list[str] | None = None, now: datetime | None = None) -> dict:
    not_after = (now or datetime.now(UTC)) + timedelta(days=days)
    names = names if names is not None else [domain, f"www.{domain}", f"dashboard.{domain}", f"api.{domain}"]
    return {
        "notAfter": not_after.strftime("%b %d %H:%M:%S %Y GMT"),
        "subjectAltName": tuple(("DNS", name) for name in names),
    }


def http(status: int, body: bytes = b"", headers: dict | None = None) -> bytes:
    lines = [f"HTTP/1.1 {status} X", f"Content-Length: {len(body)}", "Connection: close"]
    lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


class _Timeout(io.RawIOBase):
    def readable(self):
        return True

    def readinto(self, buffer):
        raise TimeoutError("timed out reading from 11.0.0.1")


class FakeNet:
    """Answers by host name. ``answers[host]`` is response bytes, or an exception raised at the TLS handshake, or
    ``"read_timeout"``. ``connect_error`` makes the TCP connection fail. ``certs[host]`` is what getpeercert returns.
    Records every connection: (ip, port, server_hostname) and the bytes sent."""

    def __init__(self):
        self.answers: dict[str, object] = {}
        self.certs: dict[str, dict] = {}
        self.connect_error: Exception | None = None
        self.connections: list[dict] = []
        self.lock = threading.Lock()
        self.now: datetime | None = None  # the date certificates are issued against (the cycle tests pin it)

    def healthy(self, domain: str = DOMAIN, days: float = 60) -> None:
        self.answers.update(
            {
                f"api.{domain}": http(200, OK_HEALTH),
                domain: http(200, b"<html></html>"),
                f"dashboard.{domain}": http(200),
            }
        )
        self.certs[f"api.{domain}"] = cert(domain, days, now=self.now)

    def fail(self, domain: str = DOMAIN, kinds=("api", "site", "dashboard"), answer: object = None) -> None:
        hosts = {"api": f"api.{domain}", "site": domain, "dashboard": f"dashboard.{domain}"}
        for kind in kinds:
            self.answers[hosts[kind]] = answer if answer is not None else http(503, b'{"status": "error"}')

    def create_connection(self, address, timeout=None):
        record = {"ip": address[0], "port": address[1], "timeout": timeout, "sent": b""}
        with self.lock:
            self.connections.append(record)
        if self.connect_error is not None:
            raise self.connect_error
        return _Raw(self, record)

    def context(self):
        return _Context(self)

    def hosts(self) -> list[str]:
        return [c.get("host") for c in self.connections]


class _Raw:
    def __init__(self, net, record):
        self.net, self.record = net, record
        self.down = threading.Event()

    def shutdown(self, how):
        self.record["shutdown"] = True
        self.down.set()

    def settimeout(self, value):
        self.record["raw_timeout"] = value

    def close(self):
        pass


class _Trickle(io.RawIOBase):
    """A peer that sends one byte of a never-ending header line every 20 ms, until the connection is shut down."""

    def __init__(self, raw):
        self.raw, self.sent = raw, b"HTTP/1.1 200 OK\r\nX-Slow: "

    def readable(self):
        return True

    def readinto(self, buffer):
        if self.sent:
            buffer[0], self.sent = self.sent[0], self.sent[1:]
            return 1
        if self.raw.down.wait(0.02):
            raise OSError("connection shut down")
        buffer[0] = ord("a")
        return 1


class _Context:
    def __init__(self, net):
        self.net = net

    def wrap_socket(self, raw, server_hostname=None):
        raw.record["host"] = server_hostname
        answer = self.net.answers.get(server_hostname, OSError("no route"))
        if isinstance(answer, Exception):
            raise answer
        return _TLS(self.net, raw.record, answer, raw)


class _TLS:
    def __init__(self, net, record, answer, raw=None):
        self.net, self.record, self.answer, self.raw = net, record, answer, raw

    def settimeout(self, value):
        self.record["sock_timeout"] = value

    def shutdown(self, how):
        self.raw.shutdown(how)

    def sendall(self, data: bytes):
        self.record["sent"] += data

    def makefile(self, mode="rb"):
        if self.answer == "read_timeout":
            return io.BufferedReader(_Timeout())
        if self.answer == "trickle":
            return io.BufferedReader(_Trickle(self.raw), buffer_size=1)
        return io.BytesIO(self.answer)

    def getpeercert(self):
        return self.net.certs.get(self.record["host"], {})

    def close(self):
        pass


def verify_error(code: int) -> ssl.SSLCertVerificationError:
    error = ssl.SSLCertVerificationError(1, f"certificate verify failed for {IP}")
    error.verify_code = code
    return error


@pytest.fixture
def net(monkeypatch):
    fake = FakeNet()
    monkeypatch.setattr(probes, "_create_connection", fake.create_connection)
    monkeypatch.setattr(probes, "_tls_context", fake.context)
    return fake
