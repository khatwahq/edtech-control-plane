"""S-V2 (design/signer.md §8): SIGN_KEK exists in the signer only. Production settings start the signer with SIGN_KEK
and the database only and refuse it anything else; every other service refuses SIGN_KEK; the rendered compose
environments give it to the signer alone, on its own queue, with no egress; the install scripts generate, check and add
it. Every value here is made at run time; none is printed by the code under test."""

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
from tests.test_deploy_env_scripts import check_env, env_text, valid_env, write_env
from tests.test_settings_environments import GOOD_BOT, GOOD_CHAT, GOOD_KEK, GOOD_KEY

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
BASH = shutil.which("bash")
PROBE = (
    "import django; django.setup(); from django.conf import settings as s; "
    "from features import signer; print(signer.sign_kek_configured(), repr(s.DATA_KEK), len(s.SECRET_KEY) >= 50)"
)
SETS_SIGN_KEK = re.compile(r"^\s+SIGN_KEK:", re.M)
SERVICES = ("backend", "worker", "ssh-worker", "beat", "migrate", "edge", "spa", "zot", "postgres", "redis")


def kek() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def _run(env: dict) -> subprocess.CompletedProcess[str]:
    drop = ("DJANGO_", "POSTGRES_", "DATA_KEK", "SSH_KEK", "SIGN_KEK", "TELEGRAM_", "EMAIL_", "RELEASES_GITHUB")
    drop += ("GHCR_", "REGISTRY_MIRROR_", "PANEL_SERVICE", "FEATURES_HOLD")
    clean = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    clean.update({k: v for k, v in env.items() if v is not None})
    return subprocess.run(
        [sys.executable, "-W", "ignore", "-c", PROBE],
        cwd=BACKEND,
        env=clean,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _signer(**env):
    """The signer's environment in deploy/compose.prod.yml: SIGN_KEK, the database, the broker, the hosts."""
    base = {
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        "DJANGO_ALLOWED_HOSTS": "cp.example.test",
        "POSTGRES_PASSWORD": "unused",
        "PANEL_SERVICE": "signer",
        "SIGN_KEK": kek(),
    }
    return _run(base | env)


def _web(**env):
    base = {
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        "DJANGO_SECRET_KEY": GOOD_KEY,
        "DJANGO_ALLOWED_HOSTS": "cp.example.test",
        "POSTGRES_PASSWORD": "unused",
        "DATA_KEK": GOOD_KEK,
        "TELEGRAM_BOT_TOKEN": GOOD_BOT,
        "TELEGRAM_CHAT_ID": GOOD_CHAT,
    }
    return _run(base | env)


def test_the_signer_starts_with_sign_kek_and_the_database_only():
    result = _signer()
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True '' True"  # SIGN_KEK usable, no DATA_KEK, a random secret key of its own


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
        "REGISTRY_MIRROR_HTPASSWD_HASH",
        "SSH_KEK",
    ],
)
def test_production_refuses_a_signer_that_holds_anything_else(name):
    values = {
        "DATA_KEK": GOOD_KEK,
        "DATA_KEK_RETIRED": f"1:{GOOD_KEK}",
        "DJANGO_SECRET_KEY": GOOD_KEY,
        "SSH_KEK": kek(),
    }
    values |= {"TELEGRAM_BOT_TOKEN": GOOD_BOT, "TELEGRAM_CHAT_ID": GOOD_CHAT}
    value = values.get(name, "x" * 24)
    result = _signer(**{name: value})
    assert result.returncode != 0 and f"the signer (SIGN_KEK set) must not have: {name}" in result.stderr
    assert value not in result.stderr


@pytest.mark.parametrize("service", ["web", "worker", "ssh-worker"])
def test_every_other_service_refuses_sign_kek(service):
    value = kek()
    if service in ("ssh-worker",):
        prod = {"DJANGO_SETTINGS_MODULE": "config.settings.prod", "DJANGO_ALLOWED_HOSTS": "cp.example.test"}
        result = _run(prod | {"POSTGRES_PASSWORD": "unused", "SSH_KEK": kek(), "SIGN_KEK": value})
    else:  # web, beat and migrate have no PANEL_SERVICE; the worker has PANEL_SERVICE=worker
        result = _web(SIGN_KEK=value, PANEL_SERVICE="worker" if service in ("worker",) else None)
    assert result.returncode != 0 and "only the signer (PANEL_SERVICE=signer) may have: SIGN_KEK" in result.stderr
    assert value not in result.stderr


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("", "SIGN_KEK is missing"),
        (base64.urlsafe_b64encode(b"dev-only-placeholder-not-a-key!!").decode(), "must not use a dev placeholder"),
        ("not-base64!", "SIGN_KEK must be urlsafe base64"),
    ],
    ids=["missing", "placeholder", "malformed"],
)
def test_production_refuses_a_signer_without_a_good_sign_kek_without_printing_it(value, message):
    result = _signer(SIGN_KEK=value)
    assert result.returncode != 0 and message in result.stderr
    assert not value or value not in result.stderr


