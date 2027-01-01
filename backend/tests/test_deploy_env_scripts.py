"""The deploy scripts' one shared reader of deploy/.env (deploy/scripts/lib/env-file.sh), as check-env.sh, env-value.sh
and backup.sh use it. Each test runs the real scripts with bash against a throwaway copy of deploy/scripts and a
throwaway env file: never the repository's own deploy/.env, never docker (backup.sh gets a stub that fails)."""

from __future__ import annotations

import base64
import os
import secrets
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")


@pytest.fixture
def deploy(tmp_path):
    """A copy of deploy/scripts in a throwaway deploy directory; returns that directory."""
    target = tmp_path / "deploy"
    shutil.copytree(REPO / "deploy" / "scripts", target / "scripts")
    return target


def write_env(deploy: Path, text: str) -> Path:
    path = deploy / ".env"
    path.write_bytes(text.encode())
    path.chmod(0o600)
    return path


def run(script: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [BASH, str(script), *args], capture_output=True, text=True, timeout=30, env=env or dict(os.environ), check=False
    )


# --- env-value.sh ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "args", "printed"),
    [
        ("PANEL_DOMAIN=panel.example.test\n", ["PANEL_DOMAIN"], "panel.example.test"),
        ("PANEL_LOCAL_PORT=8091\n", ["PANEL_LOCAL_PORT", "8090"], "8091"),
        ("OTHER=1\n", ["PANEL_LOCAL_PORT", "8090"], "8090"),
        ("PANEL_LOCAL_PORT=\n", ["PANEL_LOCAL_PORT", "8090"], "8090"),
        ("PANEL_DOMAINX=other.test\nPANEL_DOMAIN=panel.example.test", ["PANEL_DOMAIN"], "panel.example.test"),
        ("HOOKS_DOMAIN=hooks.example.test\n", ["HOOKS_DOMAIN"], "hooks.example.test"),
        ("REGISTRY_DOMAIN=registry.example.test\n", ["REGISTRY_DOMAIN"], "registry.example.test"),
    ],
    ids=[
        "domain",
        "port",
        "port-default-missing",
        "port-default-empty",
        "no-final-newline-and-lookalike-name",
        "hooks-domain",
        "registry-domain",
    ],
)
def test_env_value_prints_a_well_formed_value(deploy, line, args, printed):
    write_env(deploy, line)
    result = run(deploy / "scripts" / "env-value.sh", *args)
    assert (result.returncode, result.stdout) == (0, printed), result.stderr


@pytest.mark.parametrize(
    ("text", "args", "reason"),
    [
        ('PANEL_DOMAIN="panel.example.test"\n', ["PANEL_DOMAIN"], "in quotes"),
        ("PANEL_DOMAIN='panel.example.test'\n", ["PANEL_DOMAIN"], "in quotes"),
        ("PANEL_DOMAIN=panel.example.test\r\n", ["PANEL_DOMAIN"], "carriage return"),
        ("PANEL_DOMAIN=a.test\nPANEL_DOMAIN=b.test\n", ["PANEL_DOMAIN"], "on 2 lines"),
        ("export PANEL_DOMAIN=panel.example.test\n", ["PANEL_DOMAIN"], "export"),
        ("  PANEL_DOMAIN=panel.example.test\n", ["PANEL_DOMAIN"], "leading spaces"),
        ("PANEL_DOMAIN=panel.example.test # the test panel\n", ["PANEL_DOMAIN"], "comment after the value"),
        ("PANEL_DOMAIN=panel.example.test\t# tab\n", ["PANEL_DOMAIN"], "comment after the value"),
        ("PANEL_DOMAIN=panel'example.test\n", ["PANEL_DOMAIN"], "unmatched quote"),
        ("OTHER=1\n", ["PANEL_DOMAIN"], "missing or empty"),
        ("PANEL_LOCAL_PORT=abc\n", ["PANEL_LOCAL_PORT", "8090"], "not a port number"),
        ("PANEL_LOCAL_PORT=80\n", ["PANEL_LOCAL_PORT", "8090"], "not a port number"),
        ("PANEL_LOCAL_PORT=70000\n", ["PANEL_LOCAL_PORT", "8090"], "not a port number"),
        ("PANEL_LOCAL_PORT=8090 # default\n", ["PANEL_LOCAL_PORT", "8090"], "comment after the value"),
    ],
    ids=[
        "double-quotes",
        "single-quotes",
        "crlf",
        "twice",
        "export",
        "leading-spaces",
        "inline-comment",
        "inline-comment-tab",
        "unmatched-quote",
        "missing-no-default",
        "port-letters",
        "port-too-low",
        "port-too-high",
        "port-inline-comment",
    ],
)
def test_env_value_stops_instead_of_guessing(deploy, text, args, reason):
    write_env(deploy, text)
    result = run(deploy / "scripts" / "env-value.sh", *args)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith(f"STOP: {args[0]} in ")
    assert reason in result.stderr


