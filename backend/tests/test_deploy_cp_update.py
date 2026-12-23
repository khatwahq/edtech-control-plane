"""deploy/host (the self-update dispatcher, decision 53). The real dispatcher runs with bash against a throwaway
checkout: real git (a local "origin" folder, so nothing reaches a network), a stub update.sh, and fake flock and logger.
Every commit on the fake origin is signed with a throwaway release key made per test (real ssh-keygen); the refusals of
an unsigned or wrongly signed one are in test_deploy_cp_update_signed.py.
The fixed paths at the top of the script are rewritten in a copy, so the script itself has no test switch."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOST = REPO / "deploy" / "host"
DISPATCHER = HOST / "cp-update-dispatch"
INSTALLER = HOST / "install-cp-update.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(
    BASH is None or shutil.which("git") is None or shutil.which("ssh-keygen") is None,
    reason="bash, git and ssh-keygen are needed to run the dispatcher",
)

REQUEST_ID = "1" * 32
NAMESPACE = "edtech-panel-release-v1"
# the stub records how it was called; FAKE output comes from a file beside the checkout
UPDATE_STUB = """#!/bin/sh
echo "args: $*" >> {calls}
env >> {calls}.env
cat {output} 2>/dev/null
exit "$(cat {rc} 2>/dev/null || echo 0)"
"""


def executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


def throwaway_key(path: Path) -> Path:
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(path)], check=True)
    return path


def pin_line(key: Path) -> str:
    kind, encoded = key.with_name(f"{key.name}.pub").read_text().split()[:2]
    return f'edtech-panel-release namespaces="{NAMESPACE}" {kind} {encoded}\n'


def ssh_sign(key: Path, message: bytes, namespace: str = NAMESPACE) -> bytes:
    done = subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", namespace], input=message, capture_output=True, check=True
    )
    return done.stdout


def release_message(commit: str) -> bytes:
    return f"{NAMESPACE}\ncommit {commit}\n".encode()


def rewrite(source: Path, target: Path, values: dict[str, str]) -> None:
    text = source.read_text()
    for old, new in values.items():
        assert old in text, old
        text = text.replace(old, new)
    executable(target, text)


class Host:
    def __init__(self, root: Path):
        self.root = root
        self.repo = root / "control-plane"
        self.base = root / "cp-update"
        self.logs = root / "log"
        self.inbox = self.base / "inbox"
        self.outbox = self.base / "outbox"
        self.calls = root / "calls"
        self.syslog = root / "syslog"
        self.fake_output = root / "update-output"
        self.fake_rc = root / "update-rc"
        self.upstream = root / "upstream"
        self.env = dict(
            os.environ,
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CONFIG_SYSTEM="/dev/null",
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@example.test",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@example.test",
        )
        bin_dir = root / "bin"
        for folder in (self.inbox, self.outbox, self.base / "taken", self.logs, bin_dir, self.upstream):
            folder.mkdir(parents=True)
        executable(bin_dir / "flock", "#!/bin/sh\nexit 0\n")
        executable(bin_dir / "logger", f'#!/bin/sh\necho "$*" >> {self.syslog}\n')

        self.key = throwaway_key(root / "release_key")
        self.pin = root / "etc" / "release_signers"
        self.pin.parent.mkdir()
        self.pin.write_text(pin_line(self.key))

        self.git(self.upstream, "init", "-q", "-b", "main")
        stub = UPDATE_STUB.format(calls=self.calls, output=self.fake_output, rc=self.fake_rc)
        (self.upstream / "deploy" / "scripts").mkdir(parents=True)
        executable(self.upstream / "deploy" / "scripts" / "update.sh", stub)
        self.write("deploy/env.example", "DOMAIN=\n")
        self.write(".gitignore", "deploy/.env\n")
        self.old = self.commit("first")
        self.current = self.commit("second", {"a.txt": "a"})
        subprocess.run(["git", "clone", "-q", str(self.upstream), str(self.repo)], env=self.env, check=True)
        (self.repo / "deploy" / ".env").write_text("DOMAIN=sentinel-value-never-shown\n")

        self.script = root / "dispatch"
        rewrite(
            DISPATCHER,
            self.script,
            {
                "/opt/control-plane": str(self.repo),
                "/var/lib/cp-update": str(self.base),
                "/var/log/cp-update": str(self.logs),
                "/etc/cp-update": str(self.pin.parent),
                "SAFE_PATH=/usr/sbin": f"SAFE_PATH={bin_dir}:/usr/sbin",
                "OWNER_UID=0": f"OWNER_UID={os.getuid()}",
            },
        )
        self.harden()

    def harden(self) -> None:
        subprocess.run(["chmod", "-R", "go-w", str(self.root)], check=True)

    def git(self, repo: Path, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=self.env, check=True)
        return done.stdout.strip()

    def write(self, name: str, text: str) -> None:
        path = self.upstream / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, message: str, files: dict[str, str] | None = None) -> str:
        for name, text in (files or {}).items():
            self.write(name, text)
        self.git(self.upstream, "add", "-A")
        self.git(self.upstream, "commit", "-q", "--allow-empty", "-m", message)
        return self.signed_head()

    def signed_head(self) -> str:
        commit = self.git(self.upstream, "rev-parse", "HEAD")
        self.publish_signature(commit, ssh_sign(self.key, release_message(commit)))
        return commit

    def publish_signature(self, commit: str, signature: bytes) -> None:
        """What the owner pushes: a tag on the blob, named after the commit."""
        path = self.root / "signature"
        path.write_bytes(signature)
        blob = self.git(self.upstream, "hash-object", "-w", "--no-filters", str(path))
        self.git(self.upstream, "update-ref", f"refs/tags/panel-release/{commit}", blob)

    def merge(self, branch_files: dict[str, str], subject: str, title: str) -> tuple[str, str]:
        """A pull request merged the way GitHub does it: (the branch's own commit, the merge commit on main)."""
        self.git(self.upstream, "checkout", "-q", "-b", "feature")
        inner = self.commit("work in progress", branch_files)
        self.git(self.upstream, "checkout", "-q", "main")
        self.git(self.upstream, "merge", "-q", "--no-ff", "feature", "-m", subject, "-m", title)
        self.git(self.upstream, "branch", "-q", "-D", "feature")
        return inner, self.signed_head()

    def preview(self, to: str, request_id: str = REQUEST_ID) -> str:
        return f"v1 {request_id} preview {to}\n"

    def put(self, text: str | bytes, name: str = "request") -> Path:
        path = self.inbox / name
        path.write_bytes(text.encode() if isinstance(text, str) else text)
        return path

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [BASH, str(self.script), *args],
            capture_output=True,
            text=True,
            timeout=60,
            env=dict(self.env, **env),
            check=False,
        )

    def result(self, request_id: str = REQUEST_ID) -> dict:
        return json.loads((self.outbox / f"{request_id}.result").read_text())

    def dry_runs(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def logged(self) -> str:
        return self.syslog.read_text() if self.syslog.exists() else ""


@pytest.fixture
def host(tmp_path):
    tmp_path.chmod(0o755)
    return Host(tmp_path)


def assert_nothing_happened(host: Host) -> None:
    assert host.dry_runs() == []
    assert list(host.outbox.iterdir()) == []
    assert list(host.inbox.iterdir()) == []
    assert list((host.base / "taken").iterdir()) == []


# --- a good preview ---------------------------------------------------------------------------------------------------


def test_a_preview_reports_the_change_and_only_dry_runs(host):
    _, target = host.merge(
        {
            "backend/finance/migrations/0007_thing.py": "",
            "backend/finance/migrations/__init__.py": "",
            "deploy/nginx/panel.conf.template": "x",
            "deploy/env.example": "DOMAIN=\nNEW_KEY=example-default\n",
        },
        "Merge pull request #7 from someone/feature",
        'A "quoted" title \\ with a backslash',
    )
    host.put(host.preview(target))
    head_before = host.git(host.repo, "rev-parse", "HEAD")

    done = host.run()

    assert done.returncode == 0, done.stdout + done.stderr
    result = host.result()
    assert (result["state"], result["code"], result["exit_code"]) == ("finished", "ok", 0)
    assert (result["from"], result["to"], result["main"]) == (host.current, target, target)
    assert result["from_title"] == "second"
    assert result["merges"] == [
        {
            "commit": target,
            "subject": "Merge pull request #7 from someone/feature",
            "title": 'A "quoted" title \\ with a backslash',
        }
    ]
    assert result["migrations"] == {"finance": 1}
    assert result["new_env_keys"] == ["NEW_KEY"]
    assert result["host_files"] == ["deploy/nginx/panel.conf.template"]
    assert re.fullmatch(r"[0-9a-f]{64}", result["dispatcher_sha256"])
    assert host.dry_runs() == [f"args: --dry-run {target}"]
    # nothing was checked out, and the request is gone
    assert host.git(host.repo, "rev-parse", "HEAD") == head_before
    assert list(host.inbox.iterdir()) == []
    assert json.loads((host.outbox / f"{REQUEST_ID}.status").read_text())["state"] == "finished"
    for file in host.outbox.iterdir():
        assert file.stat().st_mode & 0o777 == 0o644
        assert "sentinel-value" not in file.read_text()
    (raw,) = host.logs.iterdir()
    assert raw.stat().st_mode & 0o777 == 0o600


def test_the_panel_sees_only_lines_the_deploy_scripts_write(host):
    host.fake_output.write_text(
        "FIX: SOMETHING is empty\n"
        'failed to read deploy/.env: unexpected character in "secret-from-env"\n'
        "\x1b[31mNOTE: coloured\x1b[0m\n"
        "update: FAILED: check-env.sh reports problems\n"
    )
    host.fake_rc.write_text("2")
    host.put(host.preview(host.current))

    host.run()

    result = host.result()
    assert (result["code"], result["exit_code"]) == ("dry_run_failed", 2)
    assert result["last_line"] == "update: FAILED: check-env.sh reports problems"
    shown = (host.outbox / f"{REQUEST_ID}.log").read_text()
    assert shown == "FIX: SOMETHING is empty\nupdate: FAILED: check-env.sh reports problems\n"
    (raw,) = host.logs.iterdir()
    assert "secret-from-env" in raw.read_text()  # root keeps the whole output


def test_the_environment_of_the_caller_never_reaches_update_sh(host):
    host.put(host.preview(host.current))

    host.run(UPDATE_HEALTH_TIMEOUT="1", BACKUP_DIR="/somewhere", REPO="/elsewhere", COMPOSE_FILE="x.yml")

    seen = dict(line.split("=", 1) for line in Path(f"{host.calls}.env").read_text().splitlines() if "=" in line)
    assert set(seen) <= {"PATH", "LC_ALL", "PWD", "SHLVL", "_", "OLDPWD"}
    assert seen["LC_ALL"] == "C"


# --- refusals -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "v1 {id} preview {to} --force\n",
        "v1 {id} preview --dry-run\n",
        "v1 {id} preview {to}; id\n",
        "v1 {id} preview {to}\nv1 {id} preview {to}\n",
        "v1 {id} preview {to}\n\n",
        "v1 {id} preview {upper}\n",
        "v1 {id} preview {short}\n",
        "v1 {id} preview main\n",
        "v1 {short} preview {to}\n",
        "v2 {id} preview {to}\n",
        "v1 {id} update {to}\n",
        "v1 {id} run {to}\n",
        "v1  {id} preview {to}\n",
        " v1 {id} preview {to}\n",
        "v1 {id} preview {to}\r\n",
        "v1 ../../{id} preview {to}\n",
        "",
    ],
)
def test_anything_outside_the_grammar_is_rejected_and_deleted(host, line):
    host.put(line.format(id=REQUEST_ID, to=host.current, upper=host.current.upper(), short="abc123"))

    done = host.run()

    assert done.returncode == 0, done.stderr
    assert_nothing_happened(host)
    assert "rejected" in host.logged()


