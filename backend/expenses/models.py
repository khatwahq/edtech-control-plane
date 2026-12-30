"""The vendor register, the expense categories and the expense ledger; and, apart from them, the partners' records.

Vendors and categories are edited in place (each write is versioned and audited) and never deleted: one that is no
longer used is switched off. An expense is immutable: a mistake is undone by a reversal row. The partners' models at
the end are never an expense, revenue or a payment."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from core import receipt_files
from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import Client

VIEW = "finance.expenses.view"
MANAGE = "finance.expenses.manage"
READERS = (VIEW, MANAGE)
PARTNERS_VIEW = "finance.partners.view"
PARTNERS_MANAGE = "finance.partners.manage"
PARTNERS_READERS = (PARTNERS_VIEW, PARTNERS_MANAGE)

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


class Billing(models.TextChoices):
    """How a vendor charges. Empty: not said."""

    SUBSCRIPTION = "subscription"  # every month
    PREPAID = "prepaid"  # a wallet, topped up when it runs low
    POSTPAID = "postpaid"  # every month, for what was used
    YEARLY = "yearly"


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
    only, and one that holds a number is refused (``expenses.services``). No login, key or card number is stored.

    ``due_day`` (and ``due_month`` for ``yearly``) say when it is due; the next date is computed (``expenses.billing``).
    ``owner``: the staff member responsible for it, never a contact at the vendor."""

    name = models.CharField(max_length=NAME_MAX)
    purpose = models.CharField(max_length=PURPOSE_MAX, blank=True, default="")
    category = models.ForeignKey(
        ExpenseCategory, on_delete=models.PROTECT, null=True, blank=True, related_name="vendors"
    )  # the default for its expenses
    currency = models.CharField(max_length=3, blank=True, default="")  # what it usually invoices in
    paid_from = models.CharField(max_length=LABEL_MAX, blank=True, default="")
    service = models.CharField(max_length=9, choices=Service.choices, blank=True, default="")
    billing = models.CharField(max_length=12, choices=Billing.choices, blank=True, default="")
    due_day = models.PositiveSmallIntegerField(null=True, blank=True)  # a month without it uses its last day
    due_month = models.PositiveSmallIntegerField(null=True, blank=True)  # yearly only
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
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
            models.CheckConstraint(
                condition=Q(due_day__isnull=True) | Q(due_day__gte=1, due_day__lte=31),
                name="expenses_vendor_due_day_range",
            ),
            models.CheckConstraint(
                condition=Q(due_month__isnull=True) | Q(due_month__gte=1, due_month__lte=12),
                name="expenses_vendor_due_month_range",
            ),
            # no due date without a billing that has one; a yearly one is a day and a month, or not said
            models.CheckConstraint(
                condition=Q(billing__in=["", "prepaid"], due_day__isnull=True, due_month__isnull=True)
                | Q(billing__in=["subscription", "postpaid"], due_month__isnull=True)
                | Q(billing="yearly", due_day__isnull=True, due_month__isnull=True)
                | Q(billing="yearly", due_day__isnull=False, due_month__isnull=False),
                name="expenses_vendor_billing_shape",
            ),
        ]

    def __str__(self) -> str:
        return self.name


FX_DIGITS, FX_PLACES = 20, 10
REFERENCE_CYCLES = ("", "monthly", "yearly")


class ExpenseChangeError(Exception):
    """An attempt to change or delete an append-only row: a mistake is undone by a new row, never by an edit."""


APPEND_ONLY = "append-only rows are never changed or deleted: record a reversal, or a newer row"


class LedgerQuerySet(ExpenseQuerySet):
    def update(self, **kwargs):
        raise ExpenseChangeError(APPEND_ONLY)

    def delete(self):
        raise ExpenseChangeError(APPEND_ONLY)

    def bulk_update(self, objs, fields, batch_size=None):
        raise ExpenseChangeError(APPEND_ONLY)

    def update_or_create(self, *args, **kwargs):
        raise ExpenseChangeError(APPEND_ONLY)

    def _raw_delete(self, using):
        raise ExpenseChangeError(APPEND_ONLY)


class _LedgerRow(BaseModel):
    objects = ScopedManager.from_queryset(LedgerQuerySet)()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ExpenseChangeError(APPEND_ONLY)
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ExpenseChangeError(APPEND_ONLY)


