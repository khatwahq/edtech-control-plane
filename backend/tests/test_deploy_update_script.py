"""deploy/scripts/update.sh (RUNBOOK step 18 as one script). Each test runs the real script with bash in a throwaway
deploy directory, with fake git, docker, flock and sleep first on PATH, and stub backup.sh and check-env.sh next to it:
nothing reaches a real repository, docker or the network. Every fake appends its arguments to one log, so a test sees
exactly which steps ran, and in which order."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is needed to run the deploy scripts")

COMMIT = "a" * 40
CURRENT = "b" * 40
HEALTHY = "backend running healthy\nbeat running \nedge running healthy\n"

FAKE_GIT = r"""#!/bin/sh
echo "git $*" >> "$CALLS"
[ "$1" = "-C" ] && shift 2
case "$1" in
  rev-parse)
    if [ "$2" = HEAD ]; then
      if [ -f "$CALLS.head" ]; then cat "$CALLS.head"; else echo "$FAKE_HEAD"; fi
    fi
    exit 0 ;;
  status) printf '%s' "${FAKE_DIRTY:-}"; exit 0 ;;
  fetch) exit "${FAKE_FETCH_RC:-0}" ;;
  cat-file) exit "${FAKE_CATFILE_RC:-0}" ;;
  merge-base)
    if [ "$4" = refs/remotes/origin/main ]; then exit "${FAKE_ON_MAIN_RC:-0}"; fi
    if [ "$4" = origin/main ]; then exit 99; fi  # the short name: never used
    exit "${FAKE_OLDER_RC:-1}" ;;
  checkout)
    # where HEAD lands: the commit asked for, or FAKE_CHECKOUT_LANDS (what a same-named branch would give)
    for last; do :; done
    target="${last%^\{commit\}}"
    echo "${FAKE_CHECKOUT_LANDS:-$target}" > "$CALLS.head"
    exit "${FAKE_CHECKOUT_RC:-0}" ;;
  log) echo "$FAKE_TARGET a title"; exit 0 ;;
esac
exit 0
"""

FAKE_DOCKER = r"""#!/bin/sh
echo "docker $*" >> "$CALLS"
[ "$1" = compose ] || exit 0
shift
while [ "$1" = "-f" ] || [ "$1" = "--profile" ]; do shift 2; done
case "$1" in
  config) [ "$2" = "--services" ] && printf 'backend\nbeat\nedge\n'; exit "${FAKE_CONFIG_RC:-0}" ;;
  build) exit "${FAKE_BUILD_RC:-0}" ;;
  run) exit "${FAKE_MIGRATE_RC:-0}" ;;
  up) exit "${FAKE_UP_RC:-0}" ;;
  ps) printf '%b' "$FAKE_PS"; exit 0 ;;