@pytest.mark.parametrize("extra", [b"\x00", b"\x00; id", b"x" * 200], ids=["nul", "nul-and-more", "oversize"])
def test_hidden_or_oversize_bytes_are_rejected(host, extra):
    host.put(f"v1 {REQUEST_ID} preview {host.current}".encode() + extra)

    host.run()

    assert_nothing_happened(host)
    assert "rejected" in host.logged()


def test_the_syslog_line_holds_only_a_sanitized_prefix(host):
    host.put("$(rm)\x1b[2J`x`\n;&|" + "A" * 60)

    host.run()

    (line,) = [entry for entry in host.logged().splitlines() if "rejected" in entry]
    assert re.fullmatch(r"-t cp-update -- rejected: [a-z ]+; length=\d+ prefix='[A-Za-z0-9 ._-]{0,40}'", line)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "folder", "fifo"])
def test_only_a_plain_file_with_one_name_is_read(host, kind):
    real = host.root / "elsewhere"
    real.write_text(host.preview(host.current))
    entry = host.inbox / "request"
    if kind == "symlink":
        entry.symlink_to(real)
    elif kind == "hardlink":
        os.link(real, entry)
    elif kind == "folder":
        entry.mkdir()
        (entry / "inside").symlink_to(real)
    else:
        os.mkfifo(entry)

    done = host.run()

    assert done.returncode == 0, done.stderr
    assert_nothing_happened(host)
    assert real.read_text() == host.preview(host.current)  # what a link points at is never touched