@pytest.mark.parametrize("name", ["DJANGO_SECRET_KEY", "PANEL_PROXY_SECRET"])
def test_env_value_never_reads_another_name(deploy, name):
    write_env(deploy, f"{name}=not-for-printing\n")
    result = run(deploy / "scripts" / "env-value.sh", name)
    assert result.returncode == 2
    assert "not-for-printing" not in result.stdout + result.stderr


def test_the_runbook_reads_only_public_names_with_env_value_and_never_sources_the_env_file():
    """Rehearsal BUG-1: the runbook called env-value.sh with names it refuses (exit 2 at the hop-secret steps)."""
    import re

    runbook = (REPO / "deploy" / "RUNBOOK-shared-server.md").read_text()
    called = set(re.findall(r"env-value\.sh ([A-Z_]+)", runbook))
    assert called and called <= {"PANEL_DOMAIN", "PANEL_LOCAL_PORT", "HOOKS_DOMAIN", "REGISTRY_DOMAIN"}
    assert ". deploy/.env" not in runbook


def test_a_stop_never_shows_the_value(deploy):
    write_env(deploy, "PANEL_DOMAIN=sentinel-value-1234 # comment\n")
    result = run(deploy / "scripts" / "env-value.sh", "PANEL_DOMAIN")
    assert result.returncode == 1
    assert "sentinel-value-1234" not in result.stdout + result.stderr


# --- check-env.sh --------------------------------------------------------------------------------------------------


def mirror_secret() -> tuple[str, str]:
    """A throwaway mirror password and its bcrypt hash, made at run time (as generate-secrets.sh makes them)."""
    import bcrypt

    password = secrets.token_urlsafe(32)
    return password, bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()


def valid_env() -> dict[str, str]:
    """A complete env file's settings with throwaway values made at run time (none is committed)."""
    mirror_password, mirror_hash = mirror_secret()
    return {
        "REGISTRY_MIRROR_PASSWORD": mirror_password,
        "REGISTRY_MIRROR_HTPASSWD_HASH": f"'{mirror_hash}'",
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(48),
        "DATA_KEK": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "DATA_KEK_ID": "1",
        "SSH_KEK": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "SIGN_KEK": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "POSTGRES_PASSWORD": secrets.token_hex(16),
        "POSTGRES_APP_PASSWORD": secrets.token_hex(16),
        "PANEL_DOMAIN": "panel.example.test",
        "HOOKS_DOMAIN": "hooks.panel.example.test",
        "REGISTRY_DOMAIN": "registry.panel.example.test",
        "EMAIL_HOST": "smtp.example.test",
        "EMAIL_HOST_USER": "panel@example.test",
        "EMAIL_HOST_PASSWORD": secrets.token_hex(12),
        "DEFAULT_FROM_EMAIL": "panel@example.test",
        "RELEASES_GITHUB_REPO": "example/platform",
        # a well-formed bot token built at run time (all ones as the bot id), and a fake chat
        "TELEGRAM_BOT_TOKEN": "1" * 9 + ":" + secrets.token_urlsafe(30)[:40],
        "TELEGRAM_CHAT_ID": "-1001",
    }


