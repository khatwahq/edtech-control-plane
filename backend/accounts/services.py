"""Authentication, sessions, TOTP, recovery codes, step-up and single-use links (SECURITY_AND_PERMISSIONS.md §5).

Other apps use accounts only through this module and ``accounts.models``. Every secret comparison goes through
``core.security.constant_time_equals``; secrets are stored only encrypted (TOTP seeds) or as keyed digests (session
secrets, recovery codes, link tokens), and never logged or passed to ``audit.record``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta

import segno
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from audit import services as audit
from core import mail_ar
from core.mail_ar import Ar
from core.net import client_ip, ip_prefix, lockout_network
from core.querysets import SELF
from core.security import constant_time_equals
from vault import services as vault

from . import notify, totp
from .exceptions import SessionEnded, StepUpRequired
from .models import AccountLink, LoginLock, RecoveryCode, StaffUser, StaffUserManager, TrustedDevice, UserSession

Stage = UserSession.Stage

# Step-up purposes: a proof is bound to exactly one of these and used once (SECURITY §5.1, amended in PR 2).
STEP_UP_PURPOSES = {
    "step_up.test": "harmless test endpoint",
    "recovery_codes.regenerate": "regenerate recovery codes",
    "users.reset_totp": "reset another user's TOTP (Owner)",
    "users.cancel_wait": "end another user's dangerous-permission wait now (Owner)",
    "rbac.dangerous_grant": "grant a dangerous permission, or a role that holds one",
    "users.invite": "invite a staff user with a role that holds a dangerous permission",
    "users.reinvite": "re-invite a deactivated staff user with a role that holds a dangerous permission",
    "users.deactivate": "deactivate a staff user",
    "aireviewer.tenant": "set up a client on the AI Speaking Reviewer or change its plan",
    "aireviewer.key": "issue or revoke a client's AI Speaking Reviewer key",
    "aireviewer.extra": "approve or reject a request for extra speaking minutes",
    "exports.create": "export a data file (decision 56)",
    "session.ip_changed": "the network changed; confirm before the next write",
    "servers.set_host_key": "change a server's address or SSH host-key fingerprint once it is provisioned",
    "servers.secrets": "issue, rotate or revoke a server's report token",
    "features.manage": "create, edit, archive or restore a feature package, or choose a client's package",
    "features.sign": "ask the signer to sign a client's chosen features set (decision 36)",
    "features.hold_cancel": "cancel a held or waiting features signing request (Owner; decision 36)",
    "features.suspend_approve": "approve a held suspension now, as a second Owner who did not ask for it (17 Dec)",
    "features.deliver": "deliver a client's signed features file to its servers over SSH (PR 3h)",
    "features.mac_rotation": "move a client from the owner's Mac key to the panel's key (Owner; GAP 7)",
    "clients.suspend": "suspend or un-suspend a client (PR 3i)",
    "clients.go_live": "move a client from UAT to Live, typing its slug",
    "env_backups.upload": "upload a client's sealed env recovery copy (R27)",
    "env_backups.download": "download a client's sealed env recovery copy (R27)",
    "panel.update_request": "ask for an update of the panel itself (Owner; decision 53)",
    "panel.update_approve": "approve another Owner's update of the panel",
    "panel.update_cancel": "cancel an update of the panel before the server takes it (Owner)",
    "deploy.request": "request a deployment of a release to a client's servers (PR 3f)",
    "deploy.confirm": "confirm a deployment after its dry-run, typing the client's slug (PR 3f)",
    "deploy.reconcile": "re-run a lost or unclear deployment (PR 3f)",
    "deploy.approve": "approve another person's deployment to a live client (rule 11)",
    "deploy.first_gated": "deploy a fresh server for the first time with the client's features file (Owner; GAP 11b)",
    "deploy.provision": "prepare a new server: the platform's setup as root, then the panel's root key removed (GAP 4)",
    "servers.endpoints": "update the panel endpoints a server holds (registry host, report URLs) to the panel's own "
    "values, for one server, a client's servers or all servers (Owner; GAP 15)",
    "finance.contract": "record a client's contract, a new contract version or its end (design/finance.md §7.2)",
    "finance.report_key": "trust, retire or revoke a server's monthly report key (design/finance.md §2.3, §7.2)",
    "finance.payment": "record a client's payment or refund, or reverse one (design/finance.md §1.3, §7.2)",
    "finance.settings": "change the finance settings: default commission terms, payment terms (design/finance §11.2)",
    "finance.invoice": "build, adjust, issue or void an invoice, or issue a credit note (design/finance.md §4, §7.2)",
    "finance.report_resolve": "choose the right one of two conflicting monthly reports (FQ12, decision 44)",
    "finance.send": "email an issued invoice or a credit note to one of the client's contacts (design/finance.md §4.4)",
    "finance.expenses": "record or reverse a company expense, or change a vendor or an expense category",
    "finance.partners": "change a partner or the shares, or record or reverse a contribution, loan or repayment",
    "finance.fx": "enter a month's exchange rate for the revenue dashboard (design/finance.md §6.3, §7.2)",
    "releases.accept_rebuild": "accept a client's rebuilt images under the same release version (Owner; GAP 8b)",
    "clients.domain_manage": "change a client's domain on Cloudflare: its DNS records, SSL mode and proxying",
    "clients.brand_edit": "confirm a client's brand edit: the panel sends it to the platform and merges it once the "
    "platform's checks pass (W-2)",
}
IP_CHANGED_PURPOSE = "session.ip_changed"

RECOVERY_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: 32 symbols, 5 bits each
RECOVERY_CODE_LENGTH = 10  # 50 bits
RECOVERY_CODE_COUNT = 10
_RECOVERY_TRANSLATE = str.maketrans({"O": "0", "I": "1", "L": "1"})


def _conf(name: str) -> int:
    return settings.ACCOUNTS[name]


# --- request context, for sessions and audit events ------------------------------------------------------------


def ua_hash(request) -> str:
    return hashlib.sha256(request.META.get("HTTP_USER_AGENT", "").encode("utf-8", "replace")).hexdigest()


_SELF_SERVICE = object()


def _record(
    action: str, request=None, *, user=None, actor=_SELF_SERVICE, outcome: str = audit.SUCCESS, details=None
) -> None:
    """One audit event about the account ``user`` (the target). ``actor`` omitted: that account acted itself (a
    signed-in self-service action); ``actor=None``: nobody signed in (an anonymous request, labelled ``anonymous``,
    so the target's label, address and request id are never attributed to someone who did not act). Inside the
    transaction of the change it describes (audit.services); never a secret in ``details``."""
    audit.record(
        action,
        actor=user if actor is _SELF_SERVICE else actor,
        target_type="staff_user" if user is not None else "",
        target_id=user.pk if user is not None else None,
        outcome=outcome,
        request=request,
        details=details,
    )


def _log_only(action: str, request=None, *, user=None, **fields) -> None:
    """A failed unauthenticated attempt: logged, never written to the audit table (the throttle and lockout counters
    hold it; an attacker must not be able to flood the audit log)."""
    entry = {
        "action": action,
        "user_id": str(user.pk) if user is not None else None,
        "request_id": getattr(request, "request_id", None),
        **fields,
    }
    logging.getLogger("audit").info("attempt %s", json.dumps(entry, sort_keys=True, default=str))


# --- tokens: "<uuid hex>.<secret>" -----------------------------------------------------------------------------


def _split_token(value: str | None) -> tuple[uuid.UUID, str] | None:
    if not value or not isinstance(value, str) or len(value) > 200 or "." not in value:
        return None
    ident, secret = value.split(".", 1)
    try:
        return uuid.UUID(hex=ident), secret
    except ValueError:
        return None


def _new_secret() -> str:
    return secrets.token_urlsafe(32)


# --- sessions --------------------------------------------------------------------------------------------------


def _set_cookie(request, value: str | None) -> None:
    """The middleware writes (or clears, for None) the session cookie on the response."""
    if request is not None:
        request.new_session_cookie = value if value is not None else ""


def create_session(user: StaffUser, request, stage: str, **flags) -> UserSession:
    """A new session record with a new secret. Any session the browser presented is revoked first, so a session
    cookie planted before sign-in is never upgraded (fixation)."""
    previous = getattr(request, "staff_session", None) or getattr(request, "presented_session", None)
    if previous is not None and previous.revoked_at is None:
        revoke(previous, "replaced", request)
    secret = _new_secret()
    ip = client_ip(request)
    session = UserSession.objects.create(
        user=user,
        stage=stage,
        session_key_hash=vault.keyed_digest("session", secret),
        ip=ip,
        ip_prefix=ip_prefix(ip),
        ua_hash=ua_hash(request),
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:256],
        **flags,
    )
    _set_cookie(request, f"{session.pk.hex}.{secret}")
    request.staff_session = session
    return session


def rotate(session: UserSession, request, **changes) -> bool:
    """A new secret for the same record (TOTP step, step-up); the old cookie stops working at once. Writes only the
    new key and ``changes``, and only while the session is not revoked, so a stale copy of the session never writes
    back a spent step-up proof or undoes a revocation. False (nothing written) when the session was revoked."""
    secret = _new_secret()
    fields = {"session_key_hash": vault.keyed_digest("session", secret), **changes}
    # guard: unscoped-ok: a conditional write on the session row this function was given
    if not UserSession.objects.filter(pk=session.pk, revoked_at__isnull=True).update(**fields):
        return False
    for name, value in fields.items():
        setattr(session, name, value)
    _set_cookie(request, f"{session.pk.hex}.{secret}")
    return True


def revoke(session: UserSession, reason: str, request=None) -> None:
    """Ends one session and records it in the same transaction (``auth.signed_out`` for a sign-out, otherwise
    ``auth.session_revoked`` by the system with the reason)."""
    with transaction.atomic():
        # guard: unscoped-ok: a conditional write on the session row this function was given
        updated = UserSession.objects.filter(pk=session.pk, revoked_at__isnull=True).update(
            revoked_at=timezone.now(), revoked_reason=reason
        )
        if updated and reason == "logout":
            _record("auth.signed_out", request, user=session.user)
        elif updated:
            _record(
                "auth.session_revoked",
                request,
                user=session.user,
                actor=audit.SYSTEM,
                details={"reason": reason, "count": 1},
            )
    session.revoked_at = session.revoked_at or timezone.now()
    session.revoked_reason = session.revoked_reason or reason


def revoke_all(user: StaffUser, reason: str, request=None, *, keep: UserSession | None = None, actor=None) -> int:
    """Ends every live session of ``user`` (but ``keep``) and records it in the same transaction. A caller that keeps
    working after this call wraps its transaction in ``audit.batch()`` (the head lock is the last lock)."""
    # guard: unscoped-ok: revokes every session of the given user (a system action, nothing is shown)
    sessions = UserSession.objects.filter(user=user, revoked_at__isnull=True)
    if keep is not None:
        sessions = sessions.exclude(pk=keep.pk)
    with transaction.atomic():
        ids = _ordered_lock(sessions)  # lock order step 3: session rows by ascending id
        # guard: unscoped-ok: the session rows of the given user locked just above
        count = UserSession.objects.filter(pk__in=ids).update(revoked_at=timezone.now(), revoked_reason=reason)
        if count:
            _record(
                "auth.session_revoked",
                request,
                user=user,
                actor=actor or audit.SYSTEM,
                details={"reason": reason, "count": count},
            )
    return count


@dataclass
class SessionCheck:
    session: UserSession | None
    state: str  # "none" (no cookie), "ok", "expired" (a cookie was presented but is no longer valid)


def resolve_session(request) -> SessionCheck:
    """Finds the live session for the request's cookie and applies the server-side rules on every request:
    revoked, absolute and idle timeouts, the pending-stage lifetime, User-Agent binding (a change revokes) and the IP
    prefix (a change lets reads continue and asks for a step-up before the next write)."""
    parsed = _split_token(request.COOKIES.get(settings.SESSION_COOKIE_NAME))
    if parsed is None:
        return SessionCheck(None, "expired" if request.COOKIES.get(settings.SESSION_COOKIE_NAME) else "none")
    ident, secret = parsed
    # guard: unscoped-ok: authentication itself: finds the session named by the cookie, then checks its secret
    session = UserSession.objects.select_related("user").filter(pk=ident).first()
    if session is None or not vault.verify_digest("session", secret, session.session_key_hash):
        return SessionCheck(None, "expired")
    request.presented_session = session
    if session.revoked_at is not None:
        return SessionCheck(None, "expired")
    now = timezone.now()
    reason = None
    if not session.user.is_active:
        reason = "user_inactive"
    elif now >= session.expires_at():
        reason = "absolute_timeout" if session.stage == Stage.FULL else "stage_timeout"
    elif now - session.last_seen_at >= timedelta(seconds=_conf("SESSION_IDLE_SECONDS")):
        reason = "idle_timeout"
    elif not constant_time_equals(session.ua_hash, ua_hash(request)):
        reason = "ua_changed"
    if reason:
        revoke(session, reason, request)
        return SessionCheck(None, "expired")

    changes: dict = {}
    current_prefix = ip_prefix(client_ip(request))
    ip_changed = current_prefix != session.ip_prefix
    if ip_changed:
        changes.update(ip_prefix=current_prefix, ip=client_ip(request))
        if session.stage == Stage.FULL:
            changes["ip_change_pending"] = True
    if changes or now - session.last_seen_at >= timedelta(seconds=_conf("LAST_SEEN_WRITE_SECONDS")):
        changes["last_seen_at"] = now
        with transaction.atomic():
            # guard: unscoped-ok: a write on the session row of this request
            UserSession.objects.filter(pk=session.pk).update(**changes)
            if ip_changed:  # recorded last, in the same transaction
                _record("auth.session_ip_changed", request, user=session.user)
        for name, value in changes.items():
            setattr(session, name, value)
    return SessionCheck(session, "ok")


def logout(request) -> None:
    """Signs this session out AND forgets this browser's trusted device (the device row revoked, its cookie cleared), so
    "Sign out" really signs out: the next visit asks the password and the code again. Lock order: the account row,
    this session, then the device (``revoke_device``)."""
    session = getattr(request, "staff_session", None)
    if session is not None:
        with transaction.atomic(), audit.batch():
            user = locked_account(session.user_id, ACTIVE, INVITED, INACTIVE)
            revoke(session, "logout", request)
            devices = {
                device.pk: device for device in (_presented_device(user, request), device_of(session, user)) if device
            }
            for device in devices.values():
                revoke_device(device, "logout", request)
    _set_cookie(request, None)
    _forget_device_cookie(request)


# --- password step -----------------------------------------------------------------------------------------------


def _dummy_password_check(password: str) -> None:
    # Match one password hash even on the first request after worker startup.
    make_password(password)


def _find_user(email: str) -> StaffUser | None:
    # guard: unscoped-ok: authentication itself: finds the account by email before anyone is signed in
    return StaffUser.objects.filter(email=StaffUserManager.normalize(email)).first()


# --- the global lock order (DEVELOPMENT.md, "Lock order") -------------------------------------------------------------
#
#   1. StaffUser rows: every account the transaction will touch, by ascending id, FOR NO KEY UPDATE, through
#      ``locked_account`` (host commands may then take a stronger lock on a row they already hold);
#   2. rbac rows (rbac.services): UserRole rows by id, then Role rows by id;
#   3. UserSession rows by ascending id (``lock_sessions``, ``revoke_all``, or the request's own session alone);
#   4. credential rows, by table and inside each by ascending id: AccountLink, then RecoveryCode, then LoginLock.
#
# A transaction takes a lock of a step only while it holds no lock of a later step. A single autocommit statement
# that locks one row (an attempt reservation, a session's last-seen time, a step-up proof) waits for nothing while
# holding it, so it cannot close a cycle.

ACTIVE, INVITED, INACTIVE = "active", "invited", "inactive"


class AccountStateError(Exception):
    """The account is not, or no longer, in a state the operation accepts (``StaffUser.status``)."""

    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


def _require_transaction() -> None:
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("row locks are taken inside the caller's transaction")


def _ordered_lock(queryset) -> list:
    """Locks the rows of ``queryset`` by ascending id (the order inside every lock step) and returns their ids."""
    return list(queryset.select_for_update().order_by("pk").values_list("pk", flat=True))


def locked_account(user_id, *allowed: str, others: Iterable = ()) -> StaffUser:
    """THE gate of every credential writer and of every path that takes more than one lock. Inside the caller's
    transaction: lock order step 1, the account rows of ``user_id`` and ``others`` by ascending id (FOR NO KEY
    UPDATE), then ``user_id``'s row as it is NOW. Raises ``AccountStateError`` unless its status is one of
    ``allowed`` (default: active). A deactivation or cancellation that committed first is seen here; one that comes
    later waits for this transaction and then wipes whatever it wrote."""
    _require_transaction()
    wanted = uuid.UUID(str(user_id))
    rows = {}
    for pk in sorted({wanted, *(uuid.UUID(str(other)) for other in others)}):
        # guard: unscoped-ok: locks account rows the caller found through for_user, a link, a session or a host command
        rows[pk] = StaffUser.objects.select_for_update(no_key=True).get(pk=pk)
    user = rows[wanted]
    if user.status not in (allowed or (ACTIVE,)):
        raise AccountStateError(user.status)
    return user


def lock_sessions(*user_ids) -> None:
    """Lock order step 3, for a path that writes sessions of more than one account or more than one session of an
    account: every session row of these accounts, by ascending id. The account rows are already locked (step 1)."""
    _require_transaction()
    # guard: unscoped-ok: the sessions of accounts whose rows the caller holds; nothing is shown
    _ordered_lock(UserSession.objects.filter(user_id__in=list(user_ids)))


def require_live_session(session: UserSession | None, user: StaffUser, *, stage: str = Stage.FULL) -> None:
    """Under the account row lock, after the rbac rows (lock order step 3): ONE conditional update confirms that the
    request's session is still a live ``stage`` session of ``user`` and keeps its row locked until the commit, so a
    revocation that committed first refuses the write, and one that comes later waits for it. ``SessionEnded``
    (401) otherwise."""
    if session is None:
        raise SessionEnded
    # guard: unscoped-ok: a conditional write on the session row of this request
    alive = UserSession.objects.filter(pk=session.pk, user_id=user.pk, stage=stage, revoked_at__isnull=True).update(
        last_seen_at=timezone.now()
    )
    if not alive:
        raise SessionEnded


def session_is_live(session_id, user_id, now=None) -> bool:
    """Whether ``session_id`` is still a live full session of ``user_id`` by the server-side rules
    :func:`resolve_session` applies to a request: not revoked, within its absolute and idle timeouts. A read only, for
    a background task with no request (the deploy engine's ssh-worker claim re-checks the session the person acted in);
    nothing is revoked here."""
    if session_id is None:
        return False
    # guard: unscoped-ok: a system read of one session row, named by the deployment that recorded it
    session = UserSession.objects.filter(pk=session_id, user_id=user_id, stage=Stage.FULL).first()
    now = now or timezone.now()
    return bool(
        session is not None
        and session.revoked_at is None
        and now < session.expires_at()
        and now - session.last_seen_at < timedelta(seconds=_conf("SESSION_IDLE_SECONDS"))
    )


def _network(request) -> str:
    return lockout_network(client_ip(request) if request is not None else None)


def _is_locked(user: StaffUser, request) -> bool:
    return (
        LoginLock.objects.for_user(user, SELF)
        .filter(network=_network(request), locked_until__gt=timezone.now())
        .exists()
    )


def _backoff(count: int, base: int, maximum: int) -> int:
    over = count - _conf("LOCKOUT_THRESHOLD")
    return 0 if over < 0 else min(base * 2 ** min(over, maximum.bit_length()), maximum)


@transaction.atomic
def register_failure(user: StaffUser, request=None) -> None:
    lock, _ = (
        LoginLock.objects.for_user(user, SELF).select_for_update().get_or_create(user=user, network=_network(request))
    )
    now = timezone.now()
    if lock.locked_until and lock.locked_until > now:
        return
    lock.failures += 1
    seconds = _backoff(lock.failures, _conf("LOCKOUT_BASE_SECONDS"), _conf("LOCKOUT_MAX_SECONDS"))
    if seconds:
        lock.locked_until = now + timedelta(seconds=seconds)
    lock.save()
    if seconds:  # a lockout transition (not every failure): recorded last, after the lock row is written
        _record(
            "auth.lockout",
            request,
            user=user,
            actor=None,
            outcome=audit.REFUSED,
            details={"failures": lock.failures, "locked_seconds": seconds},
        )


def _clear_failures(user: StaffUser, request=None) -> None:
    locks = LoginLock.objects.for_user(user, SELF)
    if request is not None:
        locks = locks.filter(network=_network(request))
    with transaction.atomic():
        ids = _ordered_lock(locks)  # lock order step 4 (LoginLock, last)
        # guard: unscoped-ok: the address locks of the given user, locked just above
        LoginLock.objects.filter(pk__in=ids).delete()


def _same_password(user_id, verified: str) -> StaffUser | None:
    """Inside a short transaction: locks the account row and confirms the stored hash is still the one the password
    was verified against (no reset committed in between). Nothing here computes or writes a hash."""
    try:
        user = locked_account(user_id)  # active and activated: an invited account enrols only by accept_invitation
    except AccountStateError:
        return None
    if user.password != verified:  # guard: not-a-secret: compares two stored hashes
        return None
    return user


def password_login(email: str, password: str, request) -> UserSession | None:
    """Step 1. Returns a new ``mfa_pending`` (or, before the first enrolment, ``enrolment``) session, or None. An
    unknown email, a wrong password, a locked or inactive account, and an account that needs an enrolment link all
    give None after exactly one password-hash computation. Nothing here waits: repeated failures lock only the
    failing address for the account (``register_failure``). The hash is checked with no lock held; a short
    transaction then locks the account row and confirms the stored hash is unchanged before the session is made, so
    a password reset that commits in between fails the sign-in instead of leaving a session from the old password."""
    user = _find_user(email)
    reason = ""
    if user is None or not user.is_active or user.activated_at is None:
        # An invited account has no usable password and signs in only through its invitation link; like an unknown
        # or inactive account it counts no failure, so nobody can lock its address and burn its link from outside.
        _dummy_password_check(password)
        password_ok = False
    elif _is_locked(user, request):
        _dummy_password_check(password)
        password_ok = False
        reason = "locked"
    else:
        # No setter: verifying never writes a password hash (no upgrade on sign-in).
        password_ok = check_password(password, user.password)
        if password_ok and user.enrolment_link_required:
            reason = "enrolment link required"
    if user is not None and user.is_active and user.activated_at is not None and not reason and not password_ok:
        register_failure(user, request)
    session = None
    if password_ok and not reason:
        with transaction.atomic():
            current = _same_password(user.pk, user.password)
            if current is None:
                reason = "password changed during sign-in"
            else:
                user = current
                stage = Stage.MFA_PENDING if user.has_totp else Stage.ENROLMENT
                session = create_session(user, request, stage)
    if session is None:
        _log_only("auth.login.failed", request, user=user, step="password", reason=reason)
        return None
    _log_only("auth.login.password_ok", request, user=user, next=stage)  # the sign-in is recorded after the TOTP
    return session


# --- trusted devices -------------------------------------------------------------------------------------------------
#
# THE RULE (SECURITY_AND_PERMISSIONS.md §5.1b, decision 48). After a password and a TOTP the person may tick "Keep me
# signed in on this device for 30 days". The server stores a TrustedDevice (a keyed digest of a random secret, never the
# secret) and the browser keeps ``<user id>.<device id>.<secret>`` in a ``__Host-`` cookie (Secure, HttpOnly,
# SameSite=Strict, Path=/). When a request has no live session, the middleware calls ``resume_from_device``: a fresh,
# NORMAL full session (the same idle and absolute timeouts as any other) is made with no password and no code if ALL
# hold, checked on the account row and the device row as they are now, both locked: the account is active and enrolled;
# the cookie names a device of THAT account whose secret matches (constant time); the device is not revoked and is
# within TRUSTED_DEVICE_DAYS of the moment it was trusted (use never extends it); the person's role set is the one it
# was trusted with (otherwise the device is revoked); and the address is not locked out. Step-up is untouched: every
# dangerous action still asks the code, every time. Signing out forgets the device; revoking a device ends its
# sessions. Lock order: the account row (step 1), sessions (step 3), then the device rows (after the step-4 credential
# rows). Every revocation takes the account row first, so it is serialized with a re-creation.

MAX_TRUSTED_DEVICES = 10  # live devices per user; trusting an 11th retires the one unused the longest
DEVICE_SESSION_REASON = "device_revoked"  # why a session signed in on a revoked device ended
# Failed re-creations an address may make per minute; past it every device cookie from that address is refused before
# any account row is locked (it is kept: a person behind the same address signs in again once the minute is over).
RESUME_FAILURES_PER_MINUTE = 10


def device_label(user_agent: str) -> str:
    """A coarse label for the Devices list: the browser and the system, nothing more precise than that."""
    browsers = (
        ("Edg/", "Edge"),
        ("OPR/", "Opera"),
        ("Firefox/", "Firefox"),
        ("Chrome/", "Chrome"),
        ("Safari/", "Safari"),
    )
    systems = (
        ("Windows", "Windows"),
        ("Android", "Android"),
        ("iPhone", "iOS"),
        ("iPad", "iPadOS"),
        ("Mac OS X", "macOS"),
        ("Linux", "Linux"),
    )
    browser = next((name for needle, name in browsers if needle in user_agent), "Browser")
    system = next((name for needle, name in systems if needle in user_agent), "")
    return f"{browser} on {system}" if system else browser


def _device_cookie(request) -> tuple[uuid.UUID, uuid.UUID, str] | None:
    """``(user id, device id, secret)`` from the device cookie, or None when there is none or it is malformed."""
    value = request.COOKIES.get(settings.TRUSTED_DEVICE_COOKIE_NAME) if request is not None else None
    if not value or not isinstance(value, str) or len(value) > 200 or value.count(".") != 2:
        return None
    user_part, device_part, secret = value.split(".")
    if not secret:
        return None
    try:
        return uuid.UUID(hex=user_part), uuid.UUID(hex=device_part), secret
    except ValueError:
        return None


def _forget_device_cookie(request) -> None:
    """The middleware clears the device cookie on the response."""
    if request is not None:
        request.new_device_cookie = ""


def _presented_device(user: StaffUser, request) -> TrustedDevice | None:
    """The live device of ``user`` the request's device cookie names, if its secret matches (constant time)."""
    parsed = _device_cookie(request)
    if parsed is None or parsed[0] != user.pk:
        return None
    _, ident, secret = parsed
    device = TrustedDevice.objects.for_user(user, SELF).live().filter(pk=ident).first()
    if device is None or not vault.verify_digest("trusted-device", secret, device.secret_hash):
        return None
    return device


def current_device(user: StaffUser, request) -> TrustedDevice | None:
    return _presented_device(user, request)


def device_of(session: UserSession, user: StaffUser) -> TrustedDevice | None:
    """The live device ``session`` was signed in on, if any."""
    if session.device_id is None:
        return None
    return TrustedDevice.objects.for_user(user, SELF).filter(pk=session.device_id, revoked_at__isnull=True).first()


def _attach_device(user: StaffUser, session: UserSession, device: TrustedDevice, request) -> None:
    """A code was just typed on ``device``, on this network: the session belongs to it."""
    UserSession.objects.for_user(user, SELF).filter(pk=session.pk).update(device=device)
    session.device = device
    TrustedDevice.objects.for_user(user, SELF).filter(pk=device.pk, revoked_at__isnull=True).update(
        last_used_at=timezone.now(), last_ip=client_ip(request), ip_prefix=ip_prefix(client_ip(request))
    )


def trust_device(user: StaffUser, session: UserSession, request) -> TrustedDevice:
    """Inside the TOTP step's transaction (the account row held), right after the code was confirmed: a new device for
    TRUSTED_DEVICE_DAYS from now, the session attached to it, its cookie queued."""
    now = timezone.now()
    live = TrustedDevice.objects.for_user(user, SELF).live()
    overflow = max(0, live.count() - MAX_TRUSTED_DEVICES + 1)
    for old in live.order_by("last_used_at")[:overflow]:
        revoke_device(old, "limit", request, actor=audit.SYSTEM)
    secret = _new_secret()
    ip = client_ip(request)
    label = device_label(request.META.get("HTTP_USER_AGENT", ""))
    device = TrustedDevice.objects.create(
        user=user,
        secret_hash=vault.keyed_digest("trusted-device", secret),
        label=label,
        first_ip=ip,
        last_ip=ip,
        expires_at=now + timedelta(days=_conf("TRUSTED_DEVICE_DAYS")),
        roles_version=user.roles_version,
        ip_prefix=ip_prefix(ip),
        ua_family=label,
        notice_day=timezone.localdate(now),  # this sign-in's own notice is the one of today
        notice_prefix=ip_prefix(ip),
    )
    UserSession.objects.for_user(user, SELF).filter(pk=session.pk).update(device=device)
    session.device = device
    request.new_device_cookie = f"{user.pk.hex}.{device.pk.hex}.{secret}"
    _record(
        "auth.device_trusted",
        request,
        user=user,
        details={"device_id": str(device.pk), "label": label, "days": _conf("TRUSTED_DEVICE_DAYS")},
    )
    return device


def _end_device_sessions(user: StaffUser, device_ids: list, request, actor) -> int:
    """Lock order step 3: ends every live session signed in on these devices (the account row is held)."""
    sessions = UserSession.objects.for_user(user, SELF).filter(device_id__in=device_ids, revoked_at__isnull=True)
    ids = _ordered_lock(sessions)
    if not ids:
        return 0
    count = (
        UserSession.objects.for_user(user, SELF)
        .filter(pk__in=ids)
        .update(revoked_at=timezone.now(), revoked_reason=DEVICE_SESSION_REASON)
    )
    _record(
        "auth.session_revoked",
        request,
        user=user,
        actor=actor,
        details={"reason": DEVICE_SESSION_REASON, "count": count},
    )
    return count


def revoke_device(device: TrustedDevice, reason: str, request=None, *, actor=_SELF_SERVICE) -> bool:
    """Revokes one device and ends every session signed in on it. The account row is taken first, so a re-creation of
    a session from this device (which holds that row) either finished before (its session is ended here) or comes
    after and finds the device revoked. False when it was already revoked."""
    actor = device.user if actor is _SELF_SERVICE else actor
    with transaction.atomic(), audit.batch():
        user = locked_account(device.user_id, ACTIVE, INVITED, INACTIVE)  # step 1
        _end_device_sessions(user, [device.pk], request, actor)  # step 3
        owned = TrustedDevice.objects.for_user(user, SELF).filter(pk=device.pk, revoked_at__isnull=True)
        if not _ordered_lock(owned):  # last
            return False
        owned.update(revoked_at=timezone.now(), revoked_reason=reason)
        _record(
            "auth.device_revoked",
            request,
            user=user,
            actor=actor,
            details={"device_id": str(device.pk), "reason": reason},
        )
    return True


def revoke_devices(user: StaffUser, reason: str, request=None, *, actor=audit.SYSTEM) -> int:
    """Revokes every device of ``user`` and ends their sessions, in the caller's transaction or its own. Called for a
    password change, a TOTP reset or a new enrolment, a deactivation, a re-invitation, the use of a recovery code and
    the loss of a dangerous permission, and by the person or an admin for "revoke all". The account row is taken first
    (a no-op when the caller holds it), so the set of devices cannot grow meanwhile."""
    with transaction.atomic(), audit.batch():
        user = locked_account(user.pk, ACTIVE, INVITED, INACTIVE)  # step 1
        owned = TrustedDevice.objects.for_user(user, SELF).filter(revoked_at__isnull=True)
        device_ids = list(owned.order_by("pk").values_list("pk", flat=True))
        if not device_ids:
            return 0
        _end_device_sessions(user, device_ids, request, actor)  # step 3
        ids = _ordered_lock(owned.filter(pk__in=device_ids))  # last
        count = (
            TrustedDevice.objects.for_user(user, SELF)
            .filter(pk__in=ids)
            .update(revoked_at=timezone.now(), revoked_reason=reason)
        )
        _record("auth.devices_revoked", request, user=user, actor=actor, details={"reason": reason, "count": count})
    return count


def resume_from_device(request) -> UserSession | None:
    """Called by the middleware when the request has no live session: a fresh full session from a valid trusted-device
    cookie, with no password and no code (see THE RULE above), or None. Fails closed: anything not proven valid gives
    None, and the cookie is cleared unless only the address lockout refused it (the device stays usable once that
    ends)."""
    if _resume_throttled(request):  # before any lock: an address that keeps failing is refused outright
        _log_only("auth.device_resume.refused", request, cleared=False, throttled=True)
        return None
    parsed = _device_cookie(request)
    if parsed is None:
        if request.COOKIES.get(settings.TRUSTED_DEVICE_COOKIE_NAME):
            _count_resume_failure(request)
            _forget_device_cookie(request)
        return None
    with transaction.atomic(), audit.batch():
        session, forget = _resume(request, *parsed)
    if session is None:
        _log_only("auth.device_resume.refused", request, cleared=forget)
        if forget:
            _count_resume_failure(request)
            _forget_device_cookie(request)
    return session


def _resume_failure_key(request) -> str:
    return f"accounts:device-resume-failures:{lockout_network(client_ip(request))}"


def _resume_throttled(request) -> bool:
    return (cache.get(_resume_failure_key(request)) or 0) >= RESUME_FAILURES_PER_MINUTE


def _count_resume_failure(request) -> None:
    key = _resume_failure_key(request)
    if not cache.add(key, 1, timeout=60):
        try:
            cache.incr(key)
        except ValueError:  # expired in between
            cache.add(key, 1, timeout=60)


def _resume(request, user_id, device_id, secret: str) -> tuple[UserSession | None, bool]:
    """Inside resume_from_device's transaction: ``(session, False)``, or ``(None, forget the cookie)``."""
    try:
        user = locked_account(user_id)  # step 1, active only: a deactivation that committed first refuses this
    except (AccountStateError, StaffUser.DoesNotExist):
        return None, True
    if user.enrolment_link_required or not user.has_totp:
        return None, True
    now = timezone.now()
    device = TrustedDevice.objects.for_user(user, SELF).filter(pk=device_id).first()
    if device is None or not vault.verify_digest("trusted-device", secret, device.secret_hash):
        register_failure(user, request)  # a forged or guessed cookie counts like a wrong password (the lockout)
        return None, True
    if device.revoked_at is not None or device.expires_at <= now:
        return None, True
    if device.roles_version != user.roles_version:  # the role set changed since it was trusted: never again
        revoke_device(device, "roles_changed", request, actor=audit.SYSTEM)
        return None, True
    if device_label(request.META.get("HTTP_USER_AGENT", "")) != device.ua_family:  # another browser or system
        revoke_device(device, "ua_changed", request, actor=audit.SYSTEM)
        return None, True
    if _is_locked(user, request):
        return None, False
    # The device row, locked and checked again as it is NOW (last in the lock order). Every revocation holds the
    # account row first, which this transaction holds, so none can commit between this check and the commit.
    live = TrustedDevice.objects.for_user(user, SELF).filter(
        pk=device.pk, revoked_at__isnull=True, expires_at__gt=now, roles_version=user.roles_version
    )
    if not _ordered_lock(live):
        return None, True
    network = ip_prefix(client_ip(request))
    session = create_session(
        user,
        request,
        Stage.FULL,
        device=device,
        mfa_at=now,  # the moment of this sign-in (the code itself was typed when the device was trusted)
        sign_in_network=_network(request),
        ip_change_pending=network != device.ip_prefix,  # another network than the code's: step-up before a write
    )
    today = timezone.localdate(now)
    # The new-sign-in notice: at most once a day per device, and once a day per network other than the device's own.
    notify_now = device.notice_day != today or (network != device.ip_prefix and network != device.notice_prefix)
    notice = {"notice_day": today, "notice_prefix": network} if notify_now else {}
    live.update(last_used_at=now, last_ip=client_ip(request), **notice)
    if notify_now:
        _queue_session_notice(session)
    StaffUser.objects.for_user(user, SELF).update(last_login=now)
    _record("auth.signed_in", request, user=user, details={"via": "trusted_device", "device_id": str(device.pk)})
    return session, False


# --- TOTP ----------------------------------------------------------------------------------------------------------

_USER_TOTP = ("accounts_staffuser", "totp_secret")
_SESSION_TOTP = ("accounts_usersession", "pending_totp_secret")


def _user_secret(user: StaffUser) -> bytes | None:
    if not user.has_totp:
        return None
    value = vault.EncryptedValue(
        user.totp_key_version or 0, user.totp_nonce, user.totp_ciphertext, user.totp_fingerprint
    )
    try:
        return vault.decrypt(value, table=_USER_TOTP[0], row_id=str(user.pk), field=_USER_TOTP[1])
    except vault.DecryptionError:
        return None


def verify_user_totp(user: StaffUser, code: str) -> bool:
    """A valid code for the user's confirmed seed, at a step later than the last one used (replay refused). The
    step is claimed with a conditional update, so two requests with the same code cannot both succeed."""
    secret = _user_secret(user)
    if secret is None:
        return False
    user.refresh_from_db(fields=["last_totp_step"])
    step = totp.matching_step(secret, code, after_step=user.last_totp_step)
    if step is None:
        return False
    claimed = (
        # guard: unscoped-ok: claims the TOTP step on the account row this function was given
        StaffUser.objects.filter(pk=user.pk)
        .filter(Q(last_totp_step__isnull=True) | Q(last_totp_step__lt=step))
        .update(last_totp_step=step)
    )
    user.last_totp_step = step if claimed else user.last_totp_step
    return bool(claimed)


def _mfa_failure(session: UserSession, request, step: str) -> None:
    # guard: unscoped-ok: a write on the session row of this request (lock order: the session, then the address lock)
    UserSession.objects.filter(pk=session.pk).update(mfa_failures=F("mfa_failures") + 1)
    register_failure(session.user, request)
    session.refresh_from_db(fields=["mfa_failures"])
    _log_only("auth.login.failed", request, user=session.user, step=step)
    if session.mfa_failures >= _conf("MFA_MAX_FAILURES_PER_SESSION"):
        revoke(session, "too_many_failures", request)
        _set_cookie(request, None)


def verify_mfa(
    session: UserSession, request, *, code: str = "", recovery_code: str = "", trust_this_device: bool = False
) -> str | None:
    """Step 2, on an ``mfa_pending`` session. Returns the next stage (``full``, or ``enrolment`` after a recovery
    code) or None. Lock order: the account row first, then this session, then the recovery code or the address lock;
    a deactivation takes the account row first too, so neither holds a row the other is already waiting on. The
    audit events (a lockout, a revoked session, the sign-in) are appended when the transaction's work is done."""
    with transaction.atomic(), audit.batch():
        return _verify_mfa(
            session, request, code=code, recovery_code=recovery_code, trust_this_device=trust_this_device
        )


def _verify_mfa(
    session: UserSession, request, *, code: str, recovery_code: str, trust_this_device: bool = False
) -> str | None:
    try:
        user = locked_account(session.user_id)  # step 1: a deactivation that committed first refuses this
    except AccountStateError:
        return None
    # guard: unscoped-ok: the session row of this request (step 3), refused if it was revoked meanwhile
    if not _ordered_lock(UserSession.objects.filter(pk=session.pk, revoked_at__isnull=True)):
        return None
    session.user = user
    if session.stage != Stage.MFA_PENDING or _is_locked(user, request):
        _mfa_failure(session, request, "totp")
        return None
    if recovery_code:
        if not use_recovery_code(user, recovery_code):
            _mfa_failure(session, request, "recovery_code")
            return None
        suspended_until = _suspend_dangerous(user, hours=_conf("RECOVERY_CODE_SUSPENSION_HOURS"))
        revoke_devices(user, "recovery_code", request)  # a recovery code was needed: nothing stays trusted
        if not rotate(session, request, stage=Stage.ENROLMENT, via_recovery_code=True, mfa_at=timezone.now()):
            return None
        _record("auth.recovery_code_used", request, user=user, details={"dangerous_suspended_until": suspended_until})
        notify.email_user(
            user,
            "A recovery code was used",
            "A recovery code was used to sign in to your account. You must enrol a new authenticator; dangerous "
            "permissions are suspended for 24 hours. If this was not you, contact an Owner at once.",
            ar=Ar(
                "اتستخدم كود استرداد",
                "اتستخدم كود استرداد للدخول على حسابك. لازم تسجل تطبيق مصادقة جديد، والصلاحيات الخطيرة موقوفة 24 "
                "ساعة. لو مش إنت، كلم مالك النظام فورًا.",
            ),
        )
        notify.owners(
            f"Recovery code used by {user.email}",
            "Dangerous permissions are suspended for 24 hours.",
            ar=Ar(f"كود استرداد اتستخدم: {user.email}", "الصلاحيات الخطيرة للحساب موقوفة 24 ساعة."),
        )
        return Stage.ENROLMENT
    if not verify_user_totp(user, code):
        _mfa_failure(session, request, "totp")
        return None
    if not rotate(session, request, stage=Stage.FULL, mfa_at=timezone.now(), sign_in_network=_network(request)):
        return None
    _clear_failures(user, request)
    _queue_session_notice(session)
    # guard: unscoped-ok: a write on the account row that just signed in
    StaffUser.objects.filter(pk=user.pk).update(last_login=timezone.now())
    _record("auth.signed_in", request, user=user, details={"via": "totp"})
    device = _presented_device(user, request)
    if device is not None:  # already a trusted browser (say its address was locked a while): the code was typed here
        _attach_device(user, session, device, request)
    elif trust_this_device:  # "Keep me signed in on this device for 30 days"
        trust_device(user, session, request)
    return Stage.FULL


def record_new_session_email(session: UserSession) -> None:
    """Called by the worker once the new-sign-in notice was handed to the mail backend."""
    _record("auth.new_session_email_sent", user=session.user, actor=audit.SYSTEM)


def _queue_session_notice(session: UserSession) -> None:
    from .tasks import send_new_session_email

    def enqueue():
        try:
            send_new_session_email.delay(str(session.pk))
        except Exception:
            logging.getLogger(__name__).error("Could not queue new-session email")

    transaction.on_commit(enqueue)


def _suspend_dangerous(user: StaffUser, *, hours: int):
    """Suspends the user's dangerous permissions until now + ``hours`` (never shortens a longer suspension). When it
    ends, beat sends the "dangerous permissions are back" notice (``announce_returned_permissions``)."""
    until = timezone.now() + timedelta(hours=hours)
    if user.dangerous_suspended_until is None or user.dangerous_suspended_until < until:
        # guard: unscoped-ok: a write on the account row this function was given (suspension)
        StaffUser.objects.filter(pk=user.pk).update(
            dangerous_suspended_until=until, dangerous_return_notice_pending=True
        )
        user.dangerous_suspended_until = until
        user.dangerous_return_notice_pending = True
    return user.dangerous_suspended_until


def qr_matrix(uri: str) -> list[str]:
    """The QR code as rows of "0"/"1" (with a quiet zone): the SPA draws it as SVG; no image, no inline HTML."""
    qr = segno.make(uri, error="m")
    return ["".join("1" if cell else "0" for cell in row) for row in qr.matrix_iter(border=4)]


def start_enrolment(session: UserSession) -> dict:
    """A new seed for this enrolment session, stored encrypted on the session; its provisioning URI is returned
    this once. Starting again replaces it. The user's confirmed seed (if any) is untouched until confirmation. The seed
    is written under the account row lock (the account still active or invited) and only onto the session while it is
    a live enrolment session (one conditional update): a deactivation that committed first leaves nothing here, and
    one that comes later clears it."""
    secret = totp.new_secret()
    value = vault.encrypt(secret, table=_SESSION_TOTP[0], row_id=str(session.pk), field=_SESSION_TOTP[1])
    with transaction.atomic():
        try:
            locked_account(session.user_id, ACTIVE, INVITED)  # step 1
        except AccountStateError as exc:
            raise SessionEnded from exc
        # guard: unscoped-ok: a conditional write on the live enrolment session row of this request (step 3)
        written = UserSession.objects.filter(pk=session.pk, stage=Stage.ENROLMENT, revoked_at__isnull=True).update(
            pending_totp_key_version=value.key_version,
            pending_totp_nonce=value.nonce,
            pending_totp_ciphertext=value.ciphertext,
        )
        if not written:
            raise SessionEnded
    uri = totp.provisioning_uri(secret, session.user.email)
    return {"otpauth_uri": uri, "qr": qr_matrix(uri)}


def confirm_enrolment(session: UserSession, code: str, request) -> list[str] | None:
    """Confirms the pending seed with a code from the authenticator. On success: the seed moves to the user
    (re-encrypted for the user's row), new recovery codes are issued (returned once), every other session of the
    user is revoked, and this session becomes full (rotated)."""
    session.refresh_from_db()
    if session.stage != Stage.ENROLMENT or session.pending_totp_ciphertext is None:
        return None
    pending = vault.EncryptedValue(
        session.pending_totp_key_version, session.pending_totp_nonce, session.pending_totp_ciphertext, ""
    )
    try:
        secret = vault.decrypt(pending, table=_SESSION_TOTP[0], row_id=str(session.pk), field=_SESSION_TOTP[1])
    except vault.DecryptionError:
        return None
    step = totp.matching_step(secret, code)
    if step is None:
        _mfa_failure(session, request, "enrolment")
        return None
    user = session.user
    value = vault.encrypt(secret, table=_USER_TOTP[0], row_id=str(user.pk), field=_USER_TOTP[1])
    activation = None
    with transaction.atomic(), audit.batch():
        # Lock order step 1: the account row, before its roles, sessions, codes and address locks. A deactivation or
        # cancellation that committed first is seen here, and one that comes later waits for this commit and then
        # revokes the session made here.
        try:
            locked_account(user.pk, ACTIVE, INVITED)
        except AccountStateError:
            return None
        # guard: unscoped-ok: a write on the account row that owns this enrolment session
        StaffUser.objects.filter(pk=user.pk, is_active=True).update(
            totp_key_version=value.key_version,
            totp_nonce=value.nonce,
            totp_ciphertext=value.ciphertext,
            totp_fingerprint=value.fingerprint,
            totp_confirmed_at=timezone.now(),
            last_totp_step=step,
            enrolment_link_required=False,
            last_login=timezone.now(),
        )
        user.refresh_from_db()
        if user.activated_at is None:
            activation = _activate(user, request, session)  # step 2: its role assignments
        lock_sessions(user.pk)  # step 3: every session of the account, by ascending id
        revoke_all(user, "totp_enrolled", request, keep=session)
        revoke_devices(user, "totp_enrolled", request)  # a new authenticator: nothing stays trusted
        if not rotate(
            session,
            request,
            stage=Stage.FULL,
            sign_in_network=_network(request),
            mfa_at=timezone.now(),
            pending_totp_nonce=None,
            pending_totp_ciphertext=None,
        ):
            transaction.set_rollback(True)  # revoked meanwhile: keep the earlier seed and codes
            return None
        codes = generate_recovery_codes(user)  # step 4: recovery codes, then address locks
        _clear_failures(user)
        _record(
            "auth.mfa_enrolled",
            request,
            user=user,
            details={"after_recovery": session.via_recovery_code, "via_invitation": activation is not None},
        )
    _queue_session_notice(session)
    if activation is not None:
        _announce_activation(user, activation)
    notify.email_user(
        user,
        "New authenticator enrolled",
        "A new authenticator app was enrolled for your account and your other sessions were signed out.",
        ar=Ar("اتسجل تطبيق مصادقة جديد", "اتسجل تطبيق مصادقة جديد لحسابك وكل الجلسات التانية اتقفلت."),
    )
    return codes


def _activate(user: StaffUser, request, session: UserSession) -> dict:
    """Inside confirm_enrolment's transaction, under the account row lock: the invited account becomes active now,
    and every dangerous permission its roles hold starts its 24 h wait from this moment (rbac)."""
    from rbac import services as rbac  # rbac depends on accounts; imported here to keep the import graph acyclic

    now = timezone.now()
    # guard: unscoped-ok: a conditional write on the locked account row (activation happens once)
    StaffUser.objects.filter(pk=user.pk, is_active=True, activated_at__isnull=True).update(activated_at=now)
    user.activated_at = now
    waits = rbac.start_waits_on_activation(user, now)
    _record("users.activated", request, user=user, details=waits)  # inside confirm_enrolment's audit.batch()
    return waits


def _announce_activation(user: StaffUser, waits: dict) -> None:
    """All Owners are told when an account that holds a dangerous permission is activated (rule 6): the wait runs
    from now. The subject is fixed text; the address is in the body only."""
    if waits.get("dangerous"):
        notify.owners(
            "Staff account activated with dangerous permissions",
            f"Account: {user.email}\nDangerous permissions: {', '.join(waits['dangerous'])}\n"
            f"Effective from (UTC): {waits['dangerous_effective_at']}",
            ar=Ar(
                "حساب جديد بصلاحيات خطيرة اتفعّل",
                f"الحساب: {user.email}\nالصلاحيات الخطيرة: {', '.join(waits['dangerous'])}\n"
                f"تبدأ من (UTC): {mail_ar.ltr(waits['dangerous_effective_at'])}",
            ),
        )


# --- recovery codes -------------------------------------------------------------------------------------------------


def normalize_recovery_code(value: str) -> str:
    return "".join((value or "").upper().split()).replace("-", "").translate(_RECOVERY_TRANSLATE)


def _format_recovery_code(raw: str) -> str:
    return f"{raw[:5]}-{raw[5:]}"


def generate_recovery_codes(user: StaffUser) -> list[str]:
    """10 new codes; the old set stops working. Only keyed digests are stored; the plaintext is returned once."""
    raw_codes = [
        "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_CODE_LENGTH))
        for _ in range(RECOVERY_CODE_COUNT)
    ]
    with transaction.atomic():
        _delete_recovery_codes(user)
        RecoveryCode.objects.bulk_create(
            RecoveryCode(user=user, code_hmac=vault.keyed_digest("recovery-code", raw)) for raw in raw_codes
        )
    return [_format_recovery_code(raw) for raw in raw_codes]


def _delete_recovery_codes(user: StaffUser) -> int:
    """Inside the caller's transaction, under the account row lock: lock order step 4, by ascending id."""
    # guard: unscoped-ok: the recovery codes of the account row the caller holds
    ids = _ordered_lock(RecoveryCode.objects.filter(user=user))
    # guard: unscoped-ok: the recovery code rows locked just above
    return RecoveryCode.objects.filter(pk__in=ids).delete()[0]


def use_recovery_code(user: StaffUser, value: str) -> bool:
    """Consumes one unused code. Every unused code is compared (constant time), so timing says nothing about which
    matched; the code is claimed with a conditional update, so it works once even under concurrency."""
    normalized = normalize_recovery_code(value)
    if len(normalized) != RECOVERY_CODE_LENGTH:  # guard: not-a-secret: compares a length with a constant
        return False
    match = None
    # guard: unscoped-ok: compares the given user's own unused codes in constant time
    for row in RecoveryCode.objects.filter(user=user, used_at__isnull=True):
        if vault.verify_digest("recovery-code", normalized, row.code_hmac):
            match = row
    if match is None:
        return False
    # guard: unscoped-ok: claims the matched code row once
    return bool(RecoveryCode.objects.filter(pk=match.pk, used_at__isnull=True).update(used_at=timezone.now()))


def regenerate_recovery_codes(user: StaffUser, request) -> list[str]:
    """New codes for the signed-in user, written under the account row lock while the account is active and the
    request's session is live: a deactivation that committed after this request was admitted leaves none."""
    with transaction.atomic():
        try:
            user = locked_account(user.pk)  # step 1
        except AccountStateError as exc:
            raise SessionEnded from exc
        require_live_session(getattr(request, "staff_session", None), user)  # step 3
        codes = generate_recovery_codes(user)  # step 4
        _record("auth.recovery_codes_regenerated", request, user=user)
    notify.email_user(
        user,
        "Recovery codes replaced",
        "Your recovery codes were replaced; the old ones no longer work.",
        ar=Ar("أكواد الاسترداد اتغيرت", "أكواد الاسترداد بتاعتك اتغيرت، والقديمة مبقتش شغالة."),
    )
    return codes


# --- step-up ---------------------------------------------------------------------------------------------------------


def step_up(session: UserSession, purpose: str, code: str, request) -> bool:
    """A fresh TOTP on a full session gives a proof for one purpose, valid STEP_UP_SECONDS and used once. The
    session key rotates. Any successful step-up also clears a pending IP-change confirmation."""
    if session.stage != Stage.FULL or purpose not in STEP_UP_PURPOSES:
        return False
    if _is_locked(session.user, request) or not verify_user_totp(session.user, code):
        register_failure(session.user, request)
        # a failure of an authenticated, privileged step: recorded in its own short transaction
        _record("auth.step_up", request, user=session.user, outcome=audit.REFUSED, details={"purpose": purpose})
        return False
    _clear_failures(session.user, request)
    proof = {} if purpose == IP_CHANGED_PURPOSE else {"step_up_at": timezone.now(), "step_up_purpose": purpose}
    with transaction.atomic():
        if not rotate(session, request, ip_change_pending=False, **proof):
            return False
        if session.device_id is not None:  # a code was typed on this trusted device, on this network
            TrustedDevice.objects.for_user(session.user, SELF).filter(
                pk=session.device_id, revoked_at__isnull=True
            ).update(ip_prefix=session.ip_prefix)
        _record("auth.step_up", request, user=session.user, details={"purpose": purpose})
    return True


def require_step_up(session: UserSession | None, purpose: str) -> None:
    """Consumes a step-up proof for ``purpose`` or raises ``403 step_up_required``. For services that decide only
    after validation whether a step-up is needed (a dangerous grant); call it last, inside the write's transaction."""
    if purpose not in STEP_UP_PURPOSES:
        raise ValueError(f"unknown step-up purpose {purpose!r}")
    if session is None or not consume_step_up(session, purpose):
        raise StepUpRequired(purpose)


def take_step_up(session: UserSession | None, purpose: str):
    """Like ``require_step_up``, and returns when the proof was taken: a features signing request records it, and the
    signer checks that it was fresh when the request was made (decision 36, design/signer.md §4)."""
    if purpose not in STEP_UP_PURPOSES:
        raise ValueError(f"unknown step-up purpose {purpose!r}")
    if session is None:
        raise StepUpRequired(purpose)
    fresh_after = timezone.now() - timedelta(seconds=_conf("STEP_UP_SECONDS"))
    # guard: unscoped-ok: reads the proof on the session row of this request
    live = UserSession.objects.filter(pk=session.pk, revoked_at__isnull=True)
    taken = (
        live.filter(step_up_purpose=purpose, step_up_at__gt=fresh_after).values_list("step_up_at", flat=True).first()
    )
    # consumes that same proof: a concurrent use of it updates nothing here
    if taken is None or not live.filter(step_up_purpose=purpose, step_up_at=taken).update(
        step_up_purpose="", step_up_at=None
    ):
        raise StepUpRequired(purpose)
    return taken


def consume_step_up(session: UserSession, purpose: str) -> bool:
    """True once per proof: the proof must name ``purpose`` and be younger than STEP_UP_SECONDS."""
    fresh_after = timezone.now() - timedelta(seconds=_conf("STEP_UP_SECONDS"))
    # guard: unscoped-ok: consumes the proof on the session row of this request
    consumed = UserSession.objects.filter(
        pk=session.pk, revoked_at__isnull=True, step_up_purpose=purpose, step_up_at__gt=fresh_after
    ).update(step_up_purpose="", step_up_at=None)
    return bool(consumed)


# --- single-use links (password reset, enrolment) --------------------------------------------------------------------

_LINK_PATHS = {
    AccountLink.Purpose.PASSWORD_RESET: "reset-password",
    AccountLink.Purpose.HOST_PASSWORD: "reset-password",
    AccountLink.Purpose.ENROLMENT: "enrol",
}


def create_link(user: StaffUser, purpose: str, *, created_by: StaffUser | None = None) -> str:
    """A single-use link valid LINK_SECONDS; earlier unused links of the same purpose stop working. The token is in
    the URL fragment, so it never reaches a server log or a Referer header. A primitive: every caller holds the account
    row (``locked_account``) first, and the guard test checks that."""
    secret = _new_secret()
    with transaction.atomic():
        # guard: unscoped-ok: supersedes the given user's earlier links (nothing is shown); step 4, by ascending id
        ids = _ordered_lock(AccountLink.objects.filter(user=user, purpose=purpose, used_at__isnull=True))
        # guard: unscoped-ok: the link rows locked just above
        AccountLink.objects.filter(pk__in=ids).update(used_at=timezone.now())
        link = AccountLink.objects.create(
            user=user,
            purpose=purpose,
            token_hmac=vault.keyed_digest("account-link", secret),
            expires_at=timezone.now() + timedelta(seconds=_conf("LINK_SECONDS")),
            created_by=created_by,
        )
    return f"{settings.PUBLIC_BASE_URL}/{_LINK_PATHS[purpose]}#token={link.pk.hex}.{secret}"


def _valid_link(token: str, purposes: set[str]) -> AccountLink | None:
    parsed = _split_token(token)
    if parsed is None:
        return None
    ident, secret = parsed
    # guard: unscoped-ok: link redemption itself: finds the link named by the token, then checks its secret
    link = AccountLink.objects.select_related("user").filter(pk=ident).first()
    if link is None or not vault.verify_digest("account-link", secret, link.token_hmac):
        return None
    if link.purpose not in purposes or link.used_at is not None or link.expires_at <= timezone.now():
        return None
    if link.attempts >= _conf("LINK_MAX_ATTEMPTS"):
        return None
    if not link.user.is_active:
        return None
    return link


def _reserve_attempt(link: AccountLink) -> bool:
    """Every credential check made with a link is preceded by this ONE conditional update: it takes one of the
    link's LINK_MAX_ATTEMPTS and requires the link unused, not expired and under the budget, so no request, path,
    network or interleaving gets more checks than the budget. While any address of the account is locked the same
    statement also spends the link (SECURITY §5.3), before the check. Returns whether it spent the link; raises
    LinkError when no attempt is left."""
    now = timezone.now()
    locked = LoginLock.objects.for_user(link.user, SELF).filter(locked_until__gt=now).exists()
    fields = {"attempts": F("attempts") + 1, **({"used_at": now} if locked else {})}
    # guard: unscoped-ok: reserves an attempt on the link row being redeemed
    taken = AccountLink.objects.filter(
        pk=link.pk, used_at__isnull=True, expires_at__gt=now, attempts__lt=_conf("LINK_MAX_ATTEMPTS")
    ).update(**fields)
    if not taken:
        raise LinkError
    return locked


def _claim_link(link: AccountLink) -> bool:
    """Marks the link used after a successful check made under an attempt this request already reserved
    (``_reserve_attempt``): one conditional update, unused and not expired at that moment."""
    now = timezone.now()
    # guard: unscoped-ok: claims the link row once
    return bool(AccountLink.objects.filter(pk=link.pk, used_at__isnull=True, expires_at__gt=now).update(used_at=now))


def _link_failure(link: AccountLink, request, action: str, step: str, spent: bool) -> None:
    """A failed code, password or email has already used one of the link's attempts (``_reserve_attempt``); it also
    counts against the address."""
    if not spent:
        register_failure(link.user, request)
    _log_only(action, request, user=link.user, step=step)


def request_password_reset(email: str, request) -> None:
    """Always the same answer and the same work: one lookup and one queued task, with a random id when the email is
    unknown, so neither the response nor its timing reveals whether the account exists."""
    from .tasks import send_password_reset

    user = _find_user(email)
    eligible = user is not None and user.is_active and user.has_totp
    send_password_reset.delay(str(user.pk if eligible else uuid.uuid4()))
    # Recorded by the worker when the email is made (send_password_reset_email), never here: the answer and its
    # timing must not depend on whether the account exists, and an unknown address writes nothing.


def send_password_reset_email(user_id: str) -> None:
    """The worker: the link is made under the account row lock while the account is active (a deactivation that
    committed after the request leaves no link) and emailed after the commit."""
    with transaction.atomic():
        try:
            user = locked_account(user_id)  # Celery task by id: the account the reset was requested for
        except (AccountStateError, StaffUser.DoesNotExist, ValueError):
            return
        if not user.has_totp:
            return
        url = create_link(user, AccountLink.Purpose.PASSWORD_RESET)
        _record("auth.password_reset_requested", user=user, actor=None)
    notify.email_user(
        user,
        "Reset your password",
        "Open this link within 30 minutes to choose a new password. You will need your authenticator code.\n\n"
        f"{url}\n\n"
        "If you did not ask for this, ignore this email.",
        kind="Password reset",
        expires_in="30 minutes",
        ar=Ar(
            "غيّر كلمة السر",
            "افتح الرابط ده خلال 30 دقيقة واختار كلمة سر جديدة. هتحتاج كود تطبيق المصادقة.\n\n"
            f"{url}\n\n"
            "لو ما طلبتش ده، تجاهل الإيميل.",
        ),
    )


class LinkError(Exception):
    """The link, the code or the credentials are not valid. One message for every cause."""


def reset_password(token: str, new_password: str, code: str, request) -> StaffUser:
    """Sets a new password from a reset link: an emailed link also needs a TOTP code; a host link (recover_owner)
    does not, because the TOTP was just cleared on the host. Every session of the user is revoked. As in
    ``accept_invitation``, the password rules that do not read the account are answered first without using an
    attempt; the rules that read it (similarity to the address) only after the attempt is reserved and the TOTP
    checked, so a link holder without the authenticator learns nothing about the address."""
    link = _valid_link(token, {AccountLink.Purpose.PASSWORD_RESET, AccountLink.Purpose.HOST_PASSWORD})
    if link is None:
        raise LinkError
    user = link.user
    validate_password(new_password)  # account-independent rules only (no user): no attempt used
    spent = _reserve_attempt(link)
    emailed = link.purpose == AccountLink.Purpose.PASSWORD_RESET  # guard: not-a-secret: compares a purpose enum
    if emailed and not verify_user_totp(user, code):
        _link_failure(link, request, "auth.password_reset.failed", "totp", spent)
        raise LinkError
    validate_password(new_password, user)  # the rules that read the account: the TOTP is proven, the attempt spent
    encoded = make_password(new_password)  # hashed before the row lock, never under it
    with transaction.atomic(), audit.batch():
        # Lock order: the account row first (a sign-in that verified the old hash sees the change and fails), then
        # its sessions, then its link and address locks, as a deactivation takes them.
        try:
            user = locked_account(user.pk)
        except AccountStateError as exc:
            raise LinkError from exc
        lock_sessions(user.pk)
        if not spent and not _claim_link(link):
            raise LinkError
        user.password, user._password = encoded, new_password  # as set_password, without hashing under the lock
        user.save(update_fields=["password", "updated_at"])
        revoke_all(user, "password_changed", request)
        _clear_failures(user)
        revoke_devices(user, "password_changed", request)  # last credential table
        _record("auth.password_reset_completed", request, user=user, actor=None, details={"via": link.purpose})
    notify.email_user(
        user,
        "Password changed",
        "Your password was changed and all your sessions were signed out.",
        ar=Ar("كلمة السر اتغيرت", "كلمة السر اتغيرت وكل جلساتك اتقفلت."),
    )
    return user


def redeem_enrolment_link(token: str, email: str, password: str, request) -> UserSession:
    """An enrolment link plus the account's email and password gives an ``enrolment`` session. The link alone is
    not enough, and neither is the password alone after a TOTP reset."""
    link = _valid_link(token, {AccountLink.Purpose.ENROLMENT})
    if link is None or link.user.activated_at is None:  # an invitation link is redeemed by accept_invitation
        _dummy_password_check(password)
        raise LinkError
    try:
        spent = _reserve_attempt(link)
    except LinkError:
        _dummy_password_check(password)
        raise
    user = link.user
    verified = user.password
    password_ok = check_password(password, verified)  # no lock held while hashing; no setter, so no hash write
    email_ok = constant_time_equals(user.email, StaffUserManager.normalize(email))
    if password_ok and email_ok:
        with transaction.atomic():
            current = _same_password(user.pk, verified)  # a reset in between fails this redemption
            if current is None:
                password_ok = False
            else:
                if not spent and not _claim_link(link):
                    raise LinkError
                user = current
                _clear_failures(user)  # the valid link lifts the lock (SECURITY §5.3)
                session = create_session(user, request, Stage.ENROLMENT, via_enrolment_link=True)
                _record("auth.enrolment_started", request, user=user)
    if not (password_ok and email_ok):
        _link_failure(link, request, "auth.enrolment_link.failed", "password", spent)
        raise LinkError
    return session


def accept_invitation(token: str, email: str, new_password: str, request) -> UserSession:
    """An invitation (or re-invitation) link plus the invited address and a new password gives an ``enrolment``
    session; the account becomes active only when that session confirms a TOTP (``confirm_enrolment``). The password
    rules that do not read the account (length, common, numeric) are answered first without using an attempt
    (SECURITY §5.1); then ONE conditional update reserves an attempt before anything that depends on the account: the
    address check, and only after it succeeds the rules that read the account (similarity to the address), so a link
    holder learns nothing about the address without spending an attempt. The new password is hashed with no lock
    held, and a short transaction locks the account row, confirms it is still the same invitation (active, not
    activated, the stored password unchanged: a resend, a cancellation or a deactivation in between fails this) and
    claims the link."""
    link = _valid_link(token, {AccountLink.Purpose.ENROLMENT})
    if link is None or link.user.activated_at is not None:
        _dummy_password_check(new_password)
        raise LinkError
    user = link.user
    validate_password(new_password)  # account-independent rules only (no user): no attempt used
    try:
        spent = _reserve_attempt(link)
    except LinkError:
        _dummy_password_check(new_password)
        raise
    if not constant_time_equals(user.email, StaffUserManager.normalize(email)):
        _dummy_password_check(new_password)
        _link_failure(link, request, "auth.invitation.failed", "email", spent)
        raise LinkError
    validate_password(new_password, user)  # the rules that read the account: the address is proven, the attempt spent
    stored = user.password
    encoded = make_password(new_password)  # hashed before the row lock, never under it
    with transaction.atomic():
        try:
            current = locked_account(user.pk, INVITED)
        except AccountStateError as exc:
            raise LinkError from exc
        # guard: not-a-secret: compares two stored (unusable) password values to detect a resend in between
        if current.password != stored:
            raise LinkError
        if not spent and not _claim_link(link):
            raise LinkError
        # guard: unscoped-ok: a write on the locked account row of this invitation
        StaffUser.objects.filter(pk=current.pk).update(password=encoded, updated_at=timezone.now())
        current.password = encoded
        _clear_failures(current)
        session = create_session(current, request, Stage.ENROLMENT, via_enrolment_link=True)
        _record("auth.invitation_accepted", request, user=current)
    return session


def send_invitation(user: StaffUser, url: str, *, again: bool = False) -> None:
    """The invitation email: fixed subject, plain text (with the panel's HTML layout as the alternative, the link as its
    button: core/email.py), and the one-time link as its only secret. No name, inviter or other free text from a
    request is put in it. Called after the commit that made the link."""
    notify.email_user(
        user,
        "You are invited to the control plane",
        ("A new invitation link was issued; earlier links no longer work.\n\n" if again else "")
        + "Open this link within 30 minutes, enter this email address, choose a password and enrol an "
        f"authenticator app:\n\n{url}\n\nIf you did not expect this, ignore this email.",
        kind="Staff invite",
        expires_in="30 minutes",
        ar=Ar(
            "دعوة للانضمام للوحة التحكم",
            ("اتعمل رابط دعوة جديد، والروابط القديمة مبقتش شغالة.\n\n" if again else "")
            + "افتح الرابط ده خلال 30 دقيقة، اكتب بريدك ده، اختار كلمة سر وسجل تطبيق مصادقة:\n\n"
            f"{url}\n\nلو ما كنتش منتظر الدعوة دي، تجاهل الإيميل.",
        ),
    )


# --- account lifecycle: the account rows are locked by the caller (rbac.staff, locked_account) ----------------------


def _drop_locks(user: StaffUser) -> None:
    # guard: unscoped-ok: the address locks of the locked account row (it may be inactive in memory); step 4, last
    ids = _ordered_lock(LoginLock.objects.filter(user=user))
    # guard: unscoped-ok: the address lock rows locked just above
    LoginLock.objects.filter(pk__in=ids).delete()


def _burn_links(user: StaffUser, now) -> int:
    # guard: unscoped-ok: every unspent link of the locked account row; step 4, by ascending id
    ids = _ordered_lock(AccountLink.objects.filter(user=user, used_at__isnull=True))
    # guard: unscoped-ok: the link rows locked just above
    return AccountLink.objects.filter(pk__in=ids).update(used_at=now)


def _revoke_and_clear(user: StaffUser, reason: str, request, now) -> int:
    """Every session revoked, and every step-up proof and pending TOTP seed cleared, revoked sessions included. Lock
    order step 3: the caller holds the account row; every session row is locked by ascending id first."""
    lock_sessions(user.pk)
    count = revoke_all(user, reason, request)
    # guard: unscoped-ok: clears proofs and pending seeds on every session of the locked account row
    UserSession.objects.filter(user=user).update(
        step_up_at=None, step_up_purpose="", pending_totp_nonce=None, pending_totp_ciphertext=None
    )
    return count


def close_account(user: StaffUser, reason: str, request=None) -> dict:
    """Deactivation (or a cancelled invitation), inside the caller's transaction and after the caller locked the
    account row (lock order step 1): the account is marked inactive with ONE conditional update, then every unspent
    link is burnt, every session revoked, every step-up proof and pending TOTP seed cleared, the recovery codes burnt
    and the address locks dropped. Any later sign-in, link, reset or session check refuses an inactive account. False
    in ``closed`` when the account was not active (nothing is changed)."""
    now = timezone.now()
    revoke_devices(user, reason, request)  # while the account still counts as active; a no-op when it is not
    # guard: unscoped-ok: a conditional write on the locked account row
    closed = StaffUser.objects.filter(pk=user.pk, is_active=True).update(
        is_active=False, dangerous_return_notice_pending=False, updated_at=now
    )
    if not closed:
        return {"closed": False}
    user.is_active = False
    sessions = _revoke_and_clear(user, reason, request, now)  # step 3, then step 4: links, codes, address locks
    links = _burn_links(user, now)
    _delete_recovery_codes(user)
    _drop_locks(user)
    return {"closed": True, "links_burnt": links, "sessions_revoked": sessions}


def reset_invitation(user: StaffUser, request=None) -> dict:
    """A resend, inside the caller's transaction and after the caller locked the row: everything the previous link
    could have produced stops working (links burnt, sessions revoked, a password chosen with it made unusable)."""
    now = timezone.now()
    # guard: unscoped-ok: a conditional write on the locked, invited account row
    StaffUser.objects.filter(pk=user.pk, is_active=True, activated_at__isnull=True).update(
        password=make_password(None), updated_at=now
    )
    sessions = _revoke_and_clear(user, "invitation_resent", request, now)
    links = _burn_links(user, now)
    _drop_locks(user)
    return {"links_burnt": links, "sessions_revoked": sessions}


def reopen_account(user: StaffUser, actor: StaffUser, request=None) -> bool:
    """Re-invitation of a deactivated account, inside the caller's transaction and after the caller locked the row:
    the account returns to the invited state with every credential wiped (password unusable, TOTP seed cleared,
    recovery codes burnt, links burnt, sessions revoked, waits and locks cleared). False if it was not inactive."""
    now = timezone.now()
    # guard: unscoped-ok: a conditional write on the locked account row
    reopened = StaffUser.objects.filter(pk=user.pk, is_active=False).update(
        is_active=True,
        activated_at=None,
        password=make_password(None),
        totp_key_version=None,
        totp_nonce=None,
        totp_ciphertext=None,
        totp_fingerprint="",
        totp_confirmed_at=None,
        last_totp_step=None,
        enrolment_link_required=True,
        dangerous_suspended_until=None,
        dangerous_return_notice_pending=False,
        invited_by=actor,
        invited_at=now,
        updated_at=now,
    )
    if not reopened:
        return False
    _revoke_and_clear(user, "reinvited", request, now)
    _burn_links(user, now)
    _delete_recovery_codes(user)
    _drop_locks(user)
    user.refresh_from_db()
    revoke_devices(user, "reinvited", request)
    return True


def email_taken(email: str) -> bool:
    # guard: unscoped-ok: a uniqueness check for an inviter who may list every staff user; no row is shown
    return StaffUser.objects.filter(email=StaffUserManager.normalize(email)).exists()


# --- Owner and host actions -------------------------------------------------------------------------------------------


def _clear_totp(user: StaffUser, request=None) -> None:
    """A primitive: the caller holds the account row (``locked_account``) and has revoked its sessions."""
    # guard: unscoped-ok: a write on the account row this function was given (TOTP reset)
    StaffUser.objects.filter(pk=user.pk).update(
        totp_key_version=None,
        totp_nonce=None,
        totp_ciphertext=None,
        totp_fingerprint="",
        totp_confirmed_at=None,
        last_totp_step=None,
        enrolment_link_required=True,
    )
    _delete_recovery_codes(user)  # step 4: codes, then address locks
    _clear_failures(user)
    user.refresh_from_db()
    revoke_devices(user, "totp_reset", request)


@audit.refusals("users.totp_reset", target_type="staff_user", target_arg="target")
def reset_totp(actor: StaffUser, target: StaffUser, reason: str, request) -> None:
    """An Owner resets another user's TOTP after verifying the person out of band (SECURITY §5.3): TOTP and codes
    cleared, sessions revoked, dangerous permissions suspended for TOTP_RESET_WAIT_HOURS, a single-use enrolment link
    emailed to the user, the other Owners notified. Everything is read again under the account rows (the actor's and
    the target's, by ascending id): the actor still an Owner with a live session, the target still active and still
    one the actor may act on, so a deactivation or a lost Owner role in between leaves no link behind."""
    from rbac import services as rbac  # see create_owner

    with transaction.atomic(), audit.batch():
        actor, target = rbac.lock_owner_action(actor, target, getattr(request, "staff_session", None))
        revoke_all(target, "totp_reset", request, actor=actor)  # step 3 (sessions locked by lock_owner_action)
        until = _suspend_dangerous(target, hours=_conf("TOTP_RESET_WAIT_HOURS"))
        url = create_link(target, AccountLink.Purpose.ENROLMENT, created_by=actor)  # step 4: link, codes, locks
        _clear_totp(target, request)
        _record(
            "users.totp_reset",
            request,
            user=target,
            actor=actor,
            details={"reason_given": bool(reason), "dangerous_suspended_until": until},  # the text: Owners' notice
        )
    notify.email_user(
        target,
        "Your authenticator was reset",
        f"An Owner reset your authenticator. Open this link within 30 minutes, sign in with your password and enrol "
        f"a new authenticator:\n\n{url}\n\nDangerous permissions return after the waiting period.",
        ar=Ar(
            "تطبيق المصادقة بتاعك اتمسح",
            "مالك النظام عمل إعادة ضبط للمصادقة. افتح الرابط خلال 30 دقيقة، ادخل بكلمة السر وسجل تطبيق جديد:\n\n"
            f"{url}\n\nالصلاحيات الخطيرة بترجع بعد فترة الانتظار.",
        ),
    )
    notify.owners(
        f"TOTP reset for {target.email}",
        f"Reset by {actor.email}. Reason: {reason}. Dangerous permissions suspended until {until.isoformat()}.",
        ar=Ar(
            f"إعادة ضبط مصادقة: {target.email}",
            f"بواسطة: {actor.email}\nالسبب: {reason}\nالصلاحيات الخطيرة موقوفة لحد: {mail_ar.ltr(until.isoformat())}",
        ),
        exclude=actor,
    )


class HostCommandError(Exception):
    pass


def create_owner(email: str, name: str, password: str) -> str:
    """The first Owner, created on the host, holding the Owner role. Refused if an active Owner exists."""
    from rbac import services as rbac  # rbac depends on accounts; imported here to keep the import graph acyclic

    if rbac.active_owner_exists():
        raise HostCommandError("an active Owner already exists")
    if _find_user(email) is not None:
        raise HostCommandError("a user with this email already exists")
    user = StaffUser(email=email, name=name, enrolment_link_required=True, activated_at=timezone.now())
    validate_password(password, user)
    user.set_password(password)
    with transaction.atomic(), audit.batch():
        user.save()
        locked_account(user.pk)  # step 1, then the Owner rows (step 2) and the link (step 4)
        rbac.make_owner_on_host(user)
        link = create_link(user, AccountLink.Purpose.ENROLMENT)
        _record("host.create_owner", user=user, actor=audit.HOST)
    notify.telegram("critical", f"First Owner created on the host: {user.email}")
    return link


def recover_owner(email: str, *, reset_password: bool) -> tuple[str, str | None]:
    """Last-Owner recovery on the host (SECURITY §5.3). Returns the enrolment link (and a password link); the caller
    prints them to the terminal only. Nothing secret is logged, emailed or sent to Telegram."""
    from rbac import services as rbac  # see create_owner

    user = _find_user(email)
    if user is None or not user.is_active or not rbac.holds_owner_role(user):
        raise HostCommandError("no active Owner with this email")
    others = rbac.active_owners().filter(totp_confirmed_at__isnull=False).exclude(pk=user.pk)
    if others.exists():
        raise HostCommandError("another active Owner with TOTP exists: they must reset this TOTP in the app")
    with transaction.atomic(), audit.batch():
        try:
            user = locked_account(user.pk)  # step 1
        except AccountStateError as exc:
            raise HostCommandError("no active Owner with this email") from exc
        lock_sessions(user.pk)
        revoke_all(user, "owner_recovered_on_host", actor=audit.HOST)  # step 3
        until = _suspend_dangerous(user, hours=48)
        enrol_url = create_link(user, AccountLink.Purpose.ENROLMENT)  # step 4: links, codes, address locks
        password_url = create_link(user, AccountLink.Purpose.HOST_PASSWORD) if reset_password else None
        _clear_totp(user)
        _record(
            "host.recover_owner",
            user=user,
            actor=audit.HOST,
            details={"sign_in_reset": reset_password, "dangerous_suspended_until": until},
        )
    notify.telegram("critical", f"Owner {user.email} was recovered on the host (recover_owner)")
    notify.email_user(
        user,
        "Your account was recovered on the host",
        "recover_owner was run for your account: your sessions were revoked and your authenticator cleared. The "
        "links were shown on the host terminal only. If this was not you, treat the host as compromised.",
        ar=Ar(
            "حسابك اترجع من على السيرفر",
            "اتشغل أمر recover_owner لحسابك: جلساتك اتلغت وتطبيق المصادقة اتمسح، والروابط ظهرت على السيرفر بس. "
            "لو مش إنت، اعتبر السيرفر مخترق.",
        ),
    )
    return enrol_url, password_url


@audit.refusals("users.dangerous_wait_cancelled", target_type="staff_user", target_arg="target")
def cancel_dangerous_wait(actor: StaffUser, target: StaffUser, reason: str, request) -> bool:
    """An Owner ends another user's dangerous-permission wait now (SECURITY §5.3: after a TOTP reset, or the 24 h after
    a recovery code). The user and all Owners are told. False if there was no wait to end. As ``reset_totp``, it is
    decided under the actor's and the target's account rows, with the actor still an Owner and its session live."""
    from rbac import services as rbac  # see create_owner

    now = timezone.now()
    with transaction.atomic():
        actor, target = rbac.lock_owner_action(actor, target, getattr(request, "staff_session", None))
        before = target.dangerous_suspended_until
        if before is None or before <= now:
            return False
        # guard: unscoped-ok: a write on the row the caller found through for_user
        StaffUser.objects.filter(pk=target.pk).update(
            dangerous_suspended_until=None, dangerous_return_notice_pending=False
        )
        _record(
            "users.dangerous_wait_cancelled",
            request,
            user=target,
            actor=actor,
            details={"reason_given": bool(reason), "suspended_until_before": before},  # the text: Owners' notice
        )
    target.dangerous_suspended_until, target.dangerous_return_notice_pending = None, False
    notify.email_user(
        target,
        "Dangerous permissions are active again",
        f"An Owner ended your waiting period. Reason: {reason}. If you did not expect this, contact an Owner.",
        ar=Ar(
            "الصلاحيات الخطيرة رجعت",
            f"مالك النظام أنهى فترة الانتظار.\nالسبب: {reason}\nلو ما كنتش منتظر ده، كلم مالك النظام.",
        ),
    )
    notify.owners(
        f"Waiting period ended early for {target.email}",
        f"Ended by {actor.email}. Reason: {reason}. Their dangerous permissions are active again.",
        ar=Ar(
            f"فترة الانتظار انتهت بدري: {target.email}",
            f"أنهاها: {actor.email}\nالسبب: {reason}\nالصلاحيات الخطيرة للحساب رجعت.",
        ),
    )
    return True


def announce_returned_permissions(now=None) -> int:
    """Beat: for every user whose dangerous-permission suspension has ended (recovery code, TOTP reset, host recovery),
    once: an audit event, an email to the user and a notice to the Owners (SECURITY §5.2, §5.3)."""
    now = now or timezone.now()
    count = 0
    # guard: unscoped-ok: system task over every user whose suspension ended; nothing is shown to a user
    due = StaffUser.objects.filter(dangerous_return_notice_pending=True, dangerous_suspended_until__lte=now)
    for user in due:
        with transaction.atomic():  # the claim and its event commit together
            # guard: unscoped-ok: claims the notice once, even if two beat runs overlap
            claimed = StaffUser.objects.filter(pk=user.pk, dangerous_return_notice_pending=True).update(
                dangerous_return_notice_pending=False
            )
            if claimed:
                _record(
                    "users.dangerous_permissions_returned",
                    user=user,
                    actor=audit.SYSTEM,
                    details={"suspended_until": user.dangerous_suspended_until},
                )
        if not claimed:
            continue
        count += 1
        notify.email_user(
            user,
            "Dangerous permissions are active again",
            "The waiting period after your account recovery has ended: your dangerous permissions are active again.",
            ar=Ar("الصلاحيات الخطيرة رجعت", "فترة الانتظار بعد استرداد حسابك انتهت، وصلاحياتك الخطيرة رجعت."),
        )
        notify.owners(
            f"Dangerous permissions are active again for {user.email}",
            "The waiting period after an account recovery (recovery code or authenticator reset) has ended.",
            ar=Ar(
                f"الصلاحيات الخطيرة رجعت: {user.email}",
                "فترة الانتظار بعد استرداد الحساب (كود استرداد أو إعادة ضبط المصادقة) انتهت.",
            ),
        )
    return count


# --- notices, for apps that have no notifications app yet (ARCHITECTURE.md §2) -------------------------------------


def notify_user(user: StaffUser, subject: str, body: str, *, ar: Ar) -> None:
    notify.email_user(user, subject, body, ar=ar)


def notify_owners(subject: str, body: str, *, ar: Ar, exclude: StaffUser | None = None) -> None:
    notify.owners(subject, body, ar=ar, exclude=exclude)


def alert_telegram(severity: str, text: str) -> None:
    notify.telegram(severity, text)


def set_preferences(user: StaffUser, changes: dict, request=None) -> None:
    """Save the signed-in user's own language and/or theme (validated values; None = follow the browser or system).
    Audited with the names of the fields, and what they were set to: neither is a secret."""
    with transaction.atomic(), audit.batch():
        locked = StaffUser.objects.for_user(user, SELF).select_for_update().get(pk=user.pk)
        for field in ("language", "theme"):
            if field in changes:
                setattr(locked, field, changes[field] or "")
        locked.save(update_fields=[field for field in ("language", "theme") if field in changes])
        _record("users.preferences_changed", request, user=locked, details={f: changes[f] for f in changes})
    for field in changes:
        setattr(user, field, changes[field] or "")
