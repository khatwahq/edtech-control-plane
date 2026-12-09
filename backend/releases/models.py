"""Releases of the platform as the panel has seen them on GitHub (DATA_MODEL.md, "Releases as built").

Record only (decision 18): a row says a tag exists, which commit it pointed at when first seen, and whether staff
withdrew it. Nothing trusts it for a deployment until the signed ``release.json`` (platform item P10). No release notes
or other text from GitHub are stored. Rows are never deleted by the application.
"""

from __future__ import annotations

from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import GreaterThan, LessThanOrEqual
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
SHA256_PATTERN = r"^[0-9a-f]{64}$"
DIGEST_PATTERN = r"^sha256:[0-9a-f]{64}$"
# edtech/edtech-backend, edtech/edtech-frontend-<slug>, edtech/edtech-dashboard-<slug>: the panel's registry paths
REPOSITORY_PATTERN = r"^edtech/edtech-(backend|(frontend|dashboard)-[a-z0-9]+(-[a-z0-9]+)*)$"
# deploy.sh's bounds for the two parts of its stdin frame (platform docs/DEPLOY_SCRIPT.md "Stdin"); the same numbers
# as releases.release_signature (a test checks they match)
MAX_RELEASE_JSON = 1048576
MAX_RELEASE_SIG = 16384
URL_PATTERN = r"^https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9._-]+/releases/tag/[0-9A-Za-z.+-]+$"


class ReleaseQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(RELEASE_READERS)


class MirrorState(models.TextChoices):
    NONE = ""  # never mirrored
    MIRRORED = "mirrored"  # every image the panel's clients need is in the registry, by digest
    FAILED = "failed"  # the last run did not finish (network, configuration); nothing was refused
    REFUSED = "refused"  # the last run was refused by the mirror rules (a critical alert says why)


