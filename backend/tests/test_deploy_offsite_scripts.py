"""deploy/scripts/offsite.sh (the off-site copy of the panel's dumps) and offsite-drill.sh (the off-site restore drill).
Each test runs the real script with bash in a throwaway deploy directory, with fake restic, flock, docker, pg_restore,
psql, createdb and dropdb first on PATH: nothing reaches a real repository, storage target, database or the network.
Every fake appends what it was asked to one log, so a test sees exactly which steps ran, and in which order. The
values in the settings files are fakes made for these tests, never a real key or password."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")

# Fake values only: each is looked for in the output, where none may ever appear.
KEY_ID = "FAKEKEYIDFORTESTS0001"
SECRET = "fake-secret-for-tests-not-real-0002"
PASSWORD = "fake-restic-password-for-tests-0003"
REPOSITORY = "s3:https://storage.example.test/fake-bucket/panel"
INHERITED = "inherited-from-the-caller-0004"

DUMPS = ("control-plane-20261205T023000Z.dump", "control-plane-20261206T023000Z.dump")

FAKE_RESTIC = r"""#!/bin/sh
# Records the command, and only whether each credential arrived (never its value).
printf 'restic %s' "$*" >> "$CALLS"
for name in RESTIC_REPOSITORY RESTIC_PASSWORD_FILE AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY RESTIC_PASSWORD; do
  eval "value=\${$name:-}"
  [ -n "$value" ] && printf ' [%s]' "$name" >> "$CALLS"
done
echo >> "$CALLS"
[ "$1" = "--no-lock" ] && shift
case "$1" in
  init) exit "${FAKE_INIT_RC:-0}" ;;
  backup) exit "${FAKE_BACKUP_RC:-0}" ;;
  forget) exit "${FAKE_FORGET_RC:-0}" ;;
  check) exit "${FAKE_CHECK_RC:-0}" ;;
  restore)
    target=""
    while [ $# -gt 0 ]; do [ "$1" = "--target" ] && target="$2"; shift; done
    if [ -z "${FAKE_RESTORE_EMPTY:-}" ]; then
      mkdir -p "$target/var/backups/control-plane"
      for name in control-plane-20261205T023000Z.dump control-plane-20261206T023000Z.dump; do
        echo "content of $name" > "$target/var/backups/control-plane/$name"
      done
    fi
    echo "$target" > "$CALLS.target"
    exit "${FAKE_RESTORE_RC:-0}" ;;
esac
exit 0
"""

FAKE_DOCKER = r"""#!/bin/sh
echo "docker $*" >> "$CALLS"
[ "$1" = compose ] || exit 0
shift
while [ "$1" = "-f" ]; do shift 2; done
command="$1"; shift
case "$command" in
  exec)
    while :; do
      case "$1" in
        -T) shift ;;
        -e) export "$2"; shift 2 ;;
        *) break ;;
      esac
    done
    shift  # the service
    export POSTGRES_USER=owner POSTGRES_DB="${FAKE_LIVE_DB:-control_plane}"
    exec "$@" ;;
  run) exit "${FAKE_VERIFY_RC:-0}" ;;
esac
exit 0
"""

FAKE_PG_RESTORE = r"""#!/bin/sh
echo "pg_restore $* <$(cat)" >> "$CALLS"
case " $* " in
  *" --list "*)
    printf '%b' "${FAKE_LIST-; TABLE DATA public audit_auditevent o\n; TABLE DATA public accounts_staffuser o\n}"
    exit "${FAKE_LIST_RC:-0}" ;;
esac
exit "${FAKE_LOAD_RC:-0}"
"""

FAKE_PSQL = r"""#!/bin/sh
echo "psql $*" >> "$CALLS"
case "$*" in
  *pg_database*) [ -n "${FAKE_DB_EXISTS:-}" ] && echo 1; exit "${FAKE_PSQL_RC:-0}" ;;
  *audit_auditevent*) echo "${FAKE_COUNT:-42}"; exit 0 ;;
