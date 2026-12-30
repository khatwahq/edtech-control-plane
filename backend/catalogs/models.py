"""Settings, Catalogs (CA1 to CA3): the providers, regions, server plans, OS images and currencies that forms offer.

Only the currencies are seeded (migration 0004). No row is ever deleted: an entry no longer wanted is hidden
(``is_active`` false). A server stores its provider, region, plan, OS and specs as its own text and numbers, and money
stores its own currency code, so no edit here changes a server or anything recorded.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import SERVER_READERS

NAME_MAX = 100  # as long as the server's own fields
VCPU_MAX = 1024  # the server's own limit (fleet.serializers)
SIZE_MAX = 2_147_483_647
PRICE_MAX = 999_999_999_999  # minor units
CURRENCY = r"^[A-Z]{3}$"  # ISO 4217, upper case


class CatalogQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(SERVER_READERS)


class Entry(BaseModel):
    name = models.CharField(max_length=NAME_MAX)
    order = models.PositiveIntegerField()
    is_active = models.BooleanField(default=True)  # false: hidden, no longer offered
    is_default = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)  # every edit names it

    objects = ScopedManager.from_queryset(CatalogQuerySet)()

    class Meta:
        abstract = True
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.name


class Provider(Entry):
    class Meta(Entry.Meta):
        constraints = [
            models.UniqueConstraint(Lower("name"), name="catalogs_provider_name_once"),
            models.UniqueConstraint("is_default", condition=Q(is_default=True), name="catalogs_provider_one_default"),
            models.CheckConstraint(condition=~Q(name=""), name="catalogs_provider_named"),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(is_active=True), name="catalogs_provider_default_active"
            ),
        ]


class Region(Entry):
    provider = models.ForeignKey(Provider, on_delete=models.PROTECT, related_name="regions")

    class Meta(Entry.Meta):
        constraints = [
            models.UniqueConstraint("provider", Lower("name"), name="catalogs_region_name_once"),
            models.UniqueConstraint("provider", condition=Q(is_default=True), name="catalogs_region_one_default"),
            models.CheckConstraint(condition=~Q(name=""), name="catalogs_region_named"),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(is_active=True), name="catalogs_region_default_active"
            ),
        ]


class Plan(Entry):
    """``monthly_price_minor`` and ``currency`` are a server cost: read and written only with ``servers.costs``."""

    provider = models.ForeignKey(Provider, on_delete=models.PROTECT, related_name="plans")
    vcpu = models.PositiveSmallIntegerField()
    ram_mb = models.PositiveIntegerField()
    disk_gb = models.PositiveIntegerField()
    monthly_price_minor = models.BigIntegerField(null=True, blank=True)  # integer minor units of ``currency``
    currency = models.CharField(max_length=3, blank=True, default="")

    class Meta(Entry.Meta):
        constraints = [
            models.UniqueConstraint("provider", Lower("name"), name="catalogs_plan_name_once"),
            models.UniqueConstraint("provider", condition=Q(is_default=True), name="catalogs_plan_one_default"),
            models.CheckConstraint(condition=~Q(name=""), name="catalogs_plan_named"),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(is_active=True), name="catalogs_plan_default_active"
            ),
            models.CheckConstraint(
                condition=Q(vcpu__gte=1, ram_mb__gte=1, disk_gb__gte=1), name="catalogs_plan_specs_positive"
            ),
            models.CheckConstraint(
                condition=Q(monthly_price_minor__isnull=True, currency="")
                | Q(monthly_price_minor__isnull=False, monthly_price_minor__gte=0, currency__regex=CURRENCY),
                name="catalogs_plan_price_complete",
            ),
        ]


class OSImage(Entry):
    """An operating system a server can be ordered with: one list, of no provider."""

    class Meta(Entry.Meta):
        constraints = [
            models.UniqueConstraint(Lower("name"), name="catalogs_os_image_name_once"),
            models.UniqueConstraint("is_default", condition=Q(is_default=True), name="catalogs_os_image_one_default"),
            models.CheckConstraint(condition=~Q(name=""), name="catalogs_os_image_named"),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(is_active=True), name="catalogs_os_image_default_active"
            ),
        ]


class Currency(Entry):
    """A currency money may be recorded in; ``name`` is its ISO 4217 code (``currencies.TWO_DECIMALS``). New money is
    checked against the entries not hidden (``core.currencies``); a contract, payment, rate or expense stores its own
    code, with no foreign key, and keeps it whatever happens here."""

    class Meta(Entry.Meta):
        constraints = [
            models.UniqueConstraint(Lower("name"), name="catalogs_currency_name_once"),
            models.UniqueConstraint("is_default", condition=Q(is_default=True), name="catalogs_currency_one_default"),
            models.CheckConstraint(condition=Q(name__regex=CURRENCY), name="catalogs_currency_iso"),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(is_active=True), name="catalogs_currency_default_active"
            ),
        ]
