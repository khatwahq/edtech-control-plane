"""The features signer (decision 36; design/signer.md; design/phase-3.md §3.1, §3.5). It runs in the ``signer``
container, the one process with ``SIGN_KEK``, on the Celery queue ``sign``, one task at a time.

This is the ONLY module that imports the Ed25519 API for features files (import-linter) and the ONLY module that reads
``SIGN_KEK`` (tests/guards). The private key exists in plaintext only inside a call here: it is decrypted to sign and
dropped. It is never returned, printed, logged, put in a Celery argument or result, an audit detail, an exception or a
database column other than ``SigningKey.private_ciphertext``.

What the signer does with a ``SigningRequest`` (``sign``), under the client's row lock:

1. re-reads the request, and re-checks everything (§3.5; ``Refusal`` codes): the requester is active, enrolled and
   holds ``features.sign``; the step-up was fresh **when the request was made**; every key is in the catalog and
   released; the client is not archived and not on hold; the ``suspended_mode`` rule; the pending rule; the size;
2. decides **risky** against the base (§5: the verified installed payload when the server reports one, else the newest
   confirmed file; a file signed by the owner's old key verifies with its ``external`` key);
3. a risky request waits a hold that the signer starts from its own clock and seals with a MAC under ``SIGN_KEK``
   (``web`` cannot write a hold that the signer accepts); there is no early release;
4. signs with the one ``active`` key: version ``max(last + 1, now)``, ``issued_at`` now, ``expires_at`` + 30 days;
5. writes the ``FeatureFile`` and a ``SignEvent`` in one transaction (the default worker chains it into the audit log).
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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import StaffUser, UserSession
from audit import services as audit
from fleet.models import Client
from rbac import services as rbac
from vault import services as vault

from . import catalog
from .exceptions import Invalid
from .models import SIGN, FeatureFile, FeaturesHold, SignEvent, SigningKey, SigningRequest

logger = logging.getLogger("features.signer")

# --- the platform's format, exactly (platform backend/core/feature_file.py; design/phase-3.md §3.1) ----------------
FORMAT = "edtech-features/1"
SIGNING_PREFIX = b"edtech-features/1\n"
MAX_FILE_BYTES = 64 * 1024
MAX_INT = 2**63 - 1
LIFETIME = timedelta(days=30)
RENEW_AT = timedelta(days=10)  # design/phase-3.md §3.6: renewed when 10 days are left
SUSPENDED_MODE = "suspended_mode"
KEY_PURPOSE = "features-signing-key"  # with the row id, the associated data of the private key's encryption
_NONCE_BYTES = 12
_B64URL = re.compile(r"^[A-Za-z0-9_-]*={0,2}$")
Kind, State = SigningRequest.Kind, SigningRequest.State
PERSON_KINDS = (Kind.SIGN, Kind.SUSPEND, Kind.UNSUSPEND)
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
    and the signer starts the hold again from its own clock, with a new notice."""
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"features-hold-seal").derive(_kek())
    message = json.dumps(
        [
            "features-hold-seal/2",
            str(req.pk),
            str(req.client_id),
            str(req.kind),
            str(req.requested_by_id),
            sorted(the_plan.enabled),
            sorted(the_plan.removed),
            the_plan.base.source,
            the_plan.base.version,
            started_at.astimezone(UTC).isoformat(),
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


def read_signed_payload(raw: bytes, public_raw: bytes) -> dict | None:
    """The signed payload when ``raw`` is a well-formed file signed by ``public_raw``, else None (the platform's
    envelope and signature checks, in its order: nothing in the payload is read before the signature is checked)."""
    if not isinstance(raw, bytes | bytearray | memoryview) or len(raw) > MAX_FILE_BYTES:
        return None
    try:
        envelope = json.loads(bytes(raw).decode("utf-8"))
        if not isinstance(envelope, dict) or envelope.get("format") != FORMAT:
            return None
        payload_bytes = b64url_decode(envelope["payload"])
        signature = b64url_decode(envelope["signature"])
        Ed25519PublicKey.from_public_bytes(public_raw).verify(signature, SIGNING_PREFIX + payload_bytes)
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


def verify_genuine(raw: bytes, client_slug: str) -> tuple[dict, SigningKey] | None:
    """The payload of a genuine file for this client (signed by an active, next, retired or external key; never a
    revoked one; expiry not checked: a base may be expired) and the key that signed it, else None."""
    # guard: unscoped-ok: the signer's own key rows (public parts), read to verify a signature
    for key in SigningKey.objects.filter(state__in=VERIFY_STATES).order_by("created_at"):
        data = read_signed_payload(raw, b64url_decode(key.public_key))
        if data is not None and _valid_payload(data, client_slug):
            return data, key
    return None


def build_file(private: Ed25519PrivateKey, *, client: str, version: int, issued_at: int, expires_at: int, enabled):
    """The platform's exact envelope (``feature_file.sign``): compact sorted payload JSON, the signature over the
    prefix and those bytes, the envelope with an indent of 2 and a final newline."""
    payload = json.dumps(
        {"client": client, "version": version, "issued_at": issued_at, "expires_at": expires_at, "enabled": enabled},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    signature = private.sign(SIGNING_PREFIX + payload)
    envelope = {"format": FORMAT, "payload": b64url_encode(payload), "signature": b64url_encode(signature)}
    return (json.dumps(envelope, indent=2) + "\n").encode("utf-8")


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
    """The file the client's server reports as installed (its envelope, from the detailed health answer, §3.6 (2)), or
    None. **3h plugs in here**: delivery and the health read are not built, so today no server reports one."""
    return None


@dataclass(frozen=True)
class Base:
    source: str  # "installed", "confirmed" or "none"
    enabled: tuple[str, ...] | None = None
    version: int = 0
    expires_at: int = 0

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
            data = verified[0]
            return Base("installed", tuple(data["enabled"]), data["version"], data["expires_at"])
    confirmed_files = FeatureFile.State.CONFIRMED
    # guard: unscoped-ok: the signer reads the client's newest confirmed file, under the client's lock
    confirmed = FeatureFile.objects.filter(client=client, state=confirmed_files).order_by("-version").first()
    if confirmed is None:
        return Base("none")
    verified = verify_genuine(bytes(confirmed.content), client.slug)
    if verified is None:
        raise Refusal("base_not_genuine", alert=True)
    data = verified[0]
    return Base("confirmed", tuple(data["enabled"]), data["version"], data["expires_at"])


# --- the re-checks (design/phase-3.md §3.5; design/signer.md §4, §5) --------------------------------------------------


@dataclass(frozen=True)
class Plan:
    enabled: list[str]
    risky: bool
    base: Base
    removed: list[str]


def _check_requester(req: SigningRequest) -> None:
    # guard: unscoped-ok: the signer re-reads the requester of the request it is signing
    user = StaffUser.objects.filter(pk=req.requested_by_id).first()
    if user is None or not user.is_active or user.activated_at is None:
        raise Refusal("requester_inactive")
    if not user.has_totp:
        raise Refusal("requester_not_enrolled")
    # TODO(3i): a suspend or un-suspend re-checks clients.suspend (design/phase-3.md §4) once that permission exists.
    if SIGN not in rbac.effective_permissions(user):
        raise Refusal("requester_lacks_permission")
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


def plan(req: SigningRequest, client: Client) -> Plan:
    if req.kind in (Kind.ROTATION,):
        raise Refusal("rotation_not_built")  # TODO(P-ROT): rotation files need the platform's rotation format
    if client.status == Client.Status.ARCHIVED:
        raise Refusal("client_archived")
    if req.kind in PERSON_KINDS:
        _check_requester(req)
    # guard: unscoped-ok: whether the client is on hold, under its lock
    if req.kind not in (Kind.SUSPEND, Kind.UNSUSPEND) and FeaturesHold.objects.filter(client=client).exists():
        raise Refusal("client_on_hold")
    base = base_of(client)
    pending = FeatureFile.State.SIGNED, FeatureFile.State.DELIVERED
    # guard: unscoped-ok: the pending rule, under the client's lock
    if req.kind in (Kind.SIGN, Kind.RENEWAL) and FeatureFile.objects.filter(client=client, state__in=pending).exists():
        raise Refusal("file_pending")
    suspended = client.status == Client.Status.SUSPENDED
    if req.kind in (Kind.SIGN, Kind.RENEWAL) and base.enabled is not None and base.suspended != suspended:
        raise Refusal("suspended_mode_mismatch", alert=True)  # only a suspend or un-suspend may change it
    if req.kind in (Kind.RENEWAL,):
        if base.enabled is None:
            raise Refusal("nothing_to_renew")
        _product(base.enabled)
        enabled = list(base.enabled)  # a renewal never changes enabled
    else:
        if req.kind in (Kind.SUSPEND,) and not suspended:
            raise Refusal("client_not_suspended")
        if req.kind in (Kind.UNSUSPEND,) and suspended:
            raise Refusal("client_suspended")
        source = (
            base.enabled if req.kind in (Kind.SUSPEND, Kind.UNSUSPEND) and base.enabled is not None else req.features
        )
        enabled = catalog.ordered([*_product(source), *([SUSPENDED_MODE] if suspended else [])])
    removed = [key for key in (base.enabled or ()) if key not in enabled and key != SUSPENDED_MODE]
    changes_suspension = base.enabled is not None and base.suspended != (SUSPENDED_MODE in enabled)
    risky = req.kind in (Kind.SUSPEND, Kind.UNSUSPEND, Kind.ROTATION) or bool(removed) or changes_suspension
    return Plan(enabled, risky, base, removed)


# --- signing ----------------------------------------------------------------------------------------------------------


def _hold_minutes() -> int:
    return int(settings.FEATURES_HOLD_MINUTES)


def _hold_ended(req: SigningRequest, the_plan: Plan, now: datetime) -> bool | None:
    """None: no valid hold for this exact change (none, one the signer did not seal, or one sealed for other content:
    started again); else whether it has ended."""
    started, seal = req.hold_started_at, req.hold_seal
    if started is None or not seal or not hmac.compare_digest(seal, _hold_seal(req, the_plan, started)):
        return None
    return now >= started + timedelta(minutes=_hold_minutes())


def _describe(req: SigningRequest, client: Client, the_plan: Plan) -> str:
    if req.kind in (Kind.SUSPEND, Kind.UNSUSPEND):
        change = "suspend" if req.kind in (Kind.SUSPEND,) else "un-suspend"
    else:
        change = "remove " + ", ".join(the_plan.removed) if the_plan.removed else "change suspended mode"
    requester = req.requested_by.email if req.requested_by_id else "the system"
    return (
        f"Features file for {client.name} ({client.slug}) held {_hold_minutes()} min: {change}. "
        f"Requested by {requester}. Reason: {req.reason or '-'}. Any Owner may cancel it."
    )


def _start_hold(req: SigningRequest, client: Client, the_plan: Plan, now: datetime) -> None:
    req.hold_started_at, req.hold_seal = now, _hold_seal(req, the_plan, now)
    req.state, req.risky = State.HELD, True
    req.save(update_fields=["hold_started_at", "hold_seal", "state", "risky", "updated_at"])
    text = _describe(req, client, the_plan)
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
            "hold_minutes": _hold_minutes(),
        },
        alert_kind=HOLD_ALERT,
        alert_text=text,
        alert_dedupe=hold_dedupe(req.pk),
        owners_subject=f"Features file held for {client.name}"[:200],
        owners_body=text,
    )


def hold_dedupe(request_id) -> str:
    return f"{HOLD_ALERT}:request:{request_id}"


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


def _sign(req: SigningRequest, client: Client, the_plan: Plan, now: datetime) -> FeatureFile:
    # guard: unscoped-ok: the one active key
    key = SigningKey.objects.filter(state=SigningKey.State.ACTIVE).first()
    if key is None:
        raise Refusal("no_active_key", alert=True)
    private = _private_key(key)
    now_s = int(now.timestamp())
    version = next_version(client, now_s)
    expires_s = now_s + int(LIFETIME.total_seconds())
    content = build_file(
        private, client=client.slug, version=version, issued_at=now_s, expires_at=expires_s, enabled=the_plan.enabled
    )
    del private
    if len(content) > MAX_FILE_BYTES:
        raise Refusal("too_large")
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
        try:
            if not sign_kek_configured():
                raise Refusal("sign_kek_missing", alert=True)
            the_plan = plan(req, client)
            if the_plan.risky:
                ended = _hold_ended(req, the_plan, now)
                if ended is None:
                    _start_hold(req, client, the_plan, now)
                    return State.HELD
                if not ended:
                    return State.HELD
            _sign(req, client, the_plan, now)
        except Refusal as refusal:
            _refuse(req, client, refusal, now)
            return State.REFUSED
    return State.SIGNED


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
    re-signed from the verified payload of that file with only version, issued_at and expires_at changed. Retried every
    hour until it is confirmed (3h); a refusal (suspended mode disagreeing with the client's status) alerts."""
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
            if base.enabled is None or base.expires_at - int(now.timestamp()) > RENEW_AT.total_seconds():
                continue
            # guard: unscoped-ok: an undecided renewal of this client already waits
            if SigningRequest.objects.filter(client=client, kind=Kind.RENEWAL, state__in=("pending", "held")).exists():
                continue
            # guard: unscoped-ok: a newer file waits for its confirmation (3h): renewing now would be refused
            if FeatureFile.objects.filter(client=client, state__in=("signed", "delivered")).exists():
                continue
            # guard: unscoped-ok: the system's renewal request (no person: design/phase-3.md §3.5)
            req = SigningRequest.objects.create(client=client, kind=Kind.RENEWAL, features=list(base.enabled))
        sign(req.pk)
        due += 1
    return due
