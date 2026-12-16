"""The image registry's accounts: the htpasswd writer and Zot's generated access rules (decision 34;
design/registry.md §2-§3; SECURITY_AND_PERMISSIONS.md §4.3). Runs only in the ssh-worker, the one service that mounts
the ``zot-auth`` volume read-write (Zot mounts it read-only); anywhere else every call is refused before any file.

**Per-deploy pull password** (§4.3): :func:`set_password` generates a random password for a client's account (its
slug), writes its bcrypt hash into htpasswd under an exclusive lock with an atomic replace, waits until a login to Zot's
internal ``/v2/`` with it succeeds (bounded), and returns it **in memory only** to its caller in the same process (the
deploy engine, PR 3f, which sends it on stdin through ``remote.services.deploy``). :func:`revoke` replaces the hash with
that of a discarded random value and, given the old password, checks that Zot now refuses it. :func:`sweep` (beat, on
the ``ssh`` queue) revokes every password older than design/phase-3.md §5.2's deadline, which covers a crashed deploy.
The password is never a Celery argument or result, a log line, an ``SshEvent`` field or a database value
(tests/remote/test_registry.py checks each).

**Access rules** (:func:`sync_access`): Zot's ``config.json`` is generated here, under the same lock, from
``deploy/zot/config.json`` (git, mounted read-only) and the panel's clients: for every client that is not archived,
``read`` on ``edtech/edtech-backend``, ``edtech/edtech-frontend-<slug>`` and ``edtech/edtech-dashboard-<slug>``, nothing
else; the ``mirror`` account's ``read``+``create`` is copied from the base file's ``edtech/**`` entry into each of those
entries (Zot applies the longest matching pattern only). Tag retention keeps, in front of the base file's "last 5 per
repository", every tag a client is pinned to or a server of it runs, and in that client's own repositories the derived
tags of its pending and accepted rebuilds of those releases (GAP 8b). An archived client's account and entries go.
Zot reloads the file without a restart (check V2). It runs when a client is added, archived or restored (sent at
commit by fleet) and every 10 minutes (beat), and when the ssh-worker starts; it rewrites only when something changed.

**Reserved names** (fleet.models.RESERVED_SLUGS, ``mirror`` first): never a client account here, whatever the
database holds. Their htpasswd lines are kept as they are, with one exception: the ``mirror`` line. The ssh-worker's
env holds the mirror's bcrypt **hash** (``REGISTRY_MIRROR_HTPASSWD_HASH``, made with the password by
deploy/scripts/generate-secrets.sh; the password itself is in the default worker's env only), and :func:`sync_access`
keeps the line equal to it: at start, on every sync and so after a rebuild or a restore of ``zot-auth``. A hash is not
the password: it gives the ssh-worker no push right it did not already have (see below). Unset, the line is left as it
is; malformed, it is left as it is and the sync logs it (by name, never the value).

**What the ssh-worker is trusted with** (design/registry.md §2, check V7): Zot reads one htpasswd file only, and this
module writes Zot's whole configuration. A compromised ssh-worker can therefore replace the mirror's hash or rewrite the
access rules, and so push images. Option B (P10, signed ``release.json``) limits what that achieves.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
import secrets
import tempfile
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

import bcrypt
from django.conf import settings
from django.db.models import Q

from fleet.models import RESERVED_SLUGS, Client, Server
from releases.models import REBUILD_TAG_PATTERN, ReleaseRebuild
from vault import services as vault

from . import actions, zot

__all__ = ["PASSWORD_MAX_AGE", "RegistryRefused", "revoke", "set_password", "sweep", "sync_access"]

logger = logging.getLogger(__name__)

HTPASSWD, CONFIG, AGES, LOCK = "htpasswd", "config.json", "password-ages.json", ".lock"
FILE_MODE = 0o644  # Zot runs as another user (65532) and reads these; they hold bcrypt hashes and access rules only
# design/phase-3.md §5.2: revoked at the latest 2 x HEALTH_TIMEOUT (deploy.sh, 300 s) + 15 min after the run started,
# which is also the 25 min deploy limit (ARCHITECTURE.md §3).
PASSWORD_MAX_AGE = 2 * 300 + 15 * 60
# bcrypt cost: the password is 256 random bits, so the cost protects nothing against guessing, and Zot pays it on
# every request a pull makes and on every wrong login of a flood. Low on purpose.
BCRYPT_ROUNDS = 6
LOGIN_WAIT, LOGIN_POLL = 15.0, 0.25  # Zot polls the file every second; the check is bounded
REPOSITORY = "edtech"
BACKEND_REPO = f"{REPOSITORY}/edtech-backend"
MIRROR_PATTERN = f"{REPOSITORY}/**"
_USER = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_REBUILD_TAG = re.compile(REBUILD_TAG_PATTERN)  # a rebuild's derived tag, `<version>-r<N>` (releases.models)
MIRROR_ACCOUNT = "mirror"
MIRROR_HASH_ENV = "REGISTRY_MIRROR_HTPASSWD_HASH"
# A bcrypt hash as htpasswd -B and the bcrypt module write it (Zot reads any of these prefixes): nothing else is written
_BCRYPT = re.compile(r"\$2[aby]\$(0[4-9]|[12][0-9]|3[01])\$[./A-Za-z0-9]{53}")


class RegistryRefused(Exception):
    """Refused or not confirmed, with a stable ``code``; never carries a password or a hash."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _repos(slug: str) -> tuple[str, str, str]:
    return BACKEND_REPO, f"{REPOSITORY}/edtech-frontend-{slug}", f"{REPOSITORY}/edtech-dashboard-{slug}"


