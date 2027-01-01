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
- the three root commands of "prepare a new server" (GAP 4 and 4b, docs/design/prepare-server.md), with the one-time
  provisioning key only: :func:`prepare_baseline_command` (unpack the release's server scripts from stdin, check their
  sha256 again, run ``server-baseline.sh --swap 4``: one literal, no value at all), :func:`prepare_command` (the same
  unpack and check, then ``edtech-ops-setup.sh`` with fixed flags) and :func:`prepare_close_command` (remove the panel's
  own key line from root's ``authorized_keys``). Each is one fixed text with checked values, matched again against its
  form.
- the root commands of the steps after the setup (§9 there), each the same unpack and check, then one script:
  :func:`prepare_app_command` (``server-app.sh`` for the client's folder) :func:`prepare_env_command` (``server-env.sh``
  with four public values) and :func:`prepare_sites_command` (``server-sites.sh``), and
  :func:`prepare_harden_command` (``server-harden.sh``, then the panel's own root key line removed). Before the last one
  the panel logs in as ``edtech-ops`` and sends ``ping``, which runs nothing.
- ``panel-endpoints show`` and ``panel-endpoints set`` (GAP 15, deployments.endpoints; platform
  EDTECH_OPS.md "Panel endpoints", v1.3.0): the literals, no argument. ``set`` takes ONE compact JSON line on stdin
  (:func:`endpoints_stdin`), its two values checked by the platform's own rules first. A dispatcher older than v1.3.0
  answers 126.
- ``purge-demo dry-run`` and ``purge-demo apply`` (the demo purge inside go-live, deployments.purge; wt contract v1):
  the literals. On stdin ONE compact JSON line (:func:`purge_demo_stdin`). A dispatcher without them answers 126.
- ``set-stage live`` (go-live, after every server's demo purge; wt contract v1.1): the literal. On stdin ONE compact
  JSON line (:func:`set_stage_stdin`). There is no verb that sets a server back to UAT. A dispatcher without it answers
  126. The stage of a prepare is ``--stage uat|live`` of :func:`prepare_command`.
- ``set-stage check`` (contract v1.2): the literal, read only, with the same stdin line. It ships in the script that has
  ``live``, so a server that answers it can finish a go-live; an older dispatcher answers 126.
- ``video-install show`` and ``set``: the literals. ``set`` takes the values of the client's video library, four secrets
  among them, as one line on stdin (platform VSTREAM_VIDEO.md). An older dispatcher answers 126.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import uuid
from dataclasses import dataclass

from django.db import models

from fleet.services import endpoint_rules as endpoints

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

PURGE_DEMO_DRY_RUN = "purge-demo dry-run"
PURGE_DEMO_APPLY = "purge-demo apply"
PURGE_DEMO_FORM = re.compile(r"purge-demo (dry-run|apply)")
PURGE_DEMO_STDIN_MAX = 1024
PURGE_DEMO_SHA256 = re.compile(r"[0-9a-f]{64}")

SET_STAGE_LIVE = "set-stage live"
SET_STAGE_CHECK = "set-stage check"
SET_STAGE_FORM = re.compile(r"set-stage (live|check)")  # the second check: exactly a literal, nothing after it

CLIENT_CONFIG_SHOW = "client-config show"
CLIENT_CONFIG_SET = "client-config set"
CLIENT_CONFIG_FORM = re.compile(r"client-config (show|set)")  # the second check: exactly a literal, nothing after it
CLIENT_CONFIG_SHOW_MAX = 256  # bytes: the platform's limit for the request line of ``show``
CLIENT_CONFIG_SET_MAX = 8192  # and of ``set``
CLIENT_CONFIG_KEYS = (  # in the order of the platform's form
    ("payment", ("instapay", "wallet", "instructions")),
    ("contact", ("phone", "whatsapp", "email", "address", "address_en")),
)
# The answer is ONE ASCII line (``\uXXXX``) with every value: up to about 25,000 characters of Arabic text.
CLIENT_CONFIG_LINE_MAX = 64 * 1024

SERVER_ENV_SEAL = "server-env seal"  # one literal, nothing after it
SERVER_ENV_SEAL_MAX = 512  # bytes: the platform's limit for its request line

VIDEO_INSTALL_SHOW = "video-install show"
VIDEO_INSTALL_SET = "video-install set"
VIDEO_INSTALL_FORM = re.compile(r"video-install (show|set)")  # the second check: exactly a literal, nothing after it
VIDEO_INSTALL_SHOW_MAX = 256  # bytes: the platform's limit for the request line of ``show``
VIDEO_INSTALL_SET_MAX = 4096  # and of ``set``
VIDEO_SECRET = re.compile(r"[A-Za-z0-9._~+/=:@%,-]{16,512}")  # the platform's characters and lengths
VIDEO_HOSTS = re.compile(r"[a-z0-9.-]{1,253}(,[a-z0-9.-]{1,253}){0,3}")

EDTECH_OPS_USER = "edtech-ops"  # the login the dispatcher runs as (decision 25)
BOOTSTRAP_USER = "root"  # only with the one-time bootstrap key, only for BOOTSTRAP_FORM


class RemoteAction(models.TextChoices):
    """Everything remote can do on a server. A new member needs a builder below and the argv-corpus tests."""

    DEPLOY = "deploy"
    DRY_RUN = "dry_run"
    BOOTSTRAP = "bootstrap"
    INSTALL_FEATURES = "install_features"
    FEATURES_ROTATE = "rotate_features"  # GAP 7: a Mac rotation and its paired file, one stdin
    PREPARE_SCAN = "prepare_scan"  # GAP 4: read the host key the server presents; no login, nothing runs
    PREPARE_BASELINE = "prepare_baseline"  # GAP 4b: the server scripts on stdin, server-baseline.sh as root
    PREPARE = "prepare"  # GAP 4: the server scripts on stdin, edtech-ops-setup.sh as root
    PREPARE_APP = "prepare_app"  # after the setup: the deploy user, the app folder, the release's files
    PREPARE_ENV = "prepare_env"  # after the app step: the production env files, their secrets made on the server
    PREPARE_SITES = "prepare_sites"  # after the env files: the nginx sites and the certificate
    PREPARE_PING = "prepare_ping"  # before the harden step: the panel's lasting login works, nothing else runs
    PREPARE_HARDEN = "prepare_harden"  # the last step: the firewall, no root and no password login
    PREPARE_CLOSE = "prepare_close"  # GAP 4: the panel's own root key line removed
    ENDPOINTS_SHOW = "endpoints_show"  # GAP 15: ``panel-endpoints show``, read only
    ENDPOINTS_UPDATE = "endpoints_update"  # GAP 15: ``panel-endpoints set``, the panel's own values on stdin
    PURGE_DEMO_DRY_RUN = "purge_demo_dry_run"  # go-live: what the demo purge would delete; changes nothing
    PURGE_DEMO_APPLY = "purge_demo_apply"  # go-live: a database backup, then the demo rows deleted
    SET_STAGE_LIVE = "set_stage_live"  # go-live: the server is marked Live, after every server's purge
    SET_STAGE_CHECK = "set_stage_check"  # before any purge: can this server be marked Live; changes nothing
    CLIENT_CONFIG_SHOW = "client_config_show"  # the site's contact and payment values, read only
    CLIENT_CONFIG_CHANGE = "client_config_change"  # the same values changed; the site's backend restarts
    SERVER_ENV_SEAL = "server_env_seal"  # the server's env files, sealed to the recovery key: ciphertext comes back
    VIDEO_INSTALL_SHOW = "video_install_show"  # which video values the site has, as fingerprints; read only
    VIDEO_INSTALL_CHANGE = "video_install_change"  # the library's values on stdin; the site's backend restarts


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


# --- GAP 4: prepare a new server (docs/design/prepare-server.md) ------------------------------------------------------

PREPARE_DIR = "/root/edtech-prepare"
PREPARE_PUBKEY = "edtech-ops.pub"  # the server's edtech-ops public key, written by the panel next to the scripts
PREPARE_SUMS = "SHA256SUMS"  # the panel's list, checked on the server with sha256sum -c (the second end)
PREPARE_STDIN_MAX = 4 * 1024 * 1024  # the tar of the scripts: a few hundred KB today
# The server scripts' own names (``scripts/server/<name>`` in release.json): a plain file name, never a path, and never
# one of the names the panel writes itself.
SCRIPT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
PREPARE_RECIPIENT = "recovery.pub"  # the company recovery key's PUBLIC half: server-env.sh seals to it
PREPARE_OWNER_KEYS = "owner-keys.pub"  # the people of the server access list, one public key a line
RESERVED_NAMES = frozenset({PREPARE_PUBKEY, PREPARE_SUMS, PREPARE_RECIPIENT, PREPARE_OWNER_KEYS})
# What edtech-ops-setup.sh needs next to it (it refuses without them): a release whose list lacks one is refused before
# any connection.
REQUIRED_SCRIPTS = (
    "edtech-ops-setup.sh",
    "deploy.sh",
    "edtech-ops-dispatch",
    "report-token-install.sh",
    "features-install.sh",
    "features-trust-reset.sh",
    "panel-endpoints.sh",  # platform #210: v1.3.0's setup stops without it
)
FROM_MAX = 200
_FROM = re.compile(r"[0-9a-f.:/]+(,[0-9a-f.:/]+)*")
_PREPARE = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/edtech-ops-setup.sh" --pubkey "$d/edtech-ops.pub" --app-dir /opt/edtech/{slug} '
    '--backup-dir /opt/edtech/{slug}/backups --from {cidr}{stage} || rc=$?; cd /; rm -rf -- "$d"; exit $rc'
)
# GAP 4b (platform #211; EDTECH_OPS.md "Baseline before setup"): the baseline runs first, as root, from the same checked
# folder. Its argv is one literal: ``--swap 4`` (the time zone keeps its default, Africa/Cairo). Never
# ``--accept-dropins`` (a refusal there is the Owner's to read, never the panel's to override), never ``--no-reload``.
# It reads no stdin (``</dev/null``: the tar on the session's stdin is for ``tar`` only).
BASELINE_SCRIPT = "server-baseline.sh"
BASELINE_ARGV = "--swap 4"
_BASELINE = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-baseline.sh" --swap 4 </dev/null || rc=$?; cd /; rm -rf -- "$d"; exit $rc'
)
PREPARE_BASELINE_FORM = re.compile(re.escape(_BASELINE))  # the second check: exactly the literal
PREPARE_FORM = re.compile(
    re.escape(_PREPARE.split("{slug}")[0])
    + r"(?P<slug>[a-z0-9]+(-[a-z0-9]+)*)"
    + re.escape(" --backup-dir /opt/edtech/")
    + r"(?P=slug)"
    + re.escape("/backups --from ")
    + r"[0-9a-f.:/]+(,[0-9a-f.:/]+)*"
    + r"( --stage (uat|live))?"
    + re.escape(_PREPARE.split("{stage}")[1])
)
# After the setup (docs/design/prepare-server.md §9): the release's own server-app.sh, from the same checked folder. Its
# files are in ``files/``, one per role, with their own SHA256SUMS (server-app.sh reads both). Never ``--adopt``.
APP_FILES = "files/"
APP_ROLE = re.compile(r"[a-z][a-z_]{0,39}")
_APP = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-app.sh" --app-dir /opt/edtech/{slug} --slug {slug} --files "$d/files" '
    '--owner-keys "$d/owner-keys.pub" </dev/null || rc=$?; '
    'cd /; rm -rf -- "$d"; exit $rc'
)
APP_SLUG_MIN, APP_SLUG_MAX = 3, 40  # server-app.sh's own limits
PREPARE_APP_FORM = re.compile(
    re.escape(_APP.split("{slug}")[0])
    + r"(?P<slug>[a-z0-9]+(-[a-z0-9]+)*)"
    + re.escape(" --slug ")
    + r"(?P=slug)"
    + re.escape(_APP.split("{slug}")[2])
)
# The env step (§9): four public values. Every secret is made by server-env.sh on the server and stays there. Never
# ``--adopt``. Always sealed to the company recovery key (owner decision O5).
_ENV = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-env.sh" --app-dir /opt/edtech/{slug} --slug {slug} --domain {domain} '
    '--features-key {key} --registry-host {registry} --seal-to "$d/recovery.pub" </dev/null || rc=$?; '
    'cd /; rm -rf -- "$d"; exit $rc'
)
FEATURES_KEY = re.compile(r"[A-Za-z0-9_-]{43}")  # an Ed25519 public key, base64url without padding
TAKEN_LABELS = ("www.", "api.", "dashboard.")  # the script adds these itself: the domain is the apex
PREPARE_ENV_FORM = re.compile(
    re.escape(_ENV.split("{slug}")[0])
    + r"(?P<slug>[a-z0-9]+(-[a-z0-9]+)*)"
    + re.escape(" --slug ")
    + r"(?P=slug)"
    + re.escape(" --domain ")
    + r"[a-z0-9-]+(\.[a-z0-9-]+)+"
    + re.escape(" --features-key ")
    + FEATURES_KEY.pattern
    + re.escape(" --registry-host ")
    + r"[a-z0-9.:/_-]+"
    + re.escape(_ENV.split("{registry}")[1])
)
# The sites step (§9): the client's slug and domain, the panel's contact address for the certificate, the server's own
# address. Never ``--adopt`` or ``--staging``.
_SITES = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-sites.sh" --app-dir /opt/edtech/{slug} --domain {domain} '
    "--email {email} --public-ip {ip} </dev/null || rc=$?; "
    'cd /; rm -rf -- "$d"; exit $rc'
)
EMAIL_MAX = 254
EMAIL = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
)  # the script's own rule: shell-safe characters only
PREPARE_SITES_FORM = re.compile(
    re.escape(_SITES.split("{slug}")[0])
    + r"[a-z0-9]+(-[a-z0-9]+)*"
    + re.escape(" --domain ")
    + r"[a-z0-9-]+(\.[a-z0-9-]+)+"
    + re.escape(" --email ")
    + EMAIL.pattern
    + re.escape(" --public-ip ")
    + r"[0-9]{1,3}(\.[0-9]{1,3}){3}"
    + re.escape(_SITES.split("{ip}")[1])
)
RECIPIENT = re.compile(r"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}")
KEY_BLOB = re.compile(r"AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}")  # an ssh-ed25519 public key's base64 (68 chars)
_CLOSE = (
    'set -eu; umask 077; f=/root/.ssh/authorized_keys; test -f "$f" || {{ echo absent; exit 0; }}; '
    't=$(mktemp /root/.ssh/.cp-prepare.XXXXXX); grep -v -F -- \'{blob}\' "$f" > "$t" || [ $? -eq 1 ]; '
    'chmod 600 "$t"; mv -f -- "$t" "$f"; echo removed'
)
PREPARE_CLOSE_FORM = re.compile(
    re.escape(_CLOSE.split("{blob}")[0].replace("{{", "{").replace("}}", "}"))
    + KEY_BLOB.pattern
    + re.escape(_CLOSE.split("{blob}")[1])
)


