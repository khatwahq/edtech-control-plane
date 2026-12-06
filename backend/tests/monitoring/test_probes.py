"""monitoring.probes, the third network module (decision 18): only the IP on the record, port 443, the domain as the
TLS name and Host, the certificate verified, GET only, no credential, no redirect followed, 10 s, fixed codes."""

from __future__ import annotations

import ssl
import time

import pytest

from monitoring import probes

from .conftest import DOMAIN, IP, OK_HEALTH, cert, http, verify_error


def test_one_get_to_the_ip_on_the_record_with_the_domain_as_tls_name_and_host(net):
    net.healthy()
    result = probes.probe(IP, DOMAIN, probes.API)
    assert result.ok and result.status == 200 and result.error == ""
    (connection,) = net.connections
    assert (connection["ip"], connection["port"], connection["host"]) == (IP, 443, f"api.{DOMAIN}")
    assert connection["timeout"] == 10 and connection["sock_timeout"] == 10
    request = connection["sent"].decode()
    assert request.startswith("GET /api/health/ HTTP/1.1\r\n")
    assert f"\r\nHost: api.{DOMAIN}\r\n" in request
    lowered = request.lower()
    for header in ("authorization", "cookie", "x-health-token", "proxy-authorization"):
        assert header not in lowered  # no credential of any kind


@pytest.mark.parametrize(("kind", "host", "path"), [("site", DOMAIN, "/"), ("dashboard", f"dashboard.{DOMAIN}", "/")])
def test_the_site_and_dashboard_probes_are_fixed_requests(net, kind, host, path):
    net.healthy()
    assert probes.probe(IP, DOMAIN, kind).ok
    (connection,) = net.connections
    assert connection["host"] == host and connection["sent"].decode().startswith(f"GET {path} HTTP/1.1\r\n")


def test_the_real_tls_context_verifies_the_chain_and_the_name():
    context = probes._context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_a_failure_and_is_never_followed(net, status):
    net.healthy()
    net.answers[f"api.{DOMAIN}"] = http(status, b"", {"Location": "https://elsewhere.example.test/"})
    result = probes.probe(IP, DOMAIN, probes.API)
    assert (result.ok, result.status, result.error) == (False, status, "redirect")
    assert len(net.connections) == 1  # nothing else was contacted


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (http(503, b'{"status": "error"}'), "status"),
        (http(500), "status"),
        (http(200, b'{"status": "degraded"}'), "body"),
        (http(200, b"not json"), "body"),
        (http(200, b'{"status": NaN}'), "body"),
        (http(200, b'{"status": "ok"}' + b" " * 5000), "too_large"),
        (b"garbage that is not http\r\n\r\n", "protocol"),
        ("read_timeout", "timeout"),
        (TimeoutError("timed out"), "timeout"),
        (verify_error(62), "tls_name"),  # the certificate is not for this name
        (verify_error(10), "tls_verify"),  # expired, or an unknown CA
        (ssl.SSLError("handshake failure"), "tls"),
        (ConnectionResetError("reset by 11.0.0.1"), "connect"),
    ],
)
def test_each_failure_is_a_fixed_code(net, answer, expected):
    net.healthy()
    net.answers[f"api.{DOMAIN}"] = answer
    result = probes.probe(IP, DOMAIN, probes.API)
    assert (result.ok, result.error) == (False, expected)
    assert IP not in repr(result) and DOMAIN not in repr(result)  # no exception text is kept


def test_a_refused_connection_is_connect_and_a_slow_answer_is_a_timeout(net, monkeypatch):
    net.connect_error = ConnectionRefusedError("refused")
    assert probes.probe(IP, DOMAIN, probes.SITE).error == "connect"
    net.connect_error = None
    net.healthy()
    ticks = iter([0.0, 0.0, 10.5])  # the start, the watchdog's deadline, the end
    monkeypatch.setattr(probes.time, "monotonic", lambda: next(ticks))
    result = probes.probe(IP, DOMAIN, probes.SITE)
    assert (result.ok, result.error) == (False, "timeout")


