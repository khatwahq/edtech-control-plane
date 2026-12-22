"""Production settings are checked in a fresh interpreter, so each case controls the whole environment."""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
GOOD_KEY = "k" * 20 + "-not-a-real-key-generated-for-tests-only-" + "z" * 20
GOOD_KEK = base64.urlsafe_b64encode(b"t" * 32).decode()  # a well-formed test value, not a real key
# A well-formed Telegram bot token and chat id, built here: neither is real (the bot id is all ones).
GOOD_BOT = "1" * 9 + ":" + "fake-bot-for-settings-tests-" + "x" * 12
GOOD_CHAT = "-1001"

PROBE = (
    "import json, django; django.setup(); from django.conf import settings as s; "
    "print(json.dumps({'debug': s.DEBUG, 'hosts': s.ALLOWED_HOSTS, 'ssl': s.SECURE_SSL_REDIRECT, "
    "'hsts': s.SECURE_HSTS_SECONDS, 'cookie': s.SESSION_COOKIE_NAME, "
    "'proxies': s.REST_FRAMEWORK['NUM_PROXIES']}))"
)


def _run(settings_module: str, probe: str = PROBE, **env: str) -> subprocess.CompletedProcess:
    clean = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("DJANGO_", "POSTGRES_", "DATA_KEK", "SSH_KEK", "TELEGRAM_"))
    }
    clean.update({"DJANGO_SETTINGS_MODULE": settings_module, **env})
    return subprocess.run(
        [sys.executable, "-c", probe], cwd=BACKEND, env=clean, capture_output=True, text=True, timeout=60, check=False
    )


def _prod(**env):
    base = {
        "DJANGO_SECRET_KEY": GOOD_KEY,
        "DJANGO_ALLOWED_HOSTS": "cp.example.test",
        "POSTGRES_PASSWORD": "unused",
        "DATA_KEK": GOOD_KEK,
        "TELEGRAM_BOT_TOKEN": GOOD_BOT,
        "TELEGRAM_CHAT_ID": GOOD_CHAT,
    }
    base.update(env)
    return _run("config.settings.prod", **{k: v for k, v in base.items() if v is not None})


def test_prod_defaults_are_secure():
    result = _prod()
    assert result.returncode == 0, result.stderr
    values = json.loads(result.stdout)
    assert values == {
        "debug": False,
        "hosts": ["cp.example.test"],
        "ssl": True,
        "hsts": 300,
        "proxies": 1,
        "cookie": "__Host-cp_session",
    }


def test_prod_requires_a_secret_key():
    result = _prod(DJANGO_SECRET_KEY=None)
    assert result.returncode != 0 and "DJANGO_SECRET_KEY" in result.stderr


def test_prod_refuses_a_placeholder_secret_key():
    result = _prod(DJANGO_SECRET_KEY="change-me-" + "x" * 60)
    assert result.returncode != 0 and "placeholder" in result.stderr


def test_prod_refuses_debug():
    result = _prod(DJANGO_DEBUG="1")
    assert result.returncode != 0 and "DJANGO_DEBUG" in result.stderr


def test_prod_requires_hosts_and_refuses_wildcards():
    assert _prod(DJANGO_ALLOWED_HOSTS=None).returncode != 0
    for bad in ("*", ".example.test", "cp.example.test,*.example.test"):
        result = _prod(DJANGO_ALLOWED_HOSTS=bad)
        assert result.returncode != 0 and "Wildcard" in result.stderr, bad


def test_prod_requires_the_database_password():
    result = _prod(POSTGRES_PASSWORD=None)
    assert result.returncode != 0 and "POSTGRES_PASSWORD" in result.stderr


def test_prod_requires_a_well_formed_data_kek():
    assert "DATA_KEK" in _prod(DATA_KEK=None).stderr
    for bad in ("short", base64.urlsafe_b64encode(b"x" * 31).decode(), "not base64 !!"):
        result = _prod(DATA_KEK=bad)
        assert result.returncode != 0 and "DATA_KEK" in result.stderr, bad


def test_prod_refuses_the_dev_placeholder_kek():
    placeholder = _env_example()["DATA_KEK"]
    result = _prod(DATA_KEK=placeholder)
    assert result.returncode != 0 and "placeholder" in result.stderr


