"""ARCHITECTURE.md §4, "tests that prove there is no generic run-command path", extended in PR 3e:

1. the surface of remote is exactly ``deploy``, ``dry_run``, ``bootstrap``, ``install_features`` (PR 3h),
   ``rotate_features`` (GAP 7), the four prepare steps (GAP 4, 4b) and the two panel-endpoints verbs (GAP 15), with
   model ids and enums for parameters (and the deploy's registry password as bytes, for stdin);
2. only ``remote.services`` reaches the SSH client, and ``asyncssh`` is imported only by ``remote.transport``;
3. the argv corpus: hostile inputs either raise before any connection or build exactly the dispatcher's form.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import io
import json
import shutil
import subprocess
import tarfile
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest

from remote import actions
from remote import services as remote
from remote.actions import BootstrapMode, RemoteAction

BACKEND = Path(__file__).resolve().parents[2]
HOSTILE_VERSIONS = [
    "",
    "v1.0.0; id",
    "v1.0.0 && id",
    "$(id)",
    "`id`",
    "v1.0.0\nid",
    "v1.0.0\n",
    "v1.0.0\r",
    "v1.0.0\x00",
    " v1.0.0",
    "v1.0.0 ",
    "v1.0.0  --dry-run",
    "v1.0.0 --force",
    "--force",
    "v1.0",
    "v1.0.0.0",
    "1.0.0",
    "V1.0.0",
    "v01.0.0",
    "v1.00.0",
    "v1.0.0-rc1",
    "v1.0.0+build",
    "v\u0661.\u0660.\u0660",  # Arabic-Indic digits
    "v\uff11.0.0",  # a full-width digit
    "v1.0.0" + "0" * 40,
    "v" + "1" * 40 + ".0.0",
    "v1.0.0'",
    'v1.0.0"',
    "v1.0.0|id",
    "v1.0.0>x",
    "v1.0.0\tid",
    "deploy v1.0.0",
    None,
    1,
    b"v1.0.0",
]
GOOD_VERSIONS = ["v0.0.0", "v1.2.3", "v10.20.30", "v1.0.10"]
HOSTILE_SLUGS = ["", "A", "a_b", "-a", "a-", "a--b", "a b", "a;id", "$(id)", "a\nb", "é", "a" * 64, None]
HOSTILE_DOMAINS = [
    "",
    "localhost",
    "example.com;id",
    "example.com id",
    "example.com\n",
    "-a.example.com",
    "a-.example.com",
    "EXAMPLE.com",
    "example.123",
    "example..com",
    "https://example.com",
    "example.com/x",
    "example.com:22",
    "ex$(id).com",
    "a" * 64 + ".com",
    ("a" * 60 + ".") * 5 + "com",
    None,
]


SURFACE = {
    "deploy", "dry_run", "bootstrap", "install_features", "rotate_features", "prepare_scan", "prepare_baseline",
    "prepare", "prepare_close", "endpoints_show", "endpoints_update", "purge_demo_dry_run", "purge_demo_apply",
    "set_stage_live",
}  # fmt: skip


def test_the_surface_is_exactly_deploy_dry_run_bootstrap_install_features_rotate_features_prepare_and_endpoints():
    public = {name for name, value in vars(remote).items() if callable(value) and not name.startswith("_")}
    own = {name for name in public if getattr(vars(remote)[name], "__module__", "") == remote.__name__}
    assert own - {"RemoteRefused"} == SURFACE
    assert set(remote.__all__) == SURFACE
    assert set(RemoteAction.values) == SURFACE


@pytest.mark.parametrize(
    ("function", "expected"),
    [
        (
            remote.deploy,
            {
                "server_id": uuid.UUID,
                "release_id": uuid.UUID,
                "registry_password": bytes,
                "on_output": Callable[[bytes], None] | None,  # sees the output (remote.live_steps); never sent
            },
        ),
        (remote.dry_run, {"server_id": uuid.UUID, "release_id": uuid.UUID}),
        (remote.bootstrap, {"server_id": uuid.UUID, "mode": BootstrapMode}),
        (remote.install_features, {"server_id": uuid.UUID, "file_id": uuid.UUID}),
        (remote.rotate_features, {"server_id": uuid.UUID, "rotation_id": uuid.UUID, "file_id": uuid.UUID}),
        (remote.prepare_scan, {"server_id": uuid.UUID, "prepare_id": uuid.UUID}),
        (remote.prepare_baseline, {"server_id": uuid.UUID, "prepare_id": uuid.UUID, "release_id": uuid.UUID}),
        (remote.prepare, {"server_id": uuid.UUID, "prepare_id": uuid.UUID, "release_id": uuid.UUID}),
        (remote.prepare_close, {"server_id": uuid.UUID, "prepare_id": uuid.UUID}),
        (remote.endpoints_show, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
        (remote.endpoints_update, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
        (remote.purge_demo_dry_run, {"server_id": uuid.UUID, "row_id": uuid.UUID}),
        (remote.purge_demo_apply, {"server_id": uuid.UUID, "row_id": uuid.UUID}),
        (remote.set_stage_live, {"server_id": uuid.UUID, "row_id": uuid.UUID}),
    ],
)
def test_parameters_are_model_ids_and_enums_never_a_free_string(function, expected):
    hints = inspect.get_annotations(function, eval_str=True)
    parameters = inspect.signature(function).parameters
    assert {name: hints[name] for name in parameters} == expected
    assert str not in expected.values()


def _imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names |= {module, *(f"{module}.{alias.name}" for alias in node.names)}
            if node.level:
                names |= {f".{alias.name}" for alias in node.names} | {f".{module}"}
    return names


def test_only_remote_services_reaches_the_ssh_client():
    users = []
    for path in BACKEND.rglob("*.py"):
        rel = path.relative_to(BACKEND)
        if rel.parts[0] in {".venv", "tests"} or rel.as_posix() == "remote/transport.py":
            continue
        names = _imports(path)
        if names & {"remote.transport", ".transport", "remote.transport.run"} or any(
            name.startswith("asyncssh") or name.startswith("paramiko") for name in names
        ):
            users.append(rel.as_posix())
    assert users == ["remote/services.py"]
    assert "asyncssh" in _imports(BACKEND / "remote" / "transport.py")


@pytest.mark.parametrize("version", HOSTILE_VERSIONS)
def test_a_hostile_version_raises_before_any_command_is_built(version):
    for builder in (actions.deploy_command, actions.dry_run_command):
        with pytest.raises(actions.InvalidArgument):
            builder(version)


@pytest.mark.parametrize("version", GOOD_VERSIONS)
def test_a_good_version_builds_exactly_the_dispatcher_form(version):
    assert actions.deploy_command(version) == f"deploy {version}"
    assert actions.dry_run_command(version) == f"deploy {version} --dry-run"
    for command in (actions.deploy_command(version), actions.dry_run_command(version)):
        assert actions.DISPATCHER.fullmatch(command) and len(command) <= actions.DISPATCHER_MAX


def test_the_dispatcher_pattern_is_the_platforms_own():
    """Copied from the platform's scripts/server/edtech-ops-dispatch (``RE=...`` and the 64-character limit); the
    integration test runs the same dispatcher. A change on either side must change both."""
    assert actions.DISPATCHER.pattern == (r"deploy (v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*))( --dry-run)?")
    assert actions.DISPATCHER_MAX == 64
    dispatcher = (BACKEND / "tests" / "remote" / "sshd" / "edtech-ops-dispatch").read_text(encoding="utf-8")
    assert "readonly RE='^" + actions.DISPATCHER.pattern + "$'" in dispatcher
    assert "[ ${#request} -le 64 ]" in dispatcher


@pytest.mark.parametrize("slug", HOSTILE_SLUGS)
def test_a_hostile_slug_never_reaches_the_bootstrap_command(slug):
    with pytest.raises(actions.InvalidArgument):
        actions.bootstrap_command(BootstrapMode.RUN, slug, "example.com")


@pytest.mark.parametrize("domain", HOSTILE_DOMAINS)
def test_a_hostile_domain_never_reaches_the_bootstrap_command(domain):
    with pytest.raises(actions.InvalidArgument):
        actions.bootstrap_command(BootstrapMode.RUN, "client-a", domain)


@pytest.mark.parametrize("mode", ["", "RUN", "run;id", "shell", "id", None, "run "])
def test_a_mode_outside_the_enum_is_refused(mode):
    with pytest.raises(actions.InvalidArgument):
        actions.bootstrap_command(mode, "client-a", "example.com")


@pytest.mark.parametrize("mode", BootstrapMode.values)
def test_the_bootstrap_command_has_its_one_fixed_form(mode):
    command = actions.bootstrap_command(mode, "client-a", "lms.example.com")
    assert command == f"bash /root/edtech-bootstrap/bootstrap.sh {mode} client-a lms.example.com"
    assert actions.BOOTSTRAP_FORM.fullmatch(command)


def test_features_install_is_the_literal_with_no_argument():
    """design/phase-3.md §3.6: ``features install``, the file on stdin; nothing a caller passes reaches the command."""
    assert actions.features_install_command() == "features install"
    assert actions.FEATURES_INSTALL_FORM.fullmatch(actions.features_install_command())
    assert inspect.signature(actions.features_install_command).parameters == {}


@pytest.mark.parametrize(
    "command",
    ["features install ", " features install", "features install x", "features  install", "features install\n",
     "features install; id", "features installx", "Features install", "features", "install", "deploy v1.0.0"],
)  # fmt: skip
def test_the_features_form_matches_the_literal_only(command):
    assert not actions.FEATURES_INSTALL_FORM.fullmatch(command)


@pytest.mark.parametrize("value", [b"", "a string", None, 1, bytearray(b"x"), b"x" * (actions.FEATURES_STDIN_MAX + 1)])
def test_features_stdin_is_a_bounded_byte_string(value):
    with pytest.raises(actions.InvalidArgument):
        actions.check_features_stdin(value)


def test_features_stdin_accepts_up_to_the_platforms_limit():
    assert actions.FEATURES_STDIN_MAX == 65_536
    assert actions.check_features_stdin(b"x" * 65_536) == b"x" * 65_536


def test_the_features_command_never_reaches_the_deploy_dispatcher_pattern():
    assert not actions.DISPATCHER.fullmatch(actions.features_install_command())


# --- GAP 7: features rotate ------------------------------------------------------------------------------------------

ROTATION = b'{\n  "format": "edtech-features-rotation/1",\n  "payload": "p",\n  "signature": "s"\n}\n'
PAIRED = b'{\n  "format": "edtech-features/1",\n  "payload": "q",\n  "signature": "t"\n}\n'


def test_features_rotate_is_the_literal_with_no_argument():
    """Platform FEATURES_INSTALL.md "Key rotation": the sudoers entry allows exactly ``rotate``; the root-only
    ``--without-paired-file`` can never be built."""
    assert actions.features_rotate_command() == "features rotate"
    assert inspect.signature(actions.features_rotate_command).parameters == {}
    assert not actions.DISPATCHER.fullmatch(actions.features_rotate_command())


@pytest.mark.parametrize(
    "command",
    ["features rotate ", "features rotate --without-paired-file", "features rotate x", "features  rotate",
     "features rotate\n", "features rotate; id", "Features rotate", "features install", "rotate"],
)  # fmt: skip
def test_the_rotate_form_matches_the_literal_only(command):
    assert not actions.FEATURES_ROTATE_FORM.fullmatch(command)


def test_the_rotation_stdin_is_the_two_files_verbatim_with_no_separator():
    stdin = actions.rotation_stdin(ROTATION, PAIRED)
    assert stdin == ROTATION + PAIRED
    # the installer's split: after the FIRST line that is exactly "}", both parts back byte for byte
    lines = stdin.split(b"\n")
    cut = sum(len(line) + 1 for line in lines[: lines.index(b"}") + 1])
    assert (stdin[:cut], stdin[cut:]) == (ROTATION, PAIRED)


@pytest.mark.parametrize(
    "rotation",
    [ROTATION[:-1], ROTATION.replace(b"\n}\n", b"}\n"), ROTATION.replace(b"\n}\n", b"\n}\r\n"),
     b'{"format":"edtech-features-rotation/1"}\n', b"}\n" + ROTATION, ROTATION + b"\n", b""],
)  # fmt: skip
def test_a_rotation_without_the_installers_framing_is_never_sent(rotation):
    with pytest.raises(actions.InvalidArgument):
        actions.rotation_stdin(rotation, PAIRED)


@pytest.mark.parametrize(
    ("rotation", "paired"),
    [(ROTATION, b""), (ROTATION, "text"), (None, PAIRED), (ROTATION, b"x" * (actions.FEATURES_STDIN_MAX + 1)),
     (b" " * actions.FEATURES_STDIN_MAX + ROTATION, PAIRED)],
)  # fmt: skip
def test_each_part_is_a_bounded_byte_string(rotation, paired):
    with pytest.raises(actions.InvalidArgument):
        actions.rotation_stdin(rotation, paired)


# --- GAP 4: the two root commands of "prepare a new server" -----------------------------------------------------------

BLOB = "AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43
HOSTILE_FROM = [
    "", " ", "192.0.2.4;id", "192.0.2.4 && id", "$(id)", "192.0.2.4/33", "198.51.100.1/8", "192.0.2.4\n", "example.com",
    "192.0.2.4,", ",192.0.2.4", "192.0.2", "192.0.2.4 198.51.100.8", "192.0.2.4'", None, 1, "1" * 300,
]  # fmt: skip


@pytest.mark.parametrize("slug", HOSTILE_SLUGS)
def test_a_hostile_slug_never_reaches_the_prepare_command(slug):
    with pytest.raises(actions.InvalidArgument):
        actions.prepare_command(slug, "203.0.113.5")


@pytest.mark.parametrize("value", HOSTILE_FROM)
def test_a_hostile_from_never_reaches_the_prepare_command(value):
    with pytest.raises(actions.InvalidArgument):
        actions.prepare_command("client-a", value)


def test_the_prepare_command_has_its_one_fixed_form():
    command = actions.prepare_command("client-a", "203.0.113.5, 2001:db8::/32")
    assert actions.PREPARE_FORM.fullmatch(command)
    assert "--app-dir /opt/edtech/client-a --backup-dir /opt/edtech/client-a/backups" in command
    assert "--from 203.0.113.5,2001:db8::/32 " in command
    assert "sha256sum -c --quiet --strict SHA256SUMS" in command and "curl" not in command and "wget" not in command
    assert command.startswith("set -eu; umask 077; exec 2>&1; ")
    # another slug in the backup folder than in the app folder does not match the form
    assert not actions.PREPARE_FORM.fullmatch(command.replace("/opt/edtech/client-a/backups", "/opt/edtech/x/backups"))


@pytest.mark.parametrize(
    "line",
    ["", "ssh-rsa " + BLOB, "ssh-ed25519 " + BLOB[:-1], "ssh-ed25519 " + BLOB + "'", "ssh-ed25519 '$(id)'",
     "ssh-ed25519", "ssh-ed25519 " + BLOB.replace("A", "/", 30), None],
)  # fmt: skip
def test_the_close_command_takes_only_an_ed25519_public_key(line):
    with pytest.raises(actions.InvalidArgument):
        actions.prepare_close_command(line)


def test_the_close_command_removes_exactly_the_panels_own_line():
    command = actions.prepare_close_command(f"ssh-ed25519 {BLOB} cp-bootstrap-server-1")
    assert actions.PREPARE_CLOSE_FORM.fullmatch(command)
    assert f"grep -v -F -- '{BLOB}' " in command and "cp-bootstrap" not in command


@pytest.mark.parametrize(
    "name", ["", ".hidden", "a/b", "../x", "a..b", "edtech-ops.pub", "SHA256SUMS", "x" * 65, "a b"]
)
def test_a_script_name_is_a_plain_file_name(name):
    with pytest.raises(actions.InvalidArgument):
        actions.check_script_name(name)


# --- GAP 15: panel-endpoints show and set (platform EDTECH_OPS.md "Panel endpoints", v1.3.0) -------------------------

GOOD_REGISTRY = "registry.example.com/edtech"
GOOD_HOOKS = "https://hooks.example.com"
# The platform's own refusal corpus (scripts/server/tests/panel-endpoints.sh), with made-up names.
HOSTILE_REGISTRIES = [
    "",
    "Registry.example.com/edtech",
    "registry.example.com/../edtech",
    "registry.example.com/./x",
    "registry.example.com/x/..",
    "registry.example.com:0/edtech",
    "registry.example.com:70000",
    "registry.example.com:01",
    "-reg.example/edtech",
    "reg-.example",
    "reg..example",
    "reg.example;id",
    "reg.example$(id)",
    'reg.example"x',
    "reg.exampleA",
    "reg.example/edtech/",
    "reg.example/Edtech",
    "reg.example/a b",
    "reg.example\nX=1",
    "reg.example\\x",
    "https://reg.example",
    "a" * 201,
    "r\u0435g.example",
    None,
    5,
    b"reg.example",
]
HOSTILE_HOOKS = [
    "", "http://hooks.example.com", "https://hooks.example.com/", "https://hooks.example.com/hooks",
    "https://user@hooks.example.com", "https://hooks.example.com?x=1", "https://hooks.example.com:99999",
    "https://hooks.example.com:0", "https://hooks.example.com#x", "https://hooks.example.com\nEDTECH_REPORT_TOKEN=x",
    "https://Hooks.example.com", "hooks.example.com", "https://hooks.example.com:443/x", "https://" + "a" * 200,
    'https://hooks.example.com"', None,
]  # fmt: skip


def test_the_endpoints_commands_are_the_two_literals_with_no_argument():
    assert actions.endpoints_show_command() == "panel-endpoints show"
    assert actions.endpoints_update_command() == "panel-endpoints set"
    for command in ("panel-endpoints", "panel-endpoints show x", "panel-endpoints  show", "panel-endpoints set; id",
                    "panel-endpoints reset", " panel-endpoints show", "panel-endpoints show\n"):  # fmt: skip
        assert not actions.ENDPOINTS_FORM.fullmatch(command)
    assert not actions.DISPATCHER.fullmatch("panel-endpoints set")


@pytest.mark.parametrize("value", HOSTILE_REGISTRIES)
def test_a_hostile_registry_host_never_reaches_stdin(value):
    with pytest.raises(actions.InvalidArgument):
        actions.endpoints_stdin(value, GOOD_HOOKS)


@pytest.mark.parametrize("value", HOSTILE_HOOKS)
def test_a_hostile_hooks_url_never_reaches_stdin(value):
    with pytest.raises(actions.InvalidArgument):
        actions.endpoints_stdin(GOOD_REGISTRY, value)


@pytest.mark.parametrize(
    "registry",
    ["registry.example.com", "registry.example.com:5000/edtech", "reh-panel-registry:5000/reh", "r.example/a/b.c_d-e",
     "localhost:65535", "a" * 63 + ".example"],
)  # fmt: skip
def test_good_values_build_exactly_the_one_compact_line(registry):
    line = actions.endpoints_stdin(registry, "https://hooks.example.com:8443")
    assert line == json.dumps({"registry_host": registry, "hooks_base_url": "https://hooks.example.com:8443"},
                              separators=(",", ":")).encode() + b"\n"  # fmt: skip
    assert line.count(b"\n") == 1 and b" " not in line and len(line) <= actions.ENDPOINTS_STDIN_MAX
    assert list(json.loads(line)) == ["registry_host", "hooks_base_url"]


def test_the_line_never_exceeds_the_platforms_limit():
    registry = "/".join(["r.example", *["a" * 60] * 3])[:200]
    assert len(actions.endpoints_stdin(registry, GOOD_HOOKS)) <= 512


# --- GAP 4b: the baseline's root command ------------------------------------------------------------------------------

BASELINE_COMMAND = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-baseline.sh" --swap 4 </dev/null || rc=$?; cd /; rm -rf -- "$d"; exit $rc'
)


def test_the_baseline_command_is_one_literal_with_no_value_from_anyone():
    """Platform #211: ``server-baseline.sh --swap 4`` (the time zone's default), no stdin; never ``--accept-dropins``
    (the Owner reads that refusal) and never ``--no-reload``. The builder takes no parameter at all."""
    assert inspect.signature(actions.prepare_baseline_command).parameters == {}
    command = actions.prepare_baseline_command()
    assert command == BASELINE_COMMAND and actions.PREPARE_BASELINE_FORM.fullmatch(command)
    assert actions.BASELINE_SCRIPT == "server-baseline.sh" and actions.BASELINE_ARGV == "--swap 4"
    assert f'bash "$d/{actions.BASELINE_SCRIPT}" {actions.BASELINE_ARGV} </dev/null ' in command
    for flag in ("--accept-dropins", "--no-reload", "--timezone", "curl", "wget"):
        assert flag not in command
    for changed in (command + " --accept-dropins", command.replace("--swap 4", "--swap 8"), command + "\n"):
        assert not actions.PREPARE_BASELINE_FORM.fullmatch(changed)


# --- the demo purge inside go-live -----------------------------------------------------------------------------------


def test_the_purge_commands_are_two_literals_and_one_bounded_line_of_stdin():
    assert actions.purge_demo_command(apply=False) == "purge-demo dry-run"
    assert actions.purge_demo_command(apply=True) == "purge-demo apply"
    for command in ("purge-demo", "purge-demo apply x", "purge-demo  apply", "purge-demo apply; id", "purge-demo all"):
        assert not actions.PURGE_DEMO_FORM.fullmatch(command)
    request = "0b9d6c0e-2f55-4d86-9a57-6f4a4a1a2b3c"
    assert actions.purge_demo_stdin(request, "client-a") == (
        b'{"schema":"edtech-purge-demo/1","request_id":"' + request.encode() + b'","client":"client-a"}\n'
    )
    assert b'"expect_sha256":"' + b"a" * 64 in actions.purge_demo_stdin(request, "client-a", "a" * 64)
    for slug, digest in (("client a", ""), ("client-a", "a" * 63), ("client-a", "A" * 64)):
        with pytest.raises(actions.InvalidArgument):
            actions.purge_demo_stdin(request, slug, digest)


def test_set_stage_is_one_literal_and_one_line_of_stdin():
    assert actions.set_stage_command() == "set-stage live"
    for command in ("set-stage", "set-stage uat", "set-stage live x", "set-stage  live", "set-stage live; id"):
        assert not actions.SET_STAGE_FORM.fullmatch(command)
    request = "0b9d6c0e-2f55-4d86-9a57-6f4a4a1a2b3c"
    assert actions.set_stage_stdin(request, "client-a") == (
        b'{"schema":"edtech-set-stage/1","request_id":"' + request.encode() + b'","client":"client-a"}\n'
    )
    with pytest.raises(actions.InvalidArgument):
        actions.set_stage_stdin(request, "client a")


@pytest.mark.parametrize("stage", ["uat", "live"])
def test_the_prepare_command_carries_only_a_known_stage(stage):
    command = actions.prepare_command("client-a", "203.0.113.5", stage)
    assert actions.PREPARE_FORM.fullmatch(command) and f"--from 203.0.113.5 --stage {stage} || rc=$?" in command
    assert not actions.PREPARE_FORM.fullmatch(command.replace(f"--stage {stage}", "--stage prod"))
    assert "--stage" not in actions.prepare_command("client-a", "203.0.113.5")
    for bad in ("LIVE", "uat ", "live; id", None):
        with pytest.raises(actions.InvalidArgument):
            actions.prepare_command("client-a", "203.0.113.5", bad)


# --- adopting a server that already runs the client's platform --------------------------------------------------------


def adopt_command(app_dir="/opt/client-a", backup_dir="/root/backups", slug="client-a", live=False):
    return actions.adopt_command(slug, "203.0.113.5", app_dir=app_dir, backup_dir=backup_dir, live=live)


@pytest.mark.parametrize(
    "app_dir",
    [
        "", "/", "/opt", "/opt/", "/opt/edtech", "/opt/edtech/", "/srv/app", "/opt/a/b", "/opt/../etc", "/opt/A",
        "/opt/a b", "/opt/a;id", "/opt/$(id)", "/opt/a\n", "/opt/a'", "/opt/edtech/a/b", "/opt/" + "a" * 80, None,
    ],
)  # fmt: skip
def test_only_an_app_folder_below_opt_is_adopted(app_dir):
    with pytest.raises(actions.InvalidArgument):
        adopt_command(app_dir=app_dir)


@pytest.mark.parametrize("backup_dir", ["", "/root", "/opt/client-b/backups", "/root/backups/", "/root/backups;id"])
def test_only_the_two_known_backup_folders_are_accepted(backup_dir):
    with pytest.raises(actions.InvalidArgument):
        adopt_command(backup_dir=backup_dir)


def test_the_adopt_command_names_the_folders_and_never_marks_a_server_in_use_uat():
    for app_dir in ("/opt/client-a", "/opt/edtech/client-a"):
        for backup_dir in ("/root/backups", f"{app_dir}/backups"):
            command = adopt_command(app_dir, backup_dir)
            assert f" --app-dir {app_dir} --backup-dir {backup_dir} --from 203.0.113.5 ||" in command
            assert "--stage" not in command
    assert " --from 203.0.113.5 --stage live ||" in adopt_command(live=True)
    with pytest.raises(actions.InvalidArgument):
        adopt_command(slug="client-a;id")


def _adopt_here(tmp_path, *, slug="client-a", files=True, client="client-a"):
    """The command's own text, run by a real shell in a folder that stands for ``/``: a stand-in setup prints its
    arguments, so what runs before it, and whether it runs at all, is seen."""
    root = tmp_path / "root"
    app = tmp_path / "opt" / "client-a"
    root.mkdir()
    (app / "backend").mkdir(parents=True)
    (app / ".deploy").mkdir()
    if files:
        (app / "docker-compose.prod.yml").write_text("services: {}\n")
        (app / ".env").write_text(f"DB_NAME=x\nCLIENT_SLUG={client}\n")
        (app / "backend" / ".env.prod").write_text("X=1\n")
        (app / ".deploy" / "current_version").write_text("v1.2.0\n")
    setup = b'echo "setup ran: $*"\n'
    sums = f"{hashlib.sha256(setup).hexdigest()}  edtech-ops-setup.sh\n".encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in (("edtech-ops-setup.sh", setup), ("SHA256SUMS", sums)):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    command = adopt_command(slug=slug).replace("/root/", f"{root}/").replace("/opt/", f"{tmp_path}/opt/")
    if not shutil.which("sha256sum"):
        pytest.skip("no sha256sum here")
    done = subprocess.run(["bash", "-c", command], input=buffer.getvalue(), capture_output=True, check=False)
    return done.returncode, done.stdout.decode().splitlines(), root / "edtech-prepare"


def test_the_adopt_command_says_the_running_version_then_runs_the_setup(tmp_path):
    code, lines, folder = _adopt_here(tmp_path)
    # guard: not-a-secret: a shell's exit code
    assert code == 0 and lines[0] == "adopt_version=v1.2.0" and lines[1].startswith("setup ran: --pubkey ")
    assert not folder.exists()


@pytest.mark.parametrize(
    ("case", "code", "word"),
    [({"files": False}, 66, "adopt_no_app"), ({"client": "client-b"}, 67, "adopt_wrong_client"),
     ({"client": "client-a-2"}, 67, "adopt_wrong_client")],
)  # fmt: skip
def test_the_adopt_command_stops_before_the_setup(tmp_path, case, code, word):
    got, lines, folder = _adopt_here(tmp_path, **case)
    # guard: not-a-secret: a shell's exit code
    assert (got, lines) == (code, [word]) and not folder.exists()
