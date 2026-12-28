"""Staff accounts, server-side sessions, recovery codes and single-use links (DATA_MODEL.md §1, SECURITY §5)."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet


class StaffUserQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({"users.view", "users.manage"})
    owner_field = "pk"  # SELF: the user themselves


class StaffUserManager(BaseUserManager.from_queryset(StaffUserQuerySet)):  # type: ignore[misc]
    """No ``create_superuser``: there is no superuser. Owners are created on the host (``create_owner``)."""

    def get_by_natural_key(self, email):
        return self.get(email=self.normalize(email))

    @staticmethod
    def normalize(email: str) -> str:
        return (email or "").strip().lower()


class StaffUser(AbstractBaseUser, BaseModel):
    """A staff member. Password hashed with argon2id (PASSWORD_HASHERS); TOTP seed encrypted with DATA_KEK."""

    email = models.EmailField(max_length=254, unique=True)  # stored lower-case (save); also unique on lower()
    name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)

    # TOTP (RFC 6238). The seed is stored only encrypted (vault, AAD bound to this row and field).
    totp_key_version = models.PositiveSmallIntegerField(null=True, blank=True)
    totp_nonce = models.BinaryField(null=True, blank=True)
    totp_ciphertext = models.BinaryField(null=True, blank=True)
    totp_fingerprint = models.CharField(max_length=32, blank=True, default="")
    totp_confirmed_at = models.DateTimeField(null=True, blank=True)
    last_totp_step = models.BigIntegerField(null=True, blank=True)
    # Set by a TOTP reset (Owner or recover_owner): the next enrolment needs a single-use enrolment link, so a
    # password alone never enrols a new authenticator.
    enrolment_link_required = models.BooleanField(default=False)

    invited_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    invited_at = models.DateTimeField(null=True, blank=True)
    # Null while the account is invited (an invitation, or a re-invitation after a deactivation): no usable password,
    # no TOTP, and no permission at all until the person completes the enrolment (rbac.permissions_of). Set when the
    # first TOTP enrolment of the invitation is confirmed; the 24 h wait for dangerous permissions starts then.
    activated_at = models.DateTimeField(null=True, blank=True)
    dangerous_suspended_until = models.DateTimeField(null=True, blank=True)
    # Set with a suspension; cleared when the "dangerous permissions are back" notice is sent, or the wait cancelled.
    dangerous_return_notice_pending = models.BooleanField(default=False)
    last_approver_action_at = models.DateTimeField(null=True, blank=True)

    # Who is an Owner: the Owner role (rbac.UserRole on the system role), set only by host-side commands.
    # Optimistic concurrency for this user's role set: raised by one in the same transaction as every change of the
    # set (rbac.services.set_roles, rbac.staff.reinvite, the host Owner commands); PUT /api/users/<id>/roles/ must name
    # the version it was made on (409 otherwise). Written only by rbac, under this row's lock.
    roles_version = models.PositiveIntegerField(default=1)

    # Display preferences, the user's own (DS-1). Empty = follow the browser (language) or the system (theme), or never
    # chosen (sidebar: open); the API shows it as null. Last write wins: they are not a shared record, so there is no
    # version to check.
    LANGUAGES = ("ar", "en")
    THEMES = ("light", "dark")
    SIDEBARS = ("open", "closed")
    language = models.CharField(max_length=2, blank=True, default="")
    theme = models.CharField(max_length=5, blank=True, default="")
    sidebar = models.CharField(max_length=6, blank=True, default="")

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    objects = StaffUserManager()

    class Meta:
        constraints = [models.UniqueConstraint(Lower("email"), name="accounts_staffuser_email_ci_unique")]

    def __str__(self) -> str:
        return self.email

    def save(self, *args, **kwargs):
        self.email = StaffUserManager.normalize(self.email)
        super().save(*args, **kwargs)

    @property
    def status(self) -> str:
        """``inactive`` (deactivated, or an invitation cancelled), ``invited`` (not activated yet) or ``active``."""
        if not self.is_active:
            return "inactive"
        return "invited" if self.activated_at is None else "active"

    @property
    def has_totp(self) -> bool:
        return self.totp_confirmed_at is not None and self.totp_ciphertext is not None


class SelfOwnedQuerySet(ScopedQuerySet):
    owner_field = "user"  # SELF only: no catalog permission lists another user's rows


class LoginLock(BaseModel):
    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="+")
    network = models.CharField(max_length=64)
    failures = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(SelfOwnedQuerySet)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "network"], name="accounts_unique_login_network")]


class RecoveryCode(BaseModel):
    """One of 10 single-use codes; only an HMAC (pepper derived from DATA_KEK) is stored."""

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="+")
    code_hmac = models.CharField(max_length=80)
    used_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(SelfOwnedQuerySet)()


class UserSessionQuerySet(ScopedQuerySet):
    owner_field = "user"  # SELF only: no catalog permission lists another user's rows

    def live(self):
        return self.filter(revoked_at__isnull=True)


class UserSession(BaseModel):
    """A server-side session. The cookie holds ``<id>.<secret>``; only an HMAC of the secret is stored, and it
    changes at every rotation (password step, TOTP, step-up)."""

    class Stage(models.TextChoices):
        MFA_PENDING = "mfa_pending"  # password ok, TOTP or recovery code next (5 min)
        ENROLMENT = "enrolment"  # must enrol a TOTP before anything else
        FULL = "full"

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="+")
    stage = models.CharField(max_length=16, choices=Stage.choices)
    session_key_hash = models.CharField(max_length=80)
    last_seen_at = models.DateTimeField(default=timezone.now)
    ip = models.GenericIPAddressField(null=True, blank=True)
    ip_prefix = models.CharField(max_length=64, blank=True, default="")
    user_agent = models.CharField(max_length=256, blank=True, default="")
    sign_in_network = models.CharField(max_length=64, blank=True, default="")
    ua_hash = models.CharField(max_length=64)
    mfa_at = models.DateTimeField(null=True, blank=True)
    mfa_failures = models.PositiveSmallIntegerField(default=0)
    via_recovery_code = models.BooleanField(default=False)
    via_enrolment_link = models.BooleanField(default=False)
    # TOTP seed being enrolled by this session, encrypted (AAD bound to this row); moved to the user on confirm.
    pending_totp_key_version = models.PositiveSmallIntegerField(default=1)
    pending_totp_nonce = models.BinaryField(null=True, blank=True)
    pending_totp_ciphertext = models.BinaryField(null=True, blank=True)
    # Step-up proof: one purpose, single use, valid STEP_UP_TTL after step_up_at.
    step_up_at = models.DateTimeField(null=True, blank=True)
    step_up_purpose = models.CharField(max_length=64, blank=True, default="")
    # The client's IP prefix changed: reads continue, the next write needs a step-up (SECURITY §5.4).
    ip_change_pending = models.BooleanField(default=False)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=32, blank=True, default="")
    # The trusted device this session was signed in on (made by its TOTP step with the tick, or re-created from its
    # cookie). Revoking the device ends this session too.
    device = models.ForeignKey("TrustedDevice", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    objects = ScopedManager.from_queryset(UserSessionQuerySet)()

    class Meta:
        indexes = [models.Index(fields=["user", "revoked_at"])]

    def expires_at(self):
        seconds = {
            self.Stage.FULL: settings.ACCOUNTS["SESSION_ABSOLUTE_SECONDS"],
            self.Stage.ENROLMENT: settings.ACCOUNTS["ENROLMENT_SECONDS"],
        }.get(self.stage, settings.ACCOUNTS["MFA_PENDING_SECONDS"])
        return self.created_at + timedelta(seconds=seconds)


class TrustedDeviceQuerySet(ScopedQuerySet):
    owner_field = "user"  # SELF only: another user's devices are revoked through accounts.services, never listed

    def live(self):
        return self.filter(revoked_at__isnull=True, expires_at__gt=timezone.now())


class TrustedDevice(BaseModel):
    """A browser the person chose to keep signed in on, after a password and a TOTP ("Keep me signed in on this device
    for 30 days", decision 48). While it is live, its cookie re-creates a normal full session with no password and no
    code (``accounts.services.resume_from_device``), until ``expires_at`` (TRUSTED_DEVICE_DAYS from the trust moment;
    use never extends it). The cookie holds ``<user id>.<device id>.<secret>``; only a keyed digest of the secret is
    stored. Dangerous actions still ask the code every time (step-up is unchanged)."""

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="+")
    secret_hash = models.CharField(max_length=80)
    label = models.CharField(max_length=80, blank=True, default="")  # coarse: browser and OS from the User-Agent
    first_ip = models.GenericIPAddressField(null=True, blank=True)
    last_used_at = models.DateTimeField(default=timezone.now)
    last_ip = models.GenericIPAddressField(null=True, blank=True)
    expires_at = models.DateTimeField()
    # The person's role set when the device was trusted: any change since (StaffUser.roles_version) revokes it.
    roles_version = models.PositiveIntegerField()
    # The network (ip_prefix) where a code was last typed on this device: a session re-created from another network
    # starts with the IP-change step-up pending, exactly as a live session that moved would.
    ip_prefix = models.CharField(max_length=64, blank=True, default="")
    # The browser family and system when it was trusted (as the label: "Chrome on macOS"). A re-creation from another
    # family is refused and revokes the device (the session's own User-Agent binding, kept for the device).
    ua_family = models.CharField(max_length=80, blank=True, default="")
    # The new-sign-in notice for a re-created session: the Cairo day and the network of the last one sent. At most one
    # a day per device, plus one a day for a network other than the device's own (ip_prefix).
    notice_day = models.DateField(null=True, blank=True)
    notice_prefix = models.CharField(max_length=64, blank=True, default="")
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=32, blank=True, default="")

    objects = ScopedManager.from_queryset(TrustedDeviceQuerySet)()

    class Meta:
        indexes = [models.Index(fields=["user", "revoked_at"])]


class AccountLinkQuerySet(ScopedQuerySet):
    owner_field = "user"  # SELF only: no catalog permission lists another user's rows


class AccountLink(BaseModel):
    """A single-use, short-lived link (password reset, enrolment). The URL carries ``<id>.<secret>`` in its fragment;
    only an HMAC of the secret is stored."""

    class Purpose(models.TextChoices):
        PASSWORD_RESET = "password_reset"  # noqa: S105 - a purpose name; emailed; needs a TOTP code too (SECURITY §5.3)
        HOST_PASSWORD = "host_password"  # noqa: S105 - a purpose name; printed by recover_owner --reset-password; the TOTP was just cleared
        ENROLMENT = "enrolment"  # needs the password too; leads to a TOTP enrolment

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="+")
    purpose = models.CharField(max_length=16, choices=Purpose.choices)
    token_hmac = models.CharField(max_length=80)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    # Credential checks made with this link, from any network, each reserved before the check; once LINK_MAX_ATTEMPTS
    # are used without success the link is burnt.
    attempts = models.PositiveSmallIntegerField(default=0)
    created_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    objects = ScopedManager.from_queryset(AccountLinkQuerySet)()
