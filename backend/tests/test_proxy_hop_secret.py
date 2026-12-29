"""Proxy mode's hop secret (docs/SECURITY_AND_PERMISSIONS.md §2, "Shared server"): host nginx sends PANEL_PROXY_SECRET
in X-Panel-Proxy-Secret on every request; the edge (deploy/edge/Caddyfile.proxy) refuses every request without it
(421) before the allowlist, a forwarded header or an upstream is looked at, and removes it before proxying.

Here: check-env.sh run for real against throwaway env files (secrets made at run time), and static checks of the
committed compose, Caddy, nginx and runbook files. The edge's behaviour (each refusal, the stripped header, the
forwarded address believed only with the secret) runs against the real edge image in deploy/smoke/smoke-edge-proxy.sh
(CI job "edge (proxy mode)"), and the whole chain in deploy/smoke/smoke-proxy.sh."""

from __future__ import annotations

import re
import secrets
import shutil
from pathlib import Path

import pytest

from tests.test_deploy_env_scripts import BASH, check_env, env_text, run, valid_env, write_env

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "deploy"

needs_repo = pytest.mark.skipif(not (DEPLOY / "compose.prod.yml").is_file(), reason="only backend/ is mounted here")
needs_bash = pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")

HEADER = "X-Panel-Proxy-Secret"


@pytest.fixture
def deploy(tmp_path):
    """A copy of deploy/scripts in a throwaway deploy directory (as in test_deploy_env_scripts.py)."""
    target = tmp_path / "deploy"
    shutil.copytree(DEPLOY / "scripts", target / "scripts")
    return target


def proxy_env(**changes: str | None) -> str:
    """A complete proxy-mode env file; a None value drops that line."""
    values = {**valid_env(), "PANEL_MODE": "proxy", "PANEL_PROXY_SECRET": secrets.token_hex(32)}
    for name, value in changes.items():
        if value is None:
            values.pop(name, None)
        else:
            values[name] = value
    return env_text(values)


# --- check-env.sh ----------------------------------------------------------------------------------------------------


@needs_repo
@needs_bash
@pytest.mark.parametrize(
    "secret",
    [secrets.token_hex(32), secrets.token_hex(16) + "a1b2c3d4e5f60718", secrets.token_urlsafe(32)],
    ids=["openssl-rand-hex-32", "32-hex-plus", "urlsafe"],
)
def test_check_env_accepts_proxy_mode_with_a_good_secret(deploy, secret):
    result = check_env(deploy, proxy_env(PANEL_PROXY_SECRET=secret))
    assert result.returncode == 0, result.stdout
    assert "PANEL_PROXY_SECRET" not in result.stdout


@needs_repo
@needs_bash
@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (None, "PANEL_PROXY_SECRET is required with PANEL_MODE=proxy"),
        ("", "PANEL_PROXY_SECRET is required with PANEL_MODE=proxy"),
        ("short", "PANEL_PROXY_SECRET must be 32 to 256 letters"),
        ("0123456789abcdef0123456789abcde", "PANEL_PROXY_SECRET must be 32 to 256 letters"),  # 31 characters
        ("x" * 257, "PANEL_PROXY_SECRET must be 32 to 256 letters"),
        ("0123456789abcdef0123456789abcdef!", "PANEL_PROXY_SECRET must be 32 to 256 letters"),  # nginx/Caddy specials
        ("0123456789abcdef0123456789*abcdef", "PANEL_PROXY_SECRET must be 32 to 256 letters"),  # a Caddy wildcard
        ("a" * 64, "PANEL_PROXY_SECRET is not random enough"),
        ("abcd" * 16, "PANEL_PROXY_SECRET is not random enough"),
        ("'" + "0123456789abcdef" * 4 + "'", "PANEL_PROXY_SECRET is written in quotes"),
    ],
    ids=["missing", "empty", "short", "31-chars", "too-long", "bang", "star", "one-char", "four-chars", "quoted"],
)
def test_check_env_refuses_proxy_mode_without_a_good_secret(deploy, value, reason):
    result = check_env(deploy, proxy_env(PANEL_PROXY_SECRET=value))
    assert result.returncode == 1, result.stdout
    assert f"FIX: {reason}" in result.stdout


