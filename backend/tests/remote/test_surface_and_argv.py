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
    "prepare", "prepare_app", "prepare_env", "prepare_sites", "prepare_harden", "prepare_close", "endpoints_show",
    "endpoints_update", "purge_demo_dry_run", "purge_demo_apply", "set_stage_live",
    "set_stage_check", "client_config_show", "client_config_change", "server_env_seal",
    "access_show", "access_add", "access_remove",
}  # fmt: skip


def test_the_surface_is_exactly_deploy_dry_run_bootstrap_install_features_rotate_features_prepare_and_endpoints():
    public = {name for name, value in vars(remote).items() if callable(value) and not name.startswith("_")}
    own = {name for name in public if getattr(vars(remote)[name], "__module__", "") == remote.__name__}
    assert own - {"RemoteRefused"} == SURFACE
    assert set(remote.__all__) == SURFACE
    # the ping is part of prepare_harden: nothing else can ask for it
    assert set(RemoteAction.values) == SURFACE | {"prepare_ping"}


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
        (remote.prepare_app, {"server_id": uuid.UUID, "prepare_id": uuid.UUID, "release_id": uuid.UUID}),
        (remote.prepare_env, {"server_id": uuid.UUID, "prepare_id": uuid.UUID, "release_id": uuid.UUID}),
        (remote.prepare_sites, {"server_id": uuid.UUID, "prepare_id": uuid.UUID, "release_id": uuid.UUID}),
        (remote.prepare_harden, {"server_id": uuid.UUID, "prepare_id": uuid.UUID, "release_id": uuid.UUID}),
        (remote.prepare_close, {"server_id": uuid.UUID, "prepare_id": uuid.UUID}),
        (remote.endpoints_show, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
        (remote.endpoints_update, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
        (remote.purge_demo_dry_run, {"server_id": uuid.UUID, "row_id": uuid.UUID}),
        (remote.purge_demo_apply, {"server_id": uuid.UUID, "row_id": uuid.UUID}),
        (remote.set_stage_live, {"server_id": uuid.UUID, "row_id": uuid.UUID}),
        (remote.set_stage_check, {"server_id": uuid.UUID, "row_id": uuid.UUID}),
        (remote.client_config_show, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
        (remote.client_config_change, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
        (remote.server_env_seal, {"server_id": uuid.UUID, "row_id": uuid.UUID}),
        (remote.access_show, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
        (remote.access_add, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
        (remote.access_remove, {"server_id": uuid.UUID, "job_id": uuid.UUID}),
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


# --- the app step's root command (docs/design/prepare-server.md §9) ---------------------------------------------------

APP_COMMAND = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-app.sh" --app-dir /opt/edtech/client-a --slug client-a --files "$d/files" '
    '--owner-keys "$d/owner-keys.pub" </dev/null || rc=$?; cd /; rm -rf -- "$d"; exit $rc'
)


def test_the_app_command_has_one_value_the_clients_slug():
    assert actions.prepare_app_command("client-a") == APP_COMMAND and actions.PREPARE_APP_FORM.fullmatch(APP_COMMAND)
    assert "--adopt" not in APP_COMMAND
    for changed in (
        APP_COMMAND + "\n", APP_COMMAND.replace("--files", "--adopt --files"),
        APP_COMMAND.replace("--slug client-a", "--slug client-b"),
    ):  # fmt: skip
        assert not actions.PREPARE_APP_FORM.fullmatch(changed)
    # the platform's script takes 3 to 40 characters
    assert actions.prepare_app_command("abc") and actions.prepare_app_command("a" * 40)
    for slug in ("ab", "a" * 41, "client a", "client-a;id", "-client", "../x", "", None):
        with pytest.raises(actions.InvalidArgument):
            actions.prepare_app_command(slug)


FEATURES_PUBLIC = "Ab_-" * 10 + "abc"
RECOVERY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43
ENV_COMMAND = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-env.sh" --app-dir /opt/edtech/client-a --slug client-a --domain client-a.example '
    f"--features-key {FEATURES_PUBLIC} --registry-host registry.example.com/edtech "
    '--seal-to "$d/recovery.pub" </dev/null || rc=$?; '
    'cd /; rm -rf -- "$d"; exit $rc'
)


def env_command(
    slug="client-a", domain="client-a.example", key=FEATURES_PUBLIC, registry="registry.example.com/edtech"
):
    return actions.prepare_env_command(slug, domain, key, registry)


def test_the_env_command_holds_four_public_values_and_is_always_sealed():
    assert env_command() == ENV_COMMAND
    assert "--adopt" not in ENV_COMMAND and ' --seal-to "$d/recovery.pub" ' in ENV_COMMAND
    for changed in (ENV_COMMAND + ";", ENV_COMMAND.replace("--slug client-a", "--slug client-b"),
                    ENV_COMMAND.replace(" </dev/null", " --adopt </dev/null"),
                    ENV_COMMAND.replace(' --seal-to "$d/recovery.pub"', "")):  # fmt: skip
        assert not actions.PREPARE_ENV_FORM.fullmatch(changed)


def test_the_peoples_keys_go_as_whole_lines_of_one_form():
    line = f"{RECOVERY} panel-access-{uuid.UUID(int=7)}"
    assert actions.owner_key_lines([line, line]) == (line + "\n").encode() * 2
    for bad in ([], [RECOVERY], [line + "\n" + line], ['command="id" ' + line], [line + " x"], [None], [line, ""]):
        with pytest.raises(actions.InvalidArgument):
            actions.owner_key_lines(bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"slug": "ab"}, {"slug": "a;b"}, {"domain": ""}, {"domain": "www.client-a.example"},
        {"domain": "api.client-a.example"}, {"domain": "dashboard.client-a.example"}, {"domain": "a.example;id"},
        {"key": "a" * 42}, {"key": "a" * 44}, {"key": "a" * 42 + "="}, {"key": "a" * 42 + "$"}, {"key": None},
        {"registry": ""}, {"registry": "https://r.example"}, {"registry": "r.example/$(id)"},
    ],
)  # fmt: skip
def test_the_env_command_refuses_a_value_out_of_form(bad):
    with pytest.raises(actions.InvalidArgument):
        env_command(**bad)


def test_the_recovery_key_goes_as_one_line_without_its_comment():
    assert actions.recipient_line(RECOVERY + " owner laptop") == RECOVERY.encode() + b"\n"
    for bad in ("", "ssh-rsa AAAA", RECOVERY[:-1], RECOVERY.replace("ssh-ed25519 ", ""), None, RECOVERY + "A"):
        with pytest.raises(actions.InvalidArgument):
            actions.recipient_line(bad)


SITES_COMMAND = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-sites.sh" --app-dir /opt/edtech/client-a --domain client-a.example '
    "--email certs@company.example --public-ip 203.0.113.9 </dev/null || rc=$?; "
    'cd /; rm -rf -- "$d"; exit $rc'
)


def sites_command(slug="client-a", domain="client-a.example", email="certs@company.example", address="203.0.113.9"):
    return actions.prepare_sites_command(slug, domain, email, address)


def test_the_sites_command_is_the_one_fixed_form():
    assert sites_command() == SITES_COMMAND
    for changed in (SITES_COMMAND + ";", SITES_COMMAND.replace(" </dev/null", " --staging </dev/null"),
                    SITES_COMMAND.replace(" </dev/null", " --adopt </dev/null")):  # fmt: skip
        assert not actions.PREPARE_SITES_FORM.fullmatch(changed)


@pytest.mark.parametrize(
    "bad",
    [
        {"slug": "ab"}, {"domain": ""}, {"domain": "www.client-a.example"}, {"domain": "a.example;id"}, {"email": ""},
        {"email": "a@b"}, {"email": "a b@c.example"}, {"email": "a@c.example;id"}, {"email": "$(id)@c.example"},
        {"email": "a" * 250 + "@c.example"}, {"email": None}, {"address": "2001:db8::1"},
        {"address": "client-a.example"},
        {"address": "203.0.113.9;id"}, {"address": ""},
    ],
)  # fmt: skip
def test_the_sites_command_refuses_a_value_out_of_form(bad):
    with pytest.raises(actions.InvalidArgument):
        sites_command(**bad)


HARDEN_COMMAND = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-harden.sh" </dev/null || rc=$?; cd /; rm -rf -- "$d"; [ "$rc" -eq 0 ] || exit "$rc"; '
    "( f=/root/.ssh/authorized_keys; t=$(mktemp /root/.ssh/.cp-prepare.XXXXXX) && "
    f'{{ grep -v -F -- \'{RECOVERY.split()[1]}\' "$f" > "$t" || [ $? -eq 1 ]; }} && '
    'chmod 600 "$t" && mv -f -- "$t" "$f" ) >/dev/null 2>&1 || true; exit 0'
)


