"""The registry's `mirror` account in the install scripts (decision 34): generate-secrets.sh makes the password (for the
worker) and its bcrypt hash (for the ssh-worker) together; add-mirror-secret.sh adds both to an existing env file once;
check-env.sh checks their shapes and the GHCR credential pair. Each test runs the real scripts with bash on throwaway
copies; no value is committed, and no value is ever printed."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import bcrypt
import pytest

from tests.test_deploy_env_scripts import check_env, env_text, valid_env, write_env

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")
HASH = re.compile(r"\$2[aby]\$06\$[./A-Za-z0-9]{53}")


@pytest.fixture
def deploy(tmp_path):
    target = tmp_path / "deploy"
    shutil.copytree(REPO / "deploy" / "scripts", target / "scripts")
    shutil.copy(REPO / "deploy" / "env.example", target / "env.example")
    return target


def _run(script: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [BASH, str(script), *args], capture_output=True, text=True, timeout=60, env=env or dict(os.environ), check=False
    )


def _values(text: str) -> tuple[str, str]:
    password = re.search(r"^REGISTRY_MIRROR_PASSWORD=(.*)$", text, re.M).group(1)
    quoted = re.search(r"^REGISTRY_MIRROR_HTPASSWD_HASH=(.*)$", text, re.M).group(1)
    return password, quoted


def _no_bcrypt_path(tmp_path: Path) -> dict[str, str]:
    """A PATH with the shell tools the scripts need and neither python3 nor htpasswd."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("head", "base64", "od", "tr", "awk", "ln", "mktemp", "sed", "grep", "cut", "chmod", "rm", "mv", "stat",
                 "dirname", "cat", "sort", "env"):  # fmt: skip
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    return {**os.environ, "PATH": str(bin_dir)}


def test_generate_secrets_makes_the_mirror_password_and_its_hash_together(deploy):
    result = _run(deploy / "scripts" / "generate-secrets.sh")
    assert result.returncode == 0, result.stderr
    text = (deploy / ".env").read_text()
    password, quoted = _values(text)
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", password)
    assert quoted.startswith("'") and quoted.endswith("'")  # it contains "$": compose must take it literally
    digest = quoted[1:-1]
    assert HASH.fullmatch(digest) and bcrypt.checkpw(password.encode(), digest.encode())
    for value in (password, digest):
        assert value not in result.stdout + result.stderr
    assert "REGISTRY_MIRROR_PASSWORD" in result.stdout and "GHCR_TOKEN" in result.stdout
    assert re.search(r"^GHCR_TOKEN=$", text, re.M) and re.search(r"^GHCR_USERNAME=$", text, re.M)  # the Owner's


def test_generate_secrets_stops_without_a_bcrypt_tool_and_writes_nothing(deploy, tmp_path):
    result = _run(deploy / "scripts" / "generate-secrets.sh", env=_no_bcrypt_path(tmp_path))
    assert result.returncode == 2 and "no bcrypt tool" in result.stderr
    assert not (deploy / ".env").exists()
    assert not list(deploy.glob(".env.tmp.*"))


def test_add_mirror_secret_adds_both_once_to_an_existing_file(deploy):
    values = valid_env()
    del values["REGISTRY_MIRROR_PASSWORD"]
    values["REGISTRY_MIRROR_HTPASSWD_HASH"] = ""  # an empty line from an older template is replaced
    path = write_env(deploy, env_text(values))
    result = _run(deploy / "scripts" / "add-mirror-secret.sh", str(path))
    assert result.returncode == 0, result.stderr
    text = path.read_text()
    password, quoted = _values(text)
    assert text.count("REGISTRY_MIRROR_HTPASSWD_HASH=") == 1
    assert bcrypt.checkpw(password.encode(), quoted.strip("'").encode())
    assert password not in result.stdout + result.stderr
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    for name, value in values.items():  # every other line is kept
        if name != "REGISTRY_MIRROR_HTPASSWD_HASH":
            assert f"{name}={value}\n" in text, name
    assert check_env(deploy, text).returncode == 0
    again = _run(deploy / "scripts" / "add-mirror-secret.sh", str(path))
    assert again.returncode == 0 and "already set" in again.stdout and path.read_text() == text


