"""The features signer (decision 36; design/signer.md; design/phase-3.md §3.1, §3.5). It runs in the ``signer``
container, the one process with ``SIGN_KEK``, on the Celery queue ``sign``, one task at a time.

This is the ONLY module that imports the Ed25519 API for features files (import-linter) and the ONLY module that reads
``SIGN_KEK`` (tests/guards). The private key exists in plaintext only inside a call here: it is decrypted to sign and
dropped. It is never returned, printed, logged, put in a Celery argument or result, an audit detail, an exception or a
database column other than ``SigningKey.private_ciphertext``.

What the signer does with a ``SigningRequest`` (``sign``), under the client's row lock:

1. re-reads the request, refuses it if a decision is recorded for it (cancelled, signed or refused: the append-only
   audit log or its own outbox, never the row's state, which ``web`` can write back; ``recorded_decision``), and
   re-checks everything (§3.5; ``Refusal`` codes): the requester is active, enrolled and holds ``features.sign``
   (``clients.suspend`` for a suspend or un-suspend); the step-up was fresh **when the request was made**; every key
   is in the catalog and released; the client is not archived and not on hold; the ``suspended_mode`` rule; the
   pending rule; the size; and, just before it signs, that a feature being turned on has its screens on
   (``_check_screens``);
2. decides **risky** against the base (§5: the verified installed payload when the server reports one, else the newest
   confirmed file; a file signed by the owner's old key verifies with its ``external`` key);
3. a risky request waits a hold that the signer starts from its own clock and seals with a MAC under ``SIGN_KEK``
   (``web`` cannot write a hold that the signer accepts): ``FEATURES_HOLD_MINUTES`` (60) for a removal or a rotation,
   ``FEATURES_SUSPEND_HOLD_MINUTES`` (15) for a suspend (``models.hold_minutes``). An un-suspend is not held (owner,
   17 Dec): it is signed at once, after the same re-checks. The one early release is a suspend's: a second Owner's
   approval, which the signer verifies again under its locks and binds to this exact hold (``_approver``); every
   other held kind always runs its full time;
4. signs with the one ``active`` key: version ``max(last + 1, now)``, ``issued_at`` now, ``expires_at`` + 30 days,
   and the client's support WhatsApp link as it is now, when it is set and valid (``support_link_of``; omitted
   otherwise, so a file without one is byte-for-byte the five-field form). Every features file takes the link as it
   is when it is signed, a renewal and a rotation's paired file too: the one field besides version, issued_at and
   expires_at that they may change;
5. writes the ``FeatureFile`` and a ``SignEvent`` in one transaction (the default worker chains it into the audit log).

A ``rotation`` request (P-ROT, design/signer.md §6.1, §6.2; created by the host command ``features_key rotate``) is
always held, and then produces **two** artifacts in that one transaction: the rotation file
(``edtech-features-rotation/1``) signed by the ``active`` key, and the paired features file, the client's current set
re-signed by the ``next`` key (only version, issued_at and expires_at change), delivered together in one install (Q7).
``_unlock`` is the one door to a private key: the ``next`` key opens only for that paired file of a rotation request;
everything else opens the ``active`` key only. The state changes after delivery (``mark_rotation_delivered``,
``confirm_rotation``, ``fail_rotation``, ``finish_rotation``) are built here for 3h to call; nothing delivers yet.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import StaffUser, UserSession
from audit import services as audit
from core.security import constant_time_equals
from fleet.models import DELIVERY_STATUSES, SUPPORT_WHATSAPP_MAX_LENGTH, Client, Server, validate_support_whatsapp_url
from rbac import services as rbac
from vault import services as vault

from . import catalog, screens
from .exceptions import Invalid
from .models import (
    APPROVE_PURPOSE,
    SIGN,
    SUSPEND,
    FeatureFile,
    FeaturesHold,
    MacRotation,
    RotationFile,
    SignEvent,
    SigningKey,
    SigningRequest,
    held_file,
    hold_minutes,
)

logger = logging.getLogger("features.signer")

# --- the platform's format, exactly (platform backend/core/feature_file.py; design/phase-3.md §3.1) ----------------
FORMAT = "edtech-features/1"
SIGNING_PREFIX = b"edtech-features/1\n"
MAX_FILE_BYTES = 64 * 1024
MAX_INT = 2**63 - 1
LIFETIME = timedelta(days=30)
# The optional top-level payload field the platform reads after the signature (INBOX_CP "Platform -> CP 21:40", 2):
# the client's support WhatsApp group link. No link: the field is OMITTED (never "" or null). The value rule is the
# panel's fleet/validators.py SUPPORT_WHATSAPP and its length cap, the same rule the platform reads it with.
SUPPORT_LINK_FIELD = "support_whatsapp_url"
# the client's "Powered by Khatwa" switch (``Client.powered_by_khatwa``): written ONLY as ``false``. ON (the default)
# omits the field, so those files are byte-for-byte what they were before the switch existed. The platform ignores a
# payload field it does not know, so a server on an older release accepts the file and keeps showing the signature.
POWERED_BY_FIELD = "powered_by_khatwa"
LINK_INCLUDED, LINK_NOT_SET, LINK_OMITTED_INVALID = "included", "not_set", "omitted_invalid"
# --- P-ROT: the rotation file (agreed with the platform, Supervisor 16:40; P-ROT.md §4.1) ----------------------------
ROTATION_FORMAT = "edtech-features-rotation/1"
ROTATION_PREFIX = b"edtech-features-rotation/1\n"  # its own domain: a features signature never verifies as a rotation
MAX_ROTATION_LIFETIME = timedelta(days=7)  # the most the platform accepts: expires_at - issued_at <= 7 days
ROTATION_LIFETIME = MAX_ROTATION_LIFETIME  # what the signer gives a rotation file (never more than the cap)
RENEW_AT = timedelta(days=10)  # design/phase-3.md §3.6: renewed when 10 days are left
SUSPENDED_MODE = "suspended_mode"
KEY_PURPOSE = "features-signing-key"  # with the row id, the associated data of the private key's encryption
_NONCE_BYTES = 12
_B64URL = re.compile(r"^[A-Za-z0-9_-]*={0,2}$")
Kind, State = SigningRequest.Kind, SigningRequest.State
PERSON_KINDS = (Kind.SIGN, Kind.SUSPEND, Kind.UNSUSPEND, Kind.MAC_ROTATION)
HOLD_ALERT = "features.hold"
REFUSAL_ALERT = "features.sign_refused"


class SignKekMissing(ImproperlyConfigured):
    """This process has no SIGN_KEK: only the signer container holds it."""


class Refusal(Exception):
    """The signer refuses the request. ``code`` is stable; ``alert`` opens a critical alert (§3.5)."""

    def __init__(self, code: str, *, alert: bool = False):
        super().__init__(code)
        self.code = code
        self.alert = alert


# --- SIGN_KEK: read here and nowhere else --------------------------------------------------------------------------


def sign_kek_configured() -> bool:
    return bool(getattr(settings, "SIGN_KEK", ""))


def _kek() -> bytes:
    value = getattr(settings, "SIGN_KEK", "")
    if not value:
        raise SignKekMissing("SIGN_KEK is not set: the features key is used only in the signer container")
    return vault.parse_kek(value, "SIGN_KEK")


def _aad(row_id) -> bytes:
    return f"features_signingkey|{row_id}|{KEY_PURPOSE}".encode()


def _hold_seal(req, the_plan, started_at: datetime) -> str:
    """A MAC, under a key derived from SIGN_KEK, of the hold's start **and of everything the Owners were told**: the
    request, its client, kind and requester, the file it would sign, what it removes, and the base it was judged
    against. ``web`` has no SIGN_KEK, so it can neither forge a start (T5) nor keep a valid seal while it rewrites the
    request (another client, kind or set) or revives an old one against a changed base: any difference fails the check
    and the signer starts the hold again from its own clock, with a new notice. A rotation's seal also covers the old
    and the new key's fingerprints, so a different next key (or active key) after the hold starts it again. The
    client's support link is NOT covered: a change to it alone never restarts a hold or moves its end (someone who may
    edit a client must not be able to postpone an Owner's suspension). It has its own seal, ``_hold_link_seal``, which
    only decides whether the Owners are told that it changed."""
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"features-hold-seal").derive(_kek())
    rotation = [the_plan.old_fingerprint, the_plan.new_fingerprint] if req.kind in (Kind.ROTATION,) else []
    if req.kind in (Kind.MAC_ROTATION,):  # GAP 7: the uploaded rotation's bytes and both keys
        rotation = [the_plan.old_fingerprint, the_plan.new_fingerprint, the_plan.rotation_sha256]
    message = json.dumps(
        [
            "features-hold-seal/2",
            str(req.pk),
            str(req.client_id),
            str(req.kind),
            str(req.requested_by_id),
            sorted([*the_plan.enabled, *the_plan.left_out]),  # what is left out may change: it never restarts a hold
            sorted(the_plan.removed),
            the_plan.base.source,
            the_plan.base.version,
            started_at.astimezone(UTC).isoformat(),
            *rotation,
        ],
        separators=(",", ":"),
    ).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


# --- encodings and the verifier (a port of the platform's read_signed_payload / verify) ------------------------------


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or not _B64URL.match(text):
        raise ValueError("not base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def fingerprint_of(public_raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(public_raw).hexdigest()


def load_public_key(text: str) -> bytes:
    """The 32 raw bytes of a public key given as the platform's ``FEATURES_PUBLIC_KEY`` (base64 or base64url)."""
    cleaned = (text or "").strip()
    try:
        raw = base64.b64decode(cleaned, validate=True) if ("+" in cleaned or "/" in cleaned) else b64url_decode(cleaned)
    except (ValueError, binascii.Error):
        raise ValueError("not a base64 or base64url public key") from None
    if len(raw) != 32:
        raise ValueError("a public key is 32 bytes")
    Ed25519PublicKey.from_public_bytes(raw)
    return raw


def read_signed_payload(
    raw: bytes, public_raw: bytes, *, fmt: str = FORMAT, prefix: bytes = SIGNING_PREFIX
) -> dict | None:
    """The signed payload when ``raw`` is a well-formed file signed by ``public_raw``, else None (the platform's
    envelope and signature checks, in its order: nothing in the payload is read before the signature is checked).
    ``fmt`` and ``prefix`` are the features file's by default; a rotation file passes ``ROTATION_FORMAT`` and
    ``ROTATION_PREFIX``."""
    if not isinstance(raw, bytes | bytearray | memoryview) or len(raw) > MAX_FILE_BYTES:
        return None
    try:
        envelope = json.loads(bytes(raw).decode("utf-8"))
        if not isinstance(envelope, dict) or envelope.get("format") != fmt:
            return None
        payload_bytes = b64url_decode(envelope["payload"])
        signature = b64url_decode(envelope["signature"])
        Ed25519PublicKey.from_public_bytes(public_raw).verify(signature, prefix + payload_bytes)
        data = json.loads(payload_bytes.decode("utf-8"))
    except (KeyError, TypeError, ValueError, RecursionError, InvalidSignature, binascii.Error):
        return None
    return data if isinstance(data, dict) else None


def _valid_payload(data: dict, client_slug: str) -> bool:
    ints = [data.get(name) for name in ("version", "issued_at", "expires_at")]
    if any(type(value) is not int or not 0 <= value <= MAX_INT for value in ints) or ints[0] < 1:
        return False
    enabled = data.get("enabled")
    return (
        data.get("client") == client_slug
        and ints[2] > ints[1]
        and isinstance(enabled, list)
        and all(isinstance(key, str) for key in enabled)
    )


VERIFY_STATES = (SigningKey.State.ACTIVE, SigningKey.State.NEXT, SigningKey.State.RETIRED, SigningKey.State.EXTERNAL)


def _verifying_keys():
    """The keys a signature may verify with: active, next, retired and external, never revoked, and never an external
    (Mac) key once ``features_key mac-retired`` recorded its destruction (GAP 7: after it the panel trusts nothing the
    Mac key signed)."""
    # guard: unscoped-ok: the signer's own key rows (public parts), read to verify a signature
    keys = SigningKey.objects.filter(state__in=VERIFY_STATES)
    return keys.exclude(state=SigningKey.State.EXTERNAL, retired_at__isnull=False).order_by("created_at")