def test_the_harden_command_is_the_one_fixed_form():
    assert actions.prepare_harden_command(RECOVERY + " cp-bootstrap-x") == HARDEN_COMMAND
    for changed in (HARDEN_COMMAND + ";", HARDEN_COMMAND.replace(" </dev/null", " --adopt </dev/null"),
                    HARDEN_COMMAND.replace("server-harden.sh", "other.sh")):  # fmt: skip
        assert not actions.PREPARE_HARDEN_FORM.fullmatch(changed)
    for bad in ("", "ssh-ed25519 x", "ssh-ed25519 AAAA'; id; '"):
        with pytest.raises(actions.InvalidArgument):
            actions.prepare_harden_command(bad)


@pytest.mark.parametrize(("script_exit", "file_there"), [(0, True), (0, False), (5, True)])
def test_the_harden_command_in_a_real_shell(tmp_path, script_exit, file_there):
    """The command itself, with the root paths moved to a temporary folder and a stand-in script: the result line stays
    the last one, the panel's key line goes only after a success, and other keys stay."""
    ssh = tmp_path / "root" / ".ssh"
    ssh.mkdir(parents=True)
    keys = ssh / "authorized_keys"
    other = "ssh-ed25519 AAAAother someone"
    if file_there:
        keys.write_text(f"{RECOVERY} cp-bootstrap-x\n{other}\n")
    script = f'echo working\necho \'{{"step":"result"}}\'\nexit {script_exit}\n'.encode()
    sums = f"{hashlib.sha256(script).hexdigest()}  server-harden.sh\n".encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in (("server-harden.sh", script), ("SHA256SUMS", sums)):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "sha256sum").write_text(
        "#!/bin/sh\nexit 0\n"
    )  # its own flags differ off Linux; the sums are not the point
    (tools / "sha256sum").chmod(0o755)
    command = HARDEN_COMMAND.replace("/root/", f"{tmp_path}/root/")
    done = subprocess.run(
        ["bash", "-c", command], input=buffer.getvalue(), capture_output=True, check=False, timeout=30,
        env={"PATH": f"{tools}:/usr/bin:/bin"},
    )  # fmt: skip
    assert done.returncode == script_exit, done.stdout
    assert done.stdout.decode().splitlines()[-1] == '{"step":"result"}'
    if file_there:
        left = keys.read_text().splitlines()
        assert left == ([other] if script_exit == 0 else [f"{RECOVERY} cp-bootstrap-x", other])
    assert not (tmp_path / "root" / "edtech-prepare").exists()


