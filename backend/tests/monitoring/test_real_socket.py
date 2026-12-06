"""The total deadline against a real TLS socket on loopback (the fakes cannot show it: ``wrap_socket`` detaches the raw
socket, so only a watchdog on the TLS socket ends a read). The certificate is made here, self-signed for
``api.example.test``, and trusted through the client context: verification stays on. Only the connection is pointed at
the local server; nothing leaves this machine."""

from __future__ import annotations

import datetime as dt
import socket
import ssl
import threading
import time

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from monitoring import probes

from .conftest import IP

HOST = "api.example.test"


@pytest.fixture(scope="module")
def tls_files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("tls")
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = folder / "cert.pem", folder / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return cert_path, key_path


def serve(tls_files, behaviour: str):
    """A loopback server; ``trickle`` sends a never-ending header one byte every 50 ms after the handshake, ``silent``
    accepts and never answers the handshake, ``ok`` answers a healthy health check."""
    cert_path, key_path = tls_files
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    stop = threading.Event()

    def handle(conn):
        try:
            if behaviour == "silent":
                stop.wait(30)
                return
            tls = context.wrap_socket(conn, server_side=True)
            tls.recv(4096)
            if behaviour == "ok":
                body = b'{"status": "ok"}'
                tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(body), body))
                return
            tls.sendall(b"HTTP/1.1 200 OK\r\nX-Slow: ")
            while not stop.wait(0.05):
                tls.sendall(b"a")
        except OSError:
            pass
        finally:
            conn.close()

    def accept():
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            threading.Thread(target=handle, args=(conn,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return listener.getsockname()[1], stop, listener


@pytest.fixture
def local(monkeypatch, tls_files):
    servers = []

    def start(behaviour: str):
        port, stop, listener = serve(tls_files, behaviour)
        servers.append((stop, listener))
        real = probes._create_connection
        monkeypatch.setattr(probes, "_create_connection", lambda address, timeout: real(("127.0.0.1", port), timeout))
        cafile = str(tls_files[0])

        def context():
            ctx = probes._context()  # the probe's own settings: CERT_REQUIRED, check_hostname, TLS 1.2+
            ctx.load_verify_locations(cafile=cafile)
            return ctx

        monkeypatch.setattr(probes, "_tls_context", context)

    yield start
    for stop, listener in servers:
        stop.set()
        listener.close()


@pytest.mark.parametrize("behaviour", ["trickle", "silent"])
def test_a_real_slow_peer_is_cut_at_the_total_deadline(local, monkeypatch, behaviour):
    monkeypatch.setattr(probes, "TIMEOUT_SECONDS", 1.0)
    local(behaviour)
    started = time.monotonic()
    result = probes.probe(IP, "example.test", probes.API)
    elapsed = time.monotonic() - started
    assert (result.ok, result.error) == (False, "timeout")
    assert elapsed < 2.0, elapsed


def test_a_real_healthy_answer_passes_with_verification_on(local):
    local("ok")
    result = probes.probe(IP, "example.test", probes.API)
    assert (result.ok, result.status, result.error) == (True, 200, "")
    assert probes.tls_info(IP, "example.test").ok
