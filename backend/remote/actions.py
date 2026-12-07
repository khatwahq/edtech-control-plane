"""The fixed commands ``remote`` may send, and the checks of every value that goes into one (ARCHITECTURE.md §4).

Nothing here takes a command string. A command is built from an enum and values checked against fixed patterns, and
the result is checked again against the form the server accepts, so a bug in one builder cannot widen the surface:

- ``deploy vX.Y.Z`` and ``deploy vX.Y.Z --dry-run``: exactly the platform dispatcher's own pattern
  (``edtech-ops-dispatch``: ``^deploy (v(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*))( --dry-run)?$``, at
  most 64 characters); anything else there exits 126, the second layer;
- ``bash /root/edtech-bootstrap/bootstrap.sh <mode> <slug> <domain>``: the one bootstrap form (WORKFLOWS.md §4).

``install_features`` (``features install``) is not built: the platform's dispatcher does not accept it yet
(design/phase-3.md §7.1 item 3; PHASES.md, "3e").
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

EDTECH_OPS_USER = "edtech-ops"  # the login the dispatcher runs as (decision 25)
BOOTSTRAP_USER = "root"  # only with the one-time bootstrap key, only for BOOTSTRAP_FORM


class RemoteAction(models.TextChoices):
    """Everything remote can do on a server. A new member needs a builder below and the argv-corpus tests."""

    DEPLOY = "deploy"
    DRY_RUN = "dry_run"
    BOOTSTRAP = "bootstrap"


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
