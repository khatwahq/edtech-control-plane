"""The fixed commands ``remote`` may send, and the checks of every value that goes into one (ARCHITECTURE.md §4).

Nothing here takes a command string. A command is built from an enum and values checked against fixed patterns, and
the result is checked again against the form the server accepts, so a bug in one builder cannot widen the surface:

- ``deploy vX.Y.Z`` and ``deploy vX.Y.Z --dry-run``: exactly the platform dispatcher's own pattern
  (``edtech-ops-dispatch``: ``^deploy (v(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*))( --dry-run)?$``, at
  most 64 characters); anything else there exits 126, the second layer;
- ``bash /root/edtech-bootstrap/bootstrap.sh <mode> <slug> <domain>``: the one bootstrap form (WORKFLOWS.md §4);
- ``features install``: the literal, with no argument (design/phase-3.md §3.6, PR 3h). The signed features file goes on
  stdin, at most ``FEATURES_STDIN_MAX`` bytes. A dispatcher that does not know it answers 126 (every server today: the
  platform has not shipped the installer, §7.1 item 3).
- ``features rotate``: the literal, with no argument (GAP 7; platform FEATURES_INSTALL.md "Key rotation"). On stdin a
  Mac-signed rotation file, then its paired features file, verbatim, with no separator (``rotation_stdin``).
"""

from __future__ import annotations

import re

from django.db import models

# ASCII digits only ([0-9], never \d, which also matches other scripts' digits), no leading zeros, at most 32 chars.
VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
VERSION_MAX = 32
# The platform dispatcher's pattern, copied exactly (scripts/server/edtech-ops-dispatch), and its length limit.
DISPATCHER = re.compile(r"deploy (v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*))( --dry-run)?")
DISPATCHER_MAX = 64
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
SLUG_MAX = 63
DOMAIN_LABEL = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")
DOMAIN_MAX = 253
BOOTSTRAP_SCRIPT = "/root/edtech-bootstrap/bootstrap.sh"
BOOTSTRAP_FORM = re.compile(
    r"bash /root/edtech-bootstrap/bootstrap\.sh (run|harden|close) [a-z0-9]+(-[a-z0-9]+)* [a-z0-9-]+(\.[a-z0-9-]+)+"
)

FEATURES_INSTALL = "features install"
FEATURES_INSTALL_FORM = re.compile(r"features install")  # the second check: exactly the literal, nothing after it
FEATURES_STDIN_MAX = 65_536  # the platform's limit for a features file (design/phase-3.md §3.1)
FEATURES_ROTATE = "features rotate"
FEATURES_ROTATE_FORM = re.compile(r"features rotate")  # the second check: exactly the literal, nothing after it

EDTECH_OPS_USER = "edtech-ops"  # the login the dispatcher runs as (decision 25)
BOOTSTRAP_USER = "root"  # only with the one-time bootstrap key, only for BOOTSTRAP_FORM


class RemoteAction(models.TextChoices):
    """Everything remote can do on a server. A new member needs a builder below and the argv-corpus tests."""

    DEPLOY = "deploy"
    DRY_RUN = "dry_run"
    BOOTSTRAP = "bootstrap"
    INSTALL_FEATURES = "install_features"
    FEATURES_ROTATE = "rotate_features"  # GAP 7: a Mac rotation and its paired file, one stdin


class BootstrapMode(models.TextChoices):
    RUN = "run"
    HARDEN = "harden"
    CLOSE = "close"


class InvalidArgument(ValueError):
    """A value that does not fit its fixed pattern: refused before any connection. The message never repeats it."""

    def __init__(self, what: str):
        super().__init__(f"invalid {what}")
        self.what = what


def _ascii(value) -> bool:
    return isinstance(value, str) and value.isascii() and value.isprintable()


def check_version(value) -> str:
    """A release version as the dispatcher accepts it: ``vX.Y.Z``, ASCII digits, no leading zeros, ≤ 32 chars."""
    if not _ascii(value) or len(value) > VERSION_MAX or not VERSION.fullmatch(value):
        raise InvalidArgument("version")
    return value


def check_slug(value) -> str:
    if not _ascii(value) or len(value) > SLUG_MAX or not SLUG.fullmatch(value):
        raise InvalidArgument("slug")
    return value


def check_domain(value) -> str:
    """A client's domain as fleet records it: lower-case labels, at least one dot, a last label that is not all
    digits; no scheme, port, path or space."""
    if not _ascii(value) or len(value) > DOMAIN_MAX:
        raise InvalidArgument("domain")
    labels = value.split(".")
    if len(labels) < 2 or labels[-1].isdigit() or not all(DOMAIN_LABEL.fullmatch(label) for label in labels):
        raise InvalidArgument("domain")
    return value


def _checked_dispatch(command: str) -> str:
    if len(command) > DISPATCHER_MAX or not DISPATCHER.fullmatch(command):  # the second check: never widened
        raise InvalidArgument("command")
    return command


def deploy_command(version: str) -> str:
    return _checked_dispatch(f"deploy {check_version(version)}")


def dry_run_command(version: str) -> str:
    return _checked_dispatch(f"deploy {check_version(version)} --dry-run")


def bootstrap_command(mode, slug: str, domain: str) -> str:
    if mode not in BootstrapMode.values:
        raise InvalidArgument("mode")
    command = f"bash {BOOTSTRAP_SCRIPT} {BootstrapMode(mode).value} {check_slug(slug)} {check_domain(domain)}"
    if not BOOTSTRAP_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def features_install_command() -> str:
    """``features install``: no argument at all, so nothing a caller passes can reach the command line."""
    command = FEATURES_INSTALL
    if not FEATURES_INSTALL_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def check_features_stdin(value) -> bytes:
    """The signed file as stdin: bytes, not empty, at most ``FEATURES_STDIN_MAX``. Its content is the installer's to
    verify; the panel checks only that it is a bounded byte string."""
    if not isinstance(value, bytes) or not 0 < len(value) <= FEATURES_STDIN_MAX:
        raise InvalidArgument("features file")
    return value


def features_rotate_command() -> str:
    """``features rotate``: no argument at all (the platform's sudoers entry allows exactly ``rotate``; the root-only
    ``--without-paired-file`` can never be sent)."""
    command = FEATURES_ROTATE
    if not FEATURES_ROTATE_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def rotation_stdin(rotation, paired) -> bytes:
    """The stdin of ``features rotate``, exactly as the platform's framing contract says (FEATURES_INSTALL.md
    "Delivery: the pair on one stdin"): the rotation file's bytes, then the paired file's bytes, verbatim, with no
    separator; each part 1 to 65 536 bytes. The installer splits after the FIRST line that is exactly ``}``, so the
    rotation must end with that line and its newline and have no earlier one; then the split gives back both parts byte
    for byte. Anything else is refused here, never sent."""
    for part in (rotation, paired):
        if not isinstance(part, bytes) or not 0 < len(part) <= FEATURES_STDIN_MAX:
            raise InvalidArgument("features file")
    lines = rotation[:-1].split(b"\n") if rotation.endswith(b"\n") else []
    if b"}" not in lines or lines.index(b"}") != len(lines) - 1:
        raise InvalidArgument("rotation framing")
    return rotation + paired