@needs_repo
@needs_bash
def test_check_env_never_prints_the_secret(deploy):
    bad = "zz" + secrets.token_hex(8)  # 18 characters: refused, and must not be echoed
    result = check_env(deploy, proxy_env(PANEL_PROXY_SECRET=bad))
    assert result.returncode == 1
    assert bad not in result.stdout + result.stderr


@needs_repo
@needs_bash
@pytest.mark.parametrize("mode", ["", "standalone"])
def test_check_env_needs_no_secret_on_a_standalone_server(deploy, mode):
    values = {**valid_env(), "PANEL_MODE": mode}
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0, result.stdout
    assert "PANEL_PROXY_SECRET" not in result.stdout


@needs_repo
@needs_bash
def test_check_env_notes_an_unused_secret_on_a_standalone_server(deploy):
    values = {**valid_env(), "PANEL_MODE": "standalone", "PANEL_PROXY_SECRET": "short"}
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0, result.stdout
    assert "NOTE: PANEL_PROXY_SECRET is set but unused" in result.stdout


# --- add-proxy-secret.sh --------------------------------------------------------------------------------------------


@needs_repo
@needs_bash
@pytest.mark.parametrize("line", ["", "PANEL_PROXY_SECRET=\n"], ids=["no-line", "empty-line"])
def test_add_proxy_secret_fills_a_good_secret_that_check_env_accepts(deploy, line):
    values = {**valid_env(), "PANEL_MODE": "proxy"}
    path = write_env(deploy, env_text(values, extra=line))
    result = run(deploy / "scripts" / "add-proxy-secret.sh")
    assert result.returncode == 0, result.stderr
    text = path.read_text()
    found = re.findall(r"^PANEL_PROXY_SECRET=(.*)$", text, re.M)
    assert len(found) == 1 and re.fullmatch(r"[0-9a-f]{64}", found[0])
    assert found[0] not in result.stdout + result.stderr  # the name only, never the value
    assert (path.stat().st_mode & 0o777) == 0o600
    assert run(deploy / "scripts" / "check-env.sh").returncode == 0


@needs_repo
@needs_bash
def test_add_proxy_secret_never_replaces_a_secret(deploy):
    kept = secrets.token_hex(32)
    path = write_env(deploy, proxy_env(PANEL_PROXY_SECRET=kept))
    result = run(deploy / "scripts" / "add-proxy-secret.sh")
    assert result.returncode == 0 and "already set; nothing was changed" in result.stdout
    assert re.findall(r"^PANEL_PROXY_SECRET=(.*)$", path.read_text(), re.M) == [kept]


@needs_repo
@needs_bash
def test_add_proxy_secret_stops_on_a_line_it_could_misread(deploy):
    path = write_env(deploy, proxy_env(PANEL_PROXY_SECRET=None) + "export PANEL_PROXY_SECRET=x\n")
    before = path.read_text()
    result = run(deploy / "scripts" / "add-proxy-secret.sh")
    assert result.returncode == 2 and "PANEL_PROXY_SECRET" in result.stderr
    assert path.read_text() == before


# --- the committed files ---------------------------------------------------------------------------------------------


@needs_repo
def test_the_template_lists_the_secret_empty():
    template = (DEPLOY / "env.example").read_text()
    assert re.search(r"^PANEL_PROXY_SECRET=$", template, re.M)
    assert "openssl rand -hex 32" in template


@needs_repo
def test_only_the_proxy_edge_gets_the_secret():
    proxy = (DEPLOY / "compose.proxy.yml").read_text()
    edge = proxy[proxy.index("  edge:\n") : proxy.index("  backend:\n")]
    assert "      PANEL_PROXY_SECRET: ${PANEL_PROXY_SECRET:-}\n" in edge
    assert proxy.count("${PANEL_PROXY_SECRET") == 1  # no other service of the proxy file
    assert "PANEL_PROXY_SECRET" not in (DEPLOY / "compose.prod.yml").read_text()
    # the standalone edge trusts no proxy and has no hop check
    standalone = (DEPLOY / "edge" / "Caddyfile").read_text()
    assert "PANEL_PROXY_SECRET" not in standalone and HEADER not in standalone
    assert "trusted_proxies" not in re.sub(r"#.*", "", standalone)