def check_from(value) -> str:
    """``--from`` of edtech-ops-setup.sh: one or more IP addresses or networks, comma-separated, each parsed by
    ``ipaddress`` and written back in its own normal form (so nothing but digits, hex, dots, colons and slashes)."""
    if not _ascii(value) or not value or len(value) > FROM_MAX:
        raise InvalidArgument("from")
    parts = []
    for part in value.split(","):
        part = part.strip()
        try:  # an address stays an address; a network must have no host bits set
            parts.append(str(ipaddress.ip_network(part, strict=True) if "/" in part else ipaddress.ip_address(part)))
        except ValueError:
            raise InvalidArgument("from") from None
    out = ",".join(parts)
    if len(out) > FROM_MAX or not _FROM.fullmatch(out):
        raise InvalidArgument("from")
    return out


def check_script_name(value) -> str:
    if not _ascii(value) or not SCRIPT_NAME.fullmatch(value) or value in RESERVED_NAMES or ".." in value:
        raise InvalidArgument("script name")
    return value


def app_member(role: str) -> str:
    """The name of a role's file in the tar: ``files/<role>``, a role of server-app.sh's own form."""
    if not _ascii(role) or not APP_ROLE.fullmatch(role):
        raise InvalidArgument("script name")
    return APP_FILES + role


