from django.conf import settings
from django.db import models

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

READERS = ("clients.onboard",)

# The wizard's 12 steps, in order (panel-v2 handoff §14.1), and the optional "video": the keys of ``readiness.CHECKS``,
# which decide what is done. ``link`` is where a step with no form in the wizard yet is done today (the panel's existing
# screen), or None.
STEPS = (
    ("client", "Client details", "Name and contacts of the new client", "/clients"),
    ("contract", "Contract", "Dates, plan and the commission terms", "/finance/contracts"),
    ("payment", "First payment", "Record the client's first payment", "/finance/contracts"),
    ("server", "Create server", "Provider, plan, region and address", "/servers"),
    ("server_setup", "Server set up by Contabo", "Contabo builds the server", "/servers"),
    ("server_confirm", "Confirm the server", "The panel reads the server's fingerprint", "/servers"),
    ("domain", "Domain and Cloudflare", "Point the client's four names to the server", "/clients"),
    ("video", "Video library", "The client's own library at the video service", "/clients"),
    ("team_access", "Team access", "Choose who can log in to the server", None),
    ("recovery_key", "Company recovery key", "The company's own key on the server", None),
    ("prepare", "Prepare the server", "Make the server ready to host the client", "/servers"),
    ("brand", "Brand", "Name, colours, fonts, logo and contact details", None),
    ("deploy", "First deploy", "Put the client's platform on its server", "/deployments"),
)
STEP_KEYS = tuple(key for key, *_ in STEPS)
# Steps that a client may skip: never the first open step, and in neither number of the progress. "video" is there only
# while its app says so (``readiness.step_keys``).
OPTIONAL_STEPS = ("video",)
BRAND_STEP = "brand"
# the steps with their own form inside the wizard; says nothing about progress
LIVE_STEPS = ("brand",)


class OnboardingQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class Onboarding(BaseModel):
    """One wizard per client: its draft, saved after each step. ``brand`` holds the Brand step's form values as the
    person typed them (flat, plain text); the brand.json is built from them and offered once the platform's
    checker accepts it.

    Whether a step is done is never stored: it is read from the records each time (``readiness``), for what the reader
    may know. ``current_step`` is only where the person left the wizard (a key of ``STEPS``; empty: nowhere chosen).
    ``db_default``: a release from before the column can still insert rows (a rollback)."""

    client = models.OneToOneField("fleet.Client", on_delete=models.PROTECT, related_name="onboarding")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    brand = models.JSONField(default=dict, blank=True)
    brand_done_at = models.DateTimeField(null=True, blank=True)
    current_step = models.CharField(max_length=20, blank=True, default="", db_default="")
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(OnboardingQuerySet)()


class AssetRole(models.TextChoices):
    LOGO = "logo"
    ICONMARK = "iconmark"
    FAVICON = "favicon"


class OnboardingAsset(BaseModel):
    """An uploaded logo or icon, already checked by the platform's rules (``brand_rules``)."""

    onboarding = models.ForeignKey(Onboarding, on_delete=models.CASCADE, related_name="assets")
    role = models.CharField(max_length=10, choices=AssetRole.choices)
    suffix = models.CharField(max_length=5)
    content = models.BinaryField()
    size = models.PositiveIntegerField()

    objects = ScopedManager.from_queryset(OnboardingQuerySet)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["onboarding", "role"], name="onboarding_one_asset_per_role")]


BRAND_EDITORS = ("clients.brand.edit",)


class BrandEditQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(BRAND_EDITORS)


class BrandEdit(BaseModel):
    """W-2: one edit of an EXISTING client's brand (owner 16 Dec 17:11), from the client's current brand on the
    platform's main to a merged pull request, or to a stop that waits for a person. ``brand`` holds the form's values
    as the person typed them; ``base`` the client's folder as the bot read it at ``base_sha`` (paths, blob shas and
    the texts of brand.json, brand.ts, build.json and landing.json). One edit in progress per client."""

    class State(models.TextChoices):
        READING = "reading", "Reading the current brand"
        DRAFT = "draft", "Editing"
        QUEUED = "queued", "Confirmed, about to be sent"
        PUSHING = "pushing", "Sending to the platform"
        WAITING = "waiting", "Waiting for the platform's checks"
        MERGED = "merged", "Merged"
        NEEDS_PERSON = "needs_person", "Waiting for a person"
        REFUSED = "refused", "Refused"
        CANCELLED = "cancelled", "Cancelled"

    ACTIVE = (State.READING, State.DRAFT, State.QUEUED, State.PUSHING, State.WAITING)

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="brand_edits")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    state = models.CharField(max_length=12, choices=State.choices, default=State.READING, db_index=True)
    version = models.PositiveIntegerField(default=1)
    brand = models.JSONField(default=dict, blank=True)
    before = models.JSONField(default=dict, blank=True)
    base = models.JSONField(default=dict, blank=True)
    base_sha = models.CharField(max_length=40, blank=True)
    previewed_version = models.PositiveIntegerField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # the push: the branch number n (panel/brand-<slug>-<n>, never reused), the tree entries pushed (path -> blob sha
    # or None for a removal, to rebuild the same commit on a newer main), the head commit and the pull request
    attempt = models.PositiveIntegerField(default=0)
    rebuilds = models.PositiveSmallIntegerField(default=0)
    entries = models.JSONField(default=dict, blank=True)
    branch = models.CharField(max_length=120, blank=True)
    head_sha = models.CharField(max_length=40, blank=True)
    pr_number = models.PositiveIntegerField(null=True, blank=True)
    pr_url = models.CharField(max_length=300, blank=True)
    wait_until = models.DateTimeField(null=True, blank=True)
    status_seen = models.CharField(max_length=200, blank=True)
    merge_sha = models.CharField(max_length=40, blank=True)
    reason_code = models.CharField(max_length=40, blank=True)
    reason = models.CharField(max_length=300, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # the bot's claim on the row while it talks to GitHub (two runs never push or merge the same edit twice)
    busy_until = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(BrandEditQuerySet)()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["client"],
                condition=models.Q(state__in=["reading", "draft", "queued", "pushing", "waiting"]),
                name="brand_edit_one_active_per_client",
            )
        ]


class BrandEditAsset(BaseModel):
    """A picture of a brand edit: ``before`` is the client's current file (shown in the preview), ``after`` a
    replacement the person uploaded, already checked by the platform's rules (``brand_rules``)."""

    class Side(models.TextChoices):
        BEFORE = "before"
        AFTER = "after"

    edit = models.ForeignKey(BrandEdit, on_delete=models.CASCADE, related_name="assets")
    side = models.CharField(max_length=6, choices=Side.choices)
    role = models.CharField(max_length=10, choices=AssetRole.choices)
    suffix = models.CharField(max_length=5)
    content = models.BinaryField()
    size = models.PositiveIntegerField()

    objects = ScopedManager.from_queryset(BrandEditQuerySet)()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["edit", "side", "role"], name="brand_edit_one_asset_per_side_and_role")
        ]