def test_web_starts_without_sign_kek_and_the_hold_has_a_floor():
    result = _web()
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().startswith("False")
    result = _web(FEATURES_HOLD_MINUTES="5")
    assert result.returncode != 0 and "FEATURES_HOLD_MINUTES must be from 60 to 1440" in result.stderr
    # the suspend hold (owner, 17 Dec): 15 minutes by default, never less in production
    result = _web(FEATURES_SUSPEND_HOLD_MINUTES="5")
    assert result.returncode != 0 and "FEATURES_SUSPEND_HOLD_MINUTES must be from 15 to 1440" in result.stderr
    assert _web(FEATURES_SUSPEND_HOLD_MINUTES="15").returncode == 0


def test_only_the_signers_tasks_go_to_the_sign_queue():
    router = app.amqp.router
    for name in ("features.sign", "features.sign_due", "features.renew_due"):
        assert router.route({}, name)["queue"].name == "sign", name
    assert router.route({}, "features.chain_sign_events")["queue"].name == "celery"
    assert router.route({}, "remote.tasks.anything")["queue"].name == "ssh"


# --- the rendered compose environments --------------------------------------------------------------------------------


def _service(compose: str, name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [a-z][a-z-]*:\n|^[a-z]|\Z)", compose, re.M | re.S)
    assert match, name
    return match.group(1)


def _environment(compose: str, name: str) -> dict[str, str]:
    """The service's environment as compose renders it: its own entries over x-backend-env when it merges it."""
    anchors = compose.split("\nservices:\n", 1)[0]
    shared = dict(re.findall(r"^  ([A-Z_]+): (.*)$", anchors.split("x-backend-env:", 1)[1].split("\nx-", 1)[0], re.M))
    block = _service(compose, name)
    own = dict(re.findall(r"^      ([A-Z_]+): (.*)$", block, re.M))
    merges = "<<: *backend_env" in block or ("environment:" not in block and "<<: *backend" in block)
    return {**shared, **own} if merges else own


def test_only_the_signer_gets_sign_kek_in_production():
    compose = (REPO / "deploy" / "compose.prod.yml").read_text()
    signer = _environment(compose, "signer")
    assert signer["SIGN_KEK"].startswith("${SIGN_KEK:?") and signer["PANEL_SERVICE"] == "signer"
    assert set(signer) == {
        "DJANGO_SETTINGS_MODULE",
        "DJANGO_ALLOWED_HOSTS",
        "DJANGO_LOG_LEVEL",
        "POSTGRES_HOST",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "REDIS_URL",
        "CELERY_TASK_TIME_LIMIT",
        "PANEL_SERVICE",
        "SIGN_KEK",
        "FEATURES_HOLD_MINUTES",
        "FEATURES_SUSPEND_HOLD_MINUTES",
    }
    assert signer["POSTGRES_USER"] == "${POSTGRES_APP_USER:-control_plane_app}"  # the runtime role, DML only
    block = _service(compose, "signer")
    assert '"-Q", "sign"' in block and '"--concurrency=1"' in block and "networks: [data]" in block
    assert "volumes:" not in block and "ports:" not in block
    for name in SERVICES:
        assert "SIGN_KEK" not in _environment(compose, name), name
        assert not SETS_SIGN_KEK.search(_service(compose, name)), name
    assert not SETS_SIGN_KEK.search(compose.split("\nservices:\n", 1)[0])


def test_only_the_signer_gets_sign_kek_in_development():
    compose = (REPO / "docker-compose.dev.yml").read_text()
    assert 'SIGN_KEK: ""' in compose.split("\nservices:\n", 1)[0]  # every backend service, even if .env sets it
    signer = _service(compose, "signer")
    assert "SIGN_KEK: ${SIGN_KEK:-}" in signer and '"-Q", "sign"' in signer and '"--concurrency=1"' in signer
    for name in ("SSH_KEK", "DATA_KEK", "EMAIL_HOST_PASSWORD", "TELEGRAM_BOT_TOKEN", "GHCR_TOKEN"):
        assert f'{name}: ""' in signer, name