@pytest.mark.parametrize(
    ("address", "domain", "expected"),
    [
        ("client-a.example.test", DOMAIN, "no_ip"),  # a host name: never resolved
        ("", DOMAIN, "no_ip"),
        ("127.0.0.1", DOMAIN, "not_public"),
        ("10.1.2.3", DOMAIN, "not_public"),
        ("172.17.0.2", DOMAIN, "not_public"),  # a container network
        ("169.254.169.254", DOMAIN, "not_public"),  # cloud metadata
        ("::1", DOMAIN, "not_public"),
        ("fd00::1", DOMAIN, "not_public"),
        ("203.0.113.5", DOMAIN, "not_public"),
        (IP, "", "no_domain"),
        (IP, "https://client-a.example.test", "no_domain"),
        (IP, "client-a.example.test/path", "no_domain"),
        (IP, "client-a.example.test\r\nX-Evil: 1", "no_domain"),
        (IP, "Client-A.example.test", "no_domain"),
    ],
)
def test_a_target_that_is_not_a_public_ip_with_a_clean_domain_is_never_contacted(net, address, domain, expected):
    for kind in probes.KINDS:
        assert probes.probe(address, domain, kind).error == expected
    assert probes.tls_info(address, domain).error == expected
    assert net.connections == []


def test_tls_info_reads_expiry_and_the_four_names(net):
    net.healthy(days=20)
    info = probes.tls_info(IP, DOMAIN)
    assert (
        info.ok and info.missing == () and 19 <= (info.not_after - info.not_after.now(info.not_after.tzinfo)).days <= 20
    )
    assert net.connections[0]["host"] == f"api.{DOMAIN}"
    net.certs[f"api.{DOMAIN}"] = cert(DOMAIN, names=[DOMAIN, f"api.{DOMAIN}"])
    assert probes.tls_info(IP, DOMAIN).missing == (f"www.{DOMAIN}", f"dashboard.{DOMAIN}")
    net.certs[f"api.{DOMAIN}"] = cert(DOMAIN, names=[DOMAIN, f"*.{DOMAIN}"])  # a wildcard covers the three
    assert probes.tls_info(IP, DOMAIN).missing == ()
    net.certs[f"api.{DOMAIN}"] = {}
    assert probes.tls_info(IP, DOMAIN).error == "protocol"
    net.answers[f"api.{DOMAIN}"] = verify_error(10)
    assert probes.tls_info(IP, DOMAIN).error == "tls_verify"


def test_the_health_answer_must_be_status_ok(net):
    net.healthy()
    net.answers[f"api.{DOMAIN}"] = http(200, OK_HEALTH)
    assert probes.probe(IP, DOMAIN, probes.API).ok
    net.answers[f"api.{DOMAIN}"] = http(200, b'["ok"]')
    assert probes.probe(IP, DOMAIN, probes.API).error == "body"


@pytest.mark.parametrize("answer", ["trickle", "slow_handshake"])
def test_a_peer_that_trickles_bytes_is_cut_at_the_total_deadline(net, monkeypatch, answer):
    """Each read stays under the socket timeout, but the whole request may not: the watchdog shuts the connection down
    at the deadline, so one slow server can never hold a probe (and with it the cycle) longer than TIMEOUT_SECONDS."""
    monkeypatch.setattr(probes, "TIMEOUT_SECONDS", 0.3)
    net.healthy()
    net.answers[f"api.{DOMAIN}"] = answer
    started = time.monotonic()
    result = probes.probe(IP, DOMAIN, probes.API)
    assert time.monotonic() - started < 2
    assert (result.ok, result.error) == (False, "timeout")
    assert net.connections[0]["shutdown"] is True
    started = time.monotonic()
    assert probes.tls_info(IP, DOMAIN).error == ("timeout" if answer == "slow_handshake" else "")
    assert time.monotonic() - started < 2