esac
exit 0
"""


def stub(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


def settings_text(password_file: Path, repository: str = REPOSITORY, extra: str = "") -> str:
    return (
        f"RESTIC_REPOSITORY={repository}\n"
        f"RESTIC_PASSWORD_FILE={password_file}\n"
        f"AWS_ACCESS_KEY_ID={KEY_ID}\n"
        f"AWS_SECRET_ACCESS_KEY={SECRET}\n"
        f"{extra}"
    )


@pytest.fixture
def world(tmp_path):
    """A throwaway deploy directory, backup folder, settings file (600) and password file (600), and the fakes."""
    deploy = tmp_path / "repo" / "deploy"
    shutil.copytree(REPO / "deploy" / "scripts", deploy / "scripts")
    (deploy / "compose.prod.yml").write_text("services: {}\n")
    (deploy / "compose.proxy.yml").write_text("services: {}\n")
    env_file = deploy / ".env"
    env_file.write_text("OTHER=1\n")
    env_file.chmod(0o600)

    backups = tmp_path / "backups"
    backups.mkdir(mode=0o700)
    for name in DUMPS:
        (backups / name).write_text(f"content of {name}\n")

    etc = tmp_path / "etc-restic"
    etc.mkdir(mode=0o700)
    password_file = etc / "panel.password"
    password_file.write_text(PASSWORD + "\n")
    password_file.chmod(0o600)
    settings = etc / "panel.env"
    settings.write_text(settings_text(password_file))
    settings.chmod(0o600)

    temp = tmp_path / "tmp"
    temp.mkdir()
    calls = tmp_path / "calls"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub(bin_dir / "restic", FAKE_RESTIC)
    stub(bin_dir / "docker", FAKE_DOCKER)
    stub(bin_dir / "flock", '#!/bin/sh\nexit "${FAKE_FLOCK_RC:-0}"\n')
    stub(bin_dir / "pg_restore", FAKE_PG_RESTORE)
    stub(bin_dir / "psql", FAKE_PSQL)
    stub(bin_dir / "createdb", '#!/bin/sh\necho "createdb $*" >> "$CALLS"\nexit "${FAKE_CREATEDB_RC:-0}"\n')
    stub(bin_dir / "dropdb", '#!/bin/sh\necho "dropdb $*" >> "$CALLS"\nexit "${FAKE_DROPDB_RC:-0}"\n')

    def run(script: str, *args: str, **fake: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            CALLS=str(calls),
            OFFSITE_ENV_FILE=str(settings),
            BACKUP_DIR=str(backups),
            TMPDIR=str(temp),
            # Inherited from the caller: the scripts must ignore every one of these.
            RESTIC_PASSWORD=INHERITED,
            RESTIC_REPOSITORY="/inherited/repository",
        )
        env.update({key.upper(): value for key, value in fake.items()})
        for leftover in (calls, Path(f"{calls}.target")):
            if leftover.exists():
                leftover.unlink()
        result = subprocess.run(
            [BASH, str(deploy / "scripts" / script), *args],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            check=False,
        )
        return result, calls.read_text().splitlines() if calls.exists() else []

    return SimpleNamespace(
        deploy=deploy, backups=backups, settings=settings, password_file=password_file, temp=temp, run=run
    )


def last_line(result: subprocess.CompletedProcess[str]) -> str:
    return result.stdout.strip().splitlines()[-1]


def restic_calls(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("restic ")]


def assert_no_secret(result: subprocess.CompletedProcess[str]) -> None:
    output = result.stdout + result.stderr
    for value in (KEY_ID, SECRET, PASSWORD, INHERITED, REPOSITORY, "fake-bucket"):
        assert value not in output


# --- offsite.sh: off by default --------------------------------------------------------------------------------------


def test_not_configured_exits_1_and_runs_nothing(world):
    world.settings.unlink()
    before = sorted(p.name for p in world.backups.iterdir())
    result, calls = world.run("offsite.sh")
    assert result.returncode == 1, result.stdout + result.stderr
    assert last_line(result).startswith("offsite: NOT CONFIGURED:")
    assert calls == []  # no restic call at all
    assert sorted(p.name for p in world.backups.iterdir()) == before  # not even the lock file


def test_not_configured_exits_1_even_without_restic_installed(world, tmp_path):
    world.settings.unlink()
    (tmp_path / "bin" / "restic").unlink()
    result, calls = world.run("offsite.sh")
    assert result.returncode == 1
    assert calls == []


def test_the_example_file_unchanged_is_refused_as_a_placeholder(world):
    shutil.copyfile(REPO / "deploy" / "restic.env.example", world.settings)
    world.settings.chmod(0o600)
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2
    assert "placeholder" in last_line(result)
    assert calls == []


# --- offsite.sh: the settings and password files ---------------------------------------------------------------------


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620, 0o602, 0o644, 0o660, 0o666, 0o610])
def test_a_settings_file_open_to_group_or_others_is_refused(world, mode):
    world.settings.chmod(mode)
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2
    assert "group or others" in last_line(result)
    assert calls == []


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644])
def test_a_password_file_open_to_group_or_others_is_refused(world, mode):
    world.password_file.chmod(mode)
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2
    assert "the password file" in last_line(result)
    assert calls == []


def test_a_settings_file_that_is_a_symbolic_link_is_refused(world, tmp_path):
    real = tmp_path / "real.env"
    world.settings.rename(real)
    world.settings.symlink_to(real)
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2
    assert "symbolic link" in last_line(result)
    assert calls == []


def test_a_missing_password_file_is_refused(world):
    world.password_file.unlink()
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2
    assert calls == []


def test_mode_400_is_accepted(world):
    world.settings.chmod(0o400)
    world.password_file.chmod(0o400)
    result, _ = world.run("offsite.sh")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("extra:RESTIC_PASSWORD=inline\n", "RESTIC_PASSWORD is set"),
        ("extra:RESTIC_PASSWORD_COMMAND=cat /x\n", "RESTIC_PASSWORD_COMMAND is set"),
        ("repo:s3:https://user:pw@storage.example.test/b/panel", "carries a user or password"),
        ("repo:rest:https://user:pw@backup.example.test/panel", "carries a user or password"),
        ("repo:", "RESTIC_REPOSITORY is missing or empty"),
        ("extra:RESTIC_REPOSITORY=/twice\n", "written on 2 lines"),
        ("extra: export AWS_DEFAULT_REGION=x\n", "AWS_DEFAULT_REGION"),
        ("password:relative/panel.password", "must be an absolute path"),
    ],
    ids=["inline-password", "password-command", "s3-userinfo", "rest-userinfo", "no-repository", "repository-twice",
         "export-line", "relative-password-file"],
)  # fmt: skip
def test_a_malformed_settings_file_is_refused_without_its_values(world, text, reason):
    kind, _, value = text.partition(":")
    if kind == "extra":
        world.settings.write_text(settings_text(world.password_file, extra=value))
    elif kind == "repo":
        world.settings.write_text(settings_text(world.password_file, repository=value))
    else:
        world.settings.write_text(settings_text(Path(value)))
    world.settings.chmod(0o600)
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2, result.stdout + result.stderr
    assert reason in last_line(result)
    assert calls == []
    assert_no_secret(result)
    assert "pw@" not in result.stdout + result.stderr


def test_an_s3_repository_needs_both_keys(world):
    world.settings.write_text(f"RESTIC_REPOSITORY={REPOSITORY}\nRESTIC_PASSWORD_FILE={world.password_file}\n")
    world.settings.chmod(0o600)
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2
    assert "AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY" in last_line(result)
    assert calls == []


# --- offsite.sh: the copy ---------------------------------------------------------------------------------------------


def test_backup_then_forget_and_prune_then_check(world):
    result, calls = world.run("offsite.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    assert last_line(result).startswith("offsite: OK 2 dump(s) copied")
    commands = [call.split()[1] for call in restic_calls(calls)]
    assert commands == ["backup", "forget", "check"]
    forget = restic_calls(calls)[1]
    for flag in ("--keep-daily 7", "--keep-weekly 4", "--keep-monthly 12", "--prune", "--group-by host,tags",
                 "--tag control-plane", "--host control-plane"):  # fmt: skip
        assert flag in forget


def test_restic_gets_the_settings_of_the_file_and_nothing_inherited(world):
    result, calls = world.run("offsite.sh")
    assert result.returncode == 0
    for call in restic_calls(calls):
        assert "[RESTIC_REPOSITORY] [RESTIC_PASSWORD_FILE] [AWS_ACCESS_KEY_ID] [AWS_SECRET_ACCESS_KEY]" in call
        assert "[RESTIC_PASSWORD]" not in call  # the caller's RESTIC_PASSWORD was removed


def test_only_the_dumps_are_given_to_restic_never_an_env_file(world, tmp_path):
    # Everything that could sit next to the dumps, and must never leave the server through this script.
    (world.backups / ".env").write_text("DATA_KEK=not-real\n")
    (world.backups / "control-plane.env").write_text("x\n")
    (world.backups / ".partial.ABCDEFGH").write_text("half\n")
    (world.backups / ".lock").write_text("")
    (world.backups / "notes.txt").write_text("x\n")
    (world.backups / "control-plane-link.dump").symlink_to(world.deploy / ".env")
    (world.backups / "control-plane-dir.dump").mkdir()
    result, calls = world.run("offsite.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    backup = restic_calls(calls)[0]
    paths = backup.split(" -- ", 1)[1].split(" [", 1)[0].split()
    assert paths == [str(world.backups / name) for name in DUMPS]
    assert ".env" not in backup
    assert str(world.deploy) not in backup


def test_no_dump_means_no_copy(world):
    for name in DUMPS:
        (world.backups / name).unlink()
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2
    assert "no control-plane-*.dump" in last_line(result)
    assert calls == []


def test_a_missing_backup_folder_is_refused(world):
    shutil.rmtree(world.backups)
    result, calls = world.run("offsite.sh")
    assert result.returncode == 2
    assert calls == []


def test_a_running_backup_is_not_copied(world):
    result, calls = world.run("offsite.sh", fake_flock_rc="1")
    assert result.returncode == 2
    assert "is running" in last_line(result)
    assert calls == []


def test_a_failed_backup_stops_forget_and_check(world):
    result, calls = world.run("offsite.sh", fake_backup_rc="1")
    assert result.returncode == 3
    assert [call.split()[1] for call in restic_calls(calls)] == ["backup"]
    assert "nothing was forgotten" in last_line(result)


def test_an_incomplete_snapshot_also_stops_forget_and_check(world):
    result, calls = world.run("offsite.sh", fake_backup_rc="3")  # restic: some files could not be read
    assert result.returncode == 3
    assert [call.split()[1] for call in restic_calls(calls)] == ["backup"]


def test_a_failed_forget_stops_the_check(world):
    result, calls = world.run("offsite.sh", fake_forget_rc="1")
    assert result.returncode == 4
    assert [call.split()[1] for call in restic_calls(calls)] == ["backup", "forget"]


def test_a_failed_check_is_reported(world):
    result, calls = world.run("offsite.sh", fake_check_rc="1")
    assert result.returncode == 5
    assert [call.split()[1] for call in restic_calls(calls)] == ["backup", "forget", "check"]


@pytest.mark.parametrize("fake", [{}, {"fake_backup_rc": "1"}, {"fake_forget_rc": "1"}, {"fake_check_rc": "1"}])
def test_secrets_are_never_printed(world, fake):
    result, _ = world.run("offsite.sh", **fake)
    assert_no_secret(result)


def test_init_creates_the_repository_only(world):
    result, calls = world.run("offsite.sh", "--init")
    assert result.returncode == 0
    assert [call.split()[1] for call in restic_calls(calls)] == ["init"]
    assert_no_secret(result)


def test_a_failed_init_exits_3(world):
    result, calls = world.run("offsite.sh", "--init", fake_init_rc="1")
    assert result.returncode == 3
    assert len(restic_calls(calls)) == 1


@pytest.mark.parametrize("args", [["--prune"], ["--init", "x"], ["now"]])
def test_unknown_arguments_are_refused(world, args):
    result, calls = world.run("offsite.sh", *args)
    assert result.returncode == 2
    assert calls == []


# --- offsite-drill.sh ------------------------------------------------------------------------------------------------


def drill_steps(calls: list[str]) -> list[str]:
    names = []
    for call in calls:
        if call.startswith("psql") and "pg_database" in call:
            names.append("exists?")
        elif call.startswith("restic "):
            names.append(call.split(" [", 1)[0].split(" --host")[0])
        elif call.startswith("pg_restore") and "--list" in call:
            names.append("list")
        elif call.startswith("createdb"):
            names.append(call)
        elif call.startswith("pg_restore"):
            names.append("load")
        elif call.startswith("psql") and "count" in call:
            names.append("count")
        elif call.startswith("docker compose") and " run " in call:
            names.append("verify")
        elif call.startswith("dropdb"):
            names.append(call)
    return names


def test_drill_restores_lists_loads_verifies_and_drops(world):
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test")
    assert result.returncode == 0, result.stdout + result.stderr
    assert drill_steps(calls) == [
        "exists?",
        "restic --no-lock restore latest",
        "list",
        "createdb -U owner drill_test",
        "load",
        "count",
        "verify",
        "dropdb -U owner drill_test",
    ]
    assert last_line(result).startswith(f"offsite-drill: OK {DUMPS[1]} restored into drill_test")
    assert "42 audit event(s); chain verified" in last_line(result)
    # the newest dump was the one listed and loaded
    assert all(DUMPS[1] in call for call in calls if call.startswith("pg_restore"))
    verify = next(call for call in calls if " run " in call)
    assert "-e POSTGRES_DB=drill_test migrate python manage.py verify_audit_chain" in verify
    # the temporary folder is gone, and it was made under TMPDIR
    assert list(world.temp.iterdir()) == []
    assert Path((world.temp.parent / "calls.target").read_text().strip()).parent == world.temp


def test_drill_only_reads_the_repository(world):
    _, calls = world.run("offsite-drill.sh")
    assert restic_calls(calls)
    for call in restic_calls(calls):
        assert call.startswith("restic --no-lock restore latest --host control-plane --tag control-plane --target ")


def test_drill_default_name_is_new_and_dropped(world):
    result, calls = world.run("offsite-drill.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    created = next(call for call in calls if call.startswith("createdb"))
    name = created.split()[-1]
    assert re.fullmatch(r"offsite_drill_\d{14}", name)
    assert f"dropdb -U owner {name}" in calls


def test_drill_refuses_an_existing_database_and_never_drops_it(world):
    result, calls = world.run("offsite-drill.sh", "--db", "already_there", fake_db_exists="1")
    assert result.returncode == 2
    assert "exists already" in last_line(result)
    assert drill_steps(calls) == ["exists?"]  # no restore, no createdb, and above all no dropdb


@pytest.mark.parametrize(
    ("env_line", "name"),
    [("OTHER=1\n", "control_plane"), ("POSTGRES_DB=panel_live\n", "panel_live")],
    ids=["default-live-name", "live-name-from-env"],
)
def test_drill_refuses_the_live_database_name_before_anything_runs(world, env_line, name):
    (world.deploy / ".env").write_text(env_line)
    result, calls = world.run("offsite-drill.sh", "--db", name)
    assert result.returncode == 2
    assert "is the live database" in last_line(result)
    assert calls == []


def test_drill_refuses_the_containers_live_database_name(world):
    # deploy/.env and the running container disagree: the container's own POSTGRES_DB is refused too.
    result, calls = world.run("offsite-drill.sh", "--db", "renamed_live", fake_live_db="renamed_live")
    assert result.returncode == 2
    assert "is the live database" in last_line(result)
    assert not any(call.startswith(("createdb", "dropdb", "restic", "pg_restore")) for call in calls)


@pytest.mark.parametrize("name", ["postgres", "template0", "template1", "Drill", "a-b", "x;drop", "", "9x", "a" * 64])
def test_drill_refuses_reserved_and_malformed_names(world, name):
    result, calls = world.run("offsite-drill.sh", "--db", name)
    assert result.returncode == 2
    assert calls == []


def test_drill_not_configured_runs_nothing(world):
    world.settings.unlink()
    result, calls = world.run("offsite-drill.sh")
    assert result.returncode == 1
    assert last_line(result).startswith("offsite-drill: NOT CONFIGURED")
    assert calls == []


def test_drill_refuses_an_unsafe_settings_file(world):
    world.settings.chmod(0o644)
    result, calls = world.run("offsite-drill.sh")
    assert result.returncode == 2
    assert calls == []


def test_drill_restore_failure_creates_nothing(world):
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test", fake_restore_rc="1")
    assert result.returncode == 3
    assert not any(call.startswith(("createdb", "dropdb")) for call in calls)
    assert list(world.temp.iterdir()) == []


def test_drill_snapshot_without_a_dump(world):
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test", fake_restore_empty="1")
    assert result.returncode == 3
    assert "holds no control-plane-*.dump" in last_line(result)
    assert not any(call.startswith("createdb") for call in calls)


@pytest.mark.parametrize("fake", [{"fake_list_rc": "1"}, {"fake_list": "; TABLE DATA public other owner\\n"}])
def test_drill_unlistable_dump_creates_nothing(world, fake):
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test", **fake)
    assert result.returncode == 4
    assert not any(call.startswith(("createdb", "dropdb")) for call in calls)
    assert list(world.temp.iterdir()) == []


def test_drill_createdb_refusal_drops_nothing(world):
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test", fake_createdb_rc="1")
    assert result.returncode == 5
    assert not any(call.startswith(("dropdb", "pg_restore -U")) for call in calls)


def test_drill_failed_load_still_drops_the_throwaway_database(world):
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test", fake_load_rc="1")
    assert result.returncode == 5
    assert drill_steps(calls)[-1] == "dropdb -U owner drill_test"
    assert "verify" not in drill_steps(calls)
    assert list(world.temp.iterdir()) == []


def test_drill_failed_chain_check_still_drops_the_throwaway_database(world):
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test", fake_verify_rc="1")
    assert result.returncode == 6
    assert drill_steps(calls)[-2:] == ["verify", "dropdb -U owner drill_test"]


def test_drill_chain_check_can_be_skipped_and_says_so(world):
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test", drill_verify_chain="0")
    assert result.returncode == 0
    assert "verify" not in drill_steps(calls)
    assert "chain NOT verified (DRILL_VERIFY_CHAIN=0)" in last_line(result)


def test_drill_reports_a_database_it_could_not_drop(world):
    result, _ = world.run("offsite-drill.sh", "--db", "drill_test", fake_dropdb_rc="1")
    assert result.returncode == 7
    assert "drill_test" in last_line(result)


def test_drill_uses_the_proxy_compose_file_on_a_shared_server(world):
    (world.deploy / ".env").write_text("PANEL_MODE=proxy\n")
    result, calls = world.run("offsite-drill.sh", "--db", "drill_test")
    assert result.returncode == 0, result.stdout + result.stderr
    docker = [call for call in calls if call.startswith("docker compose")]
    assert docker and all("compose.proxy.yml" in call for call in docker)


@pytest.mark.parametrize("fake", [{}, {"fake_load_rc": "1"}, {"fake_verify_rc": "1"}, {"fake_restore_rc": "1"}])
def test_drill_never_prints_a_secret(world, fake):
    result, _ = world.run("offsite-drill.sh", "--db", "drill_test", **fake)
    assert_no_secret(result)
