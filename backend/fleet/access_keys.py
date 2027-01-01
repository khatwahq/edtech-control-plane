"""The people who may log in to client servers over SSH (owner decision O4, 17 Dec; docs/design/prepare-server.md §9):
their PUBLIC keys. "Prepare server" installs every listed key for the ``deploy`` login of a new server, and refuses a
server that would get none: hardening then closes every other way in.

The list is for emergencies; daily work goes through the panel. Only public keys are kept: a pasted private key is
refused and never stored or logged. A row is never deleted: a removed key stays, with the servers it was put on.
``deployments.server_logins`` puts a listed key on a running server and takes one off; this module keeps the list."""

from __future__ import annotations

import base64
import binascii
import hashlib
import struct
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, Invalid, NotFound
from .models import AccessKey, AccessKeyPlacement, ServerCredential

PERMISSION = "servers.access.manage"
PURPOSE = "servers.access"
TEXT_MAX = 2000  # a 4096-bit RSA line with a comment is about 800 characters
RSA_BITS = 3072  # the platform's minimum (server-app.sh)
_CURVES = {b"ecdsa-sha2-nistp256": 65, b"ecdsa-sha2-nistp384": 97, b"ecdsa-sha2-nistp521": 133}


@dataclass(frozen=True)
class Parsed:
    line: str  # "<type> <base64>", without the comment
    kind: str
    fingerprint: str


def _not_a_key() -> Invalid:
    return Invalid("This is not one OpenSSH public key line, like ssh-ed25519 AAAA...", "not_a_public_key")


def _fields(blob: bytes) -> list[bytes]:
    """The length-prefixed strings of an SSH key blob; the whole blob must be used."""
    fields, at = [], 0
    while at < len(blob):
        if at + 4 > len(blob):
            raise _not_a_key()
        size = struct.unpack(">I", blob[at : at + 4])[0]
        if at + 4 + size > len(blob):
            raise _not_a_key()
        fields.append(blob[at + 4 : at + 4 + size])
        at += 4 + size
    return fields


def _check_body(kind: bytes, fields: list[bytes]) -> None:
    """The key's own parts have the shape of its type."""
    if kind == b"ssh-ed25519":
        good = len(fields) == 1 and len(fields[0]) == 32
    elif kind in _CURVES:
        curve = kind.rsplit(b"-", 1)[1]
        good = len(fields) == 2 and fields[0] == curve and len(fields[1]) == _CURVES[kind] and fields[1][:1] == b"\x04"
    else:
        good = len(fields) == 2 and bool(fields[0]) and bool(fields[1])
        if good and int.from_bytes(fields[1], "big").bit_length() < RSA_BITS:
            raise Invalid(
                f"An RSA key must have at least {RSA_BITS} bits. A new ssh-ed25519 key is better.", "weak_key"
            )
    if not good:
        raise _not_a_key()


def parse(text: str) -> Parsed:
    """One public key line, by the platform's own rules (server-app.sh ``key_identity``): the type first (no options
    before it), then the key. The comment is dropped."""
    text = (text or "").strip()
    if "PRIVATE KEY" in text.upper():
        raise Invalid(
            "This is a PRIVATE key. It was not saved. Never paste it anywhere: paste the .pub file.", "private_key"
        )
    if not text or len(text) > TEXT_MAX or not text.isascii() or not text.isprintable():
        raise _not_a_key()
    kind, _, rest = text.partition(" ")
    encoded = rest.split(" ", 1)[0]
    if kind not in {"ssh-ed25519", "ssh-rsa", *(name.decode() for name in _CURVES)}:
        if kind.startswith(("ssh-", "sk-", "ecdsa-")):
            raise Invalid("The servers do not accept this key type. Use ssh-ed25519.", "key_type")
        raise _not_a_key()
    try:
        blob = base64.b64decode(encoded, validate=True)
    except binascii.Error:
        raise _not_a_key() from None
    fields = _fields(blob)
    if not fields or fields[0] != kind.encode() or base64.b64encode(blob).decode() != encoded:
        raise _not_a_key()
    _check_body(fields[0], fields[1:])
    digest = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    return Parsed(f"{kind} {encoded}", kind, f"SHA256:{digest}")


def _authorize(actor, request):
    actor, permissions = rbac.lock_actor(actor)
    if PERMISSION not in permissions:
        raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
    return actor


def _spend_step_up(actor, request) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)


def _tell_owners(subject: str, body: str) -> None:
    transaction.on_commit(lambda: accounts.notify_owners(subject, body))


def check(public_key: str) -> Parsed:
    """A key that may join the list: a person's, and not on it yet."""
    parsed = parse(public_key)
    # guard: unscoped-ok: whether this is one of the panel's own keys, which must not become a person's login
    if ServerCredential.objects.filter(fingerprint=parsed.fingerprint).exists():
        raise Invalid("This is one of the panel's own keys, not a person's.", "panel_key")
    if parsed.line.split()[1] in str(getattr(settings, "ENV_BACKUP_RECIPIENT", "") or ""):
        raise Invalid("This is the company recovery key. It must not be a login key.", "recovery_key")
    # guard: unscoped-ok: servers.access.manage (scope all) checked under the account lock
    if AccessKey.objects.filter(fingerprint=parsed.fingerprint, removed_at__isnull=True).exists():
        raise Conflict("This key is already on the list.", "already_listed")
    return parsed