def env_text(values: dict[str, str], extra: str = "") -> str:
    return "# a comment line\n" + "".join(f"{k}={v}\n" for k, v in values.items()) + extra


def check_env(deploy, text: str) -> subprocess.CompletedProcess[str]:
    write_env(deploy, text)
    return run(deploy / "scripts" / "check-env.sh")


def test_check_env_accepts_a_complete_file(deploy):
    result = check_env(deploy, env_text(valid_env()))
    assert result.returncode == 0, result.stdout
    assert "OK:" in result.stdout


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("", "HOOKS_DOMAIN is empty"),
        ("https://hooks.example.test", "HOOKS_DOMAIN must be a lowercase hostname"),
        ("panel.example.test", "HOOKS_DOMAIN must differ from PANEL_DOMAIN"),
    ],
)
def test_check_env_requires_a_separate_hooks_domain(deploy, value, reason):
    values = valid_env()
    values["HOOKS_DOMAIN"] = value
    result = check_env(deploy, env_text(values))
    assert result.returncode != 0 and reason in result.stdout


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("", "REGISTRY_DOMAIN is empty"),
        ("https://registry.example.test", "REGISTRY_DOMAIN must be a lowercase hostname"),
        ("registry.example.test:443", "REGISTRY_DOMAIN must be a lowercase hostname"),
        ("panel.example.test", "REGISTRY_DOMAIN must differ from PANEL_DOMAIN and HOOKS_DOMAIN"),
        ("hooks.panel.example.test", "REGISTRY_DOMAIN must differ from PANEL_DOMAIN and HOOKS_DOMAIN"),
    ],
)
def test_check_env_requires_a_separate_registry_domain(deploy, value, reason):
    values = valid_env()
    values["REGISTRY_DOMAIN"] = value
    result = check_env(deploy, env_text(values))
    assert result.returncode != 0 and reason in result.stdout


def test_check_env_reports_a_missing_registry_domain_line(deploy):
    values = valid_env()
    del values["REGISTRY_DOMAIN"]
    result = check_env(deploy, env_text(values))
    assert result.returncode != 0 and "REGISTRY_DOMAIN is missing from the file" in result.stdout


def test_check_env_still_accepts_a_quoted_password_with_a_dollar(deploy):
    values = valid_env()
    values["EMAIL_HOST_PASSWORD"] = "'pa$$ word #1'"
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda v: v.update(PANEL_DOMAIN='"panel.example.test"'), "PANEL_DOMAIN is written in quotes"),
        (lambda v: v.update(PANEL_LOCAL_PORT="'8091'"), "PANEL_LOCAL_PORT is written in quotes"),
        (lambda v: v.update(EMAIL_HOST="smtp.example.test # the relay"), "EMAIL_HOST has a comment after the value"),
        (lambda v: v.update(EMAIL_HOST="smtp.example.test\r"), "EMAIL_HOST ends in a carriage return"),
        (lambda v: v.update(PANEL_MODE="prox'y"), "PANEL_MODE has an unmatched quote"),
    ],
    ids=["quoted-domain", "quoted-port", "inline-comment", "crlf", "unmatched-quote"],
)
def test_check_env_reports_what_the_runbook_would_stop_on(deploy, change, reason):
    values = valid_env()
    change(values)
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1
    assert f"FIX: {reason}" in result.stdout