@needs_repo
def test_every_variable_the_proxy_compose_file_reads_is_in_the_template():
    proxy = (DEPLOY / "compose.proxy.yml").read_text()
    template = (DEPLOY / "env.example").read_text()
    read = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", proxy))
    listed = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", template, flags=re.M))
    assert "PANEL_PROXY_SECRET" in read and read - listed == set()


def _proxy_site() -> list[str]:
    """The directive lines (comments dropped) of Caddyfile.proxy's :8090 site."""
    text = (DEPLOY / "edge" / "Caddyfile.proxy").read_text()
    site = text[text.index("http://:8090 {") :]
    return [line.strip() for line in site.splitlines() if line.strip() and not line.strip().startswith("#")]


@needs_repo
def test_the_proxy_edge_checks_the_secret_first_then_removes_it():
    lines = _proxy_site()
    assert lines[1] == "route {"  # one route: the order below is the order Caddy runs them in
    matcher = lines.index("@untrusted_hop not {")
    # an exact match of the whole value (no "*" wildcard), and a configured secret of 32+ characters
    assert lines[matcher + 1] == f'header {HEADER} "{{$PANEL_PROXY_SECRET}}"'
    assert lines[matcher + 2] == 'expression `size("{$PANEL_PROXY_SECRET}") >= 32`'
    refuse = lines.index('respond @untrusted_hop "Misdirected Request" 421 {')
    strip = lines.index(f"request_header -{HEADER}")
    assert lines[refuse + 1] == "close"
    # before it: only the response-header lines; after it, the removal, then everything that reaches an upstream
    assert all(line.startswith(("@https ", "header ", "route {", "http://")) for line in lines[:matcher])
    assert refuse < strip
    first_use = min(
        i for i, line in enumerate(lines) if line.startswith(("handle", "reverse_proxy", "@not_allowed", "@hooks"))
    )
    assert strip < first_use
    assert sum(HEADER in line for line in lines) == 2  # the check and the removal, nothing else


@needs_repo
def test_the_proxy_edge_still_trusts_only_the_gateway_for_forwarded_headers():
    text = (DEPLOY / "edge" / "Caddyfile.proxy").read_text()
    assert "trusted_proxies static {$PANEL_PROXY_PEER}" in text and "trusted_proxies_strict" in text
    assert "@not_allowed not client_ip {$PANEL_ALLOWED_IPS}" in text


@needs_repo
@pytest.mark.parametrize(
    ("name", "domain"),
    [
        ("panel.conf.template", "PANEL_DOMAIN"),
        ("registry.conf.template", "REGISTRY_DOMAIN"),
        ("hooks.conf.template", "HOOKS_DOMAIN"),
    ],
)
def test_host_nginx_sends_the_secret_and_replaces_the_forwarded_headers(name, domain):
    text = (DEPLOY / "nginx" / name).read_text()
    directives = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    assert f'proxy_set_header {HEADER} "${{PANEL_PROXY_SECRET}}";' in directives
    # replaced with the TCP peer, never appended ($proxy_add_x_forwarded_for would keep the client's own chain)
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in directives
    assert "proxy_set_header X-Forwarded-Proto $scheme;" in directives
    assert "proxy_add_x_forwarded_for" not in text
    assert set(re.findall(r"\$\{([A-Z_]+)\}", text)) == {domain, "PANEL_LOCAL_PORT", "PANEL_PROXY_SECRET"}


@needs_repo
def test_the_runbook_renders_the_site_files_for_root_only_and_checks_the_refusal():
    runbook = (DEPLOY / "RUNBOOK-shared-server.md").read_text()
    for name in ("PANEL_DOMAIN", "REGISTRY_DOMAIN", "HOOKS_DOMAIN"):
        assert f"envsubst '${{{name}}} ${{PANEL_LOCAL_PORT}} ${{PANEL_PROXY_SECRET}}'" in runbook, name
    assert "chmod 644 /etc/nginx/sites-available" not in runbook
    assert "chmod 600 /etc/nginx/sites-available/control-plane-panel.conf" in runbook
    assert "openssl rand -hex 32" in runbook
    assert "421" in runbook  # the loopback port without the secret is refused, and the runbook checks it
    # a placeholder only, never a value
    assert not re.search(rf"{HEADER}: [0-9a-f]{{32,}}", runbook)