class ExpenseCounter(models.Model):
    """The one row holding the last number given in the ledger. Locked (``SELECT ... FOR UPDATE``) in the transaction
    that records the row, so a refused write gives its number back; it only moves up by one (migration 0010)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    last = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name="expenses_counter_once")]

    def __str__(self) -> str:
        return f"EXP {self.last}"


class Expense(_LedgerRow):
    """Money the company spent (``expense``), or the cancellation of an earlier row (``reversal``). **Immutable from
    creation** (the model, its queryset and database triggers, migration 0004). A reversal copies the row it cancels,
    ``spent_on`` included, so every report nets the two to zero in the period of the mistake; ``recorded_at`` says
    when. A row is reversed at most once and a reversal is never reversed.

    ``number``: ``EXP-0043``, one gapless series over expenses and reversals in the order they were recorded; never
    reused.

    ``amount_minor``: integer minor units of ``currency``, above zero; the kind gives the direction. ``fx_rate``: how
    many ``fx_currency`` one unit of ``currency`` bought on the day, as entered; only ``reports.in_egp`` uses it.
    ``cycle``: empty for a one-off; nothing creates the next charge."""

    class Kind(models.TextChoices):
        EXPENSE = "expense"
        REVERSAL = "reversal"

    class Cycle(models.TextChoices):
        MONTHLY = "monthly"
        YEARLY = "yearly"

    number = models.CharField(max_length=14, unique=True)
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
            models.CheckConstraint(
                condition=Q(number__regex=r"^EXP-[0-9]{4,10}$"), name="expenses_expense_number_shape"
            ),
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


RECEIPT_MAX_BYTES = receipt_files.MAX_BYTES


class ExpenseReceipt(_LedgerRow):
    """The proof of an expense: a PDF or a photo, kept **in the database**, so it is private, in the panel's encrypted
    backups and served only by the permission-checked download. Never changed, replaced or deleted (the model, its
    queryset and the triggers of migration 0008); a wrong one is marked by an ``ExpenseReceiptWithdrawal``.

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


# --- the partners: what they put in or lent, and their default shares (docs/design/partners.md) ----------------------

FULL_SHARE = 10_000  # basis points: the shares in force on a day are usable only when they add up to this


class PartnerQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(PARTNERS_READERS)


class PartnerLedgerQuerySet(LedgerQuerySet):
    scope_permissions = frozenset(PARTNERS_READERS)


class Partner(BaseModel):
    """Someone who owns a part of the company. The name is typed in the panel and lives only here."""

    name = models.CharField(max_length=NAME_MAX)
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(PartnerQuerySet)()

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="expenses_partner_name_once"),
            models.CheckConstraint(condition=~Q(name=""), name="expenses_partner_named"),
        ]

    def __str__(self) -> str:
        return self.name


class PartnerShare(_LedgerRow):
    """A partner's default profit share from ``starts_on`` until their next row. **Immutable from creation** (database
    triggers, migration 0006). In force on a day: each partner's row with the latest ``starts_on`` up to that day, and
    of two with the same start the one recorded last. Zero ends a share.

    A row is always a default. A contract's own split can come later as a new nullable ``contract`` column (null: the
    default) or a table of its own; no stored row changes for it."""

    partner = models.ForeignKey(Partner, on_delete=models.PROTECT, related_name="shares")
    share_bps = models.PositiveSmallIntegerField()
    starts_on = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(PartnerLedgerQuerySet)()

    class Meta:
        ordering = ["-starts_on", "-recorded_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(share_bps__lte=FULL_SHARE), name="expenses_partnershare_bounded"),
        ]
        indexes = [models.Index(fields=["partner", "starts_on"], name="expenses_partnershare_day")]

    def __str__(self) -> str:
        return f"{self.partner_id} {self.starts_on}"


class PartnerEntry(_LedgerRow):
    """Money between a partner and the company: a ``contribution``, a ``loan`` to it, or a ``loan_repayment`` by it.
    **Never revenue, an expense or a payment.** Immutable from creation (database triggers, migration 0006). A row
    with ``reverses`` cancels that one: it copies it, its kind and day included, and counts with a minus sign. A row is
    reversed at most once and a reversal is never reversed. ``amount_minor``: minor units of ``currency``, above
    zero."""

    class Kind(models.TextChoices):
        CONTRIBUTION = "contribution"
        LOAN = "loan"
        LOAN_REPAYMENT = "loan_repayment"

    partner = models.ForeignKey(Partner, on_delete=models.PROTECT, related_name="entries")
    kind = models.CharField(max_length=14, choices=Kind.choices)
    happened_on = models.DateField()
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    note = models.CharField(max_length=NOTE_MAX, blank=True, default="")
    reverses = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by")
    reason = models.CharField(max_length=NOTE_MAX, blank=True, default="")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(PartnerLedgerQuerySet)()

    class Meta:
        ordering = ["-happened_on", "-recorded_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="expenses_partnerentry_amount_positive"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="expenses_partnerentry_currency_iso"),
            models.CheckConstraint(
                condition=Q(kind__in=["contribution", "loan", "loan_repayment"]),
                name="expenses_partnerentry_kind_known",
            ),
            models.CheckConstraint(
                condition=Q(reverses__isnull=False) & ~Q(reason="") | Q(reverses__isnull=True, reason=""),
                name="expenses_partnerentry_reversal_shape",
            ),
        ]
        indexes = [
            models.Index(fields=["happened_on"], name="expenses_partnerentry_day"),
            models.Index(fields=["partner", "currency"], name="expenses_partnerentry_balance"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.pk}"
