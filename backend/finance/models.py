"""A client's contracts (design/finance.md §1.1), PR F1.

``Contract``: one per signed agreement, with a free reference from the paper (``number``, unique per client). Its terms
live in its versions. ``ends_on`` is null while the agreement is open-ended and is set once, when it ends (with a
reason and a step-up). A contract is never deleted.

``ContractVersion``: the terms from ``starts_on``. **Append-only**: a change of terms is a new version; nothing updates
or deletes a version, through the model, its queryset or any database client (triggers, migration 0002). Versions of
a contract have strictly increasing ``starts_on`` and ``version`` 1, 2, ... (unique constraints, the service and an
insert trigger), so at most one version is in force on any day. A version's end is derived, never stored: the day
before its successor's ``starts_on``, else the contract's ``ends_on``.

``CommissionTerms``: part of a version (one-to-one; absent: no commission), written with it and append-only like it.
**No default anywhere**: no rate, minimum or cap in code, settings, fixtures or migrations (a guard test). Terms without
a rate produce no commission line (``commission_terms_in_force``).

Every amount is an integer in minor units with an ISO 4217 code; rates are integer basis points. No float exists in
this app (a guard test).
"""

from __future__ import annotations

from datetime import date, timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import COST_HISTORY_READERS, Client, Server

VIEW = "finance.view"
MANAGE = "finance.manage"
READERS = (VIEW, MANAGE)  # finance.manage reads back what it writes
CURRENCY = r"^[A-Z]{3}$"  # ISO 4217, upper case
MAX_BASIS_POINTS = 10_000  # a bound (100 %), never a rate: there is no default rate (design/finance.md §3.3)
MAX_TIERS = 10


class AppendOnlyError(Exception):
    """An attempt to change or delete a contract version or its commission terms."""


class FinanceQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class AppendOnlyQuerySet(FinanceQuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("contract versions and commission terms are never updated: add a new version")

    def delete(self):
        raise AppendOnlyError("contract versions and commission terms are never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("contract versions and commission terms are never updated: add a new version")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("contract versions and commission terms are never updated: add a new version")

    def _raw_delete(self, using):
        raise AppendOnlyError("contract versions and commission terms are never deleted")


class _AppendOnly(BaseModel):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError(f"a {type(self).__name__} is never updated: add a new version")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError(f"a {type(self).__name__} is never deleted")


class Contract(BaseModel):
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="finance_contracts")
    number = models.CharField(max_length=40)  # the reference on the signed paper
    ends_on = models.DateField(null=True, blank=True)  # null: open-ended; set once
    end_reason = models.CharField(max_length=500, blank=True, default="")  # never audited as text
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    ended_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(FinanceQuerySet)()

    class Meta:
        ordering = ["client_id", "created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["client", "number"], name="finance_contract_number_per_client"),
            models.CheckConstraint(condition=~Q(number=""), name="finance_contract_number_not_empty"),
            models.CheckConstraint(
                condition=Q(ends_on__isnull=True, end_reason="", ended_at__isnull=True)
                | Q(ends_on__isnull=False, ended_at__isnull=False),
                name="finance_contract_end_recorded_together",
            ),
        ]

    def __str__(self) -> str:
        return self.number


class ContractVersion(_AppendOnly):
    class BillingPeriod(models.TextChoices):
        MONTH = "month"

    contract = models.ForeignKey(Contract, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()  # 1, 2, ... per contract
    starts_on = models.DateField()
    plan = models.CharField(max_length=100)  # a commercial name
    # The features package the plan is meant to give: display only. Finance never changes a package (§1.1).
    package = models.ForeignKey("features.Package", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    base_fee_minor = models.BigIntegerField(null=True, blank=True)  # null: no base fee
    currency = models.CharField(max_length=3)
    billing_period = models.CharField(max_length=5, choices=BillingPeriod.choices)
    # Null until the owner answers FQ7: no code path sets it in F1, and an invoice without terms has no due date.
    payment_terms_days = models.PositiveSmallIntegerField(null=True, blank=True)
    signed_on = models.DateField(null=True, blank=True)
    supersedes = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="superseded_by"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        ordering = ["contract_id", "version"]
        constraints = [
            models.UniqueConstraint(fields=["contract", "version"], name="finance_version_number_per_contract"),
            models.UniqueConstraint(fields=["contract", "starts_on"], name="finance_version_start_per_contract"),
            models.CheckConstraint(condition=Q(version__gte=1), name="finance_version_positive"),
            models.CheckConstraint(
                condition=Q(base_fee_minor__isnull=True) | Q(base_fee_minor__gte=0),
                name="finance_base_fee_not_negative",
            ),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_version_currency_iso"),
            models.CheckConstraint(condition=~Q(plan=""), name="finance_version_plan_not_empty"),
        ]

    def __str__(self) -> str:
        return f"{self.contract_id} v{self.version}"


class CommissionTerms(_AppendOnly):
    """How the commission of a month would be computed (design/finance.md §3). Which model applies, and its numbers,
    are the owner's (FQ1 to FQ3): nothing here has a default, and F1 computes no commission."""

    class Model(models.TextChoices):
        PERCENT = "percent"
        FLAT = "flat"
        TIERED = "tiered"
        HYBRID = "hybrid"

    class Base(models.TextChoices):
        PAID_ORDERS = "paid_orders"

    contract_version = models.OneToOneField(ContractVersion, on_delete=models.PROTECT, related_name="commission_terms")
    model = models.CharField(max_length=7, choices=Model.choices)
    rate_bp = models.PositiveIntegerField(null=True, blank=True)  # basis points; null: no rate, no commission line
    # [{"from_minor": int, "rate_bp": int}], at most 10, from_minor strictly increasing; only for the tiered model.
    tiers = models.JSONField(null=True, blank=True)
    minimum_minor = models.BigIntegerField(null=True, blank=True)
    cap_minor = models.BigIntegerField(null=True, blank=True)
    base = models.CharField(max_length=11, choices=Base.choices)
    currency = models.CharField(max_length=3)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        ordering = ["contract_version_id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(rate_bp__isnull=True) | Q(rate_bp__lte=MAX_BASIS_POINTS), name="finance_terms_rate_bounds"
            ),
            models.CheckConstraint(
                condition=Q(minimum_minor__isnull=True) | Q(minimum_minor__gte=0), name="finance_terms_minimum_bounds"
            ),
            models.CheckConstraint(
                condition=Q(cap_minor__isnull=True) | Q(cap_minor__gte=0), name="finance_terms_cap_bounds"
            ),
            models.CheckConstraint(
                condition=Q(cap_minor__isnull=True)
                | Q(minimum_minor__isnull=True)
                | Q(cap_minor__gte=models.F("minimum_minor")),
                name="finance_terms_cap_not_below_minimum",
            ),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_terms_currency_iso"),
        ]

    @property
    def has_rate(self) -> bool:
        """A rate is set: a flat rate, or at least one tier. Nothing else may stand in for one."""
        return self.rate_bp is not None or bool(self.tiers)


# --- reads used by the service and later PRs -------------------------------------------------------------------------


def version_end(version: ContractVersion, successor: ContractVersion | None) -> date | None:
    """A version's last day: the day before its successor starts, else the contract's end (null: open-ended)."""
    if successor is not None:
        return successor.starts_on - timedelta(days=1)
    return version.contract.ends_on


def version_in_force(versions: list[ContractVersion], contract: Contract, day: date) -> ContractVersion | None:
    """The one version of ``contract`` in force on ``day`` (``versions``: the contract's versions), or None."""
    if contract.ends_on is not None and day > contract.ends_on:
        return None
    started = [v for v in versions if v.contract_id == contract.pk and v.starts_on <= day]
    return max(started, key=lambda v: v.starts_on, default=None)


def commission_terms_in_force(version: ContractVersion | None) -> CommissionTerms | None:
    """The terms a commission line may use, or None: no version, no terms, or terms without a rate mean **no
    commission line** (design/finance.md §3.3). Nothing supplies a rate that the terms do not carry."""
    if version is None:
        return None
    try:
        terms = version.commission_terms
    except CommissionTerms.DoesNotExist:
        return None
    return terms if terms.has_rate else None


# --- server cost per month (design/finance.md §1.6, §1.7; PR F3) -----------------------------------------------------


class CostMonthQuerySet(ScopedQuerySet):
    """Read with ``finance.view``, or with ``servers.costs`` narrowed to the servers the reader may see (the views)."""

    scope_permissions = frozenset(COST_HISTORY_READERS)


class ServerCostMonth(BaseModel):
    """What a server cost in one closed Cairo month, in one currency (``finance.server_costs``): computed from the
    server's cost history (``fleet.ServerCostChange``) by the beat job on the 2nd of the next month, or by
    ``manage.py finance_cost_months --month YYYY-MM``. A re-run replaces the month's rows in one transaction.

    ``amount_minor``: integer minor units of ``currency``, rounded once for the row (``ROUND_HALF_UP``). A yearly cost
    counts as one twelfth a month; a change inside the month is counted by days (``days_counted`` of the month's
    days carried this currency's cost). A month whose cost changed currency has one row per currency: two currencies
    are never added. ``client``: the client the server served (null: inventory); there is no assignment history yet,
    so it is the server's client when the month is computed. ``provider`` and ``plan``: from the newest change in force
    that month in this currency."""

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="cost_months")
    month = models.DateField()  # the month's first day
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, blank=True, related_name="cost_months")
    provider = models.CharField(max_length=100, blank=True, default="")
    plan = models.CharField(max_length=100, blank=True, default="")
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    days_counted = models.PositiveSmallIntegerField()

    objects = ScopedManager.from_queryset(CostMonthQuerySet)()

    class Meta:
        ordering = ["month", "server_id", "currency"]
        constraints = [
            models.UniqueConstraint(fields=["server", "month", "currency"], name="finance_cost_month_per_currency"),
            models.CheckConstraint(condition=Q(month__day=1), name="finance_cost_month_first_day"),
            models.CheckConstraint(condition=Q(amount_minor__gte=0), name="finance_cost_month_not_negative"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_cost_month_currency_iso"),
            models.CheckConstraint(
                condition=Q(days_counted__gte=1, days_counted__lte=31), name="finance_cost_month_days"
            ),
        ]
        indexes = [models.Index(fields=["month", "client"], name="finance_cost_month_client")]

    def __str__(self) -> str:
        return f"{self.server_id} {self.month:%Y-%m} {self.currency}"


class FxRate(BaseModel):
    """A monthly exchange rate, entered by hand (design/finance.md §1.7, §6.3). **The table only, and empty**: no API,
    no screen and no code writes it. Rates are entered by hand later, and only if the owner's answer to FQ4 asks for a
    converted margin; the panel never calls a rate API (decision 18). A change will be a new row (the newest
    ``created_at`` wins), every change audited, by the PR that builds the entry."""

    month = models.DateField()  # the month's first day
    from_currency = models.CharField(max_length=3)
    to_currency = models.CharField(max_length=3)
    rate = models.DecimalField(max_digits=20, decimal_places=10)  # how many to_currency one from_currency buys
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    source_note = models.CharField(max_length=100, blank=True, default="")

    objects = ScopedManager.from_queryset(FinanceQuerySet)()

    class Meta:
        ordering = ["month", "from_currency", "to_currency", "created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(month__day=1), name="finance_fx_month_first_day"),
            models.CheckConstraint(condition=Q(rate__gt=0), name="finance_fx_rate_positive"),
            models.CheckConstraint(condition=Q(from_currency__regex=CURRENCY), name="finance_fx_from_iso"),
            models.CheckConstraint(condition=Q(to_currency__regex=CURRENCY), name="finance_fx_to_iso"),
            models.CheckConstraint(
                condition=~Q(from_currency=models.F("to_currency")), name="finance_fx_two_currencies"
            ),
        ]
