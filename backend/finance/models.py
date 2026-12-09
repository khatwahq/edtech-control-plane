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


# --- the signed monthly report (design/finance.md §1.4, §2; PR F2) ---------------------------------------------------

KEY_READERS = (VIEW, MANAGE, "servers.secrets")  # a report key's fingerprint and state are not secret
FINGERPRINT = r"^sha256:[0-9a-f]{64}$"


class KeyQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(KEY_READERS)


class ReportSigningKey(BaseModel):
    """A server's Ed25519 **public** key for its monthly reports (design/finance.md §2.3). The private half exists only
    on the client server. Stored ``pending`` when the server first presents it; only a person (an Owner or a holder of
    ``servers.secrets``, with a fresh step-up, comparing the fingerprint) makes it ``trusted``, never the first sight.
    Trusting a rotation candidate retires the server's trusted key, which stays here so its old reports can be checked
    again. ``revoked`` (a suspected leak) is final: the reports it signed are marked, never deleted."""

    class State(models.TextChoices):
        PENDING = "pending"
        TRUSTED = "trusted"
        RETIRED = "retired"
        REVOKED = "revoked"

    server = models.ForeignKey("fleet.Server", on_delete=models.PROTECT, related_name="+")
    public_bytes = models.BinaryField(max_length=32)
    fingerprint = models.CharField(max_length=71)  # "sha256:" + hex SHA-256 of the 32 public bytes
    state = models.CharField(max_length=7, choices=State.choices, default=State.PENDING)
    first_seen_at = models.DateTimeField()
    trusted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    trusted_at = models.DateTimeField(null=True, blank=True)
    retired_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(KeyQuerySet)()

    class Meta:
        ordering = ["server_id", "first_seen_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["server", "fingerprint"], name="finance_report_key_once_per_server"),
            models.UniqueConstraint(
                fields=["server"], condition=Q(state="trusted"), name="finance_report_key_one_trusted_per_server"
            ),
            models.CheckConstraint(condition=Q(fingerprint__regex=FINGERPRINT), name="finance_report_key_fingerprint"),
            models.CheckConstraint(
                condition=Q(state__in=["pending", "trusted", "retired", "revoked"]), name="finance_report_key_state"
            ),
            # trusted only by a person, at a known time: never on first sight
            models.CheckConstraint(
                condition=Q(state="pending", trusted_at__isnull=True)
                | Q(state="revoked")
                | Q(state__in=["trusted", "retired"], trusted_at__isnull=False, trusted_by__isnull=False),
                name="finance_report_key_trusted_by_a_person",
            ),
        ]

    def __str__(self) -> str:
        return self.fingerprint


class ReportQuerySet(FinanceQuerySet):
    pass