def _app_slug(slug: str) -> str:
    if not APP_SLUG_MIN <= len(check_slug(slug)) <= APP_SLUG_MAX:
        raise InvalidArgument("slug")
    return slug


def recipient_line(public_key: str) -> bytes:
    """The recovery key's public half as server-env.sh reads it: one line, the type and the key, no comment."""
    line = " ".join(public_key.split()[:2]) if _ascii(public_key) else ""
    if not RECIPIENT.fullmatch(line):
        raise InvalidArgument("recipient")
    return (line + "\n").encode("ascii")


OWNER_KEY_LINE = re.compile(
    r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)) [A-Za-z0-9+/]+={0,2} panel-access-[0-9a-f-]{36}"
)


def owner_key_lines(lines: list[str]) -> bytes:
    """The people's public keys as server-app.sh reads them: at least one, each a whole line of the one form."""
    if not lines or not all(_ascii(line) and OWNER_KEY_LINE.fullmatch(line) for line in lines):
        raise InvalidArgument("access keys")
    return ("\n".join(lines) + "\n").encode("ascii")


def prepare_env_command(slug: str, domain: str, features_key: str, registry_host: str) -> str:
    """The env step's one root command: unpack and check as the baseline's, then ``server-env.sh`` with no stdin. The
    values are public: the client's slug and domain, the public key that features files are checked with, and the
    panel's own registry host. The recovery key's public half is in the tar."""
    if check_domain(domain).startswith(TAKEN_LABELS):
        raise InvalidArgument("domain")
    if not _ascii(features_key) or not FEATURES_KEY.fullmatch(features_key):
        raise InvalidArgument("features key")
    command = _ENV.format(
        slug=_app_slug(slug), domain=domain, key=features_key, registry=check_registry_host(registry_host),
    )  # fmt: skip
    if not PREPARE_ENV_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def contact_email_ok(value) -> bool:
    return _ascii(value) and len(value) <= EMAIL_MAX and bool(EMAIL.fullmatch(value))


