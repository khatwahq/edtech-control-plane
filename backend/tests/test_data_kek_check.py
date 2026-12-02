"""DATA_KEK is validated at startup in every environment (system check vault.E001), never only at first sign-in."""

import base64

import pytest

from vault.checks import check_data_kek

from .test_settings_environments import GOOD_KEK, GOOD_KEY, _run

# Placeholders a .env might hold: none of them is a valid key. Test values only, not keys.
BAD_KEKS = [
    "your-data_kek",
    "change-me",
    base64.urlsafe_b64encode(b"x" * 31).decode(),  # well-formed base64, wrong length
    "!!!not base64!!!",
]
CHECK = "import django; django.setup(); from django.core.management import call_command; call_command('check')"


@pytest.mark.parametrize("bad", ["", *BAD_KEKS])
def test_check_reports_a_missing_or_malformed_kek_with_a_hint_and_never_the_value(settings, bad):
    settings.DATA_KEK = bad
    errors = check_data_kek()
    assert [e.id for e in errors] == ["vault.E001"]
    assert "DATA_KEK" in errors[0].msg and "os.urandom(32)" in errors[0].hint
    if bad:
        assert bad not in errors[0].msg and bad not in errors[0].hint


def test_check_accepts_a_well_formed_kek(settings):
    settings.DATA_KEK = GOOD_KEK
    assert check_data_kek() == []


@pytest.mark.parametrize("module", ["config.settings.dev", "config.settings.prod"])
@pytest.mark.parametrize("bad", BAD_KEKS)
def test_startup_check_fails_in_every_environment(module, bad):
    env = {"DJANGO_SECRET_KEY": GOOD_KEY, "POSTGRES_PASSWORD": "unused", "DJANGO_ALLOWED_HOSTS": "cp.example.test"}
    result = _run(module, probe=CHECK, DATA_KEK=bad, **env)
    assert result.returncode != 0
    assert "DATA_KEK" in result.stderr
    assert bad not in result.stderr and bad not in result.stdout  # the value is never printed


def test_startup_check_passes_with_a_good_kek_in_dev():
    env = {"DJANGO_SECRET_KEY": GOOD_KEY, "POSTGRES_PASSWORD": "unused", "DATA_KEK": GOOD_KEK}
    result = _run("config.settings.dev", probe=CHECK, **env)
    assert result.returncode == 0, result.stderr