def verify_genuine(raw: bytes, client_slug: str) -> tuple[dict, SigningKey] | None:
    """The payload of a genuine file for this client (signed by an active, next, retired or external key; never a
    revoked one, nor a retired Mac key; expiry not checked: a base may be expired) and the key that signed it, else
    None."""
    for key in _verifying_keys():
        data = read_signed_payload(raw, b64url_decode(key.public_key))
        if data is not None and _valid_payload(data, client_slug):
            return data, key
    return None


def build_file(
    private: Ed25519PrivateKey,
    *,
    client: str,
    version: int,
    issued_at: int,
    expires_at: int,
    enabled,
    support_whatsapp_url: str | None = None,
    powered_by_khatwa: bool = True,
):
    """The platform's exact envelope (``feature_file.sign``): compact sorted payload JSON, the signature over the
    prefix and those bytes, the envelope with an indent of 2 and a final newline. ``support_whatsapp_url`` None leaves
    the field out, so the payload is exactly the five-field form (the committed vector); the caller passes only a link
    that ``support_link_of`` accepted. ``powered_by_khatwa`` False adds ``false``; True leaves the field out."""
    fields = {
        "client": client,
        "version": version,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "enabled": enabled,
    }
    if support_whatsapp_url is not None:
        fields[SUPPORT_LINK_FIELD] = support_whatsapp_url
    if powered_by_khatwa is False:
        fields[POWERED_BY_FIELD] = False
    payload = json.dumps(fields, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _envelope(FORMAT, private.sign(SIGNING_PREFIX + payload), payload)


def support_link_of(client: Client) -> tuple[str | None, str]:
    """The client's support WhatsApp link for the payload, read now (under the client's lock), and what became of it:
    ``(link, "included")`` when it is set and passes the panel's rule (``fleet.validators.SUPPORT_WHATSAPP``, at most
    ``SUPPORT_WHATSAPP_MAX_LENGTH``); ``(None, "not_set")`` when there is none; ``(None, "omitted_invalid")`` when a
    stored value fails the rule (the model validates on save, so only a write around it): left out, never a refusal.
    The link is a join credential: only the outcome is ever audited or logged, never the value."""
    value = client.support_whatsapp_url
    if value is None or value == "":
        return None, LINK_NOT_SET
    if not isinstance(value, str) or len(value) > SUPPORT_WHATSAPP_MAX_LENGTH:
        return None, LINK_OMITTED_INVALID
    try:
        validate_support_whatsapp_url(value)  # the model's own validator: SUPPORT_WHATSAPP, the agreed rule
    except ValidationError:
        return None, LINK_OMITTED_INVALID
    return value, LINK_INCLUDED


def _envelope(fmt: str, signature: bytes, payload: bytes) -> bytes:
    envelope = {"format": fmt, "payload": b64url_encode(payload), "signature": b64url_encode(signature)}
    return (json.dumps(envelope, indent=2) + "\n").encode("utf-8")


def build_rotation_file(
    private: Ed25519PrivateKey,
    *,
    client: str,
    new_public_raw: bytes,
    issued_at: int,
    expires_at: int,
    not_before: int | None = None,
) -> bytes:
    """The rotation envelope (``edtech-features-rotation/1``, P-ROT.md §4.1), in the same shape and serialization as
    ``build_file``: the payload is compact sorted JSON, the signature covers ``ROTATION_PREFIX`` and those bytes.
    ``private`` is the key the server trusts now; both fingerprints are computed here from the keys, never taken from a
    caller. Refuses the same key as old and new, a key that is not 32 bytes, times out of order and a lifetime over 7
    days, so the signer can never write a rotation the platform would refuse for its shape."""
    old_public_raw = private.public_key().public_bytes_raw()
    if not isinstance(new_public_raw, bytes) or len(new_public_raw) != 32:
        raise Refusal("bad_new_key")
    try:
        Ed25519PublicKey.from_public_bytes(new_public_raw)
    except ValueError:
        raise Refusal("bad_new_key") from None
    if hmac.compare_digest(old_public_raw, new_public_raw):
        raise Refusal("same_key", alert=True)
    not_before = issued_at if not_before is None else not_before
    times = (issued_at, not_before, expires_at)
    if any(type(value) is not int or not 0 <= value <= MAX_INT for value in times):
        raise Refusal("bad_times")
    if not issued_at <= not_before < expires_at:
        raise Refusal("bad_times")
    if expires_at - issued_at > MAX_ROTATION_LIFETIME.total_seconds():
        raise Refusal("lifetime_too_long", alert=True)
    payload = json.dumps(
        {
            "client": client,
            "old_fingerprint": fingerprint_of(old_public_raw),
            "new_public_key": b64url_encode(new_public_raw),
            "new_fingerprint": fingerprint_of(new_public_raw),
            "issued_at": issued_at,
            "not_before": not_before,
            "expires_at": expires_at,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return _envelope(ROTATION_FORMAT, private.sign(ROTATION_PREFIX + payload), payload)


# --- keys (the host command features_key, in the signer container) ------------------------------------------------


def _event(action: str, *, actor: str, target_type: str, target_ref, outcome=audit.SUCCESS, details=None, **extra):
    """The outbox row for the default worker (``features.signing.chain_sign_events``), checked against the audit
    catalog now, so a row that would be refused later is never written."""
    row = SignEvent.objects.create(  # guard: unscoped-ok: the signer's own outbox row (a system write)
        action=action,
        actor=actor,
        target_type=target_type,
        target_ref=target_ref,
        outcome=outcome,
        details=audit.clean_details(action, details, outcome),
        **extra,
    )
    transaction.on_commit(_send_chain_task)
    return row


def _send_chain_task() -> None:
    from . import tasks

    try:
        tasks.chain_sign_events.delay()
    except Exception:  # the broker is down: beat chains the row within a minute
        logger.warning("could not queue chain_sign_events; beat will chain the signer's events")


def generate_key(*, next_key: bool = False) -> SigningKey:
    """A new Ed25519 key, born here and stored only encrypted. ``active`` when there is none; with an active key it is
    refused unless ``next_key`` (the next key of a planned rotation, design/signer.md §6.2)."""
    kek = _kek()
    with transaction.atomic():
        # guard: unscoped-ok: the signer's key rows, locked to decide the new key's state
        current = {row.state for row in SigningKey.objects.select_for_update().filter(state__in=("active", "next"))}
        if SigningKey.State.ACTIVE in current and not next_key:
            raise Refusal("active_key_exists")
        if next_key and SigningKey.State.ACTIVE not in current:
            raise Refusal("no_active_key")
        if next_key and SigningKey.State.NEXT in current:
            raise Refusal("next_key_exists")
        state = SigningKey.State.NEXT if next_key else SigningKey.State.ACTIVE
        private = Ed25519PrivateKey.generate()
        public_raw = private.public_key().public_bytes_raw()
        row = SigningKey(
            id=uuid.uuid4(), state=state, public_key=b64url_encode(public_raw), fingerprint=fingerprint_of(public_raw)
        )
        nonce = os.urandom(_NONCE_BYTES)
        row.private_nonce = nonce
        row.private_ciphertext = AESGCM(kek).encrypt(nonce, private.private_bytes_raw(), _aad(row.id))
        del private
        row.save(force_insert=True)
        _event(
            "features.key_generated",
            actor="host",
            target_type="signing_key",
            target_ref=row.pk,
            details={"fingerprint": row.fingerprint, "state": state},
        )
    return row


def _private_key(row: SigningKey) -> Ed25519PrivateKey:
    try:
        raw = AESGCM(_kek()).decrypt(bytes(row.private_nonce), bytes(row.private_ciphertext), _aad(row.pk))
    except SignKekMissing:
        raise
    except Exception:  # InvalidTag and friends: never say more
        raise Refusal("key_does_not_decrypt", alert=True) from None
    return Ed25519PrivateKey.from_private_bytes(raw)


def retire_key(fingerprint: str) -> SigningKey:
    with transaction.atomic():
        # guard: unscoped-ok: the key the Owner named on the host, locked
        row = SigningKey.objects.select_for_update().filter(fingerprint=fingerprint).first()
        if row is None:
            raise Refusal("unknown_key")
        if row.state not in (SigningKey.State.ACTIVE, SigningKey.State.NEXT):
            raise Refusal("not_retirable")
        previous = row.state
        row.state, row.retired_at = SigningKey.State.RETIRED, timezone.now()
        row.save(update_fields=["state", "retired_at", "updated_at"])
        _event(
            "features.key_retired",
            actor="host",
            target_type="signing_key",
            target_ref=row.pk,
            details={"fingerprint": row.fingerprint, "previous_state": previous},
        )
    return row


def add_external_key(public_key_text: str) -> SigningKey:
    """The owner's old public key, verify-only (design/signer.md §5, §6.4): it has no private part, and the signer
    never signs with it. A server still on a file it signed is compared against that file's verified payload."""
    try:
        public_raw = load_public_key(public_key_text)
    except ValueError:
        raise Refusal("bad_public_key") from None
    with transaction.atomic():
        # guard: unscoped-ok: a uniqueness check on a public key
        if SigningKey.objects.filter(public_key=b64url_encode(public_raw)).exists():
            raise Refusal("key_known")
        row = SigningKey.objects.create(  # guard: unscoped-ok: host command write
            state=SigningKey.State.EXTERNAL,
            public_key=b64url_encode(public_raw),
            fingerprint=fingerprint_of(public_raw),
        )
        _event(
            "features.key_external_added",
            actor="host",
            target_type="signing_key",
            target_ref=row.pk,
            details={"fingerprint": row.fingerprint},
        )
    return row


def record_hold(client: Client, reason: str) -> None:
    """The outbox row of a client put on hold (the host command ``features_hold``)."""
    _event(
        "features.client_hold_set", actor="host", target_type="client", target_ref=client.pk, details={"reason": reason}
    )


# --- the base (design/signer.md §5) -----------------------------------------------------------------------------------


def installed_file(client: Client) -> bytes | None:
    """The file the client's server reports as installed (its envelope, §3.6 (2)), or None. PR 3h delivers and confirms
    files, but no server reports its installed envelope (the agent's report carries the version and expiry only), so
    today this is always None and the base is the newest confirmed file."""
    return None


@dataclass(frozen=True)
class Base:
    source: str  # "installed", "confirmed" or "none"
    enabled: tuple[str, ...] | None = None
    version: int = 0
    expires_at: int = 0
    fingerprint: str = ""  # the key whose signature on the base verified: the key the server trusts

    @property
    def suspended(self) -> bool:
        return SUSPENDED_MODE in (self.enabled or ())


def base_of(client: Client) -> Base:
    """What "removes" and "first" are measured against: the verified installed payload when the server reports one,
    else the panel's newest confirmed file (verified again: never a database column), else none. A reported file that
    does not verify with any of the panel's keys (active, next, retired, external) is not a base; a confirmed file of
    the panel that does not verify is a refusal: something wrote that row."""
    reported = installed_file(client)
    if reported is not None:
        verified = verify_genuine(reported, client.slug)
        if verified is not None:
            data, key = verified
            return Base("installed", tuple(data["enabled"]), data["version"], data["expires_at"], key.fingerprint)
    confirmed_files = FeatureFile.State.CONFIRMED
    # guard: unscoped-ok: the signer reads the client's newest confirmed file, under the client's lock
    confirmed = FeatureFile.objects.filter(client=client, state=confirmed_files).order_by("-version").first()
    if confirmed is None:
        return Base("none")
    verified = verify_genuine(bytes(confirmed.content), client.slug)
    if verified is None:
        raise Refusal("base_not_genuine", alert=True)
    data, key = verified
    return Base("confirmed", tuple(data["enabled"]), data["version"], data["expires_at"], key.fingerprint)


def removed_by_newer(client: Client, base: Base) -> list[str]:
    """The base's modules that a newer file of the client left out (PR 3h review). A file newer than the base is one
    that failed (the pending rule refuses while one waits): no server holds it, but it is the person's latest choice. A
    renewal re-signs the base's set, so it would bring such a module back with a version above that choice: it is
    refused instead, and a person signs the set they want (with its hold when it removes something)."""
    if base.enabled is None:
        return []
    # guard: unscoped-ok: the client's files newer than its base, under the client's lock
    newer = FeatureFile.objects.filter(client=client, version__gt=base.version).values_list("enabled", flat=True)
    left_out = {key for enabled in newer for key in base.enabled if key not in enabled and key != SUSPENDED_MODE}
    return [key for key in base.enabled if key in left_out]


def intent_of(client: Client, base: Base) -> tuple[str, ...] | None:
    """The set a suspend or un-suspend starts from (PR 3i review): the client's latest intent. That is its newest file
    newer than the base that no confirmed file superseded, in any other state (signed, delivered, or failed: no server
    may hold a failed file, but it is the person's latest choice, as ``removed_by_newer`` treats it for renewals),
    verified again (never the ``enabled`` column); else the base's set; None when the client has neither. A suspension
    is never refused for a pending change: it is built on top of it, so its un-suspension restores that change and
    never silently brings back (or drops) a module the newer file changed."""
    # guard: unscoped-ok: the client's newest file above its base, under the client's lock
    newer = FeatureFile.objects.filter(client=client, version__gt=base.version).exclude(
        state=FeatureFile.State.SUPERSEDED
    )
    newest = newer.order_by("-version").first()
    return base.enabled if newest is None else _verified_set(client, newest)


def _verified_set(client: Client, file: FeatureFile) -> tuple[str, ...]:
    """What ``file`` turns on, from its verified bytes (never the ``enabled`` column)."""
    verified = verify_genuine(bytes(file.content), client.slug)
    if verified is None:
        raise Refusal("base_not_genuine", alert=True)  # a file of the panel that does not verify: something wrote it
    return tuple(verified[0]["enabled"])


def held_by_servers(client: Client) -> tuple[str, ...]:
    """What the newest file a server of the client may hold turns on (``models.held_file``), verified; empty when there
    is none. Not the intent (``intent_of``): a file that failed on every server is still the person's latest choice,
    but nothing it would have turned on is on anywhere."""
    file = held_file(client.pk)
    return _verified_set(client, file) if file is not None else ()


# --- the re-checks (design/phase-3.md §3.5; design/signer.md §4, §5) --------------------------------------------------


@dataclass(frozen=True)
class Plan:
    enabled: list[str]
    risky: bool
    base: Base
    removed: list[str]
    old_fingerprint: str = ""  # a rotation: the active key, which signs the rotation file (GAP 7: the Mac key)
    new_fingerprint: str = ""  # a rotation: the next key, which signs the paired features file (GAP 7: the active key)
    rotation_sha256: str = ""  # GAP 7: the sha256 of the uploaded Mac rotation the paired file goes with
    # the client's support link as the file would carry it (``support_link_of``, read under the client's lock), what
    # became of it, and whether that differs from what the client's previous signed file carried. A join credential:
    # kept out of the repr, never audited, logged or put in a notice
    support_link: str | None = field(default=None, repr=False)
    support_link_outcome: str = "not_set"
    support_link_changed: bool = False
    # a suspend or un-suspend: the features of the client's intent that need screens and are on no server yet
    left_out: tuple[str, ...] = ()


def previous_link(client: Client) -> str | None:
    """The support link the client's newest signed file carries (any state), or None: no file, no field, or a value
    outside the rule (as the platform would read it). Read from the file's own payload, in memory only."""
    # guard: unscoped-ok: the client's newest file, under the client's lock
    row = FeatureFile.objects.filter(client=client).order_by("-version").first()
    if row is None:
        return None
    try:
        payload = json.loads(b64url_decode(json.loads(bytes(row.content).decode("utf-8"))["payload"]).decode("utf-8"))
    except (KeyError, TypeError, ValueError, RecursionError, binascii.Error):
        return None
    value = payload.get(SUPPORT_LINK_FIELD) if isinstance(payload, dict) else None
    link, _ = support_link_of(Client(support_whatsapp_url=value)) if isinstance(value, str) else (None, LINK_NOT_SET)
    return link


def _with_link(client: Client, the_plan: Plan) -> Plan:
    link, outcome = support_link_of(client)
    before = previous_link(client)
    # presence, and equality when both are there: the only comparison made, and its result is all that is kept
    changed = (link is None) != (before is None) or (link is not None and not hmac.compare_digest(link, before))
    return replace(the_plan, support_link=link, support_link_outcome=outcome, support_link_changed=changed)


def _check_requester(req: SigningRequest) -> None:
    # guard: unscoped-ok: the signer re-reads the requester of the request it is signing
    user = StaffUser.objects.filter(pk=req.requested_by_id).first()
    if user is None or not user.is_active or user.activated_at is None:
        raise Refusal("requester_inactive")
    if not user.has_totp:
        raise Refusal("requester_not_enrolled")
    # a suspend or un-suspend needs clients.suspend (design/phase-3.md §3.5, §4.1); every other person's request
    # features.sign (decision 36)
    needed = SUSPEND if req.kind in (Kind.SUSPEND, Kind.UNSUSPEND) else SIGN
    if needed not in rbac.effective_permissions(user):
        raise Refusal("requester_lacks_permission")
    if req.kind in (Kind.MAC_ROTATION,) and not rbac.is_owner(user):
        raise Refusal("requester_not_owner")  # GAP 7, owner answer Q1: an Owner only
    step_up_at, made_at = req.step_up_at, req.created_at
    window = timedelta(seconds=settings.ACCOUNTS["STEP_UP_SECONDS"])
    if step_up_at is None or req.step_up_session_ref is None or not step_up_at <= made_at <= step_up_at + window:
        raise Refusal("step_up_not_fresh")
    # guard: unscoped-ok: the session the step-up was taken on must be the requester's own
    if not UserSession.objects.filter(pk=req.step_up_session_ref, user_id=user.pk).exists():
        raise Refusal("step_up_not_fresh")
    if not (req.reason or "").strip():
        raise Refusal("no_reason")


def _product(keys) -> list[str]:
    """The product keys (the set without ``suspended_mode``), checked against the catalog: known, released, with their
    requirements (``services.check_set``)."""
    from .services import check_set

    try:
        return check_set([key for key in keys if key != SUSPENDED_MODE])
    except Invalid as exc:
        raise Refusal(f"set_{exc.code}") from None


def _check_screens(req: SigningRequest, client: Client, the_plan: Plan) -> None:
    """A feature this file would turn on needs its screens on, on every server of the client in service
    (``features.screens``), as they are now: the choice, the request and its hold may be old. A renewal and a rotation
    re-sign exactly what the client has, and a suspend or un-suspend turns nothing on (``plan`` leaves such a feature
    out), so none of them ever asks. The other kinds ask for what the newest file a server of the client may hold
    (``held_by_servers``) does not have."""
    if req.kind in (Kind.RENEWAL, Kind.ROTATION, Kind.SUSPEND, Kind.UNSUSPEND) or not screens.needing(the_plan.enabled):
        return
    have = set(held_by_servers(client))
    if screens.problem(client.pk, [key for key in the_plan.enabled if key not in have]):
        raise Refusal("screens_not_on")


def _rotation_keys() -> tuple[SigningKey, SigningKey]:
    """The active key (it signs the rotation file) and the next key (it signs the paired file). A retired, revoked or
    external key is never either."""
    # guard: unscoped-ok: the signer's key rows (public parts), read to plan a rotation
    rows = {row.state: row for row in SigningKey.objects.filter(state__in=(SigningKey.State.ACTIVE, "next"))}
    if SigningKey.State.ACTIVE not in rows:
        raise Refusal("no_active_key", alert=True)
    if SigningKey.State.NEXT not in rows:
        raise Refusal("no_next_key", alert=True)
    return rows[SigningKey.State.ACTIVE], rows[SigningKey.State.NEXT]


ROTATING = (RotationFile.State.SIGNED, RotationFile.State.DELIVERED, RotationFile.State.CONFIRMED)


def _rotation_under_way(client: Client) -> bool:
    """A rotation to the current ``next`` key is signed (or delivered, or confirmed) for this client: its server trusts,
    or is about to trust, the next key, so a file the active key signs would be refused there, and the next key signs
    nothing but the paired file. Every other signing waits until ``finish_rotation`` (or ``fail_rotation``)."""
    # guard: unscoped-ok: the next key's fingerprint, for the rotation rule under the client's lock
    upcoming = SigningKey.objects.filter(state=SigningKey.State.NEXT).values_list("fingerprint", flat=True).first()
    if upcoming is None:
        return False
    # guard: unscoped-ok: the client's rotation files, under its lock
    return RotationFile.objects.filter(client=client, new_fingerprint=upcoming, state__in=ROTATING).exists()


ROTATION_REQUEST_TTL = timedelta(hours=24)  # a host rotation request is signed within a day, or asked again


def _rotation_origin(request_id, client_id, next_fingerprint: str, created_at: datetime) -> str:
    """The host command's mark on a rotation request: a MAC under a key derived from SIGN_KEK of the request, its
    client and the ``next`` key it rotates to. ``web`` has no SIGN_KEK, so a rotation row it inserts (or one whose
    ``next`` key it swapped, e.g. by flipping a retired key back to ``next``) never carries a valid mark (T5). The mark
    also covers when the request was made, and the signer accepts it for ``ROTATION_REQUEST_TTL`` only, so an old,
    genuine request (to a key since retired) cannot be replayed."""
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"features-rotation-origin").derive(_kek())
    message = json.dumps(
        [
            "features-rotation-origin/2",
            str(request_id),
            str(client_id),
            str(next_fingerprint),
            created_at.astimezone(UTC).isoformat(),
        ],
        separators=(",", ":"),
    ).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _plan_rotation(req: SigningRequest, client: Client, base: Base) -> Plan:
    """A rotation re-signs exactly the client's current base set with the next key (as a renewal does), and the
    server must trust the active key now: its base was verified with it. Only a request the host command wrote, for
    this ``next`` key, is accepted."""
    active, upcoming = _rotation_keys()
    expected = _rotation_origin(req.pk, req.client_id, upcoming.fingerprint, req.created_at)
    if not req.origin_seal or not hmac.compare_digest(req.origin_seal, expected):
        raise Refusal("rotation_not_from_host", alert=True)
    if timezone.now() - req.created_at > ROTATION_REQUEST_TTL:
        raise Refusal("rotation_request_too_old", alert=True)
    if upcoming.retired_at is not None:
        raise Refusal("next_key_was_retired", alert=True)  # a key once retired never becomes trusted again
    if base.enabled is None:
        raise Refusal("nothing_to_rotate")
    if base.fingerprint not in (active.fingerprint,):
        raise Refusal("server_trusts_another_key", alert=True)
    if base.suspended != (client.status == Client.Status.SUSPENDED):
        raise Refusal("suspended_mode_mismatch", alert=True)
    _product(base.enabled)
    return Plan(list(base.enabled), True, base, [], active.fingerprint, upcoming.fingerprint)


def plan(req: SigningRequest, client: Client) -> Plan:
    if client.status == Client.Status.ARCHIVED:
        raise Refusal("client_archived")
    if req.kind in PERSON_KINDS:
        _check_requester(req)
    # guard: unscoped-ok: whether the client is on hold, under its lock
    if req.kind not in (Kind.SUSPEND, Kind.UNSUSPEND) and FeaturesHold.objects.filter(client=client).exists():
        raise Refusal("client_on_hold")
    if _rotation_under_way(client):
        raise Refusal("rotation_in_progress", alert=True)
    base = base_of(client)
    pending = FeatureFile.State.SIGNED, FeatureFile.State.DELIVERED
    # guard: unscoped-ok: the pending rule, under the client's lock
    waiting = FeatureFile.objects.filter(client=client, state__in=pending)
    if req.kind in (Kind.RENEWAL,):
        waiting = waiting.exclude(request_id__in=_open_pairs(client))  # GAP 7: never holds back the others' renewal
    if req.kind in (Kind.MAC_ROTATION,) and _partly(client):
        # GAP 7: a renewal of the servers on the panel's key (signed during this move's hold) goes to them only;
        # this move goes to the Mac-key servers only, so neither holds the other back
        waiting = waiting.exclude(request__kind=Kind.RENEWAL)
    has_pending = waiting.exists()
    if req.kind in (Kind.SIGN, Kind.RENEWAL, Kind.ROTATION, Kind.MAC_ROTATION) and has_pending:
        raise Refusal("file_pending")
    if req.kind in (Kind.ROTATION,):
        return _with_link(client, _plan_rotation(req, client, base))
    if req.kind in (Kind.MAC_ROTATION,):
        return _with_link(client, _plan_mac_rotation(req, client, base))
    suspended = client.status == Client.Status.SUSPENDED
    if req.kind in (Kind.SIGN,):
        # a suspension goes first: a normal file would change the set it was asked for, recorded and told to the
        # Owners with. And a normal file never carries suspended_mode, with or without a base: only a suspend may cut a
        # client off, with its hold (the status alone stays "suspended" after a suspend is cancelled)
        if _suspension_waits(client):
            raise Refusal("suspension_waiting")
        if suspended:
            raise Refusal("end_suspension_first")
    if req.kind in (Kind.SIGN, Kind.RENEWAL) and base.enabled is not None and base.suspended != suspended:
        raise Refusal("suspended_mode_mismatch", alert=True)  # only a suspend or un-suspend may change it
    left_out: tuple[str, ...] = ()
    if req.kind in (Kind.RENEWAL,):
        if base.enabled is None:
            raise Refusal("nothing_to_renew")
        if removed_by_newer(client, base):
            raise Refusal("newer_file_removed", alert=True)
        _product(base.enabled)
        enabled, compared = list(base.enabled), base.enabled  # a renewal never changes enabled
    else:
        if req.kind in (Kind.SUSPEND,) and not suspended:
            raise Refusal("client_not_suspended")
        if req.kind in (Kind.UNSUSPEND,) and suspended:
            raise Refusal("client_suspended")
        if req.kind in (Kind.SUSPEND, Kind.UNSUSPEND):
            # the latest intent, re-read here under the client's lock (never the request's list), and what the hold
            # notice measures "removes" against: a suspension changes nothing but suspended_mode
            compared = intent_of(client, base)
            # no file yet: the chosen package as the request has it. A feature that needs screens is never turned on
            # here: one that no server may hold and the confirmed file (the base) does not have is left out, and
            # "removes" is not counted for it (no hold for that). What the confirmed file has is re-signed, as by a
            # renewal, even when no server in service holds it now: its server may come back (``models.had_features``).
            # One the request does not name stays out even if a server that holds it came back since: the Owners were
            # told without it (``_start_hold`` keeps the request at what the hold shows), so less is signed, never more
            wanted = tuple(compared if compared is not None else req.features)
            had = {*(base.enabled or ()), *held_by_servers(client)}
            source = screens.without(wanted, had & set(req.features or []))
            if compared is not None:  # with no file, the request alone says the set, and its hold corrects it: no part
                left_out = tuple(key for key in wanted if key not in source)  # of the seal may depend on the difference
                compared = source
        else:
            compared, source = base.enabled, req.features
        enabled = catalog.ordered([*_product(source), *([SUSPENDED_MODE] if suspended else [])])
    removed = [key for key in (compared or ()) if key not in enabled and key != SUSPENDED_MODE]
    changes_suspension = base.enabled is not None and base.suspended != (SUSPENDED_MODE in enabled)
    risky = req.kind in (Kind.SUSPEND, Kind.UNSUSPEND, Kind.ROTATION) or bool(removed) or changes_suspension
    return _with_link(client, Plan(enabled, risky, base, removed, left_out=left_out))


def _suspension_waits(client: Client) -> bool:
    # guard: unscoped-ok: the client's undecided suspend or un-suspend, under its lock
    waiting = SigningRequest.objects.filter(client=client, kind__in=(Kind.SUSPEND, Kind.UNSUSPEND))
    return waiting.filter(state__in=(State.PENDING, State.HELD)).exists()


# --- signing ----------------------------------------------------------------------------------------------------------


def _hold_link_seal(req, link: str | None, started_at: datetime) -> str:
    """A MAC, under its own key derived from SIGN_KEK, of the support link a held file would carry (a sha256 of it, or
    none) at this hold. Compared only to tell the Owners the link changed during the hold (``_check_hold_link``): it
    never restarts the hold. ``web`` cannot compute it for another link, so it cannot hide a change; a blank one (a
    hold started before this seal existed, or one web cleared) counts as "no link"."""
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"features-hold-link-seal").derive(_kek())
    message = json.dumps(
        [
            "features-hold-link-seal/1",
            str(req.pk),
            started_at.astimezone(UTC).isoformat(),
            hashlib.sha256(link.encode()).hexdigest() if link else "",
        ],
        separators=(",", ":"),
    ).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _check_hold_link(req: SigningRequest, client: Client, the_plan: Plan) -> None:
    """A running hold whose file's support link changed since the Owners were last told: every Owner is told again
    ("support link changed", never the link). The hold and its end stay; the file is signed with the link as it is
    then."""
    started = req.hold_started_at
    expected = _hold_link_seal(req, the_plan.support_link, started)
    told = req.hold_link_seal or _hold_link_seal(req, None, started)
    if hmac.compare_digest(told, expected):
        return
    req.hold_link_seal = expected
    req.save(update_fields=["hold_link_seal", "updated_at"])
    text = (
        f"Features file for {client.name} ({client.slug}), held: the support link changed during the hold. The hold "
        f"keeps its end; the file is signed with the link as it is then. Any Owner may cancel it."
    )
    _event(
        "features.hold_link_changed",
        actor="system",
        target_type="client",
        target_ref=client.pk,
        details={"request_id": req.pk, "kind": req.kind},
        owners_subject=f"Support link changed in a held features file for {client.name}"[:200],
        owners_body=text,
    )


def _hold_minutes(req: SigningRequest) -> int:
    return hold_minutes(req.kind)


def _held(req: SigningRequest, the_plan: Plan) -> bool:
    """Whether the signer holds this request before signing it: every risky one but an un-suspend (owner, 17 Dec:
    resume is immediate). An un-suspend that would also remove a module (it never does: its set is the client's latest
    intent, ``intent_of``) keeps the hold of a removal."""
    if req.kind in (Kind.UNSUSPEND,) and not the_plan.removed:
        return False
    return the_plan.risky


def _hold_ended(req: SigningRequest, the_plan: Plan, now: datetime) -> bool | None:
    """None: no valid hold for this exact change (none, one the signer did not seal, or one sealed for other content:
    started again); else whether it has ended."""
    started, seal = req.hold_started_at, req.hold_seal
    if started is None or not seal or not hmac.compare_digest(seal, _hold_seal(req, the_plan, started)):
        return None
    return now >= started + timedelta(minutes=_hold_minutes(req))


def _describe(req: SigningRequest, client: Client, the_plan: Plan) -> str:
    if req.kind in (Kind.ROTATION,):
        change = f"key rotation from {the_plan.old_fingerprint} to {the_plan.new_fingerprint}"
    elif req.kind in (Kind.MAC_ROTATION,):
        change = (
            f"move from the Mac key {the_plan.old_fingerprint} to the panel's key {the_plan.new_fingerprint}, with "
            f"every module ON ({', '.join(the_plan.enabled)})"
        )
    elif req.kind in (Kind.SUSPEND, Kind.UNSUSPEND):
        change = "suspend" if req.kind in (Kind.SUSPEND,) else "un-suspend"
    else:
        change = "remove " + ", ".join(the_plan.removed) if the_plan.removed else "change suspended mode"
    if the_plan.support_link_changed:
        change += "; support link changed"  # that it changed, never the link
    requester = req.requested_by.email if req.requested_by_id else "the system"
    approve = " Another Owner (not the requester) may approve it now." if req.kind in (Kind.SUSPEND,) else ""
    return (
        f"Features file for {client.name} ({client.slug}) held {_hold_minutes(req)} min: {change}. "
        f"Requested by {requester}. Reason: {req.reason or '-'}. Any Owner may cancel it.{approve}"
    )


def _start_hold(req: SigningRequest, client: Client, the_plan: Plan, now: datetime) -> None:
    """A new hold (the first, or one started again because what the Owners were told changed): from the signer's own
    clock, sealed. An approval given for an earlier hold is cleared: it approved other content, so it never carries
    over (``_approver`` also checks the seal it names)."""
    req.hold_started_at, req.hold_seal = now, _hold_seal(req, the_plan, now)
    req.hold_link_seal = _hold_link_seal(req, the_plan.support_link, now)
    req.state, req.risky = State.HELD, True
    _clear_approval(req)
    req.save(update_fields=["hold_started_at", "hold_seal", "hold_link_seal", "state", "risky", *APPROVAL_FIELDS,
                            "updated_at"])  # fmt: skip
    text = f"{_describe(req, client, the_plan)} {_correct_request(req, client, the_plan)}".strip()
    _event(
        "features.hold_started",
        actor="system",
        target_type="client",
        target_ref=client.pk,
        details={
            "request_id": req.pk,
            "kind": req.kind,
            "features": the_plan.enabled,
            "removed": the_plan.removed,
            "hold_minutes": _hold_minutes(req),
        },
        alert_kind=HOLD_ALERT,
        alert_text=text,
        alert_dedupe=hold_dedupe(req.pk),
        owners_subject=f"Features file held for {client.name}"[:200],
        owners_body=text,
    )


def hold_dedupe(request_id) -> str:
    return f"{HOLD_ALERT}:request:{request_id}"


# --- a suspend's early approval by a second Owner (owner, 17 Dec; design/signer.md §5) --------------------------------
#
# ``web`` writes the approval (``features.suspension.approve``): the approver, when, the time of their step-up (purpose
# ``features.suspend_approve``), and a copy of the hold's seal as it was then; it records ``features.suspend_approved``
# in the append-only audit log in the same transaction. None of that is trusted as written. Before a held suspend is
# signed early, the signer re-checks, under the client's and the request's locks (``_approver``):
# - the request is a SUSPEND, in a hold the signer sealed for exactly this content (``_hold_ended`` is not None), and
#   the approval names that very seal (so it cannot move to another request, or to a hold started again);
# - the approver is active, enrolled, an Owner (``rbac.is_owner``) and holds ``clients.suspend`` (the suspend's own
#   permission: an approval co-signs the action), and is not the requester (ids, never emails);
# - the approval was given during this hold, within ``STEP_UP_SECONDS`` of the approver's step-up, and the log holds
#   that step-up (``auth.step_up`` by the approver, for ``features.suspend_approve``, between the two times) and the
#   approval itself (``features.suspend_approved`` by the approver, for this request and this hold's start).
# An approval that fails any check is cleared, recorded (``features.hold_approval_refused``, critical alert) and the
# hold runs on to its end: a bad approval can never shorten a hold, nor refuse or cancel the suspend.

APPROVAL_FIELDS = ("approved_by", "approved_at", "approve_step_up_at", "approved_hold_seal", "approval_reason")


def _clear_approval(req: SigningRequest) -> None:
    req.approved_by, req.approved_at, req.approve_step_up_at = None, None, None
    req.approved_hold_seal, req.approval_reason = "", ""


def _has_approval(req: SigningRequest) -> bool:
    return bool(req.approved_by_id or req.approved_at or req.approve_step_up_at or req.approved_hold_seal)


def _check_approval(req: SigningRequest, now: datetime) -> StaffUser:
    """The approver of this held suspend's approval, every check passed (the comment above), else ``Refusal``."""
    if req.kind not in (Kind.SUSPEND,):
        raise Refusal("approval_not_suspend")
    if not constant_time_equals(req.hold_seal, req.approved_hold_seal):
        raise Refusal("approval_other_hold")
    approver = req.approved_by if req.approved_by_id else None
    if approver is None or not approver.is_active or approver.activated_at is None:
        raise Refusal("approver_inactive")
    if not approver.has_totp:
        raise Refusal("approver_not_enrolled")
    if not rbac.is_owner(approver):
        raise Refusal("approver_not_owner")
    if SUSPEND not in rbac.effective_permissions(approver):
        raise Refusal("approver_lacks_permission")
    if req.requested_by_id is None or approver.pk == req.requested_by_id:
        raise Refusal("approver_is_requester")
    step_up_at, approved_at, started = req.approve_step_up_at, req.approved_at, req.hold_started_at
    window = timedelta(seconds=settings.ACCOUNTS["STEP_UP_SECONDS"])
    if step_up_at is None or approved_at is None or not step_up_at <= approved_at <= step_up_at + window:
        raise Refusal("approval_step_up_not_fresh")
    if not started <= approved_at <= now:
        raise Refusal("approval_outside_hold")
    step_up = {"purpose": APPROVE_PURPOSE}
    if not audit.recorded("auth.step_up", by=approver.pk, between=(step_up_at, approved_at), **step_up):
        raise Refusal("approval_step_up_not_recorded")
    approval = {"request_id": str(req.pk), "approver_id": str(approver.pk), "hold_started_at": started}
    if not audit.recorded("features.suspend_approved", by=approver.pk, between=(started, now), **approval):
        raise Refusal("approval_not_recorded")
    return approver


def _approver(req: SigningRequest, client: Client, now: datetime) -> StaffUser | None:
    """The Owner whose verified approval ends this hold now, or None (no approval, or one that did not verify: it is
    cleared and recorded with a critical alert, and the hold runs on)."""
    if not _has_approval(req):
        return None
    try:
        return _check_approval(req, now)
    except Refusal as refusal:
        _clear_approval(req)
        req.save(update_fields=[*APPROVAL_FIELDS, "updated_at"])
        _event(
            "features.hold_approval_refused",
            actor="system",
            target_type="client",
            target_ref=client.pk,
            outcome=audit.REFUSED,
            details={"request_id": req.pk, "kind": req.kind, "refusal": refusal.code},
            alert_kind=REFUSAL_ALERT,
            alert_text=(
                f"An early approval of the held features file for {client.name} ({client.slug}) did not verify "
                f"({refusal.code}): it was dropped and the hold runs to its end. Check who wrote it."
            ),
            alert_dedupe=f"{REFUSAL_ALERT}:request:{req.pk}:{refusal.code}",
        )
        return None


def _refuse(req: SigningRequest, client: Client, refusal: Refusal, now: datetime) -> None:
    req.state, req.refusal, req.decided_at = State.REFUSED, refusal.code[:40], now
    req.save(update_fields=["state", "refusal", "decided_at", "updated_at"])
    extra = {}
    if refusal.alert:
        extra = {
            "alert_kind": REFUSAL_ALERT,
            "alert_text": f"Features file for {client.name} ({client.slug}) refused: {refusal.code}.",
            "alert_dedupe": f"{REFUSAL_ALERT}:client:{client.pk}:{refusal.code}",
        }
    _event(
        "features.sign_refused",
        actor="system",
        target_type="client",
        target_ref=client.pk,
        outcome=audit.REFUSED,
        details={"request_id": req.pk, "kind": req.kind, "refusal": refusal.code},
        **extra,
    )


def next_version(client: Client, now_s: int) -> int:
    """``max(last + 1, now)`` (§3.5). Called under the client's row lock only, so two signings never share one."""
    # guard: unscoped-ok: the client's highest version, under its lock
    last = FeatureFile.objects.filter(client=client).aggregate(top=Max("version"))["top"] or 0
    return max(last + 1, now_s)


# --- the one door to a private key ------------------------------------------------------------------------------------

FEATURES, ROTATION, PAIRED = "features", "rotation", "paired"  # what a key is unlocked to sign


def _key_for(purpose: str, req: SigningRequest) -> SigningKey:
    """The key row for ``purpose``, locked (``finish_rotation`` takes the same rows): the ``next`` key for the paired
    file of a rotation request, the one ``active`` key for anything else. Never a retired, revoked or external key."""
    if purpose in (PAIRED,) and req.kind not in (Kind.ROTATION,):
        raise Refusal("next_key_outside_rotation", alert=True)
    state = SigningKey.State.NEXT if purpose in (PAIRED,) else SigningKey.State.ACTIVE
    # guard: unscoped-ok: the one key of this state, locked
    key = SigningKey.objects.select_for_update().filter(state=state).first()
    if key is None:
        raise Refusal(f"no_{state.value}_key", alert=True)
    return key


def _unlock(key: SigningKey, *, purpose: str, req: SigningRequest) -> Ed25519PrivateKey:
    """The only way the signer decrypts a key to sign. ``FEATURES`` (any features file) and ``ROTATION`` (a rotation
    file) open the ``active`` key only; ``PAIRED`` opens the ``next`` key only, and only for the features file paired
    with a rotation file in a ``rotation`` request. A rotation file signed with ``next``, a features file signed with
    ``next`` outside a rotation, and any ``retired``, ``revoked`` or ``external`` key are refused before decryption."""
    if purpose not in (FEATURES, ROTATION, PAIRED):
        raise Refusal("unknown_purpose", alert=True)
    if purpose in (PAIRED,) and req.kind not in (Kind.ROTATION,):
        raise Refusal("next_key_outside_rotation", alert=True)
    wanted = SigningKey.State.NEXT if purpose in (PAIRED,) else SigningKey.State.ACTIVE
    if key.state not in (wanted,):
        raise Refusal(f"key_not_{wanted.value}", alert=True)
    return _private_key(key)


def _sign(req: SigningRequest, client: Client, the_plan: Plan, now: datetime, *, approver=None) -> FeatureFile:
    key = _key_for(FEATURES, req)
    if req.kind in (Kind.MAC_ROTATION,) and key.fingerprint != the_plan.new_fingerprint:
        # GAP 7: the active key (locked since the plan) must still be the one the rotation moves to
        raise Refusal("not_panel_key", alert=True)
    private = _unlock(key, purpose=FEATURES, req=req)
    return _write_file(req, client, the_plan, now, key, private, approver=approver)


def _correct_request(req: SigningRequest, client: Client, the_plan: Plan) -> str:
    """A suspend or un-suspend signs the set the signer reads now (``plan``), which may differ from the one it was
    asked with (a file failed or arrived since). The request then takes that set and names no package, when its hold
    starts and again when it is signed, so the record, the hold and the file say the same; returns what the Owners are
    told, empty when nothing differs."""
    if req.kind not in (Kind.SUSPEND, Kind.UNSUSPEND):
        return ""
    signed = [key for key in the_plan.enabled if key != SUSPENDED_MODE]
    asked = list(req.features or [])
    if set(signed) == set(asked):
        return ""
    req.features, req.package_id, req.package_version = signed, None, None
    req.save(update_fields=["features", "package", "package_version", "updated_at"])
    known = catalog.by_key()
    changes = [
        ("Added", [key for key in signed if key not in asked]),
        ("Left out", [k for k in asked if k not in signed]),
    ]
    said = " ".join(
        f"{word}: {', '.join(known[key].label if key in known else str(key) for key in keys)}."
        for word, keys in changes
        if keys
    )
    what = "suspension" if req.kind in (Kind.SUSPEND,) else "un-suspension"
    return (
        f"The {what} of {client.name} ({client.slug}) has other features than it was asked with, because the client's "
        f"files changed since. {said}"
    )


def _write_file(
    req: SigningRequest,
    client: Client,
    the_plan: Plan,
    now: datetime,
    key: SigningKey,
    private: Ed25519PrivateKey,
    *,
    approver: StaffUser | None = None,
) -> FeatureFile:
    now_s = int(now.timestamp())
    version = next_version(client, now_s)
    expires_s = now_s + int(LIFETIME.total_seconds())
    corrected = _correct_request(req, client, the_plan)
    link, link_outcome = the_plan.support_link, the_plan.support_link_outcome
    if link_outcome in (LINK_OMITTED_INVALID,):
        logger.warning("client %s: its stored support link is not a valid invite link; left out of the file", client.pk)
    content = build_file(
        private,
        client=client.slug,
        version=version,
        issued_at=now_s,
        expires_at=expires_s,
        enabled=the_plan.enabled,
        support_whatsapp_url=link,
        powered_by_khatwa=client.powered_by_khatwa,
    )
    del private, link
    if len(content) > MAX_FILE_BYTES:
        raise Refusal("too_large")
    if read_signed_payload(content, b64url_decode(key.public_key)) is None:
        raise Refusal("file_does_not_verify", alert=True)  # its own output, checked before it is kept
    row = FeatureFile.objects.create(  # guard: unscoped-ok: the signer's write, under the client's lock
        client=client,
        version=version,
        issued_at=datetime.fromtimestamp(now_s, tz=UTC),
        expires_at=datetime.fromtimestamp(expires_s, tz=UTC),
        enabled=the_plan.enabled,
        package_id=req.package_id,
        package_version=req.package_version,
        reason=req.reason,
        requested_by_id=req.requested_by_id,
        request=req,
        content=content,
        sha256=hashlib.sha256(content).hexdigest(),
        signer_fingerprint=key.fingerprint,
    )
    req.state, req.decided_at, req.risky = State.SIGNED, now, the_plan.risky
    req.save(update_fields=["state", "decided_at", "risky", "updated_at"])
    early = (
        {"owners_subject": f"Features changed for {client.name}"[:200], "owners_body": corrected} if corrected else {}
    )
    if approver is not None:
        # signed before the hold's end on a second Owner's approval: every Owner is told by the worker, from the
        # signer's own outbox (web cannot hold this notice back)
        text = (
            f"The suspension of {client.name} ({client.slug}) was signed before its hold ended: approved by "
            f"{approver.email}, asked by {req.requested_by.email}. The file is now delivered to its servers."
        )
        early = {
            "owners_subject": f"Suspension of {client.name} approved and signed"[:200],
            "owners_body": f"{text} {corrected}".strip(),
        }
    _event(
        "features.file_signed",
        actor="system",
        target_type="client",
        target_ref=client.pk,
        details={
            "request_id": req.pk,
            "kind": req.kind,
            "file_id": row.pk,
            "version": version,
            "features": the_plan.enabled,
            "expires_at": row.expires_at,
            "package_id": req.package_id,
            "package_version": req.package_version,
            "fingerprint": key.fingerprint,
            "sha256": row.sha256,
            "risky": the_plan.risky,
            "support_whatsapp": link_outcome,  # included, not_set or omitted_invalid: never the link
            "support_whatsapp_changed": the_plan.support_link_changed,  # against the previous file: never the link
            # only when the file hides "Powered by Khatwa"
            **({} if client.powered_by_khatwa else {"powered_by_khatwa": False}),
            # a suspend signed before its hold's end, on a second Owner's verified approval: who approved
            **({"approver_id": approver.pk} if approver is not None else {}),
        },
        **early,
    )
    return row


def _sign_rotation(req: SigningRequest, client: Client, the_plan: Plan, now: datetime) -> RotationFile:
    """The two artifacts of a rotation request, after its one hold, in the caller's transaction (Q7): the rotation
    file signed by the ``active`` key, and the paired features file (the base set; only version, issued_at and
    expires_at change) signed by the ``next`` key. Both are checked against their keys before they are kept."""
    active, upcoming = _key_for(ROTATION, req), _key_for(PAIRED, req)
    if (active.fingerprint, upcoming.fingerprint) != (the_plan.old_fingerprint, the_plan.new_fingerprint):
        raise Refusal("rotation_keys_changed", alert=True)  # the seal covers them, so this is belt and braces
    now_s = int(now.timestamp())
    expires_s = now_s + int(ROTATION_LIFETIME.total_seconds())
    private = _unlock(active, purpose=ROTATION, req=req)
    new_public_raw = b64url_decode(upcoming.public_key)
    content = build_rotation_file(
        private, client=client.slug, new_public_raw=new_public_raw, issued_at=now_s, expires_at=expires_s
    )
    del private
    if len(content) > MAX_FILE_BYTES:
        raise Refusal("too_large")
    checked = read_signed_payload(
        content, b64url_decode(active.public_key), fmt=ROTATION_FORMAT, prefix=ROTATION_PREFIX
    )
    if checked is None or [checked.get("old_fingerprint"), checked.get("new_fingerprint")] != [
        active.fingerprint,
        upcoming.fingerprint,
    ]:
        raise Refusal("rotation_does_not_verify", alert=True)
    paired = _write_file(req, client, the_plan, now, upcoming, _unlock(upcoming, purpose=PAIRED, req=req))
    row = RotationFile.objects.create(  # guard: unscoped-ok: the signer's write, under the client's lock
        client=client,
        request=req,
        paired_file=paired,
        old_fingerprint=active.fingerprint,
        new_fingerprint=upcoming.fingerprint,
        issued_at=datetime.fromtimestamp(now_s, tz=UTC),
        not_before=datetime.fromtimestamp(now_s, tz=UTC),
        expires_at=datetime.fromtimestamp(expires_s, tz=UTC),
        content=content,
        sha256=hashlib.sha256(content).hexdigest(),
    )
    _event(
        "features.rotation_signed",
        actor="system",
        target_type="client",
        target_ref=client.pk,
        details={
            "request_id": req.pk,
            "rotation_id": row.pk,
            "file_id": paired.pk,
            "old_fingerprint": row.old_fingerprint,
            "new_fingerprint": row.new_fingerprint,
            "expires_at": row.expires_at,
            "sha256": row.sha256,
        },
    )
    return row


def sign(request_id) -> str:
    """The task ``features.sign(request_id)``: decides one request. Returns the request's state (never a file or a
    key). Safe to call again: a decided request is left alone, a held one is signed only once its hold has ended."""
    # guard: unscoped-ok: the request named by the task's id argument
    client_id = SigningRequest.objects.filter(pk=request_id).values_list("client_id", flat=True).first()
    if client_id is None:
        return "unknown"
    with transaction.atomic():
        # lock order: the client row, then the request (web's cancel takes the same order)
        # guard: unscoped-ok: the client's row lock (the signer's lock order)
        client = Client.objects.select_for_update(no_key=True).get(pk=client_id)
        # guard: unscoped-ok: the request, locked
        req = SigningRequest.objects.select_for_update(no_key=True).get(pk=request_id)
        if req.state not in (State.PENDING, State.HELD):
            return req.state
        now = timezone.now()
        decided = recorded_decision(req)
        if decided is not None:
            _refuse_revived(req, client, decided)
            return decided
        try:
            if not sign_kek_configured():
                raise Refusal("sign_kek_missing", alert=True)
            the_plan = plan(req, client)
            approver = None
            if _held(req, the_plan):
                ended = _hold_ended(req, the_plan, now)
                if ended is None:
                    _start_hold(req, client, the_plan, now)
                    return State.HELD
                _check_hold_link(req, client, the_plan)  # a link-only change: a notice, never a restart
                if not ended:
                    approver = _approver(req, client, now)  # a suspend's second Owner, verified again here
                    if approver is None:
                        return State.HELD
            _check_screens(req, client, the_plan)
            with transaction.atomic():  # a savepoint: a refusal while signing leaves no half-written pair
                if req.kind in (Kind.ROTATION,):
                    _sign_rotation(req, client, the_plan, now)
                else:
                    _sign(req, client, the_plan, now, approver=approver)
                    _mac_rotation_decided(req, MacRotation.State.SIGNED)
        except Refusal as refusal:
            _refuse(req, client, refusal, now)
            _mac_rotation_decided(req, MacRotation.State.REFUSED)
            return State.REFUSED
    return State.SIGNED


# --- a decided request stays decided (PR #55 re-verify, PR #59 review note) ------------------------------------------
#
# ``web`` can write the request row (T5): it could set a cancelled request back to ``held`` with its old seal and
# content unchanged, and the seal would still be valid, undoing an Owner's cancel. The row's state is therefore not
# what says a request is decided. Before it acts, the signer looks for a record of a decision that ``web`` cannot take
# back: the audit log, which is append-only for every database client of the application (audit migration 0002).
# - A cancel is recorded there by ``web`` in the cancel's own transaction (``features.sign_cancelled``, success): an
#   Owner's cancel that committed has its event, whatever happens to the row afterwards, and the signer need not have
#   seen the request cancelled.
# - The signer's own decisions (signed, refused) are in its outbox (``SignEvent``) until the worker chains them into
#   the log, and a signed request also has its file.
# A record can only make the signer refuse, never sign, so a forged one is at worst a refusal. A request found decided
# is set back to its recorded state, refused with a critical alert (something rewrote the row), and never signed.

_DECISIONS = (
    ("features.sign_cancelled", audit.SUCCESS, State.CANCELLED),
    ("features.file_signed", audit.SUCCESS, State.SIGNED),
    ("features.rotation_signed", audit.SUCCESS, State.SIGNED),
    ("features.sign_refused", audit.REFUSED, State.REFUSED),
)
_OWN_DECISIONS = {
    SignEvent.Action.FILE_SIGNED: State.SIGNED,
    SignEvent.Action.ROTATION_SIGNED: State.SIGNED,
    SignEvent.Action.SIGN_REFUSED: State.REFUSED,
}
REVIVED = "already_decided"


def recorded_decision(req: SigningRequest) -> str | None:
    """The state a decision recorded for this request gave it (cancelled, signed or refused), or None when none is
    recorded: what the signer trusts instead of the row's own state."""
    request_id = str(req.pk)
    for action, outcome, state in _DECISIONS:
        if audit.recorded(action, outcome=outcome, request_id=request_id):
            return state
    # guard: unscoped-ok: the files signed for this request
    if FeatureFile.objects.filter(request_id=req.pk).exists():
        return State.SIGNED
    # guard: unscoped-ok: the rotation file signed for this request
    if RotationFile.objects.filter(request_id=req.pk).exists():
        return State.SIGNED
    # guard: unscoped-ok: the signer's own outbox rows about this request, not chained yet
    rows = SignEvent.objects.filter(action__in=list(_OWN_DECISIONS), details__request_id=request_id)
    own = set(rows.values_list("action", flat=True))
    for action, state in _OWN_DECISIONS.items():
        if action in own:
            return state
    return None


def _refuse_revived(req: SigningRequest, client: Client, decided: str) -> None:
    req.state = decided
    req.save(update_fields=["state", "updated_at"])
    _mac_rotation_decided(req, MacRotation.State.REFUSED)  # GAP 7: an uploaded rotation never stays held
    _event(
        "features.sign_refused",
        actor="system",
        target_type="client",
        target_ref=client.pk,
        outcome=audit.REFUSED,
        details={"request_id": req.pk, "kind": req.kind, "refusal": REVIVED},
        alert_kind=REFUSAL_ALERT,
        alert_text=(
            f"A features signing request for {client.name} ({client.slug}) that was already {decided} was set back "
            "to waiting: refused, never signed. Only the panel's database can do that; check who wrote it."
        ),
        alert_dedupe=f"{REFUSAL_ALERT}:request:{req.pk}:{REVIVED}",
    )


def sign_due(limit: int = 200) -> int:
    """Beat, every minute, on the signer's queue: held requests (signed once their hold ends) and pending ones whose
    task was lost (older than two minutes)."""
    lost = timezone.now() - timedelta(minutes=2)
    # guard: unscoped-ok: system sweep over undecided requests
    rows = SigningRequest.objects.filter(state=State.HELD) | SigningRequest.objects.filter(
        state=State.PENDING, created_at__lt=lost
    )
    done = 0
    for pk in rows.order_by("created_at").values_list("pk", flat=True)[:limit]:
        try:
            sign(pk)
            done += 1
        except Exception:
            logger.exception("could not decide signing request %s; it stays for the next run", pk)
    return done


def renew_due(now: datetime | None = None) -> int:
    """Beat, hourly, on the signer's queue: a client whose base file has 10 days or fewer left gets a renewal (§3.6),
    re-signed from the verified payload of that file with only version, issued_at and expires_at changed, and the
    client's support link as it is now (``support_link_of``: a link edited since the base rides along, recorded as
    ``support_whatsapp_changed``). Retried every hour until it is confirmed (3h); a refusal (suspended mode disagreeing
    with the client's status) alerts."""
    now = now or timezone.now()
    due = 0
    # guard: unscoped-ok: system sweep over the clients that may have a file
    for client_id in Client.objects.exclude(status=Client.Status.ARCHIVED).values_list("pk", flat=True):
        with transaction.atomic():
            # guard: unscoped-ok: the client's row lock (the signer's lock order)
            client = Client.objects.select_for_update(no_key=True).get(pk=client_id)
            try:
                base = base_of(client)
            except Refusal:
                continue  # the next signing for this client is refused with the alert
            if base.enabled is None or running_expiry(client, base) - int(now.timestamp()) > RENEW_AT.total_seconds():
                continue
            if removed_by_newer(client, base):
                continue  # never re-adds what a newer file removed; the renewal alerts of 3h stay open
            # guard: unscoped-ok: an undecided renewal of this client already waits
            if SigningRequest.objects.filter(client=client, kind=Kind.RENEWAL, state__in=("pending", "held")).exists():
                continue
            # a newer file waits for its confirmation (3h): renewing now would be refused. A Mac rotation's paired file
            # waits for the servers on the Mac key only: it never holds back the others' renewal
            # guard: unscoped-ok: the client's files waiting for confirmation, under its lock
            waiting = FeatureFile.objects.filter(client=client, state__in=("signed", "delivered"))
            if waiting.exclude(request_id__in=_open_pairs(client)).exists():
                continue
            # guard: unscoped-ok: the system's renewal request (no person: design/phase-3.md §3.5)
            req = SigningRequest.objects.create(client=client, kind=Kind.RENEWAL, features=list(base.enabled))
        sign(req.pk)
        due += 1
    return due


def renew_client(slug: str) -> SigningRequest:
    """The host command ``features_renew <slug>`` (PR 3h): one renewal for one client now, whatever its days left: the
    same re-checks and the same re-signing as ``renew_due`` (the verified base's set; only version, issued_at,
    expires_at and the client's current support link change). Recorded as ``features.renewal_requested`` (actor
    ``system``). The default worker delivers the signed file like any renewal. Refused (``Refusal``) for an unknown or
    archived client, a client with nothing to renew, a renewal already waiting, or a newer file waiting for its
    confirmation."""
    with transaction.atomic():
        # guard: unscoped-ok: the client the Owner named on the host
        client_id = Client.objects.filter(slug=slug).values_list("pk", flat=True).first()
        if client_id is None:
            raise Refusal("unknown_client")
        # guard: unscoped-ok: the client's row lock (the signer's lock order)
        client = Client.objects.select_for_update(no_key=True).get(pk=client_id)
        if client.status == Client.Status.ARCHIVED:
            raise Refusal("client_archived")
        base = base_of(client)
        if base.enabled is None:
            raise Refusal("nothing_to_renew")
        # guard: unscoped-ok: an undecided renewal of this client already waits
        if SigningRequest.objects.filter(client=client, kind=Kind.RENEWAL, state__in=UNDECIDED).exists():
            raise Refusal("request_pending")
        # guard: unscoped-ok: a newer file waits for its confirmation: its delivery is retried, not re-signed
        if FeatureFile.objects.filter(client=client, state__in=("signed", "delivered")).exists():
            raise Refusal("file_pending")
        if removed_by_newer(client, base):
            raise Refusal("newer_file_removed")
        # guard: unscoped-ok: the host's renewal request (no person: design/phase-3.md §3.5)
        req = SigningRequest.objects.create(client=client, kind=Kind.RENEWAL, features=list(base.enabled))
        _event(
            "features.renewal_requested",
            actor="system",
            target_type="client",
            target_ref=client.pk,
            details={"request_id": req.pk, "via": "host"},
        )
    sign(req.pk)
    req.refresh_from_db()
    return req


FINGERPRINT = re.compile(r"sha256:[0-9a-f]{64}")


def clients_on_mac_key() -> list[str]:
    """GAP 7, owner answer Q4: the slugs of the clients that may still trust only the Mac key, so ``mac-retired`` is
    refused while any is left. Fail closed: a client that is not archived counts unless **every** server of it that is
    not archived or decommissioned (in service or not yet) has confirmed a panel-signed file (an installer verified it
    with a panel key, so that server trusts a panel key), and a client with a Mac rotation still under way (held,
    signed or delivered) always counts."""
    from deployments.models import FeatureDelivery  # here: deployments imports this app's models

    # every server of a client that is not archived or decommissioned, in service or not yet (planned, provisioned):
    # a server not yet in service may still have been installed with a Mac-signed file
    # guard: unscoped-ok: the host command's system read of every client's servers
    servers = Server.objects.filter(client__isnull=False, archived_at__isnull=True).exclude(status="decommissioned")
    servers = servers.exclude(client__status=Client.Status.ARCHIVED)
    # guard: unscoped-ok: the same system read: the servers that confirmed a panel-signed file
    confirmed = FeatureDelivery.objects.filter(state=FeatureDelivery.State.CONFIRMED).values("server_id")
    left = set(servers.exclude(pk__in=confirmed).values_list("client__slug", flat=True))
    # guard: unscoped-ok: the same system read: the Mac rotations still under way
    left |= set(MacRotation.objects.filter(state__in=MacRotation.OPEN).values_list("client__slug", flat=True))
    return sorted(left)


class MacRetiredRefused(Refusal):
    """``mac-retired`` refused while clients may still trust only the Mac key (``slugs``)."""

    def __init__(self, slugs: list[str]):
        super().__init__("clients_on_mac_key")
        self.slugs = slugs


def record_mac_retired(fingerprint: str) -> None:
    """``features_key mac-retired <fingerprint>`` (design/signer.md §6.4 step 4): records in the audit trail that the
    owner destroyed his old (Mac) key. A fingerprint that is one of the panel's own keys (active, next, retired or
    revoked) is refused: only a verify-only ``external`` key, or one the panel never stored, can be the Mac key.

    GAP 7 (owner answer Q4, the LAST step of deploy day): refused (``clients_on_mac_key``) while any client may still
    trust only the Mac key (``clients_on_mac_key``). When it passes, the stored ``external`` key with that fingerprint
    gets ``retired_at``: from then on the panel verifies nothing with it (``_verifying_keys``) and accepts no Mac
    rotation signed by it. The panel never held that key, so there is nothing else to destroy here."""
    value = (fingerprint or "").strip()
    if not FINGERPRINT.fullmatch(value):
        raise Refusal("bad_fingerprint")
    with transaction.atomic():
        # guard: unscoped-ok: whether the fingerprint is one of the panel's own keys (host command), locked
        row = SigningKey.objects.select_for_update().filter(fingerprint=value).first()
        if row is not None and row.state not in (SigningKey.State.EXTERNAL,):
            raise Refusal("panel_key")
        left = clients_on_mac_key()
        if left:
            raise MacRetiredRefused(left)
        if row is not None and row.retired_at is None:
            row.retired_at = timezone.now()
            row.save(update_fields=["retired_at", "updated_at"])
        _event(
            "features.mac_key_retired",
            actor="host",
            target_type="signing_key",
            target_ref=row.pk if row is not None else uuid.uuid5(uuid.NAMESPACE_URL, f"features-mac-key:{value}"),
            details={"fingerprint": value},
        )


# --- GAP 7: a rotation the owner signed on his Mac, delivered by the panel (design/signer.md §6.4, §6.6) -------------
#
# The checks follow the platform's ``core.feature_file.verify_rotation`` (its order and reason codes; the panel's port
# is tests/features/platform_verifier.py), against the stored ``external`` (Mac) key instead of the key a server trusts,
# then the panel's own: the new key is the panel's ACTIVE key, and the bytes keep the installer's framing
# (FEATURES_INSTALL.md "The framing contract": the rotation's last line is its first line that is exactly ``}``).

MAX_CLOCK_SKEW = 300  # the platform's: an issued_at at most 5 minutes in the future
_KEY_TEXT = re.compile(r"[A-Za-z0-9_-]{43}")
MAC_ROTATION_REFUSALS = (
    "too_large",
    "bad_json",
    "bad_format",
    "unsigned",
    "bad_encoding",
    "no_envelope_end",
    "no_mac_key",
    "mac_key_retired",
    "bad_signature",
    "bad_payload",
    "wrong_client",
    "stale_rotation",
    "bad_new_key",
    "same_key",
    "not_yet_valid",
    "expired",
    "lifetime_too_long",
    "no_active_key",
    "not_panel_key",
)


@dataclass(frozen=True)
class MacRotationCheck:
    """What a verified Mac rotation says (fingerprints and times; never a key)."""

    old_fingerprint: str
    new_fingerprint: str
    issued_at: int
    not_before: int
    expires_at: int
    sha256: str
    key_id: object = None  # the ``external`` key row whose signature verified


def _no_duplicate_keys(pairs):
    obj = {}
    for name, value in pairs:
        if name in obj:
            raise ValueError("duplicate key")  # the platform's rule: two parsers never read different values
        obj[name] = value
    return obj


def _strict_json(raw: bytes):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)


