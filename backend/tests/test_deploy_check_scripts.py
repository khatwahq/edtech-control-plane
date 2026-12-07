"""The two read-only check scripts: deploy/smoke/check-cookies.sh (host-only cookies and HSTS on a running panel) and
deploy/scripts/check-target.sh (a client server's DNS, TLS and health, as the probe sees it). Each test runs the real
script with bash and fake curl, dig and openssl first on PATH: no test reaches a network."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")


def stub(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


def run(script: str, *args: str, bin_dir: Path, **env: str) -> subprocess.CompletedProcess[str]:
    full = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", **env)
    return subprocess.run(
        [BASH, str(REPO / script), *args], capture_output=True, text=True, timeout=30, env=full, check=False
    )


# --- check-cookies.sh ------------------------------------------------------------------------------------------------

# Fake curl: the response headers of each path come from a file named after the path ("/api/health/" ->
# "_api_health_"); a missing file is a connection failure (curl's exit 7). Every call's arguments are recorded.
FAKE_CURL_HEADERS = r"""#!/bin/sh
echo "$*" >> "$CALLS"
for last; do :; done
path="/${last#https://*/}"
file="$FAKE_DIR/$(printf '%s' "$path" | tr '/' '_')"
[ -f "$file" ] || exit 7
cat "$file"
"""

HSTS = "Strict-Transport-Security: max-age=300"
CSRF = (
    "set-cookie: __Host-cp_csrftoken=sentinelcookievalue123; expires=Mon, 06 Dec 2027 00:00:00 GMT; Max-Age=31449600;"
    " Path=/; SameSite=Strict; Secure"
)
SESSION = "Set-Cookie: __Host-cp_session=sentinelsessionvalue456; HttpOnly; Path=/; SameSite=Strict; Secure"


@pytest.fixture
def cookies(tmp_path):
    """go({path: [header lines]}, *extra args) runs check-cookies.sh against fake responses."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub(bin_dir / "curl", FAKE_CURL_HEADERS)
    responses = tmp_path / "responses"
    responses.mkdir()
    calls = tmp_path / "calls"

    def go(pages: dict[str, list[str]], *args: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        for path, lines in pages.items():
            (responses / path.replace("/", "_")).write_text("\r\n".join(["HTTP/2 200", *lines, "", ""]))
        result = run(
            "deploy/smoke/check-cookies.sh",
            *(args or ("https://panel.example.test",)),
            bin_dir=bin_dir,
            FAKE_DIR=str(responses),
            CALLS=str(calls),
        )
        return result, calls.read_text().splitlines() if calls.exists() else []

    return go


def good_pages(csrf: str = CSRF) -> dict[str, list[str]]:
    return {"/": [HSTS], "/api/health/": [HSTS.lower()], "/api/auth/csrf/": [HSTS, csrf]}


def test_host_only_secure_cookies_and_hsts_pass(cookies):
    pages = good_pages()
    pages["/api/auth/csrf/"].append(SESSION)
    result, calls = cookies(pages)
    assert result.returncode == 0, result.stdout
    assert result.stdout.strip().splitlines()[-1] == "cookie check: PASSED (2 cookie(s), HSTS on every response)"
    assert "OK   /api/auth/csrf/: cookie __Host-cp_session (HttpOnly; Path=/; SameSite=Strict; Secure)" in result.stdout
    assert [call.split()[-1] for call in calls] == [
        "https://panel.example.test/",
        "https://panel.example.test/api/health/",
        "https://panel.example.test/api/auth/csrf/",
    ]
    for call in calls:  # certificates verified, HTTPS only, no credential or cookie sent
        assert "--proto =https" in call and " -k" not in call and "--insecure" not in call
        assert "-b " not in call and "Cookie" not in call and "Authorization" not in call


def test_cookie_values_are_never_printed(cookies):
    pages = good_pages(CSRF.replace("Path=/", "Path=/api"))
    pages["/api/auth/csrf/"].append(SESSION)
    result, _ = cookies(pages)
    assert "sentinel" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("cookie", "reason"),
    [
        (CSRF.replace("; Path=/;", "; Path=/; Domain=example.test;"), "has a Domain= attribute"),
        (CSRF.replace("; Path=/;", "; domain=.panel.example.test;"), "has a Domain= attribute"),
        (CSRF.replace("; Secure", ""), "is not Secure"),
        (CSRF.replace("Path=/", "Path=/api"), "does not have exactly Path=/"),
        (CSRF.replace("; Path=/", ""), "does not have exactly Path=/"),
        (CSRF.replace("; Path=/", "; Path=/; Path=/api"), "does not have exactly Path=/"),
        (CSRF.replace("__Host-cp_csrftoken", "cp_csrftoken"), "has no __Host- prefix"),
        (CSRF.replace("__Host-cp_csrftoken", "__Secure-cp_csrftoken"), "has no __Host- prefix"),
        ("Set-Cookie: csrftoken=x", "has no __Host- prefix"),
    ],
    ids=[
        "domain",
        "domain-lower-case",
        "not-secure",
        "other-path",
        "no-path",
        "two-paths",
        "no-prefix",
        "secure-prefix",
        "bare",
    ],
)
def test_a_cookie_that_is_not_host_only_fails(cookies, cookie, reason):
    result, _ = cookies(good_pages(cookie))
    assert result.returncode == 1
    assert reason in result.stdout
    assert result.stdout.strip().splitlines()[-1].startswith("cookie check: FAILED")