@pytest.mark.parametrize("name", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"])
def test_check_env_requires_the_telegram_bot_and_chat(deploy, name):
    values = valid_env()
    del values[name]
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and f"FIX: {name} is missing" in result.stdout


@pytest.mark.parametrize(
    ("name", "bad"),
    [("TELEGRAM_BOT_TOKEN", "no-colon-sentinel-value-0123456789abc"), ("TELEGRAM_CHAT_ID", "sentinel chat")],
)
def test_check_env_reports_a_malformed_telegram_setting_without_printing_it(deploy, name, bad):
    values = valid_env()
    good_token = values["TELEGRAM_BOT_TOKEN"]
    values[name] = bad
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and f"FIX: {name}" in result.stdout
    assert "sentinel" not in result.stdout + result.stderr
    assert good_token.split(":")[1] not in result.stdout + result.stderr


# The vector's TEST key (tests/remote/vectors/deploy_frame/allowed_signers): public, and never a real release key.
SIGNERS = (
    'edtech-release namespaces="edtech-release-v1" ssh-ed25519 '
    "AAAAC3NzaC1lZDI1NTE5AAAAIKiQxuHpUT4dYYVECKqPK5UpkJDk7k94sZOwdSeO38c+"
)


def test_check_env_accepts_the_release_key_in_single_quotes_and_notes_its_absence(deploy):
    values = valid_env()
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0 and "NOTE: RELEASE_SIGNERS is empty" in result.stdout
    values["RELEASE_SIGNERS"] = f"'{SIGNERS}'"
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0, result.stdout
    assert "RELEASE_SIGNERS" not in result.stdout


@pytest.mark.parametrize(
    "bad",
    [
        f'"{SIGNERS}"',  # double quotes around a value that holds double quotes: an unmatched quote
        SIGNERS,  # unquoted: compose and the reader disagree on the inner quotes
        "'" + SIGNERS.replace("edtech-release-v1", "file") + "'",
        "'" + SIGNERS.replace("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5", "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQ") + "'",
        "'" + SIGNERS + " sentinel-comment'",
        "'sentinel-not-a-key'",
    ],
)
def test_check_env_refuses_a_malformed_release_key_without_printing_it(deploy, bad):
    values = valid_env()
    values["RELEASE_SIGNERS"] = bad
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and "FIX: RELEASE_SIGNERS" in result.stdout
    assert "sentinel" not in result.stdout + result.stderr


def test_check_env_reports_a_line_written_twice_once_and_not_as_missing(deploy):
    values = valid_env()
    secret = values["DJANGO_SECRET_KEY"]
    result = check_env(deploy, env_text(values, extra=f"DJANGO_SECRET_KEY={secret}\n"))
    assert result.returncode == 1
    assert "FIX: DJANGO_SECRET_KEY is written on 2 lines" in result.stdout
    assert "DJANGO_SECRET_KEY is missing" not in result.stdout
    assert secret not in result.stdout + result.stderr


def test_check_env_reports_an_exported_line(deploy):
    values = valid_env()
    result = check_env(deploy, env_text(values, extra="export PANEL_MODE=proxy\n"))
    assert result.returncode == 1
    assert 'FIX: PANEL_MODE is written with leading spaces or "export"' in result.stdout


def test_check_env_allows_self_update_only_with_the_hosts_folders(deploy):
    """Decision 53. The folders' path is rewritten in the copy: the script itself has no test switch."""
    values = valid_env()
    script = deploy / "scripts" / "check-env.sh"
    folders = deploy.parent / "cp-update"
    script.write_text(script.read_text().replace("/var/lib/cp-update", str(folders)))
    values["PANEL_SELF_UPDATE"] = "false"
    assert check_env(deploy, env_text(values)).returncode == 0
    values["PANEL_SELF_UPDATE"] = "yes"
    assert "FIX: PANEL_SELF_UPDATE must be" in check_env(deploy, env_text(values)).stdout
    values["PANEL_SELF_UPDATE"] = "true"
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and "install-cp-update.sh" in result.stdout
    for name in ("inbox", "outbox"):
        (folders / name).mkdir(parents=True)
    assert check_env(deploy, env_text(values)).returncode == 0


# --- backup.sh: PANEL_MODE ---------------------------------------------------------------------------------------


@pytest.fixture
def backup(deploy, tmp_path):
    """backup.sh with stub docker (records its arguments, then fails like a stopped database) and flock."""
    (deploy / "compose.prod.yml").write_text("services: {}\n")
    (deploy / "compose.proxy.yml").write_text("services: {}\n")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    calls = tmp_path / "docker-calls"
    (stubs / "docker").write_text(f'#!/bin/sh\necho "$*" >> "{calls}"\nexit 1\n')
    (stubs / "flock").write_text("#!/bin/sh\nexit 0\n")
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    env = dict(os.environ, PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}", BACKUP_DIR=str(tmp_path / "backups"))
    env["BACKUP_MARK_TIMEOUT"] = "3"

    def go(text: str) -> tuple[subprocess.CompletedProcess[str], str]:
        write_env(deploy, text)
        result = run(deploy / "scripts" / "backup.sh", env=env)
        return result, calls.read_text() if calls.exists() else ""

    return go


@pytest.mark.parametrize("panel", ["up", "stopped", "hangs"])
def test_a_verified_backup_is_marked_in_the_panel_and_is_good_without_the_mark(backup, tmp_path, panel):
    calls, listing = tmp_path / "docker-calls", "TABLE DATA public audit_auditevent"
    answer = {"up": "exit 0", "stopped": "exit 1", "hangs": "trap '' TERM; while :; do sleep 1; done"}[panel]
    if not shutil.which("timeout"):  # macOS has none; CI and the servers do
        if panel in ("hangs",):
            pytest.skip("needs coreutils timeout")
        (tmp_path / "bin" / "timeout").write_text('#!/bin/sh\nshift 3\nexec "$@"\n')
        (tmp_path / "bin" / "timeout").chmod(0o755)
    (tmp_path / "bin" / "docker").write_text(
        f'#!/bin/sh\necho "$*" >> "{calls}"\n'
        f'case "$*" in *panel_backup_done*) {answer} ;; *pg_dump*) echo dump ;; *--list*) echo "{listing}" ;; esac\n'
    )
    result, made = backup("PANEL_MODE=proxy\n")
    assert result.returncode == 0 and result.stdout.strip().splitlines()[-1].startswith("backup: OK ")
    assert made.strip().endswith("compose.proxy.yml exec -T backend python manage.py panel_backup_done")
    assert ("could not be told" in result.stderr) is (panel not in ("up",))


def test_a_backup_that_failed_is_not_marked(backup):
    result, calls = backup("OTHER=1\n")
    assert result.returncode == 3 and "panel_backup_done" not in calls


@pytest.mark.parametrize(
    ("line", "uses_proxy_file"),
    [("", False), ("PANEL_MODE=standalone\n", False), ("PANEL_MODE=proxy\n", True), ('PANEL_MODE="proxy"\n', True)],
    ids=["unset", "standalone", "proxy", "proxy-quoted"],
)
def test_backup_reads_panel_mode(backup, line, uses_proxy_file):
    result, calls = backup("OTHER=1\n" + line)
    # Past the configuration: the stub docker fails as a stopped database would (exit 3), so the mode was accepted.
    assert result.returncode == 3, result.stdout
    assert ("compose.proxy.yml" in calls) is uses_proxy_file


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("export PANEL_MODE=proxy\n", 'leading spaces or "export"'),
        ("  PANEL_MODE=proxy\n", 'leading spaces or "export"'),
        ("PANEL_MODE=proxy # shared server\n", "comment after the value"),
        ("PANEL_MODE=proxy\r\n", "carriage return"),
        ("PANEL_MODE=proxy\nPANEL_MODE=standalone\n", "on 2 lines"),
        ("PANEL_MODE=shared\n", "must be empty, standalone or proxy"),
    ],
    ids=["export", "leading-spaces", "inline-comment", "crlf", "twice", "unknown-mode"],
)
def test_backup_refuses_a_panel_mode_it_could_misread(backup, line, reason):
    result, calls = backup(line)
    assert result.returncode == 2
    assert result.stdout.strip().splitlines()[-1].startswith("backup: FAILED: PANEL_MODE")
    assert reason in result.stdout
    assert calls == ""