def rotation_framing_ok(raw: bytes) -> bool:
    """The installer's framing (FEATURES_INSTALL.md "Delivery: the pair on one stdin"): it splits stdin after the
    FIRST line that is exactly ``}``. So the rotation file must end with ``}`` and its newline, and no earlier line may
    be exactly ``}``: then the split gives back these bytes, and the paired file after them, byte for byte."""
    if not isinstance(raw, bytes) or not raw.endswith(b"\n"):
        return False
    lines = raw[:-1].split(b"\n")
    return lines.index(b"}") == len(lines) - 1 if b"}" in lines else False


def verify_mac_rotation(raw: bytes, client_slug: str, *, now: datetime) -> MacRotationCheck:
    """A Mac-signed rotation for ``client_slug``, verified, or ``Refusal(code)`` (``MAC_ROTATION_REFUSALS``). Read-only:
    public keys only, no ``SIGN_KEK``; ``web`` calls it before it stores an upload, and the signer again before it signs
    the paired file. Expiry is checked against ``now``; anti-replay is the caller's (the stored rows)."""
    if not isinstance(raw, bytes) or len(raw) > MAX_FILE_BYTES:
        raise Refusal("too_large")
    try:
        envelope = _strict_json(raw)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Refusal("bad_json") from None
    if not isinstance(envelope, dict) or envelope.get("format") != ROTATION_FORMAT:
        raise Refusal("bad_format")
    if "payload" not in envelope or "signature" not in envelope:
        raise Refusal("unsigned")
    try:
        payload_bytes = b64url_decode(envelope["payload"])
        signature = b64url_decode(envelope["signature"])
    except (ValueError, binascii.Error):
        raise Refusal("bad_encoding") from None
    if not rotation_framing_ok(raw):
        raise Refusal("no_envelope_end")
    # guard: unscoped-ok: the signer's verify-only (Mac) key rows, public parts
    externals = list(SigningKey.objects.filter(state=SigningKey.State.EXTERNAL).order_by("created_at"))
    if not externals:
        raise Refusal("no_mac_key")
    signed_by = None
    for key in externals:
        try:
            Ed25519PublicKey.from_public_bytes(b64url_decode(key.public_key)).verify(
                signature, ROTATION_PREFIX + payload_bytes
            )
        except (InvalidSignature, ValueError):
            continue
        signed_by = key
        break
    if signed_by is None:
        raise Refusal("bad_signature")
    if signed_by.retired_at is not None:
        raise Refusal("mac_key_retired")
    try:
        data = _strict_json(payload_bytes)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Refusal("bad_payload") from None
    if not isinstance(data, dict):
        raise Refusal("bad_payload")
    texts = [data.get(name) for name in ("client", "old_fingerprint", "new_public_key", "new_fingerprint")]
    times = [data.get(name) for name in ("issued_at", "not_before", "expires_at")]
    if not all(isinstance(text, str) and text for text in texts):
        raise Refusal("bad_payload")
    if any(type(value) is not int or not 0 <= value <= MAX_INT for value in times):
        raise Refusal("bad_payload")
    client, old_fingerprint, new_key_text, new_fingerprint = texts
    issued_at, not_before, expires_at = times
    if client != client_slug:
        raise Refusal("wrong_client")
    if old_fingerprint != signed_by.fingerprint:
        raise Refusal("stale_rotation")
    if not _KEY_TEXT.fullmatch(new_key_text):
        raise Refusal("bad_new_key")
    try:
        new_raw = load_public_key(new_key_text)
    except ValueError:
        raise Refusal("bad_new_key") from None
    if fingerprint_of(new_raw) != new_fingerprint:
        raise Refusal("bad_new_key")
    if new_fingerprint == signed_by.fingerprint or old_fingerprint == new_fingerprint:
        raise Refusal("same_key")
    if not issued_at <= not_before < expires_at:
        raise Refusal("bad_payload")
    now_s = now.timestamp()
    if issued_at > now_s + MAX_CLOCK_SKEW or now_s < not_before - MAX_CLOCK_SKEW:
        raise Refusal("not_yet_valid")
    if now_s >= expires_at:
        raise Refusal("expired")
    if expires_at - issued_at > MAX_ROTATION_LIFETIME.total_seconds():
        raise Refusal("lifetime_too_long")
    # guard: unscoped-ok: the panel's active key (public part), compared by fingerprint computed from the key
    active = SigningKey.objects.filter(state=SigningKey.State.ACTIVE).first()
    if active is None:
        raise Refusal("no_active_key")
    if fingerprint_of(b64url_decode(active.public_key)) != new_fingerprint or active.fingerprint != new_fingerprint:
        raise Refusal("not_panel_key")
    return MacRotationCheck(
        old_fingerprint,
        new_fingerprint,
        issued_at,
        not_before,
        expires_at,
        hashlib.sha256(raw).hexdigest(),
        signed_by.pk,
    )


