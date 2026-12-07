"""Where SSH_KEK lives (ARCHITECTURE.md §9; design/phase-3.md §2.1): only in the ssh-worker, which holds SSH_KEK and
the database only. web, worker and beat run without SSH_KEK; the ssh-worker runs without DATA_KEK, the Django secret
key, SMTP, Telegram or GitHub credentials, and production refuses it any of them; the install scripts generate SSH_KEK
and check it; the compose files hand it to the ssh-worker alone, whose queue is the only one that runs SSH tasks."""

from __future__ import annotations

import base64
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from config.celery import app
from tests.test_deploy_env_scripts import check_env, env_text, valid_env
from tests.test_settings_environments import GOOD_BOT, GOOD_CHAT, GOOD_KEK, GOOD_KEY

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
BASH = shutil.which("bash")
PROBE = (
    "import django; django.setup(); from django.conf import settings as s; "
    "from vault import services as v; print(repr(s.SSH_KEK), v.ssh_kek_configured())"
)
WORKER_PROBE = (
    "import django; django.setup(); from django.conf import settings as s; from django.core import checks; "
    "from vault import services as v; errors = [e.id for e in checks.run_checks() if e.id.startswith('vault.')]; "
    "print(v.ssh_kek_configured(), repr(s.DATA_KEK), len(s.SECRET_KEY) >= 50, errors)"
)
SETS_SSH_KEK = re.compile(r"^\s+SSH_KEK:", re.M)  # an environment entry, not a comment that names it
DEV_PLACEHOLDER = base64.urlsafe_b64encode(b"dev-only-placeholder-not-a-key!!").decode()


def _prod(**env):
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "POSTGRES_", "DATA_KEK", "SSH_KEK"))}
    clean.update(
        DJANGO_SETTINGS_MODULE="config.settings.prod",
        DJANGO_SECRET_KEY=GOOD_KEY,
        DJANGO_ALLOWED_HOSTS="cp.example.test",
        POSTGRES_PASSWORD="unused",
        DATA_KEK=GOOD_KEK,
        TELEGRAM_BOT_TOKEN=GOOD_BOT,
        TELEGRAM_CHAT_ID=GOOD_CHAT,
    )
    clean.update(env)
    return subprocess.run(
        [sys.executable, "-W", "ignore", "-c", PROBE],
        cwd=BACKEND,
        env=clean,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_web_and_worker_settings_start_without_ssh_kek():
    result = _prod()
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "'' False"


def _ssh_worker(probe: str = WORKER_PROBE, **env):
    """The ssh-worker's environment in deploy/compose.prod.yml: SSH_KEK, the database, the broker, the hosts."""
    drop = ("DJANGO_", "POSTGRES_", "DATA_KEK", "SSH_KEK", "TELEGRAM_", "EMAIL_", "RELEASES_GITHUB")
    clean = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    clean.update(
        DJANGO_SETTINGS_MODULE="config.settings.prod",
        DJANGO_ALLOWED_HOSTS="cp.example.test",
        POSTGRES_PASSWORD="unused",
        SSH_KEK=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
    )
    clean.update({k: v for k, v in env.items() if v is not None})
    for name in [k for k, v in env.items() if v is None]:
        clean.pop(name, None)
    return subprocess.run(
        [sys.executable, "-W", "ignore", "-c", probe],
        cwd=BACKEND,
        env=clean,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_the_ssh_worker_starts_with_ssh_kek_and_the_database_only():
    result = _ssh_worker()
    assert result.returncode == 0, result.stderr
    # SSH_KEK usable, no DATA_KEK, a random secret key of its own, and the vault checks pass (no vault.E001)
    assert result.stdout.strip() == "True '' True []"


@pytest.mark.parametrize(
    "name",
    [
        "DATA_KEK",
        "DATA_KEK_RETIRED",
        "DJANGO_SECRET_KEY",
        "EMAIL_HOST_PASSWORD",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "RELEASES_GITHUB_TOKEN",
    ],
)
def test_production_refuses_an_ssh_worker_that_holds_anything_else(name):
    values = {"DATA_KEK": GOOD_KEK, "DATA_KEK_RETIRED": f"1:{GOOD_KEK}", "DJANGO_SECRET_KEY": GOOD_KEY}
    values |= {"TELEGRAM_BOT_TOKEN": GOOD_BOT, "TELEGRAM_CHAT_ID": GOOD_CHAT}
    value = values.get(name, "x" * 24)
    result = _ssh_worker(**{name: value})
    assert result.returncode != 0 and f"the ssh-worker (SSH_KEK set) must not have: {name}" in result.stderr
    assert value not in result.stderr


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (DEV_PLACEHOLDER, "SSH_KEK must not use a dev placeholder"),
        ("not-base64!", "SSH_KEK must be urlsafe base64"),
        (base64.urlsafe_b64encode(b"short").decode(), "SSH_KEK must decode to exactly 32 bytes"),
    ],
    ids=["placeholder", "malformed", "short"],
)
def test_production_refuses_a_bad_ssh_kek_without_printing_it(value, message):
    result = _ssh_worker(SSH_KEK=value)
    assert result.returncode != 0 and message in result.stderr
    assert value not in result.stderr