def prepare_sites_command(slug: str, domain: str, email: str, address: str) -> str:
    """The sites step's one root command: unpack and check as the baseline's, then ``server-sites.sh`` with no stdin."""
    if check_domain(domain).startswith(TAKEN_LABELS):
        raise InvalidArgument("domain")
    if not contact_email_ok(email):
        raise InvalidArgument("contact email")
    try:
        ip = str(ipaddress.IPv4Address(address))
    except ValueError:
        raise InvalidArgument("address") from None
    command = _SITES.format(slug=_app_slug(slug), domain=domain, email=email, ip=ip)
    if not PREPARE_SITES_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def prepare_app_command(slug: str) -> str:
    """The app step's one root command: unpack and check as the baseline's, then ``server-app.sh`` for the client's own
    folder, with no stdin. The slug is the only value."""
    command = _APP.format(slug=_app_slug(slug))
    if not PREPARE_APP_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def prepare_baseline_command() -> str:
    """The baseline's one root command: unpack the tar on stdin into a fresh ``/root/edtech-prepare``, check each file
    with ``sha256sum -c`` against the panel's list, run ``server-baseline.sh --swap 4`` with no stdin, remove the folder
    and exit with the script's code. No value goes in: nothing typed by anyone reaches it. stderr is folded into stdout,
    so the baseline's JSON result line stays the last line."""
    command = _BASELINE
    if not PREPARE_BASELINE_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def prepare_command(slug: str, cidr: str, stage: str = "") -> str:
    """The one root command of a prepare: unpack the tar on stdin into a fresh ``/root/edtech-prepare``, check each file
    with ``sha256sum -c`` against the panel's list, run the setup with fixed flags (app folder ``/opt/edtech/<slug>``,
    its backups below it, ``--from`` the panel's address), remove the folder and exit with the setup's code. stderr is
    folded into stdout, so the setup's JSON result line stays the last line. ``stage``: ``uat`` or ``live``, the
    client's own (``--stage``); "" only for a release whose setup has no such flag."""
    if stage not in ("", "uat", "live"):
        raise InvalidArgument("stage")
    flag = f" --stage {stage}" if stage else ""
    command = _PREPARE.format(slug=check_slug(slug), cidr=check_from(cidr), stage=flag)
    if not PREPARE_FORM.fullmatch(command):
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