def test_a_flood_is_cut_to_five_files(host):
    for number in range(12):
        path = host.put(host.preview(host.current, f"{number:032x}"), f"r{number}")
        os.utime(path, (1000 + number, 1000 + number))

    host.run()

    answered = sorted(path.stem for path in host.outbox.glob("*.result"))
    assert answered == [f"{number:032x}" for number in range(5)]
    assert list(host.inbox.iterdir()) == []
    assert "inbox flood: 12 entries, deleting 7" in host.logged()


def test_a_name_ending_in_a_newline_is_still_taken(host):
    host.put(host.preview(host.current), "request\n")

    host.run()

    assert list(host.inbox.iterdir()) == []
    assert host.result()["code"] == "ok"


def test_a_write_in_progress_is_left_alone(host):
    partial = host.put("v1 half", ".partial")

    host.run()

    assert partial.exists()
    assert list(host.outbox.iterdir()) == []


def test_an_id_is_answered_only_once(host):
    host.put(host.preview(host.current))
    host.run()
    first = (host.outbox / f"{REQUEST_ID}.result").read_text()

    host.put(host.preview(host.old))
    host.run()

    assert (host.outbox / f"{REQUEST_ID}.result").read_text() == first
    assert len(host.dry_runs()) == 1
    assert "duplicate_id" in host.logged()