def test_prod_gives_the_ai_reviewer_credential_to_no_worker():
    value = "a-made-up-admin-credential"
    assert _prod(AI_REVIEWER_ADMIN_KEY=value).returncode == 0  # web
    result = _prod(AI_REVIEWER_ADMIN_KEY=value, PANEL_SERVICE="worker")
    assert result.returncode != 0 and "AI_REVIEWER_ADMIN_KEY" in result.stderr and value not in result.stderr
    compose = (BACKEND.parent / "deploy/compose.prod.yml").read_text() if (BACKEND.parent / "deploy").is_dir() else ""
    # named once, on one service (backend), never in the environment the services share
    assert compose.count("AI_REVIEWER_ADMIN_KEY: ${") == (1 if compose else 0)
    if compose:
        assert compose.index("  backend:\n") < compose.index("AI_REVIEWER_ADMIN_KEY: ${") < compose.index("  worker:\n")


def test_dev_debug_is_off_unless_asked():
    common = {"DJANGO_SECRET_KEY": GOOD_KEY, "POSTGRES_PASSWORD": "unused", "DATA_KEK": GOOD_KEK}
    assert json.loads(_run("config.settings.dev", **common).stdout)["debug"] is False
    assert json.loads(_run("config.settings.dev", DJANGO_DEBUG="1", **common).stdout)["debug"] is True


def _env_example() -> dict[str, str]:
    import pytest

    path = BACKEND.parent / ".env.example"
    if not path.is_file():
        if os.environ.get("CI"):
            pytest.fail(".env.example not found in CI")
        pytest.skip(".env.example is not mounted here")
    values = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def test_env_example_boots_the_dev_settings():
    example = _env_example()
    result = _run("config.settings.dev", **example)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["debug"] is False


def test_env_example_placeholders_are_refused_in_production():
    example = _env_example()
    result = _run("config.settings.prod", **{**example, "DJANGO_ALLOWED_HOSTS": "cp.example.test"})
    assert result.returncode != 0 and "placeholder" in result.stderr


def test_prod_requires_the_telegram_bot_and_chat_and_never_prints_them():
    """Critical alerts go to Telegram (phase 3 PR 3a): production does not start without a usable bot token and chat,
    and the refusal names the setting, never its value."""
    for name, bad in [
        ("TELEGRAM_BOT_TOKEN", None),
        ("TELEGRAM_BOT_TOKEN", ""),
        ("TELEGRAM_BOT_TOKEN", "no-colon-" + "x" * 40),
        ("TELEGRAM_BOT_TOKEN", GOOD_BOT + "\n"),
        ("TELEGRAM_CHAT_ID", None),
        ("TELEGRAM_CHAT_ID", "12 34"),
        ("TELEGRAM_CHAT_ID", "https://t.me/x"),
    ]:
        result = _prod(**{name: bad})
        assert result.returncode != 0 and name in result.stderr, (name, bad)
        assert "fake-bot-for-settings-tests" not in result.stderr + result.stdout
    assert _prod(TELEGRAM_CHAT_ID="@alerts_channel").returncode == 0


def test_prod_counts_two_proxies_behind_host_nginx():
    result = _prod(DJANGO_NUM_PROXIES="2")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["proxies"] == 2


def test_prod_refuses_any_other_proxy_count():
    for value in ("0", "3", "two"):
        result = _prod(DJANGO_NUM_PROXIES=value)
        assert result.returncode != 0 and "DJANGO_NUM_PROXIES" in result.stderr, value


def test_prod_throttle_ignores_a_spoofed_forwarded_for(client, settings):
    """Loads the project's real prod REST_FRAMEWORK (not a value set here) and runs the anonymous throttle through it:
    behind nginx, a client that forges X-Forwarded-For is still counted by the address nginx appended."""
    probe = (
        "import json, django; django.setup(); from django.conf import settings as s; "
        "print(json.dumps(s.REST_FRAMEWORK))"
    )
    result = _run(
        "config.settings.prod",
        probe=probe,
        DJANGO_SECRET_KEY=GOOD_KEY,
        DATA_KEK=GOOD_KEK,
        DJANGO_ALLOWED_HOSTS="cp.example.test",
        POSTGRES_PASSWORD="unused",
        TELEGRAM_BOT_TOKEN=GOOD_BOT,
        TELEGRAM_CHAT_ID=GOOD_CHAT,
    )
    assert result.returncode == 0, result.stderr
    prod_drf = json.loads(result.stdout)
    assert prod_drf["NUM_PROXIES"] == 1

    settings.REST_FRAMEWORK = prod_drf
    limit = int(prod_drf["DEFAULT_THROTTLE_RATES"]["anon"].split("/")[0])
    codes = [
        client.get(
            "/api/health/",
            REMOTE_ADDR="172.18.0.2",  # nginx on the same host
            HTTP_X_FORWARDED_FOR=f"10.0.{i // 250}.{i % 250}, 203.0.113.7",  # forged by the client, then nginx's entry
        ).status_code
        for i in range(limit + 1)
    ]
    assert codes[:limit] == [200] * limit
    assert codes[-1] == 429