def key_blob(public_key: str) -> str:
    """The base64 of an ssh-ed25519 public key line, checked: the only value of the close command."""
    parts = public_key.split() if _ascii(public_key) else []
    if len(parts) < 2 or parts[0] != "ssh-ed25519" or not KEY_BLOB.fullmatch(parts[1]):
        raise InvalidArgument("key")
    return parts[1]


def prepare_close_command(public_key: str) -> str:
    """Removes every line of root's ``authorized_keys`` that holds the panel's own provisioning key (its base64 blob,
    matched as a fixed string), through a temporary file in the same folder; an absent file is nothing to remove."""
    command = _CLOSE.format(blob=key_blob(public_key))
    if not PREPARE_CLOSE_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


# The harden step (§9), then, only when it ended well, the removal of the panel's own root key line in the SAME session:
# root cannot log in again. The removal prints nothing (the script's result line stays the last one) and cannot fail the
# step: the panel destroys the key right after, once the server refuses it.
_HARDEN = (
    'set -eu; umask 077; exec 2>&1; d=/root/edtech-prepare; rm -rf -- "$d"; mkdir -m 0700 -- "$d"; '
    'tar -x -f - -C "$d" --no-same-owner --no-same-permissions; cd "$d"; sha256sum -c --quiet --strict SHA256SUMS; '
    'rc=0; bash "$d/server-harden.sh" </dev/null || rc=$?; cd /; rm -rf -- "$d"; [ "$rc" -eq 0 ] || exit "$rc"; '
    "( f=/root/.ssh/authorized_keys; t=$(mktemp /root/.ssh/.cp-prepare.XXXXXX) && "
    '{{ grep -v -F -- \'{blob}\' "$f" > "$t" || [ $? -eq 1 ]; }} && '
    'chmod 600 "$t" && mv -f -- "$t" "$f" ) >/dev/null 2>&1 || true; exit 0'
)
PREPARE_HARDEN_FORM = re.compile(re.escape(_HARDEN.format(blob="@")).replace("@", KEY_BLOB.pattern))