class MonthlyReport(BaseModel):
    """One accepted version of a client's monthly report (design/finance.md §1.4, §2.4). ``payload`` is the exact bytes
    the server signed and ``signature`` its Ed25519 signature over ``edtech-monthly/1\\n`` + payload, so anyone can
    check it again later (``manage.py finance_verify_reports``). The bytes, the signature, the signer and the (client,
    period, version) never change and nothing is deleted (database triggers, migration 0004); a higher version
    supersedes this one and both stay. Kept for the life of the client. A report signed by a key revoked later is
    marked (``signer_revoked``), never deleted.

    ``rejected`` (FQ12, decision 44): a person resolving a conflict chose another report of this version (a
    ``MonthlyReportCandidate``); a new row holds the chosen bytes and ``supersedes`` this one. The rejected row stays
    stored, and no longer holds its (client, period, version).

    ``totals``: the parsed totals, integers of minor units per currency and method. ``daily_check`` compares the days
    with the agent's daily business numbers (§2.6): a mark, never a block; ``mismatch_days`` are shown only to holders
    of ``finance.view`` and ``clients.business_metrics``."""

    class State(models.TextChoices):
        ACCEPTED = "accepted"
        SUPERSEDED = "superseded"
        REJECTED = "rejected"

    class Check(models.TextChoices):
        OK = "ok"
        MISMATCH = "mismatch"
        NO_DAILY_DATA = "no_daily_data"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    server = models.ForeignKey("fleet.Server", on_delete=models.PROTECT, related_name="+")  # the sender
    period = models.DateField()  # the month's first day
    version = models.PositiveIntegerField()
    payload = models.BinaryField(max_length=32 * 1024)
    payload_sha256 = models.CharField(max_length=64)
    signature = models.BinaryField(max_length=64)
    signer = models.ForeignKey(ReportSigningKey, on_delete=models.PROTECT, related_name="reports")
    received_at = models.DateTimeField()
    late = models.BooleanField(default=False)  # received after the 3rd of the next month (Cairo)
    state = models.CharField(max_length=10, choices=State.choices, default=State.ACCEPTED)
    totals = models.JSONField(default=list)
    daily_check = models.CharField(max_length=13, choices=Check.choices)
    mismatch_days = models.JSONField(default=list)  # ISO dates
    # the version this one replaced (its ``superseded_by`` is this row): set at insert, never changed
    supersedes = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="superseded_by"
    )
    signer_revoked = models.BooleanField(default=False)

    objects = ScopedManager.from_queryset(ReportQuerySet)()

    class Meta:
        ordering = ["client_id", "period", "version"]
        constraints = [
            # a rejected row (its conflict resolved for another report of its version) no longer holds the version
            models.UniqueConstraint(
                fields=["client", "period", "version"],
                condition=~Q(state="rejected"),
                name="finance_report_version_once",
            ),
            models.UniqueConstraint(
                fields=["client", "period"], condition=Q(state="accepted"), name="finance_report_one_accepted"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="finance_report_version_positive"),
            models.CheckConstraint(condition=Q(period__day=1), name="finance_report_period_first_day"),
            models.CheckConstraint(
                condition=Q(daily_check__in=["ok", "mismatch", "no_daily_data"]), name="finance_report_check_known"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.client_id} {self.period:%Y-%m} v{self.version}"


class RefusalQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class MonthlyReportRefusal(models.Model):
    """A refused monthly report (design/finance.md §1.4): the code only, never anything of the body."""

    id = models.BigAutoField(primary_key=True)
    server = models.ForeignKey("fleet.Server", on_delete=models.PROTECT, related_name="+")
    period = models.DateField(null=True, blank=True)  # known only once the payload was read
    code = models.CharField(max_length=32)
    at = models.DateTimeField()

    objects = ScopedManager.from_queryset(RefusalQuerySet)()

    class Meta:
        ordering = ["at", "id"]
        indexes = [models.Index(fields=["server", "at"], name="finance_refusal_server_at")]

    def __str__(self) -> str:
        return f"{self.server_id} {self.code}"


class CandidateQuerySet(ScopedQuerySet):
    """Listed with ``finance.view`` only: a candidate's totals are a client's business numbers (FQ12)."""

    scope_permissions = frozenset((VIEW,))

    def update(self, **kwargs):
        raise AppendOnlyError("a report candidate's state moves only through the conflict resolution")

    def delete(self):
        raise AppendOnlyError("report candidates are never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("a report candidate's state moves only through the conflict resolution")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("a report candidate's state moves only through the conflict resolution")

    def _raw_delete(self, using):
        raise AppendOnlyError("report candidates are never deleted")


MAX_CANDIDATES = 5  # distinct conflicting reports kept per (client, period, version); past that, refused unkept


class MonthlyReportCandidate(BaseModel):
    """A second report of a version already held, with other bytes (FQ12, decision 44): kept, so a person with
    ``finance.manage`` can compare both and choose (``finance.conflicts``); the ingest still answers ``409
    version_conflict``. Stored only after the trusted key's signature and the schema have passed, only distinct bytes
    per (client, period, version), and at most ``MAX_CANDIDATES`` of them.

    Append-only like the other finance tables: the content never changes and nothing is deleted (the model, its
    queryset and the triggers of migration 0009). Only ``state`` moves, once, from ``open`` to ``chosen`` or
    ``rejected``, through the resolution."""

    class State(models.TextChoices):
        OPEN = "open"
        CHOSEN = "chosen"
        REJECTED = "rejected"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    server = models.ForeignKey("fleet.Server", on_delete=models.PROTECT, related_name="+")  # the sender
    period = models.DateField()  # the month's first day
    version = models.PositiveIntegerField()
    payload = models.BinaryField(max_length=32 * 1024)
    payload_sha256 = models.CharField(max_length=64)
    signature = models.BinaryField(max_length=64)
    signer = models.ForeignKey(ReportSigningKey, on_delete=models.PROTECT, related_name="candidates")
    received_at = models.DateTimeField()
    totals = models.JSONField(default=list)  # as MonthlyReport.totals
    state = models.CharField(max_length=8, choices=State.choices, default=State.OPEN)

    objects = ScopedManager.from_queryset(CandidateQuerySet)()

    class Meta:
        ordering = ["client_id", "period", "version", "received_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["client", "period", "version", "payload_sha256"], name="finance_candidate_bytes_once"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="finance_candidate_version_positive"),
            models.CheckConstraint(condition=Q(period__day=1), name="finance_candidate_period_first_day"),
            models.CheckConstraint(
                condition=Q(state__in=["open", "chosen", "rejected"]), name="finance_candidate_state_known"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.client_id} {self.period:%Y-%m} v{self.version} candidate"

    def save(self, *args, **kwargs):
        if self._state.adding:
            kwargs["force_insert"] = True
        elif set(kwargs.get("update_fields") or ()) - {"state", "updated_at"} or not kwargs.get("update_fields"):
            raise AppendOnlyError("a report candidate keeps its content: only its state moves")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("a report candidate is never deleted")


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


# --- payments (design/finance.md §1.3, §9.3; PR F4) ------------------------------------------------------------------

RECORD_PAYMENT = "finance.record_payment"
PAYMENT_READERS = (VIEW, RECORD_PAYMENT)  # §7.1: finance.view reads a client's payments; the recorder reads back
REFERENCE_MAX = 100
NOTE_MAX = 500


class PaymentChangeError(AppendOnlyError):
    """An attempt to change or delete a payment: a mistake is undone by a reversal row, never by an edit."""


class PaymentQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(PAYMENT_READERS)

    def update(self, **kwargs):
        raise PaymentChangeError("payments are never changed: record a reversal")

    def delete(self):
        raise PaymentChangeError("payments are never deleted: record a reversal")

    def bulk_update(self, objs, fields, batch_size=None):
        raise PaymentChangeError("payments are never changed: record a reversal")

    def update_or_create(self, *args, **kwargs):
        raise PaymentChangeError("payments are never changed: record a reversal")

    def _raw_delete(self, using):
        raise PaymentChangeError("payments are never deleted: record a reversal")


class Payment(BaseModel):
    """Money received from a client (``payment``), returned to it (``refund``), or the cancellation of an earlier row
    (``reversal``), recorded by hand (decision 5): no gateway, no card data, no receipt file. **Immutable from
    creation** (design/finance.md §1.3; the model, its queryset and database triggers, migration 0007): a mistake is
    undone by a ``reversal`` that names the row it cancels, with a reason, and copies its amount, currency and method.
    A row is reversed at most once (a unique constraint on ``reverses``, and its lock), and a reversal is never
    reversed (the service and an insert trigger).

    Recorded against a client only: invoices come with PR F5, which adds the invoice link with its overpayment and
    currency checks. One payment will pay one invoice (no allocation table; a decision F4 records for the owner).
    No balance or credit is computed here (F5).

    ``amount_minor``: an integer of minor units of ``currency``, above zero; the kind gives the direction."""

    class Kind(models.TextChoices):
        PAYMENT = "payment"
        REFUND = "refund"
        REVERSAL = "reversal"

    class Method(models.TextChoices):
        BANK_TRANSFER = "bank_transfer"
        INSTAPAY = "instapay"
        WALLET = "wallet"
        CASH = "cash"
        OTHER = "other"

    class DuplicateReason(models.TextChoices):
        """Why a person recorded a payment the panel took for a possible duplicate (§9.3): a code, never an amount."""

        SEPARATE_PAYMENT = "separate_payment"  # a second payment of the same amount, really received
        OTHER = "other"  # explained in the note

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="finance_payments")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    method = models.CharField(max_length=13, choices=Method.choices)
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    received_on = models.DateField()  # a Cairo day, never in the future; a reversal's: the Cairo day it was recorded
    reference = models.CharField(max_length=REFERENCE_MAX, blank=True, default="")  # the bank's; empty: none given
    note = models.CharField(max_length=NOTE_MAX, blank=True, default="")
    reverses = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by"
    )  # one-to-one: a row is reversed at most once
    reason = models.CharField(max_length=NOTE_MAX, blank=True, default="")  # a reversal's, required; never audited
    duplicate_confirmed = models.BooleanField(default=False)
    duplicate_reason = models.CharField(max_length=16, choices=DuplicateReason.choices, blank=True, default="")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(PaymentQuerySet)()

    class Meta:
        ordering = ["client_id", "-received_on", "-recorded_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["client", "method", "reference"],
                condition=~Q(reference=""),
                name="finance_payment_reference_once",
            ),
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="finance_payment_amount_positive"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_payment_currency_iso"),
            models.CheckConstraint(
                condition=Q(kind__in=["payment", "refund", "reversal"]), name="finance_payment_kind_known"
            ),
            models.CheckConstraint(
                condition=Q(method__in=["bank_transfer", "instapay", "wallet", "cash", "other"]),
                name="finance_payment_method_known",
            ),
            # a reversal names what it cancels and why, and carries no reference of its own; the others name nothing
            models.CheckConstraint(
                condition=Q(kind="reversal", reverses__isnull=False, reference="")
                & ~Q(reason="")
                & Q(duplicate_confirmed=False)
                | Q(kind__in=["payment", "refund"], reverses__isnull=True, reason=""),
                name="finance_payment_reversal_shape",
            ),
            models.CheckConstraint(
                condition=Q(duplicate_confirmed=False, duplicate_reason="")
                | Q(duplicate_confirmed=True, duplicate_reason__in=["separate_payment", "other"]),
                name="finance_payment_duplicate_reason",
            ),
        ]
        indexes = [models.Index(fields=["client", "currency", "method", "received_on"], name="finance_payment_dup")]

    def __str__(self) -> str:
        return f"{self.kind} {self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PaymentChangeError("a payment is never changed: record a reversal")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PaymentChangeError("a payment is never deleted: record a reversal")