def test_the_ping_answer_is_the_dispatchers_own():
    good = '{"step":"result","tool":"edtech-ops-dispatch","status":"ok","exit_code":0,"verb":"ping"}'
    assert actions.ping_ok(["motd", good])
    for lines in (
        [],
        ["ok"],
        [good, "more"],
        [good.replace("ping", "deploy")],
        [good.replace('"ok"', '"failed"')],
        ["[]"],
    ):
        assert not actions.ping_ok(lines)


def test_a_role_is_a_plain_name_in_the_files_folder():
    assert actions.app_member("nginx_site_api") == "files/nginx_site_api"
    for role in ("", "../x", "a/b", "SHA256SUMS", "nginx-site", "_x", None):
        with pytest.raises(actions.InvalidArgument):
            actions.app_member(role)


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


def test_set_stage_is_two_literals_and_one_line_of_stdin():
    assert actions.set_stage_command() == "set-stage live"
    assert actions.set_stage_command(check=True) == "set-stage check"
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


def test_access_is_three_literals_and_one_line_of_stdin():
    request, print_ = str(uuid.UUID(int=7)), "SHA256:" + "a" * 43
    assert [actions.access_command(word) for word in ("show", "add", "remove")] == [
        "access show", "access add", "access remove",
    ]  # fmt: skip
    for word in ("", "set", "show ", "add;id"):
        with pytest.raises(actions.InvalidArgument):
            actions.access_command(word)
    head = f'{{"schema":"edtech-access/1","request_id":"{request}","client":"client-a"'
    assert actions.access_show_stdin(request, "client-a").decode() == head + "}\n"
    line = "ssh-ed25519 " + "A" * 68
    assert actions.access_add_stdin(request, "client-a", line, "sara-1", "boss").decode() == (
        f'{head},"key":"{line}","label":"sara-1","added_by":"boss"}}\n'
    )
    assert actions.access_remove_stdin(request, "client-a", print_).decode() == (f'{head},"fingerprint":"{print_}"}}\n')
    longest = actions.access_add_stdin(request, "a" * 63, "ecdsa-sha2-nistp521 " + "A" * 232, "l" * 40, "b" * 40)
    assert len(longest) <= actions.ACCESS_MAX
    for bad in (line + " comment", 'command="id" ' + line, line + "\n" + line, "ssh-rsa " + "A" * 400, "", None):
        with pytest.raises(actions.InvalidArgument):
            actions.access_add_stdin(request, "client-a", bad, "sara-1", "boss")
    for bad in ("", "a b", "-a", "a:b", "a" * 41, "سارة", None):
        with pytest.raises(actions.InvalidArgument):
            actions.access_add_stdin(request, "client-a", line, bad, "boss")
        with pytest.raises(actions.InvalidArgument):
            actions.access_add_stdin(request, "client-a", line, "sara-1", bad)
    for bad in ("", "SHA256:x", print_ + "\n", print_ + "a", None):
        with pytest.raises(actions.InvalidArgument):
            actions.access_remove_stdin(request, "client-a", bad)