def every_module() -> list[str]:
    """The paired file's set (owner answer Q3): every released module of the catalog, with its requirements, in
    catalog order. Never ``suspended_mode`` (a control switch), and never a feature that needs the platform's new
    screens (AI speaking): moving a client's key does not turn on what it did not ask for; that is a normal request."""
    return screens.without(_product([feature.key for feature in catalog.choosable()]))


def servers_on_mac_key(client: Client) -> bool:
    """GAP 7: whether a server of the client in service still trusts only the Mac key after a partly confirmed move
    (a Mac rotation ``partial``): one with no confirmed delivery of any file. Such a client takes a new Mac rotation
    (sent only to those servers, ``deployments.delivery.targets``)."""
    from deployments.models import FeatureDelivery  # here: deployments imports this app's models

    # guard: unscoped-ok: whether the client has a partly confirmed move, under its lock
    if not MacRotation.objects.filter(client=client, state=MacRotation.State.PARTIAL).exists():
        return False
    # guard: unscoped-ok: the servers of the client that confirmed a file (they trust a panel key)
    trusted = FeatureDelivery.objects.filter(client=client, state=FeatureDelivery.State.CONFIRMED).values("server_id")
    # guard: unscoped-ok: the client's servers in service (the delivery's own set: ``deployments.delivery.on_mac_key``)
    servers = Server.objects.filter(client=client, archived_at__isnull=True, status__in=DELIVERY_STATUSES)
    return servers.exclude(pk__in=trusted).exists()