@pytest.mark.parametrize("keep", ["REGISTRY_MIRROR_PASSWORD", "REGISTRY_MIRROR_HTPASSWD_HASH"])
def test_add_mirror_secret_refuses_one_without_the_other(deploy, keep):
    values = valid_env()
    del values[({"REGISTRY_MIRROR_PASSWORD", "REGISTRY_MIRROR_HTPASSWD_HASH"} - {keep}).pop()]
    path = write_env(deploy, env_text(values))
    before = path.read_text()
    result = _run(deploy / "scripts" / "add-mirror-secret.sh", str(path))
    assert result.returncode == 1 and "only one of" in result.stderr
    assert path.read_text() == before and values[keep].strip("'") not in result.stdout + result.stderr


def test_add_mirror_secret_stops_without_a_bcrypt_tool(deploy, tmp_path):
    values = valid_env()
    del values["REGISTRY_MIRROR_PASSWORD"], values["REGISTRY_MIRROR_HTPASSWD_HASH"]
    path = write_env(deploy, env_text(values))
    before = path.read_text()
    result = _run(deploy / "scripts" / "add-mirror-secret.sh", str(path), env=_no_bcrypt_path(tmp_path))
    assert result.returncode == 2 and "no bcrypt tool" in result.stderr
    assert path.read_text() == before


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda v: v.pop("REGISTRY_MIRROR_PASSWORD"), "REGISTRY_MIRROR_PASSWORD is missing from the file"),
        (lambda v: v.update(REGISTRY_MIRROR_PASSWORD="short"), "REGISTRY_MIRROR_PASSWORD is not 43 characters"),
        (lambda v: v.pop("REGISTRY_MIRROR_HTPASSWD_HASH"), "REGISTRY_MIRROR_HTPASSWD_HASH is missing from the file"),
        (lambda v: v.update(REGISTRY_MIRROR_HTPASSWD_HASH="'not-a-hash'"), "REGISTRY_MIRROR_HTPASSWD_HASH is not a"),
        (lambda v: v.update(REGISTRY_MIRROR_HTPASSWD_HASH=v["REGISTRY_MIRROR_HTPASSWD_HASH"].strip("'")), '"$"'),
        (lambda v: v.update(GHCR_USERNAME="someone"), "GHCR_USERNAME and GHCR_TOKEN are set together"),
        (lambda v: v.update(GHCR_TOKEN="ghp_" + "a" * 36), "GHCR_USERNAME and GHCR_TOKEN are set together"),
        (lambda v: v.update(GHCR_USERNAME="bad name!", GHCR_TOKEN="ghp_" + "a" * 36), "GHCR_USERNAME must be"),
        (lambda v: v.update(GHCR_USERNAME="someone", GHCR_TOKEN="short-token"), "GHCR_TOKEN is not a GitHub token"),
        (lambda v: v.update(GHCR_TOKEN_EXPIRES="17/03/2030"), "GHCR_TOKEN_EXPIRES must be a date"),
        (lambda v: v.update(GHCR_TOKEN_EXPIRES="2027-02-31"), "this day does not exist"),
        (lambda v: v.update(GHCR_TOKEN_EXPIRES="2029-02-29"), "this day does not exist"),
    ],
    ids=[
        "password-missing",
        "password-short",
        "hash-missing",
        "hash-malformed",
        "hash-unquoted",
        "user-only",
        "token-only",
        "user-malformed",
        "token-malformed",
        "token-end-malformed",
        "token-end-31-february",
        "token-end-29-february",
    ],
)
def test_check_env_checks_the_mirror_settings_without_printing_them(deploy, change, reason):
    values = valid_env()
    change(values)
    result = check_env(deploy, env_text(values))
    assert result.returncode == 1 and reason in result.stdout, result.stdout
    for name in ("REGISTRY_MIRROR_PASSWORD", "GHCR_TOKEN"):
        if len(values.get(name, "")) > 8:
            assert values[name] not in result.stdout + result.stderr


def test_check_env_accepts_a_ghcr_credential_pair_and_notes_its_absence(deploy):
    values = valid_env()
    assert "NOTE: GHCR_USERNAME and GHCR_TOKEN are empty" in check_env(deploy, env_text(values)).stdout
    values.update(GHCR_USERNAME="platform-reader", GHCR_TOKEN="ghp_" + "b" * 36)
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0, result.stdout
    assert values["GHCR_TOKEN"] not in result.stdout + result.stderr
    assert "NOTE: GHCR_TOKEN_EXPIRES is empty" in result.stdout
    values.update(GHCR_TOKEN_EXPIRES="2028-02-29")
    result = check_env(deploy, env_text(values))
    assert result.returncode == 0 and "GHCR_TOKEN_EXPIRES" not in result.stdout, result.stdout