class SignatureState(models.TextChoices):
    """What the mirror knows of the stored ``release.json`` pair (P10; releases.mirroring)."""

    NONE = ""  # nothing stored yet (never mirrored, or mirrored before the pair was stored)
    UNSIGNED = "unsigned"  # the release has no release.json.sig: an older or unsigned release
    VERIFIED = "verified"  # the pair verified with the pinned release key (RELEASE_SIGNERS)
    UNVERIFIED = "signature_unverified"  # a signature is stored, but no release key is pinned on the panel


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
    # The GHCR mirror (decision 34; releases.mirroring). Written only by the mirror job, never by the API.
    # release_json_sha256: the sha256 of the release.json the mirror stored (below); a later mirror that fetches a
    # different file is refused with a critical alert, unless it is the platform's build-client change of ONE client
    # signed with the pinned release key (releases.mirroring; SECURITY_AND_PERMISSIONS.md §4.3).
    release_json_sha256 = models.CharField(max_length=64, blank=True, default="")
    # P10: the release.json and its release.json.sig, byte for byte as the mirror fetched them from GitHub in one run
    # (sha256(release_json) == release_json_sha256); sent to a server on deploy.sh's stdin (remote.services). Written
    # only by the mirror job, never by the API, never logged or shown.
    release_json = models.BinaryField(null=True, blank=True, editable=False)
    release_json_sig = models.BinaryField(null=True, blank=True, editable=False)
    release_signature = models.CharField(
        max_length=20, choices=SignatureState.choices, blank=True, default=SignatureState.NONE
    )
    # consecutive mirror runs whose pair failed to verify with the pinned key (releases.mirroring); 0 after a success
    signature_failures = models.PositiveSmallIntegerField(default=0)
    mirror_state = models.CharField(max_length=10, choices=MirrorState.choices, blank=True, default=MirrorState.NONE)
    mirrored_at = models.DateTimeField(null=True, blank=True)
    # The run under way (releases.mirroring): set when a run starts, cleared when it ends. Only the run that holds it
    # records a result; a second run is refused while it is set; the sweep fails a run still holding it past the
    # task's hard time limit (a SIGKILL skips the run's own ending).
    mirror_run_id = models.UUIDField(null=True, blank=True)
    mirror_started_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(ReleaseQuerySet)()

    class Meta:
        ordering = ("-published_at", "-tag")
        constraints = [
            models.CheckConstraint(condition=Q(tag__regex=TAG_PATTERN), name="releases_release_tag_semver"),
            models.CheckConstraint(condition=Q(commit_sha__regex=SHA_PATTERN), name="releases_release_sha_hex40"),
            models.CheckConstraint(
                condition=Q(release_json_sha256="") | Q(release_json_sha256__regex=SHA256_PATTERN),
                name="releases_release_json_sha256_hex64",
            ),
            models.CheckConstraint(
                condition=Q(mirror_state__in=["", "mirrored", "failed", "refused"]),
                name="releases_release_mirror_state_fixed",
            ),
            models.CheckConstraint(
                condition=Q(release_json__isnull=True)
                | Q(GreaterThan(Length("release_json"), 0), LessThanOrEqual(Length("release_json"), MAX_RELEASE_JSON)),
                name="releases_release_json_bounded",
            ),
            models.CheckConstraint(
                condition=Q(release_json_sig__isnull=True)
                | Q(
                    GreaterThan(Length("release_json_sig"), 0),
                    LessThanOrEqual(Length("release_json_sig"), MAX_RELEASE_SIG),
                ),
                name="releases_release_json_sig_bounded",
            ),
            models.CheckConstraint(
                condition=Q(release_json__isnull=True, release_json_sig__isnull=True, release_signature="")
                | Q(
                    ~Q(release_json_sha256=""),
                    Q(release_json_sig__isnull=True, release_signature="unsigned")
                    | Q(release_json_sig__isnull=False, release_signature__in=["verified", "signature_unverified"]),
                    release_json__isnull=False,
                ),
                name="releases_release_json_pair_state",
            ),
            models.CheckConstraint(
                condition=Q(mirror_run_id__isnull=True, mirror_started_at__isnull=True)
                | Q(mirror_run_id__isnull=False, mirror_started_at__isnull=False),
                name="releases_release_mirror_run_marker",
            ),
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


class ReleaseImage(BaseModel):
    """One image of a release as the mirror copied it into the panel's registry: the repository there
    (``edtech/edtech-backend`` or a client's frontend or dashboard) and the manifest digest it read back, which equals
    the digest in the release.json it fetched from GitHub itself. Written by the mirror job only; never deleted."""

    class App(models.TextChoices):
        BACKEND = "backend"
        FRONTEND = "frontend"
        DASHBOARD = "dashboard"

    release = models.ForeignKey(Release, on_delete=models.PROTECT, related_name="images")
    app = models.CharField(max_length=10, choices=App.choices)
    # null for the backend; the client the frontend or dashboard was built for otherwise
    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    repository = models.CharField(max_length=200, validators=[RegexValidator(REPOSITORY_PATTERN)])
    digest = models.CharField(max_length=71, validators=[RegexValidator(DIGEST_PATTERN)])
    mirrored_at = models.DateTimeField(default=timezone.now)

    objects = ScopedManager.from_queryset(ReleaseQuerySet)()

    class Meta:
        ordering = ("release", "repository")
        constraints = [
            models.UniqueConstraint(fields=["release", "repository"], name="releases_image_one_per_repository"),
            models.CheckConstraint(condition=Q(repository__regex=REPOSITORY_PATTERN), name="releases_image_repository"),
            models.CheckConstraint(condition=Q(digest__regex=DIGEST_PATTERN), name="releases_image_digest_sha256"),
            models.CheckConstraint(
                condition=Q(app="backend", client__isnull=True)
                | Q(app__in=["frontend", "dashboard"], client__isnull=False),
                name="releases_image_client_iff_client_app",
            ),
        ]

    def __str__(self) -> str:
        return f"Release image {self.pk}"