def rotation_modules(client: Client) -> list[str]:
    """GAP 7: the set a Mac rotation's paired file carries: every released module for a client's first move (owner
    answer Q3); for a client partly moved already (``servers_on_mac_key``), the set its other servers run (the newest
    confirmed file's), so every server of the client runs one set again: the panel-key servers' modules do not change,
    the Mac-key servers move to that set (shown to the Owner before confirming)."""
    if servers_on_mac_key(client):
        base = base_of(client)
        if base.enabled is not None:
            return [key for key in base.enabled if key != SUSPENDED_MODE]
    return every_module()


def _partly(client: Client) -> bool:
    # guard: unscoped-ok: whether the client has a partly confirmed move, under its lock
    return MacRotation.objects.filter(client=client, state=MacRotation.State.PARTIAL).exists()


def _open_pairs(client: Client):
    """For a client partly moved already (a ``partial`` Mac rotation): the paired files of its Mac rotations still
    under way. They wait for the servers on the Mac key only, so they never hold back the renewal of the servers on
    the panel's key. Nothing for any other client (during a first move every server is on the Mac key)."""
    # guard: unscoped-ok: the client's Mac rotations, under its lock
    rotations = MacRotation.objects.filter(client=client)
    if not rotations.filter(state=MacRotation.State.PARTIAL).exists():
        return rotations.none().values("request_id")
    return rotations.filter(state__in=MacRotation.OPEN).values("request_id")


