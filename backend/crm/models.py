"""Prospects and their pipeline (docs/design/crm.md §2; DATA_MODEL.md, "CRM prospects as built").

- ``Stage``, ``LostReason`` and ``Source`` are reference data, seeded by a migration (§2.2). Editing them is PR C7.
  The two system stages, ``converted`` (kind ``won``) and ``lost`` (kind ``lost``), always exist, and the code relies
  on their slugs. A prospect points at its stage BY SLUG, so the database itself checks the rules tied to them.
- ``Prospect``: the person being sold to. ``own`` = the prospects whose ``assignee`` is the user (§4.1). Phone,
  WhatsApp and email are stored only encrypted under DATA_KEK (``vault.services.encrypt``, AAD
  ``crm_prospect|<row id>|<field>|<key version>``), each with a keyed digest for exact search and duplicates (purpose
  ``crm.phone`` for both phone and WhatsApp, ``crm.email``). Nothing else holds them: not the list, the audit log, a
  log line or a URL.

Rows are never deleted (``PROTECT`` everywhere): a prospect is lost, converted or (PR C8) erased. Every write names the
prospect's ``version``.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import Client

PROSPECT_READERS = ("crm.view", "crm.manage")
CONTACT_FIELDS = ("phone", "whatsapp", "email")
WON, LOST = "converted", "lost"  # the system stages' slugs


class ReferenceQuerySet(ScopedQuerySet):
    """Stages, lost reasons and sources: the same for everyone, no personal data. Read by the services and the
    options endpoint with a reviewed ``unscoped-ok`` marker; no permission lists them through ``for_user``."""


class ProspectQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(PROSPECT_READERS)
    owner_field = "assignee"


class Color(models.TextChoices):
    """A stage's colour: one of the panel's status tones (BRAND.md), never a free value."""

    NEUTRAL = "neutral"
    INFO = "info"
    PRIMARY = "primary"
    WARNING = "warning"
    SUCCESS = "success"
    DANGER = "danger"


class Stage(BaseModel):
    class Kind(models.TextChoices):
        OPEN = "open"
        WON = "won"
        LOST = "lost"

    slug = models.SlugField(max_length=40, unique=True)  # fixed once created
    name = models.CharField(max_length=60)
    order = models.PositiveSmallIntegerField()
    color = models.CharField(max_length=10, choices=Color.choices, default=Color.NEUTRAL)
    kind = models.CharField(max_length=4, choices=Kind.choices, default=Kind.OPEN)
    is_active = models.BooleanField(default=True)
    is_system = models.BooleanField(default=False)

    objects = ScopedManager.from_queryset(ReferenceQuerySet)()

    class Meta:
        ordering = ["order", "slug"]
        constraints = [
            # exactly the two system stages are not open, each with its fixed slug; they stay active
            models.CheckConstraint(
                condition=(Q(kind="open") & Q(is_system=False) & ~Q(slug__in=[WON, LOST]))
                | (Q(kind="won") & Q(slug=WON) & Q(is_system=True) & Q(is_active=True))
                | (Q(kind="lost") & Q(slug=LOST) & Q(is_system=True) & Q(is_active=True)),
                name="crm_stage_system_stages",
            ),
        ]

    def __str__(self) -> str:
        return self.slug


class LostReason(BaseModel):
    slug = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    order = models.PositiveSmallIntegerField()
    requires_description = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    objects = ScopedManager.from_queryset(ReferenceQuerySet)()

    class Meta:
        ordering = ["order", "slug"]

    def __str__(self) -> str:
        return self.slug


class Source(BaseModel):
    slug = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    order = models.PositiveSmallIntegerField()
    is_active = models.BooleanField(default=True)

    objects = ScopedManager.from_queryset(ReferenceQuerySet)()

    class Meta:
        ordering = ["order", "slug"]

    def __str__(self) -> str:
        return self.slug


def _sealed(field: str) -> Q:
    """A contact is either absent (no digest, no ciphertext) or present with all four parts."""
    empty = Q(**{f"{field}_digest": ""}) & Q(
        **{f"{field}_key_version__isnull": True, f"{field}_nonce__isnull": True, f"{field}_ciphertext__isnull": True}
    )
    present = ~Q(**{f"{field}_digest": ""}) & Q(
        **{f"{field}_key_version__isnull": False, f"{field}_nonce__isnull": False, f"{field}_ciphertext__isnull": False}
    )
    return empty | present


class Prospect(BaseModel):
    name = models.CharField(max_length=200)
    brand_name = models.CharField(max_length=200, blank=True, default="")
    subject = models.CharField(max_length=100, blank=True, default="")
    source = models.ForeignKey(
        Source, to_field="slug", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    notes = models.CharField(max_length=1000, blank=True, default="")
    # moved only by crm.services: a free move between open stages, lost with a reason, reopen, and (PR C6) conversion
    stage = models.ForeignKey(Stage, to_field="slug", on_delete=models.PROTECT, related_name="+")
    # the owner field of the 'own' scope (§4.1); null = unassigned, seen only at scope 'all'
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    lost_reason = models.ForeignKey(
        LostReason, to_field="slug", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    lost_description = models.CharField(max_length=500, blank=True, default="")
    lost_at = models.DateTimeField(null=True, blank=True)
    # the conversion (PR C6): set exactly when the stage is 'converted'; one prospect per client. fleet keeps no field
    # pointing back (related_name "+"), so fleet never needs crm.
    converted_client = models.OneToOneField(Client, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    converted_at = models.DateTimeField(null=True, blank=True)
    converted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # contacts: AES-256-GCM under DATA_KEK, with a keyed digest each (crm.contacts). Never in an API list, the audit
    # log, a log line or a URL; the detail shows them masked, the reveal returns one, audited and throttled.
    phone_key_version = models.PositiveSmallIntegerField(null=True, blank=True)
    phone_nonce = models.BinaryField(max_length=12, null=True, blank=True)
    phone_ciphertext = models.BinaryField(max_length=128, null=True, blank=True)
    phone_digest = models.CharField(max_length=80, blank=True, default="", db_index=True)
    whatsapp_key_version = models.PositiveSmallIntegerField(null=True, blank=True)
    whatsapp_nonce = models.BinaryField(max_length=12, null=True, blank=True)
    whatsapp_ciphertext = models.BinaryField(max_length=128, null=True, blank=True)
    whatsapp_digest = models.CharField(max_length=80, blank=True, default="", db_index=True)
    email_key_version = models.PositiveSmallIntegerField(null=True, blank=True)
    email_nonce = models.BinaryField(max_length=12, null=True, blank=True)
    email_ciphertext = models.BinaryField(max_length=512, null=True, blank=True)
    email_digest = models.CharField(max_length=80, blank=True, default="", db_index=True)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ProspectQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(stage_id=LOST) & Q(lost_reason__isnull=False) & Q(lost_at__isnull=False))
                | (~Q(stage_id=LOST) & Q(lost_reason__isnull=True) & Q(lost_at__isnull=True) & Q(lost_description="")),
                name="crm_prospect_lost_fields",
            ),
            models.CheckConstraint(
                condition=(Q(stage_id=WON) & Q(converted_client__isnull=False) & Q(converted_at__isnull=False))
                | (
                    ~Q(stage_id=WON)
                    & Q(converted_client__isnull=True)
                    & Q(converted_at__isnull=True)
                    & Q(converted_by__isnull=True)
                ),
                name="crm_prospect_converted_fields",
            ),
            *(
                models.CheckConstraint(condition=_sealed(field), name=f"crm_prospect_{field}_sealed")
                for field in CONTACT_FIELDS
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)  # never the name: a prospect's string form may reach a log line

    def has_contact(self, field: str) -> bool:
        return bool(getattr(self, f"{field}_digest"))