@pytest.mark.parametrize(
    ("hsts", "reason"),
    [
        (None, "must appear exactly once"),
        ("Strict-Transport-Security: max-age=0", "has no max-age above 0"),
        ("Strict-Transport-Security: includeSubDomains", "has no max-age above 0"),
        (f"{HSTS}\r\n{HSTS}", "must appear exactly once"),
    ],
    ids=["missing", "zero", "no-max-age", "twice"],
)
def test_a_response_without_hsts_fails(cookies, hsts, reason):
    pages = good_pages()
    pages["/api/health/"] = [hsts] if hsts else []
    result, _ = cookies(pages)
    assert result.returncode == 1
    assert f"FAIL /api/health/ (HTTP 200): Strict-Transport-Security {reason}" in result.stdout


def test_no_cookie_at_all_fails(cookies):
    pages = good_pages()
    pages["/api/auth/csrf/"] = [HSTS]
    result, _ = cookies(pages)
    assert result.returncode == 1
    assert "no Set-Cookie seen at all" in result.stdout


def test_no_answer_is_exit_2(cookies):
    result, _ = cookies({"/": [HSTS]})  # the other two paths do not answer
    assert result.returncode == 2
    assert "no answer from https://panel.example.test/api/health/" in result.stdout


@pytest.mark.parametrize(
    "args",
    [
        ("http://panel.example.test",),
        ("https://panel.example.test/some/path",),
        ("panel.example.test",),
        ("https://panel.example.test", "--insecure"),
        ("https://panel.example.test", "--resolve", "panel.example.test:443:127.0.0.1;id"),
        ("https://panel.example.test", "--cacert", "/nonexistent/ca.crt"),
    ],
    ids=["http", "path", "no-scheme", "insecure", "bad-resolve", "missing-ca"],
)
def test_usage_is_refused(cookies, args):
    result, calls = cookies(good_pages(), *args)
    assert result.returncode == 2
    assert calls == []


def test_cacert_and_resolve_are_passed_to_curl(cookies, tmp_path):
    ca = tmp_path / "root.crt"
    ca.write_text("not a real certificate\n")
    result, calls = cookies(
        good_pages(), "https://localhost:18443", "--cacert", str(ca), "--resolve", "localhost:18443:127.0.0.1"
    )
    assert result.returncode == 0, result.stdout
    assert all(f"--cacert {ca} --resolve localhost:18443:127.0.0.1 https://localhost:18443/" in c for c in calls)


# --- check-target.sh -------------------------------------------------------------------------------------------------

FAKE_DIG = r"""#!/bin/sh
echo "dig $*" >> "$CALLS"
for last; do :; done
printf '%b' "$FAKE_DNS" | awk -v n="$last" '$1 == n { print $2 }'
"""

FAKE_TARGET_CURL = r"""#!/bin/sh
echo "curl $*" >> "$CALLS"
for last; do :; done
case "$last" in
  */api/health/) printf '%s' "$FAKE_HEALTH"; exit 0 ;;
esac
name="${last#https://}"; name="${name%/}"
case " $FAKE_TLS_FAIL " in *" $name "*) exit 60 ;; esac
exit 0
"""

FAKE_OPENSSL = r"""#!/bin/sh
echo "openssl $*" >> "$CALLS"
case "$1" in
  s_client) echo "-----BEGIN CERTIFICATE-----"; echo "fake"; echo "-----END CERTIFICATE-----" ;;
  x509)
    case "$*" in
      *-enddate*) echo "notAfter=Mar  1 00:00:00 2027 GMT" ;;
      *-checkend*) exit "${FAKE_CHECKEND_RC:-0}" ;;
    esac ;;
esac
exit 0
"""

DOMAIN = "example.test"
IP = "192.0.2.10"