# --- SMTP and Telegram: what production reads is in the template and checked ------------------------------------------


@pytest.mark.parametrize(
    ("name", "bad", "reason"),
    [
        ("EMAIL_PORT", "sentinel", "EMAIL_PORT must be a port number"),
        ("EMAIL_PORT", "70000", "EMAIL_PORT must be a port number"),
        ("EMAIL_PORT", "0587", "EMAIL_PORT must be a port number"),
        ("EMAIL_USE_TLS", "starttls", "EMAIL_USE_TLS must be true or false"),
        ("DEFAULT_FROM_EMAIL", "sentinel-from", "DEFAULT_FROM_EMAIL must be an address"),
        ("DEFAULT_FROM_EMAIL", "sentinel@localhost", "DEFAULT_FROM_EMAIL must be an address"),
        ("DEFAULT_FROM_EMAIL", "'Sentinel <sentinel@example.test'", "DEFAULT_FROM_EMAIL must be an address"),
    ],
)
def test_check_env_reports_an_smtp_setting_django_would_refuse_without_printing_it(deploy, name, bad, reason):
    values = valid_env()
    values[name] = bad
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and f"FIX: {reason}" in result.stdout
    assert bad.strip("'") not in result.stdout.replace(reason, "")


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EMAIL_PORT", "465"),
        ("EMAIL_PORT", ""),
        ("EMAIL_USE_TLS", "True"),
        ("EMAIL_USE_TLS", ""),
        ("DEFAULT_FROM_EMAIL", "'Control plane <panel@mail.example.test>'"),
    ],
)
def test_check_env_accepts_well_formed_smtp_settings(deploy, name, value):
    values = valid_env()
    values[name] = value
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0, result.stdout


