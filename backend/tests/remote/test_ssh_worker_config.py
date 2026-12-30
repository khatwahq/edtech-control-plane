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


MIRROR_ENV = ("GHCR_", "REGISTRY_MIRROR_", "PANEL_SERVICE")


def _prod(**env):
    drop = ("DJANGO_", "POSTGRES_", "DATA_KEK", "SSH_KEK", *MIRROR_ENV)
    clean = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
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
    drop = ("DJANGO_", "POSTGRES_", "DATA_KEK", "SSH_KEK", "TELEGRAM_", "EMAIL_", "RELEASES_GITHUB", *MIRROR_ENV)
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
        "GHCR_USERNAME",
        "GHCR_TOKEN",
        "REGISTRY_MIRROR_PASSWORD",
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


# --- the GHCR mirror's credentials: the default worker only (decision 34) --------------------------------------------

MIRROR_VALUES = {
    "GHCR_USERNAME": "sentinel-ghcr-user",
    "GHCR_TOKEN": "sentinelghcrtoken" + "0" * 24,
    "REGISTRY_MIRROR_PASSWORD": "sentinel-mirror-password-" + "x" * 18,
}
SENTINEL_HASH = "$2b$06$" + "S" * 53


def test_the_worker_starts_with_the_mirror_credentials():
    result = _prod(PANEL_SERVICE="worker", **MIRROR_VALUES)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", sorted(MIRROR_VALUES))
def test_production_refuses_the_mirror_credentials_outside_the_worker(name):
    result = _prod(**{name: MIRROR_VALUES[name]})  # web, beat or migrate: no PANEL_SERVICE
    assert result.returncode != 0 and f"only the worker (PANEL_SERVICE=worker) may have: {name}" in result.stderr
    assert MIRROR_VALUES[name] not in result.stderr


def test_production_refuses_an_unknown_service_name_and_a_worker_with_ssh_kek():
    result = _prod(PANEL_SERVICE="web")
    assert result.returncode != 0 and "PANEL_SERVICE must be empty, worker or signer" in result.stderr
    result = _ssh_worker(PANEL_SERVICE="worker")
    assert result.returncode != 0 and "PANEL_SERVICE=worker is the default worker" in result.stderr


def test_the_mirror_hash_is_for_the_ssh_worker_only():
    assert _ssh_worker(REGISTRY_MIRROR_HTPASSWD_HASH=SENTINEL_HASH).returncode == 0
    for result in (
        _prod(REGISTRY_MIRROR_HTPASSWD_HASH=SENTINEL_HASH),
        _prod(PANEL_SERVICE="worker", REGISTRY_MIRROR_HTPASSWD_HASH=SENTINEL_HASH),
    ):
        assert result.returncode != 0 and "REGISTRY_MIRROR_HTPASSWD_HASH is for the ssh-worker" in result.stderr
        assert SENTINEL_HASH not in result.stderr


# --- the brand-edit bot's token (W-2): the default worker only --------------------------------------------------------

BRAND_TOKEN = "sentinelbrandtoken" + "0" * 24


def test_the_worker_starts_with_the_brand_edit_token():
    result = _prod(PANEL_SERVICE="worker", BRAND_EDIT_GITHUB_TOKEN=BRAND_TOKEN)
    assert result.returncode == 0, result.stderr


def test_production_refuses_the_brand_edit_token_outside_the_worker():
    for result in (_prod(BRAND_EDIT_GITHUB_TOKEN=BRAND_TOKEN), _ssh_worker(BRAND_EDIT_GITHUB_TOKEN=BRAND_TOKEN)):
        assert result.returncode != 0
        assert "BRAND_EDIT_GITHUB_TOKEN" in result.stderr and BRAND_TOKEN not in result.stderr


@pytest.mark.parametrize(
    "name", ["CONTABO_CLIENT_ID", "CONTABO_CLIENT_SECRET", "CONTABO_API_USER", "CONTABO_API_PASSWORD"]
)
def test_only_the_worker_may_hold_a_contabo_credential(name):
    """Decision 49: web, beat and the ssh-worker are refused one; the message never carries the value."""
    value = "fake-contabo-value"
    assert _prod(PANEL_SERVICE="worker", **{name: value}).returncode == 0
    for result in (_prod(**{name: value}), _ssh_worker(**{name: value})):
        assert result.returncode != 0
        assert name in result.stderr and value not in result.stderr


# --- the hosted-video service's account credential: the ssh-worker only (remote.vstream) ------------------------------

VIDEO_CREDENTIAL = "a-made-up-account-credential"
SETS_VIDEO_CREDENTIAL = re.compile(r"^\s+VSTREAM_ADMIN_KEY:", re.M)


def test_only_the_ssh_worker_starts_with_the_video_service_credential():
    """It can delete every client's library, so web (and beat, migrate), the default worker and the signer refuse it."""
    held = {"VSTREAM_ADMIN_KEY": VIDEO_CREDENTIAL}
    assert _ssh_worker(**held).returncode == 0
    signer = {"PANEL_SERVICE": "signer", "SSH_KEK": None, "SIGN_KEK": GOOD_KEK}
    assert _ssh_worker(**signer).returncode == 0
    for result in (_prod(**held), _prod(PANEL_SERVICE="worker", **held), _ssh_worker(**signer, **held)):
        assert result.returncode != 0
        assert "only the ssh-worker (SSH_KEK set) may have: VSTREAM_ADMIN_KEY" in result.stderr
        assert VIDEO_CREDENTIAL not in result.stderr


def test_the_compose_files_give_the_video_credential_to_the_ssh_worker_alone():
    for name in ("deploy/compose.prod.yml", "deploy/compose.proxy.yml", "deploy/compose.selfupdate.yml"):
        compose = (REPO / name).read_text()
        count = 1 if name.endswith("prod.yml") else 0
        assert len(SETS_VIDEO_CREDENTIAL.findall(compose)) == compose.count("VSTREAM_ADMIN_KEY") / 2 == count, name
    compose = (REPO / "deploy" / "compose.prod.yml").read_text()
    worker = _service(compose, "ssh-worker")
    assert "VSTREAM_ADMIN_KEY: ${VSTREAM_ADMIN_KEY:-}" in worker
    for switch in ("VIDEO_BILLING_ENABLED", "VIDEO_LIBRARY_ENABLED"):  # the claim checks both again
        assert (
            f"{switch}: ${{{switch}:-}}" in worker and f"{switch}: ${{{switch}:-}}" in compose.split("\nservices:")[0]
        )

    dev = (REPO / "docker-compose.dev.yml").read_text()
    assert 'VSTREAM_ADMIN_KEY: ""' in dev.split("\nservices:\n", 1)[0]
    assert "VSTREAM_ADMIN_KEY: ${VSTREAM_ADMIN_KEY:-}" in _service(dev, "ssh-worker")
    assert 'VSTREAM_ADMIN_KEY: ""' in _service(dev, "signer")  # its environment is its own: .env must not reach it


def test_the_video_credential_is_in_no_setting_and_read_in_one_place():
    named = {
        str(path.relative_to(BACKEND))
        for path in BACKEND.rglob("*.py")
        if "tests" not in path.relative_to(BACKEND).parts and "VSTREAM_ADMIN_KEY" in path.read_text(encoding="utf-8")
    }
    assert named == {"remote/vstream.py", "config/settings/base.py", "config/settings/prod.py"}
    for line in (BACKEND / "config/settings/base.py").read_text().splitlines():
        assert "VSTREAM_ADMIN_KEY" not in line or line.startswith("#")