def refused(host: Host, reason: str, line: str | None = None, to: str | None = None) -> None:
    host.put(line or host.preview(to))
    done = host.run()
    assert done.returncode == 0, done.stderr
    result = host.result()
    assert (result["state"], result["code"]) == ("refused", reason)
    assert host.dry_runs() == []  # update.sh never ran


def test_an_older_commit_is_refused(host):
    refused(host, "older_than_current", to=host.old)


def test_an_unknown_commit_is_refused(host):
    refused(host, "unknown_commit", to="d" * 40)


def test_a_commit_that_is_not_on_main_is_refused(host):
    host.git(host.upstream, "checkout", "-q", "-b", "other")
    elsewhere = host.commit("never merged", {"b.txt": "b"})
    host.git(host.upstream, "checkout", "-q", "main")
    refused(host, "not_on_main", to=elsewhere)


def test_a_commit_inside_a_merged_branch_is_refused(host):
    inner, _ = host.merge({"b.txt": "b"}, "Merge pull request #8", "b")
    refused(host, "not_on_main", to=inner)


def test_a_newer_commit_that_lacks_what_runs_now_is_refused(host):
    """HEAD is on a commit main does not contain in the asked one's history: going there would drop it."""
    (host.repo / "local.txt").write_text("x")
    host.git(host.repo, "add", "local.txt")
    host.git(host.repo, "commit", "-q", "-m", "only on the server")
    host.harden()
    newer = host.commit("third", {"c.txt": "c"})
    refused(host, "older_than_current", to=newer)


def test_a_dirty_tree_is_refused(host):
    (host.repo / "a.txt").write_text("changed by hand")
    host.harden()
    refused(host, "dirty_tree", to=host.current)