def test_check_env_notes_smtp_without_tls(deploy):
    values = valid_env()
    values["EMAIL_USE_TLS"] = "false"
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0 and "NOTE: EMAIL_USE_TLS is off" in result.stdout


@pytest.mark.parametrize("name", ["EMAIL_HOST", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD", "DEFAULT_FROM_EMAIL"])
def test_check_env_requires_the_smtp_settings(deploy, name):
    values = valid_env()
    values[name] = ""
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and f"FIX: {name} is empty" in result.stdout


def test_every_variable_the_production_compose_file_reads_is_in_the_template():
    import re

    compose = (REPO / "deploy" / "compose.prod.yml").read_text()
    template = (REPO / "deploy" / "env.example").read_text()
    read = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", compose))
    listed = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", template, flags=re.M))
    assert read - listed == set()
    # the SMTP and Telegram settings production needs reach the backend services
    for name in (
        "EMAIL_HOST",
        "EMAIL_PORT",
        "EMAIL_HOST_USER",
        "EMAIL_HOST_PASSWORD",
        "EMAIL_USE_TLS",
        "DEFAULT_FROM_EMAIL",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    ):
        assert f"  {name}: ${{{name}:-}}" in compose and name in listed, name


def _backend_healthcheck() -> str:
    """The backend's healthcheck program from compose.prod.yml (a folded `>-` block: lines joined with spaces)."""
    lines = (REPO / "deploy" / "compose.prod.yml").read_text().splitlines()
    start = lines.index("  backend:")
    check = next(i for i in range(start, len(lines)) if lines[i].strip() == "healthcheck:")
    at = next(i for i in range(check, len(lines)) if lines[i].strip() == "- >-") + 1
    end = next(i for i in range(at, len(lines)) if lines[i].strip().startswith("interval:"))
    return " ".join(line.strip() for line in lines[at:end])


def test_the_backend_healthcheck_sends_the_panels_name_only(monkeypatch):
    # DJANGO_ALLOWED_HOSTS is "<panel>,<hooks>": the whole value is not a valid Host header, and Django answers 400.
    import urllib.request

    seen = {}

    class Answer:
        status = 200

    def urlopen(request, timeout):
        seen["host"], seen["proto"] = request.get_header("Host"), request.get_header("X-forwarded-proto")
        return Answer()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", "panel.example.test,hooks.panel.example.test")
    with pytest.raises(SystemExit) as done:
        exec(compile(_backend_healthcheck(), "healthcheck", "exec"), {})  # noqa: S102 (the repository's own file)
    assert done.value.code == 0
    assert seen == {"host": "panel.example.test", "proto": "https"}