# --- where and how the files are written -----------------------------------------------------------------------------


def _auth_dir() -> Path:
    if not vault.ssh_kek_configured():
        raise RegistryRefused("not_ssh_worker")
    directory = getattr(settings, "REGISTRY_AUTH_DIR", "") or ""
    if not directory:
        raise RegistryRefused("not_configured")
    path = Path(directory)
    if not path.is_dir():
        raise RegistryRefused("auth_dir_missing")
    return path


def configured() -> bool:
    """True in the ssh-worker of a deployment that runs the registry; the beat tasks do nothing elsewhere."""
    try:
        _auth_dir()
        zot.endpoint()
    except (RegistryRefused, zot.ZotUnavailable):
        return False
    return True


@contextlib.contextmanager
def _locked(directory: Path) -> Iterator[None]:
    """The one writer (PHASES.md, "Zot htpasswd write locking"): an exclusive lock on a file of the volume, held for
    the whole read-change-write. The kernel drops it if the process dies."""
    fd = os.open(directory / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _write(directory: Path, name: str, text: str) -> None:
    """Atomic replace: a temporary file in the same directory, flushed and synced, renamed over the old one, and the
    directory synced. Zot never reads a half-written file."""
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=f".{name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, FILE_MODE)
        os.replace(temporary, directory / name)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)
        raise
    dir_fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def _read_htpasswd(directory: Path) -> dict[str, str]:
    try:
        text = (directory / HTPASSWD).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    entries: dict[str, str] = {}
    for line in text.splitlines():
        user, sep, digest = line.partition(":")
        if sep and user:
            entries[user] = digest
    return entries


def _write_htpasswd(directory: Path, entries: dict[str, str]) -> None:
    _write(directory, HTPASSWD, "".join(f"{user}:{entries[user]}\n" for user in sorted(entries)))