def test_client_config_is_two_literals_and_one_line_of_stdin():
    """The platform's scripts/server/client-config.sh: these keys, in this order, compact, at most 256 bytes."""
    assert actions.client_config_command() == "client-config show"
    assert actions.client_config_command(change=True) == "client-config set"
    for command in (
        "client-config set ",
        "client-config set x",
        "client-config show ",
        "client-config show\n",
        "client-config",
        "show",
    ):
        assert not actions.CLIENT_CONFIG_FORM.fullmatch(command)
    request = "00000000-0000-4000-8000-000000000001"
    assert actions.client_config_show_stdin(request, "client-a") == (
        b'{"schema":"edtech-client-config/1","request_id":"00000000-0000-4000-8000-000000000001","client":"client-a"}\n'
    )
    assert len(actions.client_config_show_stdin(request, "a" * 63)) <= actions.CLIENT_CONFIG_SHOW_MAX
    for slug in HOSTILE_SLUGS:
        with pytest.raises(actions.InvalidArgument):
            actions.client_config_show_stdin(request, slug)


def test_client_config_set_sends_both_blocks_whole_in_the_platforms_order():
    """scripts/server/client-config.sh: expect_sha256, then payment, then contact; at most 8192 bytes."""
    request = "00000000-0000-4000-8000-000000000001"
    contact = {"address_en": None, "address": "شارع", "email": "", "whatsapp": None, "phone": "+20 100 000 0000"}
    payment = {"instructions": 'a "b"\nc', "wallet": None, "instapay": "x@y"}
    values = {"contact": contact, "payment": payment}
    assert actions.client_config_change_stdin(request, "client-a", "a" * 64, values).decode() == (
        '{"schema":"edtech-client-config/1","request_id":"00000000-0000-4000-8000-000000000001","client":"client-a",'
        '"expect_sha256":"' + "a" * 64 + '","payment":{"instapay":"x@y","wallet":null,'
        '"instructions":"a \\"b\\"\\nc"},"contact":{"phone":"+20 100 000 0000","whatsapp":null,"email":"",'
        '"address":"شارع","address_en":null}}\n'
    )  # fmt: skip
    for bad in (
        None, {}, {"contact": contact}, {**values, "payment": {"wallet": "1"}},
        {**values, "payment": {**payment, "wallet": 5}}, {**values, "payment": {**payment, "wallet": "\ud800"}},
        {**values, "payment": {**payment, "instructions": "x" * 8192}},
    ):  # fmt: skip
        with pytest.raises(actions.InvalidArgument):
            actions.client_config_change_stdin(request, "client-a", "a" * 64, bad)
    for digest in ("", "a" * 63, "A" * 64, None):
        with pytest.raises(actions.InvalidArgument):
            actions.client_config_change_stdin(request, "client-a", digest, values)