def running_expiry(client: Client, base: Base) -> int:
    """GAP 7: when the earliest file a server of the client actually runs expires (seconds), for the renewal's timing:
    the base's, or earlier when a server confirmed an older file only (servers may run different files while a client
    is partly moved). Earliest wins, so no server goes past its file's expiry."""
    from deployments.models import FeatureDelivery  # here: deployments imports this app's models

    earliest = base.expires_at
    # guard: unscoped-ok: the confirmed deliveries of the client's servers in service, under its lock
    rows = FeatureDelivery.objects.filter(
        client=client, state=FeatureDelivery.State.CONFIRMED, server__status__in=DELIVERY_STATUSES,
        server__archived_at__isnull=True,
    ).values_list("server_id", "file__version", "file__expires_at")  # fmt: skip
    newest: dict = {}
    for server_id, version, expires_at in rows:
        if server_id not in newest or version > newest[server_id][0]:
            newest[server_id] = (version, expires_at)
    for _version, expires_at in newest.values():
        earliest = min(earliest, int(expires_at.timestamp())) if earliest else int(expires_at.timestamp())
    return earliest


def trusts_panel_key(client: Client) -> bool:
    """Whether the client's servers already installed a panel-signed file (one was confirmed, or a Mac rotation of
    it was): a Mac rotation would then be refused there, so none is accepted."""
    # guard: unscoped-ok: the client's confirmed panel files, under its lock
    files = FeatureFile.objects.filter(client=client, state__in=(FeatureFile.State.CONFIRMED, "superseded"))
    # guard: unscoped-ok: the client's confirmed Mac rotation
    moved = MacRotation.objects.filter(client=client, state=MacRotation.State.CONFIRMED)
    return files.exists() or moved.exists()