@pytest.mark.parametrize("path", [".", ".git/config", "deploy/scripts/update.sh"])
def test_a_checkout_others_can_write_is_refused_before_any_git_command(host, path):
    (host.repo / path).chmod(0o777)
    refused(host, "unsafe_checkout", to=host.current)
    assert host.result()["from"] == ""


def test_a_failed_fetch_is_refused(host):
    shutil.rmtree(host.upstream)
    refused(host, "fetch_failed", to=host.current)


def test_a_run_line_with_a_stale_from_is_refused(host):
    refused(host, "stale_request", line=f"v1 {REQUEST_ID} run {host.old} {host.current}\n")


def test_this_version_never_runs_an_update(host):
    newer = host.commit("third", {"c.txt": "c"})
    refused(host, "not_supported", line=f"v1 {REQUEST_ID} run {host.current} {newer}\n")
    assert host.git(host.repo, "rev-parse", "HEAD") == host.current


def test_it_takes_no_argument(host):
    host.put(host.preview(host.current))
    done = host.run("--anything")
    assert done.returncode == 126
    assert host.dry_runs() == []


def test_old_results_are_pruned(host):
    for number in range(55):
        for suffix in ("result", "status", "log"):
            path = host.outbox / f"{number:032x}.{suffix}"
            path.write_text("{}")
            os.utime(path, (1000 + number, 1000 + number))

    host.run()

    assert sorted(path.stem for path in host.outbox.glob("*.result")) == [f"{n:032x}" for n in range(5, 55)]
    assert len(list(host.outbox.iterdir())) == 150


# --- the shipped files ----------------------------------------------------------------------------------------------


def test_the_shipped_script_has_the_fixed_values_and_no_way_to_change_the_host():
    text = DISPATCHER.read_text()
    assert text.startswith("#!/bin/bash -p\n")
    for line in (
        "readonly REPO=/opt/control-plane",
        "readonly INBOX=/var/lib/cp-update/inbox",
        "readonly SAFE_PATH=/usr/sbin:/usr/bin:/sbin:/bin",
        "readonly OWNER_UID=0",
    ):
        assert f"\n{line}\n" in text
    commands = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    # the only run of update.sh is the dry run, and no other command can change what is deployed
    assert commands.count('"$UPDATE_SH"') == 1 and '"$UPDATE_SH" --dry-run "$REQ_TO"' in commands
    for word in ("docker", "checkout --", "safe_git checkout", "safe_git reset", "safe_git merge ", "eval", "source "):
        assert word not in commands, word


def test_every_removal_names_a_fixed_path():
    for line in DISPATCHER.read_text().splitlines():
        if re.match(r"\s*rm\s", line):
            targets = line.split(" -- ", 1)[1].split()
            assert all(t.strip('"').startswith(("/var/lib/cp-update/", "/var/log/cp-update/")) for t in targets), line


