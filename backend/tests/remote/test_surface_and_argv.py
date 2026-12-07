"""ARCHITECTURE.md §4, "tests that prove there is no generic run-command path", extended in PR 3e:

1. the surface of remote is exactly ``deploy``, ``dry_run`` and ``bootstrap``, with model ids and enums for parameters
   (and the deploy's registry password as bytes, for stdin);
2. only ``remote.services`` reaches the SSH client, and ``asyncssh`` is imported only by ``remote.transport``;
3. the argv corpus: hostile inputs either raise before any connection or build exactly the dispatcher's form.
"""

from __future__ import annotations

import ast
import inspect
import uuid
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


def test_the_surface_is_exactly_deploy_dry_run_and_bootstrap():
    public = {name for name, value in vars(remote).items() if callable(value) and not name.startswith("_")}
    own = {name for name in public if getattr(vars(remote)[name], "__module__", "") == remote.__name__}
    assert own - {"RemoteRefused"} == {"deploy", "dry_run", "bootstrap"}
    assert set(remote.__all__) == {"deploy", "dry_run", "bootstrap"}
    assert set(RemoteAction.values) == {"deploy", "dry_run", "bootstrap"}


@pytest.mark.parametrize(
    ("function", "expected"),
    [
        (remote.deploy, {"server_id": uuid.UUID, "release_id": uuid.UUID, "registry_password": bytes}),
        (remote.dry_run, {"server_id": uuid.UUID, "release_id": uuid.UUID}),
        (remote.bootstrap, {"server_id": uuid.UUID, "mode": BootstrapMode}),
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


def test_no_install_features_yet():
    """design/phase-3.md §7.2 row 3e lists install_features; the platform's dispatcher does not accept
    ``features install`` yet (§7.1 item 3), so it is not built (PHASES.md)."""
    assert not hasattr(remote, "install_features") and "install_features" not in RemoteAction.values
