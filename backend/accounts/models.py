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
    def scope_for(self, user):
        # Temporary until rbac (PR 3): an Owner sees every staff user, anyone else only themselves.
        if getattr(user, "is_owner", False):
            return self.all()
        return self.filter(pk=user.pk)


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

    failed_logins = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    invited_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    invited_at = models.DateTimeField(null=True, blank=True)
    dangerous_suspended_until = models.DateTimeField(null=True, blank=True)
    last_approver_action_at = models.DateTimeField(null=True, blank=True)

    # TEMPORARY until rbac (PR 3) replaces it with the Owner role and a data migration. Set only by host-side
    # commands (create_owner); no serializer exposes it and no API sets it (a guard test checks both).
    is_owner = models.BooleanField(default=False)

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
    def has_totp(self) -> bool:
        return self.totp_confirmed_at is not None and self.totp_ciphertext is not None


class RecoveryCodeQuerySet(ScopedQuerySet):
    def scope_for(self, user):
        return self.filter(user=user)


class RecoveryCode(BaseModel):
    """One of 10 single-use codes; only an HMAC (pepper derived from DATA_KEK) is stored."""

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="+")
    code_hmac = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(RecoveryCodeQuerySet)()


class UserSessionQuerySet(ScopedQuerySet):
    def scope_for(self, user):
        return self.filter(user=user)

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
    session_key_hash = models.CharField(max_length=64)
    last_seen_at = models.DateTimeField(default=timezone.now)
    ip = models.GenericIPAddressField(null=True, blank=True)
    ip_prefix = models.CharField(max_length=64, blank=True, default="")
    ua_hash = models.CharField(max_length=64)
    mfa_at = models.DateTimeField(null=True, blank=True)
    mfa_failures = models.PositiveSmallIntegerField(default=0)
    via_recovery_code = models.BooleanField(default=False)
    via_enrolment_link = models.BooleanField(default=False)
    # TOTP seed being enrolled by this session, encrypted (AAD bound to this row); moved to the user on confirm.
    pending_totp_nonce = models.BinaryField(null=True, blank=True)
    pending_totp_ciphertext = models.BinaryField(null=True, blank=True)
    # Step-up proof: one purpose, single use, valid STEP_UP_TTL after step_up_at.
    step_up_at = models.DateTimeField(null=True, blank=True)
    step_up_purpose = models.CharField(max_length=64, blank=True, default="")
    # The client's IP prefix changed: reads continue, the next write needs a step-up (SECURITY §5.4).
    ip_change_pending = models.BooleanField(default=False)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=32, blank=True, default="")

    objects = ScopedManager.from_queryset(UserSessionQuerySet)()

    class Meta:
        indexes = [models.Index(fields=["user", "revoked_at"])]

    def expires_at(self):
        seconds = {
            self.Stage.FULL: settings.ACCOUNTS["SESSION_ABSOLUTE_SECONDS"],
            self.Stage.ENROLMENT: settings.ACCOUNTS["ENROLMENT_SECONDS"],
        }.get(self.stage, settings.ACCOUNTS["MFA_PENDING_SECONDS"])
        return self.created_at + timedelta(seconds=seconds)


class AccountLinkQuerySet(ScopedQuerySet):
    def scope_for(self, user):
        return self.filter(user=user)


class AccountLink(BaseModel):
    """A single-use, short-lived link (password reset, enrolment). The URL carries ``<id>.<secret>`` in its fragment;
    only an HMAC of the secret is stored."""

    class Purpose(models.TextChoices):
        PASSWORD_RESET = "password_reset"  # noqa: S105 - a purpose name; emailed; needs a TOTP code too (SECURITY §5.3)
        HOST_PASSWORD = "host_password"  # noqa: S105 - a purpose name; printed by recover_owner --reset-password; the TOTP was just cleared
        ENROLMENT = "enrolment"  # needs the password too; leads to a TOTP enrolment

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="+")
    purpose = models.CharField(max_length=16, choices=Purpose.choices)
    token_hmac = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    objects = ScopedManager.from_queryset(AccountLinkQuerySet)()