def _read_ages(directory: Path) -> dict[str, float]:
    try:
        data = json.loads((directory / AGES).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return {k: float(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, int | float)}


def _write_ages(directory: Path, ages: dict[str, float]) -> None:
    _write(directory, AGES, json.dumps(ages, sort_keys=True) + "\n")


def _hash(password: bytes) -> str:
    return bcrypt.hashpw(password, bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("ascii")


def _discarded_hash() -> str:
    """The hash of a random value nobody keeps: the account exists and no password opens it."""
    return _hash(secrets.token_urlsafe(32).encode("ascii"))


# --- the accounts ----------------------------------------------------------------------------------------------------


def _check_account(slug) -> str:
    try:
        slug = actions.check_slug(slug)
    except actions.InvalidArgument:
        raise RegistryRefused("invalid_slug") from None
    if slug in RESERVED_SLUGS:
        raise RegistryRefused("reserved_slug")
    return slug


def _require_client(slug: str) -> None:
    # guard: unscoped-ok: the ssh-worker checks that the account it is asked to open belongs to a client (system action)
    if not Client.objects.filter(slug=slug).exclude(status=Client.Status.ARCHIVED).exists():
        raise RegistryRefused("client_not_found")


def _wait_for(slug: str, password: bytes, *, accepted: bool) -> bool:
    deadline = time.monotonic() + LOGIN_WAIT
    while True:
        try:
            if zot.login(slug, password) is accepted:
                return True
        except zot.ZotUnavailable:
            pass  # not answering, rate-limited or reloading: try again until the deadline
        if time.monotonic() >= deadline:
            return False
        time.sleep(LOGIN_POLL)


def set_password(slug: str) -> bytes:
    """A new pull password for the client ``slug``, usable as soon as this returns; the caller keeps it in memory only,
    sends it on stdin and calls :func:`revoke` at the end of the deploy, whatever the result. Refused for a reserved
    name, an unknown or archived client, or where the registry is not configured; ``login_not_ready`` (after revoking
    again) if Zot did not accept it in time."""
    directory = _auth_dir()
    slug = _check_account(slug)
    zot.endpoint()  # configured and internal, before anything is written
    _require_client(slug)
    password = secrets.token_urlsafe(32).encode("ascii")  # 43 printable characters, no space: fits deploy.sh's stdin
    with _locked(directory):
        entries = _read_htpasswd(directory)
        entries[slug] = _hash(password)
        _write_htpasswd(directory, entries)
        ages = _read_ages(directory)
        ages[slug] = time.time()
        _write_ages(directory, ages)
    if not _wait_for(slug, password, accepted=True):
        del password
        _revoke_locked(directory, slug)
        raise RegistryRefused("login_not_ready")
    return password


def _revoke_locked(directory: Path, slug: str) -> None:
    with _locked(directory):
        entries = _read_htpasswd(directory)
        if slug in entries:
            entries[slug] = _discarded_hash()
            _write_htpasswd(directory, entries)
        ages = _read_ages(directory)
        if ages.pop(slug, None) is not None:
            _write_ages(directory, ages)


def revoke(slug: str, password: bytes | None = None) -> None:
    """Ends a pull password: the account's hash becomes that of a discarded random value. Given the old password,
    waits until Zot refuses it (bounded) and raises ``revoke_not_confirmed`` if it still opens the account; the file is
    replaced either way. Works for an archived client too (its deploy may have been running)."""
    directory = _auth_dir()
    slug = _check_account(slug)
    _revoke_locked(directory, slug)
    if password is not None and not _wait_for(slug, password, accepted=False):
        raise RegistryRefused("revoke_not_confirmed")


def sweep(now: float | None = None) -> list[str]:
    """Beat, every minute, on the ssh-worker: every password set more than ``PASSWORD_MAX_AGE`` ago is revoked (a
    deploy that crashed or lost its worker never revoked its own). Returns the slugs revoked."""
    directory = _auth_dir()
    now = time.time() if now is None else now
    revoked: list[str] = []
    with _locked(directory):
        ages = _read_ages(directory)
        stale = sorted(slug for slug, set_at in ages.items() if now - set_at > PASSWORD_MAX_AGE)
        if not stale:
            return []
        entries = _read_htpasswd(directory)
        for slug in stale:
            ages.pop(slug)
            if slug in entries and slug not in RESERVED_SLUGS:
                entries[slug] = _discarded_hash()
                revoked.append(slug)
        _write_htpasswd(directory, entries)
        _write_ages(directory, ages)
    if revoked:
        logger.warning("registry: revoked %d pull password(s) past their deadline: %s", len(revoked), revoked)
    return revoked


# --- the generated access rules and retention ------------------------------------------------------------------------


def _clients() -> dict[str, set[str]]:
    """Every client that is not archived, by slug, with the tags it still needs: its pin and what its servers run."""
    # guard: unscoped-ok: the ssh-worker builds the registry's rules from every client (a system action, no user)
    rows = Client.objects.exclude(status=Client.Status.ARCHIVED).values_list("slug", "pinned_release__tag")
    needed: dict[str, set[str]] = {}
    for slug, pinned in rows:
        if slug in RESERVED_SLUGS or not _USER.fullmatch(slug or ""):
            continue  # never an account here, whatever the database holds
        needed[slug] = {pinned} if pinned else set()
    # guard: unscoped-ok: the same system action reads what each client's servers run
    running = Server.objects.filter(
        Q(archived_at__isnull=True) & ~Q(status=Server.Status.DECOMMISSIONED),
        client__slug__in=list(needed),
        installed_release__isnull=False,
    ).values_list("client__slug", "installed_release__tag")
    for slug, tag in running:
        needed[slug].add(tag)
    return needed


def _rebuilt(needed: dict[str, set[str]]) -> dict[str, set[str]]:
    """GAP 8b: per client, the derived tags (``<version>-r<N>``) of its pending and accepted rebuilds of the releases it
    still needs. An accepted one holds the images its servers pull; a pending one, those an Owner may accept."""
    # guard: unscoped-ok: the ssh-worker builds the registry's retention from every client's rebuilds (a system action)
    rows = ReleaseRebuild.objects.filter(
        slug__in=list(needed),
        release__tag__in=sorted(set().union(*needed.values())) if needed else [],
        state__in=[ReleaseRebuild.State.PENDING, ReleaseRebuild.State.ACCEPTED],
    ).values_list("slug", "release__tag", "tag")
    rebuilt: dict[str, set[str]] = {}
    for slug, release_tag, tag in rows:
        if release_tag in needed.get(slug, ()):
            rebuilt.setdefault(slug, set()).add(tag)
    return rebuilt


def _tag_pattern(tag: str) -> str | None:
    try:
        return "^" + re.escape(actions.check_version(tag)) + "$"
    except actions.InvalidArgument:
        pass
    if _REBUILD_TAG.fullmatch(tag or ""):
        return "^" + re.escape(tag) + "$"
    return None


def _entry(base_entry: dict, users: Iterable[str]) -> dict:
    policies = [dict(policy) for policy in base_entry.get("policies", [])]  # the mirror's, from the base file
    users = sorted(users)
    if users:
        policies.append({"users": users, "actions": ["read"]})
    return {"policies": policies, "defaultPolicy": [], "anonymousPolicy": []}


def render(base: dict, clients: dict[str, set[str]], rebuilt: dict[str, set[str]] | None = None) -> dict:
    """Zot's configuration: ``base`` with one access entry per client repository and the backend's, and retention
    that keeps every needed tag in front of the base policy for ``edtech/**``, plus, in a client's frontend and
    dashboard repositories only, its ``rebuilt`` derived tags. Pure; the input is not changed."""
    config = json.loads(json.dumps(base))
    try:
        access = config["http"]["accessControl"]
        repositories = access["repositories"]
        mirror_entry = repositories[MIRROR_PATTERN]
    except (KeyError, TypeError):
        raise RegistryRefused("base_config_invalid") from None
    for entry in repositories.values():  # no default or anonymous access anywhere, whatever the base file says
        entry["defaultPolicy"], entry["anonymousPolicy"] = [], []
    repositories[BACKEND_REPO] = _entry(mirror_entry, clients)
    for slug in clients:
        _, frontend, dashboard = _repos(slug)
        repositories[frontend] = _entry(mirror_entry, [slug])
        repositories[dashboard] = _entry(mirror_entry, [slug])
    access["repositories"] = dict(sorted(repositories.items()))

    retention = config.get("storage", {}).get("retention")
    policies = (retention or {}).get("policies") or []
    base_policy = next((p for p in policies if MIRROR_PATTERN in p.get("repositories", [])), None)
    if base_policy is not None:
        keep: dict[str, set[str]] = {BACKEND_REPO: set().union(*clients.values()) if clients else set()}
        for slug, tags in clients.items():
            _, frontend, dashboard = _repos(slug)
            own = set(tags) | set((rebuilt or {}).get(slug, ()))
            keep[frontend], keep[dashboard] = own, set(own)
        pinned = []
        for repo in sorted(keep):
            patterns = sorted(filter(None, (_tag_pattern(tag) for tag in keep[repo])))
            if patterns:
                policy = json.loads(json.dumps(base_policy))
                policy["repositories"] = [repo]
                policy["keepTags"] = [{"patterns": patterns}, *policy.get("keepTags", [])]
                pinned.append(policy)
        retention["policies"] = pinned + policies  # Zot takes the first policy whose repositories match
    return config


def _base_config() -> dict:
    path = getattr(settings, "REGISTRY_BASE_CONFIG", "") or ""
    if not path:
        raise RegistryRefused("not_configured")
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RegistryRefused("base_config_invalid") from None


def _mirror_hash() -> str | None:
    """The mirror's bcrypt hash from the ssh-worker's env, or None when unset or malformed (logged by name only)."""
    value = os.environ.get(MIRROR_HASH_ENV, "")
    if not value:
        return None
    if not _BCRYPT.fullmatch(value):
        logger.error("registry: %s is not a bcrypt hash; the mirror's htpasswd line is left as it is", MIRROR_HASH_ENV)
        return None
    return value


def sync_access() -> bool:
    """Writes Zot's configuration from the base file and the clients, drops the htpasswd line of an account that is
    no longer a client's (archived, or gone), and sets the ``mirror`` line to the hash in the env (restored after a
    rebuild); other reserved lines stay. True when a file changed. Zot reloads both."""
    directory = _auth_dir()
    base = _base_config()
    clients = _clients()
    mirror = _mirror_hash()
    text = json.dumps(render(base, clients, _rebuilt(clients)), indent=2, sort_keys=False) + "\n"
    changed = False
    with _locked(directory):
        try:
            current = (directory / CONFIG).read_text(encoding="utf-8")
        except FileNotFoundError:
            current = None
        if current != text:
            _write(directory, CONFIG, text)
            changed = True
        entries = _read_htpasswd(directory)
        gone = [user for user in entries if user not in clients and user not in RESERVED_SLUGS]
        restore = mirror is not None and entries.get(MIRROR_ACCOUNT) not in (mirror,)
        if gone or restore or not (directory / HTPASSWD).exists():
            for user in gone:
                del entries[user]
            if restore:
                entries[MIRROR_ACCOUNT] = mirror
                logger.info("registry: the mirror's htpasswd line was set from %s", MIRROR_HASH_ENV)
            _write_htpasswd(directory, entries)
            ages = _read_ages(directory)
            if [user for user in gone if ages.pop(user, None) is not None]:
                _write_ages(directory, ages)
            changed = True
    if changed:
        logger.info("registry: access rules written for %d client(s); %d account(s) removed", len(clients), len(gone))
    return changed