def test_only_the_opt_in_file_mounts_the_request_folders_and_only_into_the_worker():
    """OFF: the stack's own files give no container the folders or the reserved uid. deploy/compose.selfupdate.yml,
    used only with PANEL_SELF_UPDATE=true, gives them to the default worker alone, the answers read only."""
    for compose in (REPO / "deploy").glob("compose*.yml"):
        text = compose.read_text()
        if compose.name == "compose.selfupdate.yml":
            continue
        assert "cp-update" not in text and "10871" not in text and "cpworker" not in text, compose.name
    lines = [
        line.rstrip()
        for line in (REPO / "deploy" / "compose.selfupdate.yml").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert lines == [
        "services:",
        "  worker:",
        '    user: "10871:10871"',
        "    volumes:",
        "      - type: bind",
        "        source: /var/lib/cp-update/inbox",
        "        target: /var/lib/cp-update/inbox",
        "        bind: {create_host_path: false}",
        "      - type: bind",
        "        source: /var/lib/cp-update/outbox",
        "        target: /var/lib/cp-update/outbox",
        "        read_only: true",
        "        bind: {create_host_path: false}",
    ]


def test_the_reserved_uid_is_the_same_in_the_image_and_the_installer():
    uid = re.search(r"^readonly WORKER_UID=(\d+)$", INSTALLER.read_text(), re.M).group(1)
    dockerfile = (REPO / "backend" / "Dockerfile").read_text()
    assert f"groupadd --gid {uid} cpworker" in dockerfile
    assert f"useradd --uid {uid} --gid cpworker" in dockerfile
    assert "USER cpworker" not in dockerfile


# --- the installer --------------------------------------------------------------------------------------------------


@pytest.fixture
def installer(tmp_path):
    tmp_path.chmod(0o755)
    repo = tmp_path / "control-plane"
    shutil.copytree(HOST, repo / "deploy" / "host")
    calls = tmp_path / "calls"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("systemctl", "chown", "flock"):
        executable(bin_dir / name, f'#!/bin/sh\necho "{name} $*" >> {calls}\nexit 0\n')
    executable(bin_dir / "getent", '#!/bin/sh\n[ "$1" = "$FAKE_TAKEN" ]\n')
    daemon = tmp_path / "daemon.json"
    script = repo / "deploy" / "host" / "install-cp-update.sh"
    rewrite(
        INSTALLER,
        script,
        {
            "/opt/control-plane": str(repo.resolve()),
            "/usr/local/lib/cp-update": str(tmp_path / "lib"),
            "/etc/systemd/system": str(tmp_path / "units"),
            "/var/lib/cp-update": str(tmp_path / "state"),
            "/var/log/cp-update": str(tmp_path / "log"),
            "/etc/cp-update": str(tmp_path / "pin"),
            "/etc/docker/daemon.json": str(daemon),
            "OWNER_UID=0": f"OWNER_UID={os.getuid()}",
        },
    )
    subprocess.run(["chmod", "-R", "go-w", str(tmp_path)], check=True)

    def go(*args: str, taken: str = "") -> tuple[subprocess.CompletedProcess[str], str]:
        env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", FAKE_TAKEN=taken)
        done = subprocess.run(
            [BASH, str(script), *args], capture_output=True, text=True, timeout=30, env=env, check=False
        )
        return done, calls.read_text() if calls.exists() else ""

    go.root = tmp_path  # type: ignore[attr-defined]
    go.daemon = daemon  # type: ignore[attr-defined]
    return go


def test_the_installer_places_the_files_and_the_folders(installer):
    done, calls = installer()

    assert done.returncode == 0, done.stdout + done.stderr
    root = installer.root
    assert (root / "lib" / "cp-update-dispatch").read_text() == DISPATCHER.read_text()
    assert (root / "lib" / "cp-update-dispatch").stat().st_mode & 0o777 == 0o755
    assert {p.name for p in (root / "units").iterdir()} == {"cp-update.path", "cp-update.service"}
    modes = {name: (root / "state" / name).stat().st_mode & 0o777 for name in ("inbox", "taken", "outbox")}
    assert modes == {"inbox": 0o700, "taken": 0o700, "outbox": 0o755}
    assert f"chown 10871:10871 {root / 'state' / 'inbox'}" in calls
    assert "systemctl enable --now cp-update.path" in calls
    # the folder for the release key, without a key: the owner writes it, never the checkout
    assert (root / "pin").stat().st_mode & 0o777 == 0o755 and list((root / "pin").iterdir()) == []
    assert "unsigned_release" in done.stdout
    assert len(re.findall(r"^[0-9a-f]{64}  ", done.stdout, re.M)) == 3


@pytest.mark.parametrize("problem", ["argument", "uid-taken", "gid-taken", "userns", "writable"])
def test_the_installer_refuses_and_installs_nothing(installer, problem):
    args, taken = (), ""
    if problem == "argument":
        args = ("--force",)
    elif problem == "uid-taken":
        taken = "passwd"
    elif problem == "gid-taken":
        taken = "group"
    elif problem == "userns":
        installer.daemon.write_text('{"userns-remap": "default"}')
    else:
        (installer.root / "control-plane" / "deploy" / "host" / "cp-update-dispatch").chmod(0o777)

    done, calls = installer(*args, taken=taken)

    assert done.returncode == 1
    assert not (installer.root / "lib").exists() and not (installer.root / "state").exists()
    assert "systemctl" not in calls