esac
exit 0
"""


def stub(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


@pytest.fixture
def update(tmp_path):
    """Runs update.sh with the fakes. Returns go(*args, **env) -> (result, calls as a list of lines)."""
    deploy = tmp_path / "repo" / "deploy"
    shutil.copytree(REPO / "deploy" / "scripts", deploy / "scripts")
    (deploy / "compose.prod.yml").write_text("services: {}\n")
    (deploy / "compose.proxy.yml").write_text("services: {}\n")
    env_file = deploy / ".env"
    env_file.write_text("OTHER=1\n")
    env_file.chmod(0o600)
    calls = tmp_path / "calls"
    for name in ("backup.sh", "check-env.sh"):
        stub(
            deploy / "scripts" / name,
            f'#!/bin/sh\necho "{name}" >> "$CALLS"\nexit "${{FAKE_{name[:-3].upper().replace("-", "_")}_RC:-0}}"\n',
        )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub(bin_dir / "git", FAKE_GIT)
    stub(bin_dir / "docker", FAKE_DOCKER)
    stub(bin_dir / "flock", '#!/bin/sh\nexit "${FAKE_FLOCK_RC:-0}"\n')
    stub(bin_dir / "sleep", '#!/bin/sh\necho "sleep $*" >> "$CALLS"\nexit 0\n')

    def go(*args: str, env_text: str | None = None, **fake) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        if env_text is not None:
            env_file.write_text(env_text)
        env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            CALLS=str(calls),
            FAKE_HEAD=CURRENT,
            FAKE_TARGET=args[-1] if args else "",
            FAKE_PS=HEALTHY,
            UPDATE_POLL_SECONDS="1",
            UPDATE_HEALTH_TIMEOUT="3",
        )
        env.update({key.upper(): value for key, value in fake.items()})
        for leftover in (calls, Path(f"{calls}.head")):
            if leftover.exists():
                leftover.unlink()
        result = subprocess.run(
            [BASH, str(deploy / "scripts" / "update.sh"), *args],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            check=False,
        )
        return result, calls.read_text().splitlines() if calls.exists() else []

    go.deploy = deploy  # type: ignore[attr-defined]
    return go


def last_line(result: subprocess.CompletedProcess[str]) -> str:
    return result.stdout.strip().splitlines()[-1]


def steps(calls: list[str]) -> list[str]:
    """The calls reduced to the step they belong to, in order."""
    names = []
    for call in calls:
        if call in ("backup.sh", "check-env.sh"):
            names.append(call)
        elif call.startswith("git ") and (" fetch" in call or " checkout" in call):
            names.append("fetch" if " fetch" in call else "checkout")
        elif call.startswith("docker compose"):
            for word in (" build", " run --rm migrate", " up -d"):
                if call.endswith(word) or f"{word} " in call:
                    names.append(word.strip())
    return names


FULL_CHAIN = ["backup.sh", "fetch", "checkout", "check-env.sh", "build", "run --rm migrate", "up -d"]


def test_a_good_update_runs_every_step_in_order_and_waits_until_healthy(update):
    result, calls = update(COMMIT)
    assert result.returncode == 0, result.stdout + result.stderr
    assert steps(calls) == FULL_CHAIN
    assert last_line(result) == f"update: DONE: {COMMIT} is running; every service is up and healthy"
    assert f"git -C {update.deploy.parent} checkout --quiet --detach {COMMIT}^{{commit}}" in calls


def test_a_local_branch_named_like_the_hash_is_refused_before_the_build(update):
    """If `checkout` lands anywhere but the commit asked for (a branch or tag named like the hash, say), the script
    stops at the checkout: nothing is built, migrated or started."""
    other = "c" * 40
    result, calls = update(COMMIT, fake_checkout_lands=other)
    assert result.returncode == 5
    assert steps(calls) == FULL_CHAIN[:3]
    assert f"HEAD is not {COMMIT}" in last_line(result) and "nothing was built" in last_line(result)
    assert not [c for c in calls if c.startswith("docker compose") and (" build" in c or " up" in c or " run" in c)]


@pytest.mark.skipif(shutil.which("git") is None, reason="git is needed")
def test_git_itself_prefers_a_same_named_branch_unless_the_name_says_commit(tmp_path):
    """Why the script checks out "<hash>^{commit}" and then compares HEAD: with real git, a local branch named like the
    hash wins over the commit of that hash in a plain `git checkout --detach <hash>`."""
    repo = tmp_path / "r"
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")

    def git(*args: str) -> str:
        done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, check=True)
        return done.stdout.strip()

    repo.mkdir()
    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "--allow-empty", "-m", "wanted")
    wanted = git("rev-parse", "HEAD")
    git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "--allow-empty", "-m", "planted")
    planted = git("rev-parse", "HEAD")
    git("branch", wanted, planted)  # a branch called <wanted hash>, pointing at another commit

    git("checkout", "-q", "--detach", wanted)
    assert git("rev-parse", "HEAD") in (planted,)  # the trap
    git("checkout", "-q", "--detach", f"{wanted}^{{commit}}")
    assert git("rev-parse", "HEAD") in (wanted,)  # what update.sh asks for


@pytest.mark.parametrize(
    "args",
    [
        ("main",),
        ("HEAD",),
        ("abc1234",),
        (COMMIT.upper(),),
        (COMMIT + "0",),
        ("v1.2.3",),
        ("--force",),
        (f"{COMMIT};id",),
        (),
        (COMMIT, COMMIT),
        ("--dry-run",),
        ("--dry", COMMIT),
    ],
    ids=[
        "branch",
        "head",
        "short",
        "upper-case",
        "41-chars",
        "tag",
        "option",
        "injection",
        "nothing",
        "two",
        "dry-run-alone",
        "unknown-option",
    ],
)
def test_anything_but_one_full_commit_is_refused_before_any_step(update, args):
    result, calls = update(*args)
    assert result.returncode == 2
    assert last_line(result).startswith("update: FAILED:")
    assert calls == []  # no backup, no git, no docker


def test_a_failed_backup_stops_everything_before_the_checkout(update):
    result, calls = update(COMMIT, fake_backup_rc="3")
    assert result.returncode == 3
    assert steps(calls) == ["backup.sh"]
    assert not [c for c in calls if " fetch" in c or " checkout" in c or c.startswith("docker")]
    assert "nothing else ran" in last_line(result)


@pytest.mark.parametrize(
    ("fake", "reason"),
    [
        ({"fake_fetch_rc": "1"}, "git fetch failed"),
        ({"fake_catfile_rc": "1"}, "not found"),
        ({"fake_on_main_rc": "1"}, "not on origin/main"),
        ({"fake_older_rc": "0"}, "older than the current"),
    ],
    ids=["fetch-fails", "unknown-commit", "not-merged", "older"],
)
def test_a_commit_that_cannot_be_used_stops_after_the_backup_and_before_the_checkout(update, fake, reason):
    result, calls = update(COMMIT, **fake)
    assert result.returncode == 4
    assert reason in last_line(result)
    assert steps(calls)[0] == "backup.sh"
    assert "checkout" not in steps(calls)
    assert not [c for c in calls if c.startswith("docker")]


def test_the_current_commit_again_is_not_a_downgrade(update):
    # merge-base --is-ancestor X X is true; the same commit is a re-deploy, not "older".
    result, calls = update(CURRENT, fake_older_rc="0")
    assert result.returncode == 0, result.stdout
    assert steps(calls) == FULL_CHAIN


@pytest.mark.parametrize(
    ("fake", "status", "ran"),
    [
        ({"fake_checkout_rc": "1"}, 5, FULL_CHAIN[:3]),
        ({"fake_check_env_rc": "1"}, 6, FULL_CHAIN[:4]),
        ({"fake_build_rc": "1"}, 7, FULL_CHAIN[:5]),
        ({"fake_migrate_rc": "1"}, 8, FULL_CHAIN[:6]),
        ({"fake_up_rc": "1"}, 9, FULL_CHAIN),
    ],
    ids=["checkout", "check-env", "build", "migrate", "up"],
)
def test_each_step_runs_only_after_the_one_before_succeeded(update, fake, status, ran):
    result, calls = update(COMMIT, **fake)
    assert result.returncode == status
    assert steps(calls) == ran
    assert last_line(result).startswith("update: STOPPED")


@pytest.mark.parametrize(
    "ps",
    [
        "backend running starting\nbeat running \nedge running healthy\n",
        "backend running unhealthy\nbeat running \nedge running healthy\n",
        "backend running healthy\nedge running healthy\n",  # beat is not running
        "backend restarting \nbeat running \nedge running healthy\n",
        "",
    ],
    ids=["starting", "unhealthy", "missing-service", "restarting", "nothing-running"],
)
def test_an_unhealthy_stack_ends_with_exit_10_after_the_timeout(update, ps):
    result, calls = update(COMMIT, fake_ps=ps)
    assert result.returncode == 10
    assert "not every service was running and healthy after 3s" in last_line(result)
    assert [c for c in calls if c.startswith("sleep")] == ["sleep 1"] * 3


def test_never_migrates_backwards_and_never_touches_volumes(update):
    result, calls = update(COMMIT)
    assert result.returncode == 0
    docker = [c for c in calls if c.startswith("docker")]
    (migrate,) = [c for c in docker if " run " in c]
    assert migrate.endswith(" run --rm migrate")  # no app label and no migration name: forward only
    for call in docker:
        words = call.split()
        assert not {"down", "-v", "--volumes", "volume", "rm", "prune"} & set(words), call
    # and no command line of the script (comments aside) names one
    code = [
        line
        for line in (REPO / "deploy" / "scripts" / "update.sh").read_text().splitlines()
        if not line.lstrip().startswith("#")
    ]
    assert not [line for line in code if " down" in line or "volume" in line or "compose -v" in line]


def test_local_changes_in_the_checkout_are_refused_before_the_backup(update):
    result, calls = update(COMMIT, fake_dirty=" M backend/config/settings/prod.py\n")
    assert result.returncode == 2
    assert "local changes" in last_line(result)
    assert "backup.sh" not in calls


def test_another_update_running_is_refused_before_the_backup(update):
    result, calls = update(COMMIT, fake_flock_rc="1")
    assert result.returncode == 2
    assert "another update is running" in last_line(result)
    assert "backup.sh" not in calls


def test_a_shared_server_adds_the_proxy_compose_file(update):
    result, calls = update(COMMIT, env_text="PANEL_MODE=proxy\n")
    assert result.returncode == 0
    docker = [c for c in calls if c.startswith("docker compose")]
    assert docker and all("compose.proxy.yml" in c for c in docker)


def test_a_standalone_server_uses_only_the_prod_compose_file(update):
    result, calls = update(COMMIT)
    assert result.returncode == 0
    assert not [c for c in calls if "compose.proxy.yml" in c]


def test_a_panel_mode_line_it_could_misread_is_refused(update):
    result, calls = update(COMMIT, env_text="PANEL_MODE=proxy # shared\n")
    assert result.returncode == 2
    assert "PANEL_MODE" in last_line(result)
    assert "backup.sh" not in calls


def test_panel_self_update_adds_its_compose_file_last_and_only_when_true(update):
    (update.deploy / "compose.selfupdate.yml").write_text("services: {}\n")
    for text in ("OTHER=1\n", "PANEL_SELF_UPDATE=\n", "PANEL_SELF_UPDATE=false\n"):
        result, calls = update(COMMIT, env_text=text)
        assert result.returncode == 0, result.stdout
        assert not [c for c in calls if "compose.selfupdate.yml" in c]

    result, calls = update(COMMIT, env_text="PANEL_MODE=proxy\nPANEL_SELF_UPDATE=true\n")

    assert result.returncode == 0, result.stdout
    docker = [c for c in calls if c.startswith("docker compose")]
    assert docker and all("compose.proxy.yml -f " in c and "compose.selfupdate.yml" in c for c in docker)


def test_a_panel_self_update_line_that_is_not_true_or_false_is_refused(update):
    result, calls = update(COMMIT, env_text="PANEL_SELF_UPDATE=yes\n")
    assert result.returncode == 2
    assert "PANEL_SELF_UPDATE" in last_line(result)
    assert "backup.sh" not in calls


def test_the_dry_run_changes_nothing(update):
    result, calls = update("--dry-run", COMMIT)
    assert result.returncode == 0, result.stdout
    assert last_line(result) == "update: DRY RUN OK: nothing was changed"
    assert f"checkout {CURRENT} -> {COMMIT}" in result.stdout
    assert steps(calls) == ["check-env.sh"]  # no backup, no fetch, no checkout, no build, migrate or up
    assert [c.split(" -f ")[-1].split(" ", 1)[1] for c in calls if c.startswith("docker")] == ["config --quiet"]


def test_the_dry_run_reports_a_bad_env_file(update):
    result, calls = update("--dry-run", COMMIT, fake_check_env_rc="1")
    assert "backup.sh" not in calls
    assert result.returncode == 2
    assert "check-env.sh reports problems" in last_line(result)


def test_nothing_from_the_env_file_is_printed(update):
    secret = "sentinel-not-for-printing-0123456789"
    result, _ = update(COMMIT, env_text=f"DJANGO_SECRET_KEY={secret}\n")
    assert result.returncode == 0
    assert secret not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("name", "value"),
    [("UPDATE_HEALTH_TIMEOUT", "soon"), ("UPDATE_HEALTH_TIMEOUT", "0"), ("UPDATE_POLL_SECONDS", "-1")],
)
def test_bad_settings_are_refused_before_any_step(update, name, value):
    result, calls = update(COMMIT, **{name.lower(): value})
    assert result.returncode == 2
    assert name in last_line(result)
    assert calls == []


def test_merged_means_on_the_remote_tracking_branch_by_its_full_name(update):
    result, calls = update(COMMIT)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"git -C {update.deploy.parent} merge-base --is-ancestor {COMMIT} refs/remotes/origin/main" in calls
    assert not [c for c in calls if c.endswith(" origin/main") and "refs/remotes/" not in c]


@pytest.mark.skipif(shutil.which("git") is None, reason="git is needed")
def test_git_itself_prefers_a_local_branch_called_origin_main(tmp_path):
    """Why update.sh names refs/remotes/origin/main in full: with real git, a local branch called "origin/main" wins
    over the remote-tracking branch, so a commit that was never merged would pass the "on origin/main" check."""
    upstream, clone = tmp_path / "upstream", tmp_path / "clone"
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    who = ["-c", "user.name=t", "-c", "user.email=t@example.test"]

    def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, check=check)

    upstream.mkdir()
    git(upstream, "init", "-q", "-b", "main")
    git(upstream, *who, "commit", "-q", "--allow-empty", "-m", "merged")
    subprocess.run(["git", "clone", "-q", str(upstream), str(clone)], env=env, check=True, capture_output=True)
    git(clone, *who, "commit", "-q", "--allow-empty", "-m", "never merged")
    planted = git(clone, "rev-parse", "HEAD").stdout.strip()
    git(clone, "branch", "origin/main", planted)  # a local branch named like the remote-tracking one

    short = git(clone, "merge-base", "--is-ancestor", planted, "origin/main", check=False)
    full = git(clone, "merge-base", "--is-ancestor", planted, "refs/remotes/origin/main", check=False)
    assert short.returncode in (0,)  # the trap: the unmerged commit looks merged
    assert full.returncode in (1,)  # what update.sh asks: not on the remote's main


def test_the_build_includes_the_tools_profile_so_migrate_is_rebuilt(update):
    """Rehearsal BUG-3: without --profile tools the one-shot migrate image stayed old ("No migrations to apply")."""
    result, calls = update(COMMIT)
    assert result.returncode == 0, result.stdout
    (build,) = [c for c in calls if c.startswith("docker compose") and c.endswith(" build")]
    assert " --profile tools build" in build
