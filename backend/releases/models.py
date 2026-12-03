"""Releases of the platform as the panel has seen them on GitHub (DATA_MODEL.md, "Releases as built").

Record only (decision 18): a row says a tag exists, which commit it pointed at when first seen, and whether staff
withdrew it. Nothing trusts it for a deployment until the signed ``release.json`` (platform item P10). No release notes
or other text from GitHub are stored. Rows are never deleted by the application.
"""

from __future__ import annotations

from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

RELEASE_READERS = ("releases.view", "releases.manage")
# vMAJOR.MINOR.PATCH with an optional -prerelease (semver 2.0: numeric identifiers without leading zeros; no build
# metadata), at most 64 characters. releases.github uses the same pattern (a test checks they match).
TAG_PATTERN = (
    r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(-(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(\.(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?$"
)
SHA_PATTERN = r"^[0-9a-f]{40}$"
URL_PATTERN = r"^https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9._-]+/releases/tag/[0-9A-Za-z.+-]+$"


class ReleaseQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(RELEASE_READERS)


class Release(BaseModel):
    tag = models.CharField(max_length=64, unique=True, validators=[RegexValidator(TAG_PATTERN)])
    # The commit the tag pointed at when first seen; never overwritten (a different one later sets integrity_alert).
    commit_sha = models.CharField(max_length=40, validators=[RegexValidator(SHA_PATTERN)])
    published_at = models.DateTimeField(null=True, blank=True)
    prerelease = models.BooleanField(default=False)
    html_url = models.CharField(max_length=300, validators=[RegexValidator(URL_PATTERN)])
    withdrawn = models.BooleanField(default=False, db_index=True)
    integrity_alert = models.BooleanField(default=False, db_index=True)
    first_seen_at = models.DateTimeField(default=timezone.now)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ReleaseQuerySet)()

    class Meta:
        ordering = ("-published_at", "-tag")
        constraints = [
            models.CheckConstraint(condition=Q(tag__regex=TAG_PATTERN), name="releases_release_tag_semver"),
            models.CheckConstraint(condition=Q(commit_sha__regex=SHA_PATTERN), name="releases_release_sha_hex40"),
        ]

    def __str__(self) -> str:
        return f"Release {self.pk}"


class ReleasePollState(models.Model):
    """One row (id 1): how the last polls went. The error is a fixed code, never text from the network."""

    class ErrorCode(models.TextChoices):
        NONE = ""
        NETWORK = "network"
        RATE_LIMITED = "rate_limited"
        UNAUTHORIZED = "unauthorized"
        BAD_RESPONSE = "bad_response"
        NOT_CONFIGURED = "not_configured"

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=20, choices=ErrorCode.choices, blank=True, default=ErrorCode.NONE)
    consecutive_failures = models.PositiveIntegerField(default=0)
    releases_seen = models.PositiveIntegerField(default=0)  # valid tags in the last successful poll

    objects = ScopedManager.from_queryset(ReleaseQuerySet)()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="releases_poll_state_single_row"),
            models.CheckConstraint(
                condition=Q(
                    last_error_code__in=[
                        "",
                        "network",
                        "rate_limited",
                        "unauthorized",
                        "bad_response",
                        "not_configured",
                    ]
                ),
                name="releases_poll_state_error_code_fixed",
            ),
        ]

    def __str__(self) -> str:
        return "Release poll state"