def _plan_mac_rotation(req: SigningRequest, client: Client, base: Base) -> Plan:
    """GAP 7: the paired file of an uploaded Mac rotation. The rotation's bytes are verified again here (``web`` may
    write any row, but cannot forge the Mac's signature), and the set is ``rotation_modules`` (every released module,
    owner answer Q3; for a partly moved client the set its other servers run), always held (§5, owner answer Q2)."""
    # guard: unscoped-ok: the uploaded rotation of this request, under the client's lock
    row = MacRotation.objects.select_for_update(no_key=True).filter(request=req).first()
    if row is None or row.client_id != client.pk:
        raise Refusal("rotation_missing", alert=True)
    # the active key, locked from here to the signature (``_sign`` takes the same row and checks it is still this one)
    # guard: unscoped-ok: the one active key, locked
    SigningKey.objects.select_for_update().filter(state=SigningKey.State.ACTIVE).first()
    if row.state not in (MacRotation.State.HELD,):
        raise Refusal("rotation_not_held", alert=True)
    checked = verify_mac_rotation(bytes(row.content), client.slug, now=timezone.now())
    stored = (row.sha256, row.old_fingerprint, row.new_fingerprint)
    if stored != (checked.sha256, checked.old_fingerprint, checked.new_fingerprint):
        raise Refusal("rotation_changed", alert=True)
    if (base.enabled is not None or trusts_panel_key(client)) and not servers_on_mac_key(client):
        raise Refusal("already_on_panel_key")
    if client.status == Client.Status.SUSPENDED:
        raise Refusal("client_suspended")
    if list(req.features or []) != rotation_modules(client):
        # the set the Owner saw and confirmed is pinned on the request; the catalog changed since: ask again
        raise Refusal("modules_changed")
    return Plan(
        list(req.features),
        True,
        base,
        [],
        checked.old_fingerprint,
        checked.new_fingerprint,
        rotation_sha256=checked.sha256,
    )