def prepare_harden_command(public_key: str) -> str:
    command = _HARDEN.format(blob=key_blob(public_key))
    if not PREPARE_HARDEN_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


PING = "ping"  # the dispatcher's no-op verb (platform EDTECH_OPS.md)
PING_FAILED = "ops_login_failed"


def ping_ok(lines: list[str]) -> bool:
    """The dispatcher's own answer to :data:`PING`: the last line, exactly its result object."""
    try:
        data = json.loads(lines[-1]) if lines else None
    except ValueError:
        return False
    wanted = {"step": "result", "tool": "edtech-ops-dispatch", "status": "ok", "exit_code": 0, "verb": PING}
    return isinstance(data, dict) and all(data.get(name) == value for name, value in wanted.items())


def check_prepare_stdin(value) -> bytes:
    if not isinstance(value, bytes) or not 0 < len(value) <= PREPARE_STDIN_MAX:
        raise InvalidArgument("scripts")
    return value


# --- GAP 15: the panel endpoints a server holds (deployments.endpoints) ------------------------------------------

ENDPOINTS_SHOW = "panel-endpoints show"
ENDPOINTS_SET_VERB = "panel-endpoints set"
ENDPOINTS_FORM = re.compile(r"panel-endpoints (show|set)")  # the second check: exactly one of the two literals
ENDPOINTS_STDIN_MAX = 512  # the platform's limit for the one line, its newline included here (fail closed)
ENDPOINTS_LINE = re.compile(r'\{"registry_host":"[^"\\]*","hooks_base_url":"[^"\\]*"\}\n')


