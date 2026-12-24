"""The vendor register, the expense categories and the expense ledger.

Vendors and categories are edited in place (each write is versioned and audited) and never deleted: one that is no
longer used is switched off. An expense is immutable: a mistake is undone by a reversal row."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import Client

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


FX_DIGITS, FX_PLACES = 20, 10
REFERENCE_CYCLES = ("", "monthly", "yearly")


class ExpenseChangeError(Exception):
    """An attempt to change or delete an expense, a line or a receipt: a mistake is undone by a new row (a reversal, a
    withdrawal), never by an edit."""


class LedgerQuerySet(ExpenseQuerySet):
    def update(self, **kwargs):
        raise ExpenseChangeError("expenses are never changed: record a reversal")

    def delete(self):
        raise ExpenseChangeError("expenses are never deleted: record a reversal")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ExpenseChangeError("expenses are never changed: record a reversal")

    def update_or_create(self, *args, **kwargs):
        raise ExpenseChangeError("expenses are never changed: record a reversal")

    def _raw_delete(self, using):
        raise ExpenseChangeError("expenses are never deleted: record a reversal")


class _LedgerRow(BaseModel):
    objects = ScopedManager.from_queryset(LedgerQuerySet)()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ExpenseChangeError("expenses are never changed: record a reversal")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ExpenseChangeError("expenses are never deleted: record a reversal")


class Expense(_LedgerRow):
    """Money the company spent (``expense``), or the cancellation of an earlier row (``reversal``). **Immutable from
    creation** (the model, its queryset and database triggers, migration 0004). A reversal copies the row it cancels,
    ``spent_on`` included, so every report nets the two to zero in the period of the mistake; ``recorded_at`` says
    when. A row is reversed at most once and a reversal is never reversed.

    ``amount_minor``: integer minor units of ``currency``, above zero; the kind gives the direction. ``fx_rate``: how
    many ``fx_currency`` one unit of ``currency`` bought on the day, as entered; nothing here converts with it.
    ``cycle``: empty for a one-off; nothing creates the next charge."""

    class Kind(models.TextChoices):
        EXPENSE = "expense"
        REVERSAL = "reversal"

    class Cycle(models.TextChoices):
        MONTHLY = "monthly"
        YEARLY = "yearly"

    kind = models.CharField(max_length=8, choices=Kind.choices)
    spent_on = models.DateField()
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="expenses")
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, related_name="expenses")
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    fx_rate = models.DecimalField(max_digits=FX_DIGITS, decimal_places=FX_PLACES, null=True, blank=True)
    fx_currency = models.CharField(max_length=3, blank=True, default="")
    paid_from = models.CharField(max_length=LABEL_MAX, blank=True, default="")  # a label, never a number
    cycle = models.CharField(max_length=7, choices=Cycle.choices, blank=True, default="")
    note = models.CharField(max_length=NOTE_MAX, blank=True, default="")
    allocation_count = models.PositiveSmallIntegerField(default=0)  # its lines; 0: company-wide
    reverses = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by")
    reason = models.CharField(max_length=NOTE_MAX, blank=True, default="")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField()

    class Meta:
        ordering = ["-spent_on", "-recorded_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="expenses_expense_amount_positive"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="expenses_expense_currency_iso"),
            models.CheckConstraint(
                condition=Q(fx_rate__isnull=True, fx_currency="")
                | Q(fx_rate__isnull=False, fx_rate__gt=0, fx_currency__regex=CURRENCY)
                & ~Q(fx_currency=models.F("currency")),
                name="expenses_expense_fx_pair",
            ),
            models.CheckConstraint(
                condition=Q(cycle__in=["", "monthly", "yearly"]), name="expenses_expense_cycle_known"
            ),
            models.CheckConstraint(
                condition=Q(kind="reversal", reverses__isnull=False) & ~Q(reason="")
                | Q(kind="expense", reverses__isnull=True, reason=""),
                name="expenses_expense_reversal_shape",
            ),
        ]
        indexes = [models.Index(fields=["spent_on"], name="expenses_expense_day")]

    def __str__(self) -> str:
        return f"{self.kind} {self.pk}"


class ExpenseAllocation(_LedgerRow):
    """A part of an expense that belongs to a client and/or a service. An expense's lines add up exactly to its
    amount; one with no line is company-wide. Written with the expense and never afterwards (database triggers)."""

    expense = models.ForeignKey(Expense, on_delete=models.PROTECT, related_name="allocations")
    client = models.ForeignKey(
        Client, on_delete=models.PROTECT, null=True, blank=True, related_name="expense_allocations"
    )
    service = models.CharField(max_length=9, choices=Service.choices, blank=True, default="")
    amount_minor = models.BigIntegerField()

    class Meta:
        ordering = ["expense_id", "created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="expenses_allocation_amount_positive"),
            models.CheckConstraint(
                condition=Q(client__isnull=False) | ~Q(service=""), name="expenses_allocation_names_something"
            ),
            models.CheckConstraint(
                condition=Q(service__in=["", "lms", "khatwa_ai", "vstream"]),
                name="expenses_allocation_service_known",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.expense_id} {self.client_id} {self.service}"


RECEIPT_MAX_BYTES = 5 * 1024 * 1024


class ExpenseReceipt(_LedgerRow):
    """The proof of an expense: a PDF or a photo, kept **in the database**, so it is private, in the panel's encrypted
    backups and served only by the permission-checked download. Never changed, replaced or deleted (the model, its
    queryset and the triggers of migration 0006); a wrong one is marked by an ``ExpenseReceiptWithdrawal``.

    ``file_type`` is what the bytes say (``expenses.receipts``). The name of the uploaded file is not kept."""

    class FileType(models.TextChoices):
        PDF = "pdf"
        PNG = "png"
        JPG = "jpg"
        WEBP = "webp"

    expense = models.ForeignKey(Expense, on_delete=models.PROTECT, related_name="receipts")
    file_type = models.CharField(max_length=4, choices=FileType.choices)
    content = models.BinaryField(editable=False)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField()

    class Meta:
        ordering = ["expense_id", "added_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(file_type__in=["pdf", "png", "jpg", "webp"]), name="expenses_receipt_type_known"
            ),
            models.CheckConstraint(
                condition=Q(size__gte=1, size__lte=5 * 1024 * 1024), name="expenses_receipt_size_bounded"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.expense_id} {self.pk}"


class ExpenseReceiptWithdrawal(_LedgerRow):
    """Says that a receipt no longer counts, and why. The receipt and its file stay. Once, and never taken back."""

    receipt = models.OneToOneField(ExpenseReceipt, on_delete=models.PROTECT, related_name="withdrawal")
    reason = models.CharField(max_length=NOTE_MAX)
    withdrawn_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    withdrawn_at = models.DateTimeField()

    class Meta:
        ordering = ["withdrawn_at", "id"]
        constraints = [models.CheckConstraint(condition=~Q(reason=""), name="expenses_receipt_withdrawal_reason")]

    def __str__(self) -> str:
        return f"{self.receipt_id}"