def _mac_rotation_decided(req: SigningRequest, state: str) -> None:
    """The uploaded rotation follows its request: ``signed`` with the paired file, ``refused`` with the request."""
    if req.kind not in (Kind.MAC_ROTATION,):
        return
    # guard: unscoped-ok: the uploaded rotation of this request, under the client's lock
    MacRotation.objects.filter(request=req, state=MacRotation.State.HELD).update(state=state, updated_at=timezone.now())


# --- P-ROT: rotation requests (host) and what happens after delivery (3h calls these) --------------------------------

UNDECIDED = (State.PENDING, State.HELD)


def _trusting_clients():
    """The clients whose server installed a panel file (one was confirmed): the servers that trust a panel key, so
    the ones a rotation must reach. Archived clients are left out."""
    files = (FeatureFile.State.CONFIRMED, FeatureFile.State.SUPERSEDED)
    # guard: unscoped-ok: the signer's host command and finish_rotation look at every client that has a file
    with_file = FeatureFile.objects.filter(state__in=files).values("client_id")
    # guard: unscoped-ok: the same system read
    return Client.objects.exclude(status=Client.Status.ARCHIVED).filter(pk__in=with_file)


class RotationRefused(Refusal):
    """``request_rotation`` refused for one client (``slug``); nothing was created for any client."""

    def __init__(self, code: str, slug: str):
        super().__init__(code)
        self.slug = slug


def request_rotation(*, slug: str | None = None) -> list[SigningRequest]:
    """The host command ``features_key rotate --client <slug>`` (one client) or ``--all`` (``slug`` None: every
    client whose server installed a panel file). One ``rotation`` request per client, all or nothing: refused with no
    ``next`` key, for an unknown or archived client, a client with no confirmed file, or a client with a request
    waiting (pending or held, of any kind). Never an API (design/signer.md §6.2; phase-3.md §3.3). The requests are
    queued for the signer at commit, which holds each one for ``FEATURES_HOLD_MINUTES`` and re-checks everything."""
    created = []
    with transaction.atomic():
        # guard: unscoped-ok: the next key, locked while the requests are written
        upcoming = SigningKey.objects.select_for_update().filter(state=SigningKey.State.NEXT).first()
        if upcoming is None:
            raise Refusal("no_next_key")
        if upcoming.retired_at is not None:
            raise Refusal("next_key_was_retired")
        if slug is None:
            ids = list(_trusting_clients().order_by("slug").values_list("pk", flat=True))
        else:
            # guard: unscoped-ok: the client the Owner named on the host
            row = Client.objects.filter(slug=slug).first()
            if row is None:
                raise RotationRefused("unknown_client", slug)
            if row.status == Client.Status.ARCHIVED:
                raise RotationRefused("client_archived", slug)
            if not _trusting_clients().filter(pk=row.pk).exists():
                raise RotationRefused("nothing_to_rotate", slug)
            ids = [row.pk]
        for client_id in ids:
            # guard: unscoped-ok: the client's row lock (the signer's lock order)
            client = Client.objects.select_for_update(no_key=True).get(pk=client_id)
            # guard: unscoped-ok: a request of this client that waits, under its lock
            if SigningRequest.objects.filter(client=client, state__in=UNDECIDED).exists():
                raise RotationRefused("request_pending", client.slug)
            # guard: unscoped-ok: the host command's rotation request (no person: design/signer.md §6.2)
            req = SigningRequest.objects.create(
                client=client, kind=Kind.ROTATION, features=[], reason="Planned key rotation (features_key rotate)"
            )
            req.origin_seal = _rotation_origin(req.pk, client.pk, upcoming.fingerprint, req.created_at)
            req.save(update_fields=["origin_seal", "updated_at"])
            _event(
                "features.rotation_requested",
                actor="host",
                target_type="client",
                target_ref=client.pk,
                details={"request_id": req.pk, "new_fingerprint": upcoming.fingerprint},
            )
            created.append(req)
        transaction.on_commit(lambda: [_queue_sign(req.pk) for req in created])
    return created


def _queue_sign(request_id) -> None:
    from . import tasks

    try:
        tasks.sign.delay(str(request_id))
    except Exception:  # the broker is down: the signer's sweep (sign_due) takes it within minutes
        logger.warning("could not queue features.sign for %s; the signer's sweep will take it", request_id)


def _lock_rotation(rotation_id) -> RotationFile:
    # guard: unscoped-ok: the rotation 3h names, its client locked first (the signer's lock order)
    client_id = RotationFile.objects.filter(pk=rotation_id).values_list("client_id", flat=True).first()
    if client_id is None:
        raise Refusal("unknown_rotation")
    # guard: unscoped-ok: the client's row lock
    Client.objects.select_for_update(no_key=True).get(pk=client_id)
    # guard: unscoped-ok: the rotation row, locked
    return RotationFile.objects.select_for_update().select_related("paired_file").get(pk=rotation_id)


def _rotation_event(action: str, row: RotationFile, **details) -> None:
    _event(action, actor="system", target_type="client", target_ref=row.client_id, details=details)


def mark_rotation_delivered(rotation_id) -> RotationFile:
    """TODO(3h): called when ``features install`` took the pair (the rotation file and its paired features file, in
    one install). ``signed`` becomes ``delivered``, for both."""
    with transaction.atomic():
        row = _lock_rotation(rotation_id)
        if row.state not in (RotationFile.State.SIGNED,):
            raise Refusal("not_deliverable")
        row.state = RotationFile.State.DELIVERED
        row.save(update_fields=["state", "updated_at"])
        paired = row.paired_file
        if paired.state in (FeatureFile.State.SIGNED,):
            paired.state = FeatureFile.State.DELIVERED
            paired.save(update_fields=["state", "updated_at"])
        _rotation_event("features.rotation_delivered", row, rotation_id=row.pk)
    return row


def confirm_rotation(rotation_id, *, trusted_fingerprint: str) -> RotationFile:
    """TODO(3h): called with the trusted fingerprint the server's detailed health answer reports (design/signer.md
    §6.2 step 3). Confirmed only when it is this rotation's new key; any other fingerprint is refused, audited with a
    critical alert, and changes nothing else. The paired features file is confirmed by 3h's own file confirmation
    (its version)."""
    with transaction.atomic():
        row = _lock_rotation(rotation_id)
        if row.state not in (RotationFile.State.SIGNED, RotationFile.State.DELIVERED):
            raise Refusal("not_confirmable")
        matches = isinstance(trusted_fingerprint, str) and trusted_fingerprint in (row.new_fingerprint,)
        if matches:
            row.state, row.confirmed_at = RotationFile.State.CONFIRMED, timezone.now()
            row.save(update_fields=["state", "confirmed_at", "updated_at"])
            _rotation_event("features.rotation_confirmed", row, rotation_id=row.pk, new_fingerprint=row.new_fingerprint)
        else:
            _event(
                "features.rotation_confirmed",
                actor="system",
                target_type="client",
                target_ref=row.client_id,
                outcome=audit.REFUSED,
                details={
                    "rotation_id": row.pk,
                    "new_fingerprint": row.new_fingerprint,
                    "refusal": "fingerprint_mismatch",
                },
                alert_kind=REFUSAL_ALERT,
                alert_text=f"Key rotation {row.pk} not confirmed: the server reports another trusted key.",
                alert_dedupe=f"{REFUSAL_ALERT}:rotation:{row.pk}:fingerprint_mismatch",
            )
    if not matches:  # raised after the commit, so the refusal's audit event and alert are kept
        raise Refusal("fingerprint_mismatch", alert=True)
    return row


def fail_rotation(rotation_id) -> RotationFile:
    """TODO(3h): called when the install of the pair was refused or never happened. The rotation and its paired file
    become ``failed``, so the client is free for its next signing (with the active key) or a new rotation request."""
    with transaction.atomic():
        row = _lock_rotation(rotation_id)
        if row.state not in (RotationFile.State.SIGNED, RotationFile.State.DELIVERED):
            raise Refusal("not_failable")
        row.state = RotationFile.State.FAILED
        row.save(update_fields=["state", "updated_at"])
        paired = row.paired_file
        if paired.state in (FeatureFile.State.SIGNED, FeatureFile.State.DELIVERED):
            paired.state = FeatureFile.State.FAILED
            paired.save(update_fields=["state", "updated_at"])
        _rotation_event("features.rotation_failed", row, rotation_id=row.pk, file_id=paired.pk)
    return row


def finish_rotation() -> SigningKey:
    """TODO(3h): design/signer.md §6.2 steps 4 and 5, once every server confirms. The ``next`` key becomes
    ``active`` and the old ``active`` key ``retired`` (kept encrypted; it still verifies old files, never signs), in
    one transaction. Refused (``rotation_unconfirmed``) while any client whose server installed a panel file has no
    confirmed rotation from the active key to the next key; nothing changes then."""
    with transaction.atomic():
        # guard: unscoped-ok: the signer's two key rows, locked (signings lock the same rows)
        rows = {r.state: r for r in SigningKey.objects.select_for_update().filter(state__in=("active", "next"))}
        active, upcoming = rows.get(SigningKey.State.ACTIVE), rows.get(SigningKey.State.NEXT)
        if active is None:
            raise Refusal("no_active_key")
        if upcoming is None:
            raise Refusal("no_next_key")
        # guard: unscoped-ok: the confirmed rotations from the active key to the next key
        confirmed = RotationFile.objects.filter(
            state=RotationFile.State.CONFIRMED,
            old_fingerprint=active.fingerprint,
            new_fingerprint=upcoming.fingerprint,
        ).values("client_id")
        clients = _trusting_clients()
        if clients.exclude(pk__in=confirmed).exists():
            raise Refusal("rotation_unconfirmed")
        now = timezone.now()
        active.state, active.retired_at = SigningKey.State.RETIRED, now
        active.save(update_fields=["state", "retired_at", "updated_at"])
        upcoming.state = SigningKey.State.ACTIVE
        upcoming.save(update_fields=["state", "updated_at"])
        _event(
            "features.rotation_finished",
            actor="system",
            target_type="signing_key",
            target_ref=upcoming.pk,
            details={
                "old_fingerprint": active.fingerprint,
                "new_fingerprint": upcoming.fingerprint,
                "clients": clients.count(),
            },
        )
    return upcoming