def check_registry_host(value) -> str:
    """``REGISTRY_HOST`` as the platform accepts it (``fleet.endpoints``: the platform's own rules, copied)."""
    if not endpoints.registry_host_ok(value):
        raise InvalidArgument("registry host")
    return value


def check_hooks_base_url(value) -> str:
    """The hooks base URL as the platform accepts it (``fleet.endpoints``)."""
    if not endpoints.hooks_base_url_ok(value):
        raise InvalidArgument("hooks base url")
    return value


def endpoints_show_command() -> str:
    command = ENDPOINTS_SHOW
    if not ENDPOINTS_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def endpoints_update_command() -> str:
    command = ENDPOINTS_SET_VERB
    if not ENDPOINTS_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def endpoints_stdin(registry_host, hooks_base_url) -> bytes:
    """The one stdin line of ``panel-endpoints set``: ``json.dumps({"registry_host": r, "hooks_base_url": h},
    separators=(",", ":"))`` (exactly these keys, in this order, no space) and a newline, at most 512 bytes. Both values
    are checked first, and the line is matched again against its one form."""
    body = json.dumps(
        {"registry_host": check_registry_host(registry_host), "hooks_base_url": check_hooks_base_url(hooks_base_url)},
        separators=(",", ":"),
    )
    line = (body + "\n").encode("ascii")
    if len(line) > ENDPOINTS_STDIN_MAX or not ENDPOINTS_LINE.fullmatch(line.decode("ascii")):
        raise InvalidArgument("endpoints")
    return line


def purge_demo_command(*, apply: bool) -> str:
    command = PURGE_DEMO_APPLY if apply else PURGE_DEMO_DRY_RUN
    if not PURGE_DEMO_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def purge_demo_stdin(request_id: str, client_slug: str, expect_sha256: str = "") -> bytes:
    """The one stdin line of ``purge-demo``: the request, the client the panel believes the server is, and for
    ``apply`` the digest of the plan its dry run showed. At most 1 KiB."""
    data = {"schema": "edtech-purge-demo/1", "request_id": request_id, "client": check_slug(client_slug)}
    if expect_sha256:
        if not PURGE_DEMO_SHA256.fullmatch(expect_sha256):
            raise InvalidArgument("digest")
        data["expect_sha256"] = expect_sha256
    line = (json.dumps(data, separators=(",", ":")) + "\n").encode("ascii")
    if len(line) > PURGE_DEMO_STDIN_MAX:
        raise InvalidArgument("purge request")
    return line


def set_stage_command(*, check: bool = False) -> str:
    command = SET_STAGE_CHECK if check else SET_STAGE_LIVE
    if not SET_STAGE_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def set_stage_stdin(request_id: str, client_slug: str) -> bytes:
    """The one stdin line of ``set-stage live`` and ``check``: the request and the client the panel
    believes the server is."""
    data = {"schema": "edtech-set-stage/1", "request_id": request_id, "client": check_slug(client_slug)}
    line = (json.dumps(data, separators=(",", ":")) + "\n").encode("ascii")
    if len(line) > PURGE_DEMO_STDIN_MAX:
        raise InvalidArgument("stage request")
    return line


def client_config_command(*, change: bool = False) -> str:
    command = CLIENT_CONFIG_SET if change else CLIENT_CONFIG_SHOW
    if not CLIENT_CONFIG_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def client_config_show_stdin(request_id: str, client_slug: str) -> bytes:
    """The one stdin line of ``client-config show``: the request and the client the panel believes the server is."""
    data = {"schema": "edtech-client-config/1", "request_id": request_id, "client": check_slug(client_slug)}
    line = (json.dumps(data, separators=(",", ":")) + "\n").encode("ascii")
    if len(line) > CLIENT_CONFIG_SHOW_MAX:
        raise InvalidArgument("client config request")
    return line


