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
def test_check_command_fails_under_dev_and_prod_settings_with_a_malformed_kek(module, bad):
    env = {"DJANGO_SECRET_KEY": GOOD_KEY, "POSTGRES_PASSWORD": "unused", "DJANGO_ALLOWED_HOSTS": "cp.example.test"}
    result = _run(module, probe=CHECK, DATA_KEK=bad, **env)
    assert result.returncode != 0
    assert "DATA_KEK" in result.stderr
    assert bad not in result.stderr and bad not in result.stdout  # the value is never printed


def test_startup_check_passes_with_a_good_kek_in_dev():
    env = {"DJANGO_SECRET_KEY": GOOD_KEY, "POSTGRES_PASSWORD": "unused", "DATA_KEK": GOOD_KEK}
    result = _run("config.settings.dev", probe=CHECK, **env)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "current,retired",
    [(0, ""), (None, ""), (1, "missing-separator"), (1, "1:valid"), (2, "1:invalid"), (3, "1:valid,1:valid")],
)
def test_check_rejects_malformed_ring_without_echoing_keys(settings, current, retired):
    settings.DATA_KEK_ID = current
    settings.DATA_KEK_RETIRED = retired.replace(":valid", f":{GOOD_KEK}")
    [error] = check_data_kek()
    assert error.id == "vault.E001"
    assert GOOD_KEK not in str(error)


OTHER_KEK = base64.urlsafe_b64encode(bytes(range(32))).decode()  # a second well-formed test key, not a real one


@pytest.mark.parametrize(
    "current_id,retired",
    [
        (2, f"1:{GOOD_KEK}"),  # the same key material under a second id
        (1, f"2:{OTHER_KEK}"),  # a current id lower than a retired id (a downgrade)
    ],
)
def test_prod_import_rejects_a_repeated_key_or_a_lower_current_id(current_id, retired):
    env = {"DJANGO_SECRET_KEY": GOOD_KEY, "POSTGRES_PASSWORD": "unused", "DJANGO_ALLOWED_HOSTS": "cp.example.test"}
    result = _run(
        "config.settings.prod", DATA_KEK=GOOD_KEK, DATA_KEK_ID=str(current_id), DATA_KEK_RETIRED=retired, **env
    )
    assert result.returncode != 0 and "DATA_KEK" in result.stderr
    assert GOOD_KEK not in result.stderr + result.stdout and OTHER_KEK not in result.stderr + result.stdout


def test_prod_import_accepts_a_distinct_older_retired_key():
    env = {"DJANGO_SECRET_KEY": GOOD_KEY, "POSTGRES_PASSWORD": "unused", "DJANGO_ALLOWED_HOSTS": "cp.example.test"}
    result = _run("config.settings.prod", DATA_KEK=GOOD_KEK, DATA_KEK_ID="2", DATA_KEK_RETIRED=f"1:{OTHER_KEK}", **env)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("entry", ["1:", "wrong:", "2:not-base64"])
def test_prod_import_rejects_invalid_retired_keys(entry):
    env = {"DJANGO_SECRET_KEY": GOOD_KEY, "POSTGRES_PASSWORD": "unused", "DJANGO_ALLOWED_HOSTS": "cp.example.test"}
    result = _run("config.settings.prod", DATA_KEK=GOOD_KEK, DATA_KEK_RETIRED=entry + GOOD_KEK, **env)
    assert result.returncode != 0 and "DATA_KEK_RETIRED" in result.stderr
    assert GOOD_KEK not in result.stderr + result.stdout