# --- the install scripts ----------------------------------------------------------------------------------------------


@pytest.fixture
def deploy(tmp_path):
    target = tmp_path / "deploy"
    shutil.copytree(REPO / "deploy" / "scripts", target / "scripts")
    shutil.copy(REPO / "deploy" / "env.example", target / "env.example")
    return target


def _bash(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([BASH, str(script), *args], capture_output=True, text=True, timeout=60, check=False)


def _value(text: str, name: str) -> str:
    return re.search(rf"^{name}=(.*)$", text, re.M).group(1)


@pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")
def test_generate_secrets_makes_a_sign_kek_unlike_the_other_keks(deploy):
    result = _bash(deploy / "scripts" / "generate-secrets.sh")
    assert result.returncode == 0, result.stderr
    text = (deploy / ".env").read_text()
    sign, data, ssh = (_value(text, name) for name in ("SIGN_KEK", "DATA_KEK", "SSH_KEK"))
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}=", sign) and sign not in (data, ssh)
    assert sign not in result.stdout + result.stderr and "SIGN_KEK" in result.stdout


@pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda v: v.pop("SIGN_KEK"), "SIGN_KEK is missing from the file"),
        (lambda v: v.update(SIGN_KEK=""), "SIGN_KEK is empty"),
        (lambda v: v.update(SIGN_KEK="short"), "SIGN_KEK is not 32 bytes of urlsafe base64"),
        (lambda v: v.update(SIGN_KEK=v["DATA_KEK"]), "SIGN_KEK must differ from DATA_KEK and SSH_KEK"),
        (lambda v: v.update(SIGN_KEK=v["SSH_KEK"]), "SIGN_KEK must differ from DATA_KEK and SSH_KEK"),
        (lambda v: v.update(FEATURES_HOLD_MINUTES="10"), "FEATURES_HOLD_MINUTES must be a number of minutes"),
        (
            lambda v: v.update(FEATURES_SUSPEND_HOLD_MINUTES="10"),
            "FEATURES_SUSPEND_HOLD_MINUTES must be a number of minutes",
        ),
    ],
    ids=[
        "missing",
        "empty",
        "malformed",
        "same-as-data-kek",
        "same-as-ssh-kek",
        "hold-too-short",
        "suspend-hold-too-short",
    ],
)
def test_check_env_requires_a_separate_sign_kek_without_printing_it(deploy, change, reason):
    values = valid_env()
    change(values)
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and f"FIX: {reason}" in result.stdout
    if values.get("SIGN_KEK"):
        assert values["SIGN_KEK"] not in result.stdout + result.stderr


@pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")
def test_add_sign_secret_adds_it_once_to_an_existing_file(deploy):
    values = valid_env()
    values.pop("SIGN_KEK")
    write_env(deploy, env_text(values, "SIGN_KEK=\n"))
    path = deploy / ".env"
    result = _bash(deploy / "scripts" / "add-sign-secret.sh", str(path))
    assert result.returncode == 0, result.stderr
    text = path.read_text()
    added = _value(text, "SIGN_KEK")
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}=", added) and added not in (values["DATA_KEK"], values["SSH_KEK"])
    assert text.count("SIGN_KEK=") == 1 and added not in result.stdout + result.stderr
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert check_env(deploy, text).returncode == 0
    again = _bash(deploy / "scripts" / "add-sign-secret.sh", str(path))
    assert again.returncode == 0 and "already set; nothing was changed" in again.stdout
    assert path.read_text() == text  # never replaced: the key stored under it would be lost


@pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")
def test_add_sign_secret_refuses_a_malformed_file_and_a_missing_one(deploy):
    write_env(deploy, "SIGN_KEK=\nSIGN_KEK=\n")
    result = _bash(deploy / "scripts" / "add-sign-secret.sh", str(deploy / ".env"))
    assert result.returncode == 2 and "SIGN_KEK is written on 2 lines" in result.stderr
    assert _bash(deploy / "scripts" / "add-sign-secret.sh", str(deploy / "nope")).returncode == 2


def test_the_templates_list_sign_kek_empty():
    assert re.search(r"^SIGN_KEK=$", (REPO / "deploy" / "env.example").read_text(), re.M)
    assert re.search(r"^# SIGN_KEK=$", (REPO / ".env.example").read_text(), re.M)
