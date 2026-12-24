"""The vendor register and the expense categories. Both are edited in place (each write is versioned and audited) and
never deleted: a vendor or a category that is no longer used is switched off."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

VIEW = "finance.expenses.view"
MANAGE = "finance.expenses.manage"
READERS = (VIEW, MANAGE)

NAME_MAX = 100
LABEL_MAX = 60
PURPOSE_MAX = 200
NOTE_MAX = 500
CURRENCY = r"^[A-Z]{3}$"


class Service(models.TextChoices):
    """The services a cost can belong to. Empty: none in particular (company-wide)."""

    LMS = "lms"
    KHATWA_AI = "khatwa_ai"
    VSTREAM = "vstream"


class ExpenseQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class ExpenseCategory(BaseModel):
    # the fixed name of a seeded category, so a screen can translate it; null for one added by a person
    slug = models.CharField(max_length=20, null=True, blank=True, unique=True)
    name = models.CharField(max_length=NAME_MAX)
    name_ar = models.CharField(max_length=NAME_MAX, blank=True, default="")
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ExpenseQuerySet)()

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="expenses_category_name_once"),
            models.CheckConstraint(condition=~Q(name=""), name="expenses_category_named"),
        ]

    def __str__(self) -> str:
        return self.name


class Vendor(BaseModel):
    """Someone the company pays. ``paid_from`` names the card or account it is paid from ("Company card A"): a label
    only, and one that holds a number is refused (``expenses.services``). No login, key or card number is stored."""

    name = models.CharField(max_length=NAME_MAX)
    purpose = models.CharField(max_length=PURPOSE_MAX, blank=True, default="")
    category = models.ForeignKey(
        ExpenseCategory, on_delete=models.PROTECT, null=True, blank=True, related_name="vendors"
    )  # the default for its expenses
    currency = models.CharField(max_length=3, blank=True, default="")  # what it usually invoices in
    paid_from = models.CharField(max_length=LABEL_MAX, blank=True, default="")
    service = models.CharField(max_length=9, choices=Service.choices, blank=True, default="")
    note = models.CharField(max_length=NOTE_MAX, blank=True, default="")
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(ExpenseQuerySet)()

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="expenses_vendor_name_once"),
            models.CheckConstraint(condition=~Q(name=""), name="expenses_vendor_named"),
            models.CheckConstraint(
                condition=Q(currency="") | Q(currency__regex=CURRENCY), name="expenses_vendor_currency_iso"
            ),
            models.CheckConstraint(
                condition=Q(service__in=["", "lms", "khatwa_ai", "vstream"]), name="expenses_vendor_service_known"
            ),
        ]

    def __str__(self) -> str:
        return self.name