def dns(ip: str = IP, **overrides: str) -> str:
    names = dict.fromkeys((DOMAIN, f"www.{DOMAIN}", f"api.{DOMAIN}", f"dashboard.{DOMAIN}"), ip)
    names.update({k.replace("_", ".") + f".{DOMAIN}" if k != "apex" else DOMAIN: v for k, v in overrides.items()})
    return "\n".join(f"{name} {value}" for name, values in names.items() for value in values.split() if value)


@pytest.fixture
def target(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub(bin_dir / "dig", FAKE_DIG)
    stub(bin_dir / "curl", FAKE_TARGET_CURL)
    stub(bin_dir / "openssl", FAKE_OPENSSL)
    calls = tmp_path / "calls"

    def go(*args: str, **fake: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        env = {"CALLS": str(calls), "FAKE_DNS": dns(), "FAKE_HEALTH": '{"status": "ok"}', "FAKE_TLS_FAIL": ""}
        env.update({key.upper(): value for key, value in fake.items()})
        if calls.exists():
            calls.unlink()
        result = run("deploy/scripts/check-target.sh", *(args or (DOMAIN, IP)), bin_dir=bin_dir, **env)
        return result, calls.read_text().splitlines() if calls.exists() else []

    return go


def test_a_ready_server_passes(target):
    result, calls = target()
    assert result.returncode == 0, result.stdout
    assert result.stdout.strip().splitlines()[-1] == f"check-target: PASSED ({DOMAIN} at {IP})"
    for name in (DOMAIN, f"www.{DOMAIN}", f"api.{DOMAIN}", f"dashboard.{DOMAIN}"):
        assert f"OK   dns    {name} A {IP}" in result.stdout
        assert f"OK   tls    {name} certificate verifies, valid until Mar  1 00:00:00 2027 GMT" in result.stdout
    curls = [c for c in calls if c.startswith("curl ")]
    assert all("--proto =https" in c and " -k" not in c and "--insecure" not in c for c in curls)
    assert all("--resolve " in c and f":443:{IP} " in c for c in curls)  # always the recorded address, never DNS
    assert not [c for c in curls if "-H" in c or "Authorization" in c or "-b " in c]  # no credential


@pytest.mark.parametrize(
    ("fake_dns", "reason"),
    [
        (dns(api=""), f"dns    api.{DOMAIN} has no A record"),
        (dns(www="198.51.100.7"), f"dns    www.{DOMAIN} A is 198.51.100.7, not only {IP}"),
        (dns(apex=f"{IP} 198.51.100.7"), f"dns    {DOMAIN} A is {IP} 198.51.100.7, not only {IP}"),
    ],
    ids=["missing", "elsewhere", "two-addresses"],
)
def test_wrong_dns_fails(target, fake_dns, reason):
    result, _ = target(fake_dns=fake_dns)
    assert result.returncode == 1
    assert f"FAIL {reason}" in result.stdout


def test_a_certificate_that_does_not_verify_for_a_name_fails(target):
    result, _ = target(fake_tls_fail=f"dashboard.{DOMAIN}")
    assert result.returncode == 1
    assert f"FAIL tls    dashboard.{DOMAIN} at {IP}: no certificate that verifies" in result.stdout
    assert f"OK   tls    api.{DOMAIN}" in result.stdout


def test_a_certificate_close_to_expiry_is_a_warning_only(target):
    result, _ = target(fake_checkend_rc="1")
    assert result.returncode == 0
    assert f"WARN tls    {DOMAIN} certificate verifies but expires within 14 days" in result.stdout


@pytest.mark.parametrize("body", ['{"status": "degraded"}', "", "<html>login</html>"])
def test_an_unhealthy_api_fails(target, body):
    result, _ = target(fake_health=body)
    assert result.returncode == 1
    assert f"FAIL health https://api.{DOMAIN}/api/health/" in result.stdout


def test_an_ipv6_address_checks_aaaa_records(target):
    ip6 = "2001:db8::10"
    result, calls = target(DOMAIN, ip6, fake_dns=dns(ip6))
    assert result.returncode == 0, result.stdout
    assert all(" AAAA " in c for c in calls if c.startswith("dig "))
    assert f"--resolve api.{DOMAIN}:443:[{ip6}]" in " ".join(calls)


@pytest.mark.parametrize(
    "args",
    [
        (DOMAIN,),
        (f"https://{DOMAIN}", IP),
        ("Example.Test", IP),
        (DOMAIN, "server.example.test"),
        (DOMAIN, "192.0.2.300"),
        (DOMAIN, f"{IP};id"),
        (DOMAIN, IP, "extra"),
    ],
    ids=["one-argument", "url", "upper-case", "hostname-not-ip", "bad-ip", "injection", "three-arguments"],
)
def test_usage_is_refused_before_any_lookup(target, args):
    result, calls = target(*args)
    assert result.returncode == 2
    assert calls == []