def client_config_change_stdin(request_id: str, client_slug: str, expect_sha256: str, values: dict) -> bytes:
    """The one stdin line of ``client-config set``: always the whole of both blocks, in UTF-8."""
    if not isinstance(expect_sha256, str) or not PURGE_DEMO_SHA256.fullmatch(expect_sha256):
        raise InvalidArgument("digest")
    data = {"schema": "edtech-client-config/1", "request_id": request_id, "client": check_slug(client_slug),
            "expect_sha256": expect_sha256}  # fmt: skip
    for block, names in CLIENT_CONFIG_KEYS:
        given = values.get(block) if isinstance(values, dict) else None
        if not isinstance(given, dict) or set(given) != set(names):
            raise InvalidArgument("client config values")
        if any(value is not None and not isinstance(value, str) for value in given.values()):
            raise InvalidArgument("client config values")
        data[block] = {name: given[name] for name in names}
    try:
        line = (json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    except UnicodeEncodeError:  # half a character
        raise InvalidArgument("client config values") from None
    if len(line) > CLIENT_CONFIG_SET_MAX:
        raise InvalidArgument("client config values")
    return line


def server_env_seal_stdin(request_id: str, client_slug: str, recipient_public_key: str) -> bytes:
    """The one stdin line of ``server-env seal``: the request, the client the panel believes the server is, and the
    digest of the recipient line that "Prepare server" sent. It can only make the server refuse, never choose a key."""
    data = {
        "schema": "edtech-env-seal/1", "request_id": request_id, "client": check_slug(client_slug),
        "recipient_sha256": hashlib.sha256(recipient_line(recipient_public_key)).hexdigest(),
    }  # fmt: skip
    line = (json.dumps(data, separators=(",", ":")) + "\n").encode("ascii")
    if len(line) > SERVER_ENV_SEAL_MAX:
        raise InvalidArgument("seal request")
    return line


@dataclass(frozen=True, repr=False)
class VideoValues:
    """What a client's server needs of its video library. Four of them are secrets: they go to stdin, nowhere else."""

    library: uuid.UUID
    site: str
    staff: str
    api_key: str
    webhook_secret: str
    signing_key_id: str | None = None
    signing_secret: str | None = None

    def __repr__(self) -> str:  # never a secret, even in a traceback's locals
        return f"VideoValues({self.library})"


def video_install_command(*, change: bool = False) -> str:
    command = VIDEO_INSTALL_SET if change else VIDEO_INSTALL_SHOW
    if not VIDEO_INSTALL_FORM.fullmatch(command):
        raise InvalidArgument("command")
    return command


def _video_line(request_id: str, client_slug: str, limit: int, **values) -> bytes:
    head = {"schema": "edtech-video-install/1", "request_id": request_id, "client": check_slug(client_slug)}
    line = (json.dumps({**head, **values}, separators=(",", ":")) + "\n").encode("ascii")
    if len(line) > limit:
        raise InvalidArgument("video request")
    return line


def video_install_show_stdin(request_id: str, client_slug: str) -> bytes:
    """The one stdin line of ``video-install show``: the request and the client the panel believes the server is."""
    return _video_line(request_id, client_slug, VIDEO_INSTALL_SHOW_MAX)


def video_install_change_stdin(request_id: str, client_slug: str, values: VideoValues) -> bytes:
    """The one stdin line of ``video-install set``. Never another library than the one the server has: that is for a
    person on the server. An error names the field, never what was in it."""
    for name in ("api_key", "webhook_secret", "signing_key_id", "signing_secret"):
        value = getattr(values, name)
        if value is None and name.startswith("signing"):
            continue
        if not isinstance(value, str) or not VIDEO_SECRET.fullmatch(value):
            raise InvalidArgument(f"video {name}")
    # guard: not-a-secret: whether both halves of the pair are there, not what they are
    if (values.signing_key_id is None) != (values.signing_secret is None):
        raise InvalidArgument("video signing pair")
    if not (VIDEO_HOSTS.fullmatch(values.site) and VIDEO_HOSTS.fullmatch(values.staff)):
        raise InvalidArgument("video hosts")
    return _video_line(
        request_id, client_slug, VIDEO_INSTALL_SET_MAX, library=str(values.library), replace_library=False,
        site=values.site, staff=values.staff, api_key=values.api_key, webhook_secret=values.webhook_secret,
        signing_key_id=values.signing_key_id, signing_secret=values.signing_secret,
    )  # fmt: skip