def put_on_list(actor, name: str, parsed: Parsed, request) -> AccessKey:
    """Inside the caller's transaction, after its checks and its step-up."""
    try:
        with transaction.atomic():
            row = AccessKey.objects.create(  # guard: unscoped-ok: system write under the actor's lock
                name=name, public_line=parsed.line, fingerprint=parsed.fingerprint, added_by=actor
            )
    except IntegrityError:  # the same key added at the same moment
        raise Conflict("This key is already on the list.", "already_listed") from None
    _record("server_access.added", actor, row, request)
    _tell_owners(
        f"Server access: a key was added for {name}",
        f"{actor.email} added an SSH key for {name} ({row.fingerprint}). New servers will accept it for the deploy "
        "login. If you did not expect this, remove it in the panel now.",
    )
    return row


@audit.refusals("server_access.added", target_type="server_access")
def add(actor, *, name: str, public_key: str, request=None) -> AccessKey:
    with transaction.atomic():
        actor = _authorize(actor, request)
        parsed = check(public_key)
        _spend_step_up(actor, request)
        return put_on_list(actor, name, parsed, request)


def take_off_list(actor, row: AccessKey, request, *, leaving: int | None = None) -> None:
    """Inside the caller's transaction, after its checks and its step-up. ``leaving``: the servers that the caller takes
    the key off now (``deployments.server_logins``); None: it stays on them."""
    row.removed_at, row.removed_by = timezone.now(), actor
    row.save(update_fields=["removed_at", "removed_by", "updated_at"])
    count = _record("server_access.removed", actor, row, request)
    left = f" It is still on {count} server(s): take it off there in the panel too." if count else ""
    if leaving is not None:
        left = f" The panel now takes it off {leaving} server(s) as well." if leaving else ""
    _tell_owners(
        f"Server access: the key of {row.name} was removed",
        f"{actor.email} removed the SSH key of {row.name} ({row.fingerprint}) from the list.{left}",
    )


@audit.refusals("server_access.removed", target_type="server_access", target_arg="pk")
def remove(actor, pk, *, request=None) -> AccessKey:
    """Takes the key off the list: no new server gets it. The servers it was put on keep it until it is taken off there
    (``deployments.server_logins``)."""
    with transaction.atomic():
        actor = _authorize(actor, request)
        # guard: unscoped-ok: servers.access.manage (scope all) checked under the account lock
        row = AccessKey.objects.select_for_update(no_key=True).filter(pk=pk, removed_at__isnull=True).first()
        if row is None:
            raise NotFound("This key is not on the list.", "not_found")
        _spend_step_up(actor, request)
        take_off_list(actor, row, request)
    return row


def _record(action: str, actor, row: AccessKey, request) -> int:
    count = AccessKeyPlacement.objects.filter(entry=row).count()  # guard: unscoped-ok: a count, for the audit
    audit.record(
        action, actor=actor, target_type="server_access", target_id=row.pk, request=request,
        details={"fingerprint": row.fingerprint, "servers": count},
    )  # fmt: skip
    return count


def any_listed() -> bool:
    return AccessKey.objects.filter(removed_at__isnull=True).exists()  # guard: unscoped-ok: existence only


def listed_lines(taken_off: dict[str, datetime] | None = None, *, lock: bool = False) -> list[tuple[object, str]]:
    """Every listed key as ``(id, line)``, for the ssh-worker's app step. The comment on the server is the row's id, so
    a person's name never reaches a server. ``taken_off``: fingerprints to leave out, unless listed after that time.
    ``lock``: nobody leaves the list before the caller's transaction ends."""
    # guard: unscoped-ok: a system read: the keys a new server gets
    rows = AccessKey.objects.filter(removed_at__isnull=True).order_by("created_at", "id")
    if lock:
        rows = rows.select_for_update(no_key=True)
    off = taken_off or {}
    return [
        (row.pk, f"{row.public_line} panel-access-{row.pk}")
        for row in rows
        if row.fingerprint not in off or row.created_at > off[row.fingerprint]
    ]


def record_placements(server_id, key_ids) -> None:
    """Written just BEFORE the keys are sent: a lost connection must not hide a key that did arrive."""
    AccessKeyPlacement.objects.bulk_create(  # guard: unscoped-ok: system write by the ssh-worker
        [AccessKeyPlacement(entry_id=pk, server_id=server_id) for pk in key_ids], ignore_conflicts=True
    )


def sync_placements(server_id, fingerprints: set[str]) -> None:
    """A server said which keys it has now: what the panel believed gives way to it."""
    # guard: unscoped-ok: system read: the people behind those keys; a listed row counts before a removed one
    rows = AccessKey.objects.filter(fingerprint__in=fingerprints).order_by("created_at")
    there = {row.fingerprint: row.pk for row in sorted(rows, key=lambda row: row.removed_at is None)}
    here = AccessKeyPlacement.objects.filter(server=server_id)  # guard: unscoped-ok: system write by the ssh-worker
    here.exclude(entry__in=there.values()).delete()
    record_placements(server_id, there.values())