def test_the_web_and_worker_settings_still_need_data_kek_and_telegram():
    assert _prod(DATA_KEK="").returncode != 0
    assert _prod(TELEGRAM_BOT_TOKEN="").returncode != 0


def test_the_vault_check_reports_a_malformed_ssh_kek(settings):
    from vault.checks import check_ssh_kek

    settings.SSH_KEK = ""
    assert check_ssh_kek() == []
    settings.SSH_KEK = "not-a-key"
    (error,) = check_ssh_kek()
    assert error.id == "vault.E002" and "not-a-key" not in error.msg


def test_ssh_tasks_go_to_the_ssh_queue_and_nothing_else_does():
    router = app.amqp.router
    assert router.route({}, "remote.tasks.anything")["queue"].name == "ssh"
    assert router.route({}, "fleet.tasks.destroy_expired_bootstrap_keys")["queue"].name == "celery"


def _service(compose: str, name: str) -> str:
    """The text of one service block of a compose file (from its key to the next service at the same indent)."""
    match = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [a-z][a-z-]*:\n|^[a-z]|\Z)", compose, re.M | re.S)
    assert match, name
    return match.group(1)


def test_only_the_ssh_worker_gets_ssh_kek_in_production():
    compose = (REPO / "deploy" / "compose.prod.yml").read_text()
    anchors = compose.split("\nservices:\n", 1)[0]
    assert not SETS_SSH_KEK.search(anchors)  # not in x-backend-env: backend, worker, beat and migrate never get it
    worker = _service(compose, "ssh-worker")
    assert "SSH_KEK: ${SSH_KEK:?" in worker and '"-Q", "ssh"' in worker
    assert "*backend_env" not in worker  # its own list: SSH_KEK and the database only (ARCHITECTURE.md §9)
    for name in ("DATA_KEK", "DJANGO_SECRET_KEY", "EMAIL_", "TELEGRAM_", "RELEASES_GITHUB_TOKEN"):
        assert not re.search(rf"^\s+{name}", worker, re.M), name
    for name in ("backend", "worker", "beat", "migrate", "edge", "spa", "postgres", "redis"):
        assert not SETS_SSH_KEK.search(_service(compose, name)), name
    assert '"-Q", "celery"' in _service(compose, "worker")


def test_only_the_ssh_worker_gets_ssh_kek_in_development():
    compose = (REPO / "docker-compose.dev.yml").read_text()
    anchor = compose.split("\nservices:\n", 1)[0]
    assert 'SSH_KEK: ""' in anchor  # every backend service, even when .env sets it
    worker = _service(compose, "ssh-worker")
    assert "SSH_KEK: ${SSH_KEK:-}" in worker
    for name in ("DATA_KEK", "DATA_KEK_RETIRED", "EMAIL_HOST_PASSWORD", "TELEGRAM_BOT_TOKEN", "RELEASES_GITHUB_TOKEN"):
        assert f'{name}: ""' in worker, name  # emptied: .env must not reach it
    assert '"-Q", "ssh"' in _service(compose, "ssh-worker") and '"-Q", "celery"' in _service(compose, "worker")


def test_the_templates_list_ssh_kek_empty():
    assert re.search(r"^SSH_KEK=$", (REPO / "deploy" / "env.example").read_text(), re.M)
    assert re.search(r"^# SSH_KEK=$", (REPO / ".env.example").read_text(), re.M)


@pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")
def test_generate_secrets_makes_an_ssh_kek_unlike_the_data_kek(tmp_path):
    shutil.copytree(REPO / "deploy" / "scripts", tmp_path / "deploy" / "scripts")
    shutil.copy(REPO / "deploy" / "env.example", tmp_path / "deploy" / "env.example")
    result = subprocess.run(
        [BASH, str(tmp_path / "deploy" / "scripts" / "generate-secrets.sh")],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    text = (tmp_path / "deploy" / ".env").read_text()
    ssh_kek = re.search(r"^SSH_KEK=(.*)$", text, re.M).group(1)
    data_kek = re.search(r"^DATA_KEK=(.*)$", text, re.M).group(1)
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}=", ssh_kek) and ssh_kek not in (data_kek,)
    assert ssh_kek not in result.stdout + result.stderr and "SSH_KEK" in result.stdout


@pytest.fixture
def deploy(tmp_path):
    target = tmp_path / "deploy"
    shutil.copytree(REPO / "deploy" / "scripts", target / "scripts")
    return target


@pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda v: v.pop("SSH_KEK"), "SSH_KEK is missing from the file"),
        (lambda v: v.update(SSH_KEK=""), "SSH_KEK is empty"),
        (lambda v: v.update(SSH_KEK="short"), "SSH_KEK is not 32 bytes of urlsafe base64"),
        (lambda v: v.update(SSH_KEK=v["DATA_KEK"]), "SSH_KEK must differ from DATA_KEK"),
    ],
    ids=["missing", "empty", "malformed", "same-as-data-kek"],
)
def test_check_env_requires_a_separate_ssh_kek_without_printing_it(deploy, change, reason):
    values = valid_env()
    change(values)
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and f"FIX: {reason}" in result.stdout
    if values.get("SSH_KEK"):
        assert values["SSH_KEK"] not in result.stdout + result.stderr
