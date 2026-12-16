from django.conf import settings
from django.db import models

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

READERS = ("clients.onboard",)

# The wizard's steps, in order (INBOX_CP, Supervisor 16 Dec 11:45). Only "brand" is live in W-1; ``link`` is where a
# step that is not live yet can be done today (the panel's existing screen), or None.
STEPS = (
    ("client", "Client details", "Name and contacts of the new client", "/clients"),
    ("contract", "Contract and commission", "Dates, plan and the commission terms", "/finance/contracts"),
    ("server", "Server record", "Address, provider and renewal date", "/servers"),
    ("domain", "Domain and DNS", "Check that the four names point to the server", None),
    ("brand", "Brand", "Name, colours, fonts, logo and contact details", None),
    ("prepare", "Prepare the server", "Make the server ready to host the client", "/servers"),
    ("package", "Package and features", "Choose, sign and deliver the client's features", "/packages"),
    ("deploy", "First deploy", "Put the client's platform on its server", "/deployments"),
    ("support", "Support link", "The client's WhatsApp support group", "/clients"),
    ("live", "Live", "Hand over: the client goes live", None),
)
LIVE_STEPS = ("brand",)


class OnboardingQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class Onboarding(BaseModel):
    """One wizard per client: its draft, saved after each step. ``brand`` holds the Brand step's form values as the
    person typed them (flat, plain text); the brand.json is built from them and offered once the platform's
    checker accepts it."""

    client = models.OneToOneField("fleet.Client", on_delete=models.PROTECT, related_name="onboarding")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    brand = models.JSONField(default=dict, blank=True)
    brand_done_at = models.DateTimeField(null=True, blank=True)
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