def _hooks_directives() -> list[str]:
    """The directive lines (comments dropped) of deploy/nginx/hooks.conf.template."""
    text = (DEPLOY / "nginx" / "hooks.conf.template").read_text()
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def _locations(directives: list[str]) -> dict[str, list[str]]:
    """Each `location ... {` line and the directive lines inside its block."""
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    for line in directives:
        if line.startswith("location "):
            current = line
            blocks[current] = []
        elif current is not None and line == "}":
            current = None
        elif current is not None:
            blocks[current].append(line)
    return blocks


@needs_repo
def test_the_hooks_site_proxies_exactly_the_five_hook_paths_and_refuses_everything_else():
    directives = _hooks_directives()
    blocks = _locations(directives)
    assert set(blocks) == {
        "location = /hooks/report/ {",
        "location = /hooks/monthly/ {",
        "location = /hooks/sales/ {",
        "location = /hooks/sales-totals/ {",
        "location = /hooks/learning/ {",
        "location / {",
    }
    assert blocks["location / {"] == ["return 404;"]
    for path in ("/hooks/report/", "/hooks/monthly/", "/hooks/sales/", "/hooks/sales-totals/", "/hooks/learning/"):
        block = blocks[f"location = {path} {{"]
        # an exact URI: nginx forwards its normalised path, never the client's raw one
        assert block.count(f"proxy_pass http://127.0.0.1:${{PANEL_LOCAL_PORT}}{path};") == 1, path
        assert sum(line.startswith("proxy_pass ") for line in block) == 1, path
        assert f'proxy_set_header {HEADER} "${{PANEL_PROXY_SECRET}}";' in block, path
        assert "proxy_set_header X-Forwarded-For $remote_addr;" in block, path
        assert "proxy_set_header X-Real-IP $remote_addr;" in block, path
        assert "limit_req zone=control_plane_hooks burst=20 nodelay;" in block, path
    # proxy_pass only inside the five hook locations, never at server level
    assert sum(line.startswith("proxy_pass ") for line in directives) == 5
    assert "limit_req_zone $binary_remote_addr zone=control_plane_hooks:10m rate=2r/s;" in directives
    assert "server_name ${HOOKS_DOMAIN};" in directives and "client_max_body_size 64k;" in directives
    assert "listen 80;" in directives and "server_tokens off;" in directives
    # no allowlist: agents report from their own servers' addresses
    assert not any(line.startswith(("allow ", "deny ")) for line in directives)


@needs_repo
def test_the_runbook_renders_the_hooks_site_for_root_only():
    runbook = (DEPLOY / "RUNBOOK-shared-server.md").read_text()
    start = runbook.index("### The agents' report host (before the first agent)")
    section = runbook[start : runbook.index("\n## ", start)]
    site = "/etc/nginx/sites-available/control-plane-hooks.conf"
    assert "(umask 077; HOOKS_DOMAIN=" in section
    assert "envsubst '${HOOKS_DOMAIN} ${PANEL_LOCAL_PORT} ${PANEL_PROXY_SECRET}'" in section
    assert f"< deploy/nginx/hooks.conf.template > {site})" in section
    assert f"chmod 600 {site}" in section and f"test ! -e {site}" in section
    assert "nginx -t && systemctl reload nginx" in section
    assert 'certbot --nginx -d "$D" --redirect' in section
    # each block that uses $D reads it itself (a reader may come back to it in a new shell)
    blocks = re.findall(r"```sh\n(.*?)```", section, re.S)
    for block in blocks:
        if "$D" in block:
            assert "D=$(" in block, block
    assert '-X POST "https://$D/hooks/report/"' in section and "`401`" in section and "`404`" in section
    assert "certbot delete --cert-name" in section  # the undo
    assert not re.search(rf"{HEADER}: [0-9a-f]{{32,}}", section)
    # the env file's line points at the new section
    assert '"The agents\' report host" below' in runbook


@needs_repo
def test_the_edge_smoke_runs_in_ci():
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text()
    assert "deploy/smoke/smoke-edge-proxy.sh" in ci
    assert (DEPLOY / "smoke" / "smoke-edge-proxy.sh").stat().st_mode & 0o111
