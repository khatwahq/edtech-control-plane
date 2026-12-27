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
REVENUE = "finance.revenue"  # the revenue dashboard (PR F8): reads invoice totals, credit notes and rates, nothing else
READERS = (VIEW, MANAGE)  # finance.manage reads back what it writes
REVENUE_READERS = frozenset((*READERS, REVENUE))
CURRENCY = r"^[A-Z]{3}$"  # ISO 4217, upper case
PAYMENT_FX_CURRENCY = "EGP"  # what a payment's own rate converts to (finance.payment_fx)
FX_DIGITS, FX_PLACES = 20, 10  # a payment's rate, as an expense's
MAX_BASIS_POINTS = 10_000  # a bound (100 %), never a rate: there is no default rate (design/finance.md §3.3)
MAX_TIERS = 10
MAX_BANDS = 10  # student bands of the student_band model (design/finance.md §11.1)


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
    # The contract's one-off value, what the client hub's balance is counted from (finance.hub_money). Never invoiced
    # by itself and never derived from the base fee. Null: not stated, so the balance is unknown (never zero).
    upfront_minor = models.BigIntegerField(null=True, blank=True)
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
            models.CheckConstraint(
                condition=Q(upfront_minor__isnull=True) | Q(upfront_minor__gte=0),
                name="finance_upfront_not_negative",
            ),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_version_currency_iso"),
            models.CheckConstraint(condition=~Q(plan=""), name="finance_version_plan_not_empty"),
        ]

    def __str__(self) -> str:
        return f"{self.contract_id} v{self.version}"


class CommissionTerms(_AppendOnly):
    """How the commission of a month is computed (design/finance.md §3, §11.1; ``finance.commission``). Which model
    applies, and its numbers, are the owner's: nothing here has a default.

    - ``student_band``: the month's base times the rate of the band the client's student count falls in (the whole
      base at that one rate). ``bands``: ``[{"from_students": int >= 1, "rate_bp": int | null}]``, at most 10, the
      first from 1, strictly increasing; a null rate is "negotiated per contract": ``rate_bp`` on these terms is the
      contract's rate for it, and without one there is no commission line.
    - ``flat``: ``minimum_minor`` is the month's fee.
    - ``hybrid`` (minimum-or-percent): ``max(minimum, base x rate)``; ``percent``: ``base x rate``.
    - ``per_order``: ``per_order_minor`` for each paid order of the month, in place of a percentage
      (``finance.orders`` says which orders count); it takes no rate and no bands.
    - ``tiered``: kept readable for the rows stored before PR F5; refused for new terms (``commission_model_retired``).
    """

    class Model(models.TextChoices):
        PERCENT = "percent"
        FLAT = "flat"
        TIERED = "tiered"  # retired (design/finance.md §11.1): readable, never written again
        HYBRID = "hybrid"
        STUDENT_BAND = "student_band"
        PER_ORDER = "per_order"  # an option of one contract, never the Settings' default

    class Base(models.TextChoices):
        PAID_ORDERS = "paid_orders"

    contract_version = models.OneToOneField(ContractVersion, on_delete=models.PROTECT, related_name="commission_terms")
    model = models.CharField(max_length=12, choices=Model.choices)
    rate_bp = models.PositiveIntegerField(null=True, blank=True)  # basis points; null: no rate, no commission line
    # [{"from_minor": int, "rate_bp": int}], at most 10, from_minor strictly increasing; only for the tiered model.
    tiers = models.JSONField(null=True, blank=True)
    # [{"from_students": int, "rate_bp": int | null}]; only for the student_band model (design/finance.md §11.1)
    bands = models.JSONField(null=True, blank=True)
    minimum_minor = models.BigIntegerField(null=True, blank=True)
    cap_minor = models.BigIntegerField(null=True, blank=True)
    per_order_minor = models.BigIntegerField(null=True, blank=True)  # only for the per_order model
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
            models.CheckConstraint(
                condition=Q(per_order_minor__isnull=True) | Q(per_order_minor__gte=0, model="per_order"),
                name="finance_terms_per_order_bounds",
            ),
            models.CheckConstraint(
                condition=~Q(model="per_order") | Q(rate_bp__isnull=True, tiers__isnull=True, bands__isnull=True),
                name="finance_terms_per_order_alone",
            ),
        ]

    @property
    def has_rate(self) -> bool:
        """Every number the model needs is set (design/finance.md §3.3). Nothing else may stand in for one."""
        return terms_have_numbers(
            self.model,
            rate_bp=self.rate_bp,
            minimum_minor=self.minimum_minor,
            tiers=self.tiers,
            bands=self.bands,
            per_order_minor=self.per_order_minor,
        )


def terms_have_numbers(model: str | None, *, rate_bp, minimum_minor, tiers, bands, per_order_minor=None) -> bool:
    """Whether commission terms carry the number their model needs: a rate for ``percent`` and ``hybrid``, the fee
    (``minimum_minor``) for ``flat``, at least one band for ``student_band`` (a band's own null rate is decided when
    the band is picked), the amount for ``per_order``, a rate or a tier for the retired ``tiered``.
    Without it there is no commission line."""
    Model = CommissionTerms.Model
    if model in (Model.PERCENT, Model.HYBRID):
        return rate_bp is not None
    if model in (Model.FLAT,):
        return minimum_minor is not None
    if model in (Model.STUDENT_BAND,):
        return bool(bands)
    if model in (Model.PER_ORDER,):
        return per_order_minor is not None
    if model in (Model.TIERED,):
        return rate_bp is not None or bool(tiers)
    return False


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
    ``servers.secrets``, with a fresh step-up, comparing the fingerprint) makes it ``trusted``, never the first sight
    of an unknown key. The one exception (owner, 16 Dec 14:12, GAP 4c): a first key whose fingerprint equals the one
    the panel's own "Prepare server" read from the setup's result line over pinned SSH (``ReportKeyPin``) is trusted
    by the system on first sight, ``trusted_from_prepare`` naming that prepare. Trusting a rotation candidate retires
    the server's trusted key, which stays here so its old reports can be checked again. ``revoked`` (a suspected leak)
    is final: the reports it signed are marked, never deleted."""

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
    # GAP 4c: the ``deployments.ServerPrepare`` whose pinned result line named this key (an id, not a foreign key:
    # finance never imports deployments). Set only by the system's trust on first sight; ``trusted_by`` stays empty.
    trusted_from_prepare = models.UUIDField(null=True, blank=True)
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
            # trusted at a known time by a person, or by the system from the server's own prepare (GAP 4c), never both
            models.CheckConstraint(
                condition=Q(state="pending", trusted_at__isnull=True, trusted_from_prepare__isnull=True)
                | Q(state="revoked")
                | Q(
                    state__in=["trusted", "retired"],
                    trusted_at__isnull=False,
                    trusted_by__isnull=False,
                    trusted_from_prepare__isnull=True,
                )
                | Q(
                    state__in=["trusted", "retired"],
                    trusted_at__isnull=False,
                    trusted_by__isnull=True,
                    trusted_from_prepare__isnull=False,
                ),
                name="finance_report_key_trusted_by_person_or_prepare",
            ),
        ]

    def __str__(self) -> str:
        return self.fingerprint


class ReportKeyPin(BaseModel):
    """The report key a server's own setup made, as the panel's "Prepare server" read it (GAP 4c; owner 16 Dec 14:12,
    the installer route): the ``report_key_fingerprint`` of the setup's result line, read over the pinned root SSH
    session, recorded when that prepare ended ``ok``. One row per server: a later prepare that ends ``ok`` with a
    fingerprint replaces it (the setup never regenerates an existing key). Public: a fingerprint and ids only. Read by
    the monthly ingest (``finance.monthly._present``) to trust that key on first sight; written only by
    ``finance.report_keys.pin_from_prepare``."""

    server = models.OneToOneField("fleet.Server", on_delete=models.PROTECT, related_name="+")
    fingerprint = models.CharField(max_length=71)
    prepare_id = models.UUIDField()  # the deployments.ServerPrepare that read it (an id: finance never imports it)
    pinned_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(KeyQuerySet)()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(fingerprint__regex=FINGERPRINT), name="finance_report_key_pin_fingerprint"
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
    queryset and the triggers of migration 0011). Only ``state`` moves, once, from ``open`` to ``chosen`` or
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


class FxRateChangeError(AppendOnlyError):
    """An attempt to change or delete an exchange rate: a change is a new row (the newest wins)."""


class FxRateQuerySet(ScopedQuerySet):
    """Read with ``finance.view`` or ``finance.manage`` (the rates screen), or ``finance.revenue`` (the dashboard's
    converted margin). Never changed or deleted in bulk."""

    scope_permissions = REVENUE_READERS

    def update(self, **kwargs):
        raise FxRateChangeError("an exchange rate is never changed: enter a new one")

    def delete(self):
        raise FxRateChangeError("an exchange rate is never deleted: enter a new one")

    def bulk_update(self, objs, fields, batch_size=None):
        raise FxRateChangeError("an exchange rate is never changed: enter a new one")

    def update_or_create(self, *args, **kwargs):
        raise FxRateChangeError("an exchange rate is never changed: enter a new one")

    def _raw_delete(self, using):
        raise FxRateChangeError("an exchange rate is never deleted: enter a new one")


class FxRate(BaseModel):
    """A monthly exchange rate, entered by hand (design/finance.md §1.7, §6.3; PR F8: ``finance.fx``): ``rate`` is how
    many ``to_currency`` one ``from_currency`` buys in ``month``. The panel never calls a rate API (decision 18).

    **Append-only** (the model, its queryset and database triggers, migration 0014): a change is a new row for the
    same (month, from, to), and the newest ``created_at`` wins; nothing is updated or deleted, so the history stays.
    Entered with ``finance.manage`` and a fresh step-up (``finance.fx``), audited ``finance.fx_rate_set`` with the
    month and the currencies only, never the rate. Used only in that direction (``finance.revenue``): a rate from B to
    A is never inverted to convert A into B."""

    month = models.DateField()  # the month's first day
    from_currency = models.CharField(max_length=3)
    to_currency = models.CharField(max_length=3)
    rate = models.DecimalField(max_digits=20, decimal_places=10)  # how many to_currency one from_currency buys
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    source_note = models.CharField(max_length=100, blank=True, default="")

    objects = ScopedManager.from_queryset(FxRateQuerySet)()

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

    def __str__(self) -> str:
        return f"{self.month:%Y-%m} {self.from_currency}->{self.to_currency}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise FxRateChangeError("an exchange rate is never changed: enter a new one")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise FxRateChangeError("an exchange rate is never deleted: enter a new one")


# --- payments (design/finance.md §1.3, §9.3; PR F4) ------------------------------------------------------------------

RECORD_PAYMENT = "finance.record_payment"
PAYMENT_READERS = (VIEW, RECORD_PAYMENT)  # §7.1: finance.view reads a client's payments; the recorder reads back
REFERENCE_MAX = 100
NOTE_MAX = 500


class Service(models.TextChoices):
    """The company's services: money and costs are reported per service (design/finance.md §1.8)."""

    LMS = "lms"
    KHATWA_AI = "khatwa_ai"
    VSTREAM = "vstream"


SERVICE_VALUES = ["lms", "khatwa_ai", "vstream"]


class PaymentChangeError(AppendOnlyError):
    """An attempt to change or delete a payment: a mistake is undone by a reversal row, never by an edit."""


class PaymentQuerySet(ScopedQuerySet):
    # and finance.revenue, for the profit and loss totals only: the payment routes read with PAYMENT_READERS
    scope_permissions = frozenset((*PAYMENT_READERS, REVENUE))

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
    (``reversal``), recorded by hand (decision 5): no gateway, no card data. **Immutable from
    creation** (design/finance.md §1.3; the model, its queryset and database triggers, migration 0007): a mistake is
    undone by a ``reversal`` that names the row it cancels, with a reason, and copies its amount, currency and method.
    A row is reversed at most once (a unique constraint on ``reverses``, and its lock), and a reversal is never
    reversed (the service and an insert trigger).

    Recorded against a client. Which invoices it pays is a person's later (or simultaneous) act, on rows beside it:
    ``PaymentAllocation``. One payment may pay several invoices and one invoice may take several payments.

    ``amount_minor``: an integer of minor units of ``currency``, above zero; the kind gives the direction. ``fx_rate``:
    how many EGP one unit of ``currency`` was worth on the day, as entered; null: not given, and always for EGP. The
    profit and loss converts the row by it; no balance or settlement reads it (``finance.payment_fx``)."""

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

    class Purpose(models.TextChoices):
        """What the money is for (owner, 24 Dec): only ``upfront`` counts against the client's upfront value,
        ``revenue_share`` against its revenue share, ``other`` against neither. Null: not classified."""

        UPFRONT = "upfront"
        REVENUE_SHARE = "revenue_share"
        OTHER = "other"

    class DuplicateReason(models.TextChoices):
        """Why a person recorded a payment the panel took for a possible duplicate (§9.3): a code, never an amount."""

        SEPARATE_PAYMENT = "separate_payment"  # really a second payment or refund, not the same one twice
        OTHER = "other"  # explained in the note

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="finance_payments")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    method = models.CharField(max_length=13, choices=Method.choices)
    # as recorded; what it counts as now is ``finance.payment_purpose`` (a later tag can classify or correct it).
    # null: not classified (every row before migration 0020, and any recorded without one); never guessed or backfilled.
    # A refund states its own (it names no payment); a reversal copies the row it cancels (service and trigger).
    purpose = models.CharField(max_length=13, choices=Purpose.choices, null=True, blank=True)  # noqa: DJ001
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    # a refund has its own day's rate (it names no payment); a reversal copies its row's (service and trigger)
    fx_rate = models.DecimalField(max_digits=FX_DIGITS, decimal_places=FX_PLACES, null=True, blank=True)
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
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="finance_payment_amount_positive"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_payment_currency_iso"),
            models.CheckConstraint(
                condition=Q(fx_rate__isnull=True) | Q(fx_rate__gt=0) & ~Q(currency=PAYMENT_FX_CURRENCY),
                name="finance_payment_fx_rate",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=["payment", "refund", "reversal"]), name="finance_payment_kind_known"
            ),
            models.CheckConstraint(
                condition=Q(method__in=["bank_transfer", "instapay", "wallet", "cash", "other"]),
                name="finance_payment_method_known",
            ),
            models.CheckConstraint(
                condition=Q(purpose__isnull=True) | Q(purpose__in=["upfront", "revenue_share", "other"]),
                name="finance_payment_purpose_known",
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


class PaymentTagQuerySet(PaymentQuerySet):
    """Append-only and read as payments are."""


class _PaymentTag(BaseModel):
    """What a person said about a payment or refund beside its row, which never changes, nor does its money.
    **Append-only** (the model, its queryset and database triggers): the row with the highest ``number`` counts, and an
    empty one takes the earlier ones back. A reversal has no tag: it follows the row it cancels."""

    number = models.PositiveIntegerField()  # 1, 2, ... per payment: the version a correction names
    tagged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(PaymentTagQuerySet)()

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"{self.payment_id} {self.number}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PaymentChangeError("a payment's tag is never changed: add a newer one")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PaymentChangeError("a payment's tag is never deleted: add a newer one")


class PaymentServiceTag(_PaymentTag):
    """The service a payment or refund is for: said with the payment, or later to correct it (triggers: migration
    0024; ``finance.payment_service`` holds the rule). Empty: not said."""

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="service_tags")
    service = models.CharField(max_length=9, choices=Service.choices, blank=True, default="")

    class Meta:
        ordering = ["payment_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["payment", "number"], name="finance_payment_tag_number"),
            models.CheckConstraint(condition=Q(number__gt=0), name="finance_payment_tag_number_positive"),
            models.CheckConstraint(
                condition=Q(service__in=["", *SERVICE_VALUES]), name="finance_payment_tag_service_known"
            ),
        ]


class PaymentPurposeTag(_PaymentTag):
    """What a payment or refund is for, classified or corrected after it was recorded (triggers: migration 0025;
    ``finance.payment_purpose`` holds the rule). Empty: what the payment's own row says."""

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="purpose_tags")
    purpose = models.CharField(max_length=13, choices=Payment.Purpose.choices, blank=True, default="")

    class Meta:
        ordering = ["payment_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["payment", "number"], name="finance_payment_purpose_tag_number"),
            models.CheckConstraint(condition=Q(number__gt=0), name="finance_payment_purpose_tag_positive"),
            models.CheckConstraint(
                condition=Q(purpose__in=["", "upfront", "revenue_share", "other"]),
                name="finance_payment_purpose_tag_known",
            ),
        ]


class _PaymentProof(BaseModel):
    """A row kept beside a payment for good. **Append-only**: the model, its queryset and database triggers."""

    objects = ScopedManager.from_queryset(PaymentTagQuerySet)()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PaymentChangeError("a payment's receipt is never changed: withdraw it and add another")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PaymentChangeError("a payment's receipt is never deleted: withdraw it")


class PaymentReceipt(_PaymentProof):
    """The proof of a payment or refund: a PDF or a photo, kept **in the database** as an expense's is, so it is
    private, in the panel's encrypted backups and served only by the permission-checked download. It can hold the
    payer's personal data. Never changed, replaced or deleted (triggers: migration 0032); a wrong one is marked by a
    ``PaymentReceiptWithdrawal``.

    ``file_type`` is what the bytes say (``core.receipt_files``). The name of the uploaded file is not kept."""

    class FileType(models.TextChoices):
        PDF = "pdf"
        PNG = "png"
        JPG = "jpg"
        WEBP = "webp"

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="receipts")
    file_type = models.CharField(max_length=4, choices=FileType.choices)
    content = models.BinaryField(editable=False)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField()

    class Meta:
        ordering = ["payment_id", "added_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(file_type__in=["pdf", "png", "jpg", "webp"]), name="finance_receipt_type_known"
            ),
            models.CheckConstraint(
                condition=Q(size__gte=1, size__lte=5 * 1024 * 1024), name="finance_receipt_size_bounded"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.payment_id} {self.pk}"


class PaymentReceiptWithdrawal(_PaymentProof):
    """Says that a receipt no longer counts, and why. The receipt and its file stay. Once, and never taken back."""

    receipt = models.OneToOneField(PaymentReceipt, on_delete=models.PROTECT, related_name="withdrawal")
    reason = models.CharField(max_length=NOTE_MAX)
    withdrawn_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    withdrawn_at = models.DateTimeField()

    class Meta:
        ordering = ["withdrawn_at", "id"]
        constraints = [models.CheckConstraint(condition=~Q(reason=""), name="finance_receipt_withdrawal_reason")]

    def __str__(self) -> str:
        return f"{self.receipt_id}"


# --- Settings, invoices and credit notes (design/finance.md §1.2, §4, §11; PR F5a) -----------------------------------

PAYMENT_TERMS_DAYS = 14  # the owner's number (design/finance.md §11.2, FQ7): days, never money
OVERDUE_PROPOSAL_DAYS = 30  # the owner's number (§11.2, FQ7): days overdue before a suspension proposal (F6)
MAX_DAYS_SETTING = 365
REASON_MAX = 500
COMPANY_NAME_MAX = 200
INVOICE_FOOTER_MAX = 300


class FinanceSettings(BaseModel):
    """The panel's finance Settings (design/finance.md §11.2): one row (``finance.settings.current``).

    The **default commission terms** start empty: no model, rate, minimum, band or currency lives in code or a
    migration; the Owner enters them. A new contract version may start from them (copied, so a later change here never
    changes a signed version). ``student_count_source`` picks the count that chooses a student band (FQ14): empty until
    the owner answers, and a student-band contract gives no commission line meanwhile. The two day counts are the
    owner's numbers. Changed with ``finance.manage`` and a fresh step-up (``finance.settings``), versioned, audited
    with the changed field names only."""

    class CountSource(models.TextChoices):
        ACTIVE_30D = "active_30d"
        STUDENTS_TOTAL = "students_total"

    singleton = models.BooleanField(default=True, unique=True, editable=False)
    # null, not "": "not set" is null, as the API answers (no default anywhere: design/finance.md §11.2)
    commission_model = models.CharField(  # noqa: DJ001
        max_length=12, choices=CommissionTerms.Model.choices, null=True, blank=True
    )
    commission_rate_bp = models.PositiveIntegerField(null=True, blank=True)
    commission_minimum_minor = models.BigIntegerField(null=True, blank=True)
    commission_bands = models.JSONField(null=True, blank=True)
    commission_currency = models.CharField(max_length=3, null=True, blank=True)  # noqa: DJ001  (null: not set)
    student_count_source = models.CharField(  # noqa: DJ001  (null: not chosen, FQ14)
        max_length=14, choices=CountSource.choices, null=True, blank=True
    )
    payment_terms_days = models.PositiveSmallIntegerField(default=PAYMENT_TERMS_DAYS)
    # the seller's name an emailed invoice carries (PR F9, design/finance.md §4.4): empty until the Owner sets it, and
    # no invoice is emailed meanwhile
    company_name = models.CharField(max_length=COMPANY_NAME_MAX, blank=True, default="")
    # one line of plain text under an invoice ("" for none), copied into the snapshot at issue: a later change never
    # reaches an issued invoice. The database default lets the release before this column still make the row
    invoice_footer = models.CharField(max_length=INVOICE_FOOTER_MAX, blank=True, default="", db_default="")
    overdue_proposal_days = models.PositiveSmallIntegerField(default=OVERDUE_PROPOSAL_DAYS)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(FinanceQuerySet)()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(singleton=True), name="finance_settings_one_row"),
            models.CheckConstraint(
                condition=Q(payment_terms_days__gte=1, payment_terms_days__lte=MAX_DAYS_SETTING),
                name="finance_settings_payment_terms_bounds",
            ),
            models.CheckConstraint(
                condition=Q(overdue_proposal_days__gte=1, overdue_proposal_days__lte=MAX_DAYS_SETTING),
                name="finance_settings_overdue_days_bounds",
            ),
            models.CheckConstraint(
                condition=Q(commission_rate_bp__isnull=True) | Q(commission_rate_bp__lte=MAX_BASIS_POINTS),
                name="finance_settings_rate_bounds",
            ),
            models.CheckConstraint(
                condition=Q(commission_minimum_minor__isnull=True) | Q(commission_minimum_minor__gte=0),
                name="finance_settings_minimum_bounds",
            ),
            models.CheckConstraint(
                condition=Q(commission_currency__isnull=True) | Q(commission_currency__regex=CURRENCY),
                name="finance_settings_currency_iso",
            ),
            models.CheckConstraint(
                condition=Q(student_count_source__isnull=True)
                | Q(student_count_source__in=["active_30d", "students_total"]),
                name="finance_settings_count_source_known",
            ),
        ]

    def __str__(self) -> str:
        return "finance settings"


class InvoiceChangeError(AppendOnlyError):
    """An attempt to change or delete an issued invoice, its lines, a credit note or an adjustment."""


class InvoiceQuerySet(FinanceQuerySet):
    """Rows change only through ``save()`` (which checks the stored status): never a bulk update or delete. Also read
    with ``finance.revenue`` by the revenue dashboard (PR F8: totals by month, never a row)."""

    scope_permissions = REVENUE_READERS

    def update(self, **kwargs):
        raise InvoiceChangeError("invoices change only through the finance service")

    def bulk_update(self, objs, fields, batch_size=None):
        raise InvoiceChangeError("invoices change only through the finance service")

    def update_or_create(self, *args, **kwargs):
        raise InvoiceChangeError("invoices change only through the finance service")

    def delete(self):
        raise InvoiceChangeError("invoices are never deleted in bulk")

    def _raw_delete(self, using):
        raise InvoiceChangeError("invoices are never deleted in bulk")


# What may change on an invoice once it is no longer a draft (design/finance.md §1.2): the status moves, the void's
# own fields and the bookkeeping columns. Everything else is frozen (the model here, a database trigger below).
_INVOICE_MOVABLE = frozenset({"status", "voided_by_id", "voided_at", "void_reason", "void_reason_code", "version"})
_INVOICE_MOVES = {("issued", "overdue"), ("issued", "void"), ("overdue", "void")}


class Invoice(BaseModel):
    """A client's invoice for one closed Cairo month (design/finance.md §1.2, §4).

    ``draft`` (no number) is built by the beat on the 3rd or by a person (``finance.invoices.build_draft``) and may be
    rebuilt; an adjusted draft (``edited_at``) is left as it is by the beat and marked ``newer_data``. **Issued** with
    ``finance.manage`` and a fresh step-up: a gapless number (``INV-<year>-0001``), the due date, and the snapshot (the
    issued content with a random 32-byte salt) whose SHA-256 goes into the hash-chained audit log. From then on it
    never changes (the model and a database trigger), except the status moves ``issued → overdue`` (the daily sweep)
    and ``issued``/``overdue → void`` (a person, with a reason; the number is kept). Never deleted once issued.

    The month's **contract invoice** (base fee, commission, adjustments, and service charges in the contract's
    currency): at most one that is not void per (client, month). A ``charges_only`` invoice carries the client's
    ``ServiceCharge`` rows in another currency (§4.6): currencies are never added, so it is a second invoice of the
    month. Over both, at most one that is not void per (client, month, currency). Partial unique indexes. No tax line
    (§11.3). There is no ``paid`` status: whether it is paid is derived from ``PaymentAllocation`` rows
    (``finance.settlement``), and ``overdue`` stays on an invoice paid late."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        ISSUED = "issued"
        OVERDUE = "overdue"
        VOID = "void"

    class VoidReason(models.TextChoices):
        """The void's reason as a code (audited); the words stay on the invoice (never audited)."""

        ISSUED_IN_ERROR = "issued_in_error"
        WRONG_CLIENT = "wrong_client"
        WRONG_AMOUNT = "wrong_amount"
        OTHER = "other"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="finance_invoices")
    contract_version = models.ForeignKey(ContractVersion, on_delete=models.PROTECT, related_name="invoices")
    period = models.DateField()  # the month's first day
    period_start = models.DateField()  # the first day of the month a contract version was in force
    period_end = models.DateField()  # the last such day
    charges_only = models.BooleanField(default=False)  # service charges in a currency that is not the contract's (§4.6)
    number = models.CharField(max_length=20, null=True, blank=True, unique=True)
    status = models.CharField(max_length=7, choices=Status.choices, default=Status.DRAFT)
    currency = models.CharField(max_length=3)
    subtotal_minor = models.BigIntegerField()
    total_minor = models.BigIntegerField()
    # the report version the commission lines used (null: none), and why a month gave no commission line
    monthly_report = models.ForeignKey(
        MonthlyReport, on_delete=models.PROTECT, null=True, blank=True, related_name="invoices"
    )
    commission_notes = models.JSONField(default=list)  # reason codes (finance.commission.REASONS)
    newer_data = models.BooleanField(default=False)  # an adjusted draft the beat did not rebuild
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    edited_at = models.DateTimeField(null=True, blank=True)
    built_at = models.DateTimeField()
    issued_on = models.DateField(null=True, blank=True)
    due_on = models.DateField(null=True, blank=True)
    payment_terms_days = models.PositiveSmallIntegerField(null=True, blank=True)  # copied at issue
    snapshot = models.TextField(blank=True, default="")  # the exact issued JSON text, salted
    snapshot_sha256 = models.CharField(max_length=64, blank=True, default="")
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    issued_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=REASON_MAX, blank=True, default="")
    void_reason_code = models.CharField(max_length=15, choices=VoidReason.choices, blank=True, default="")
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(InvoiceQuerySet)()

    class Meta:
        ordering = ["-period", "client_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["client", "period"],
                condition=~Q(status="void") & Q(charges_only=False),
                name="finance_invoice_one_per_month",
            ),
            models.UniqueConstraint(
                fields=["client", "period", "currency"],
                condition=~Q(status="void"),
                name="finance_invoice_one_per_currency",
            ),
            models.CheckConstraint(condition=Q(period__day=1), name="finance_invoice_period_first_day"),
            models.CheckConstraint(condition=Q(period_end__gte=models.F("period_start")), name="finance_invoice_span"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_invoice_currency_iso"),
            models.CheckConstraint(
                condition=Q(status__in=["draft", "issued", "overdue", "void"]), name="finance_invoice_status_known"
            ),
            # a number, a due date and a snapshot exactly when issued (a void keeps its number)
            models.CheckConstraint(
                condition=Q(status="draft", number__isnull=True, issued_on__isnull=True, snapshot="")
                | Q(
                    status__in=["issued", "overdue", "void"],
                    number__isnull=False,
                    issued_on__isnull=False,
                    due_on__isnull=False,
                    issued_at__isnull=False,
                )
                & ~Q(snapshot="")
                & ~Q(snapshot_sha256=""),
                name="finance_invoice_issued_shape",
            ),
            models.CheckConstraint(
                condition=~Q(status="void") | (Q(voided_at__isnull=False) & ~Q(void_reason="")),
                name="finance_invoice_void_reason",
            ),
        ]
        indexes = [models.Index(fields=["status", "due_on"], name="finance_invoice_due")]

    def __str__(self) -> str:
        return self.number or f"draft {self.client_id} {self.period:%Y-%m}"

    @classmethod
    def from_db(cls, db, field_names, values):
        row = super().from_db(db, field_names, values)
        row._stored = dict(zip(field_names, values, strict=True))
        return row

    def save(self, *args, **kwargs):
        stored = getattr(self, "_stored", None)
        if not self._state.adding and stored is not None and stored.get("status") != self.Status.DRAFT:
            changed = {
                field.attname
                for field in self._meta.concrete_fields
                if field.attname in stored and getattr(self, field.attname) != stored[field.attname]
            } - {"updated_at"}
            move = (stored["status"], self.status)
            if changed - _INVOICE_MOVABLE or (self.status != stored["status"] and move not in _INVOICE_MOVES):
                raise InvoiceChangeError(f"an issued invoice never changes ({sorted(changed)})")
        super().save(*args, **kwargs)
        self._stored = {f.attname: getattr(self, f.attname) for f in self._meta.concrete_fields}

    def delete(self, *args, **kwargs):
        stored = getattr(self, "_stored", {})
        if self.status != self.Status.DRAFT or stored.get("status", self.Status.DRAFT) != self.Status.DRAFT:
            raise InvoiceChangeError("an issued invoice is never deleted: void it or issue a credit note")
        return super().delete(*args, **kwargs)


class Adjustment(BaseModel):
    """A signed amount a person adds to a client's draft (design/finance.md §4.1), with a reason (kept here, never
    audited). Open until an issued invoice carries it (``invoice`` set when that invoice is issued); a void invoice's
    adjustments are open again. Never changed otherwise or deleted (the model and a database trigger)."""

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="finance_adjustments")
    amount_minor = models.BigIntegerField()  # signed, never zero
    currency = models.CharField(max_length=3)
    reason = models.CharField(max_length=REASON_MAX)
    service = models.CharField(max_length=9, choices=Service.choices, default=Service.LMS)  # chosen when it is made
    invoice = models.ForeignKey(  # the issued invoice that carried it
        Invoice, on_delete=models.PROTECT, null=True, blank=True, related_name="carried_adjustments"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(InvoiceQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=~Q(amount_minor=0), name="finance_adjustment_not_zero"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_adjustment_currency_iso"),
            models.CheckConstraint(condition=~Q(reason=""), name="finance_adjustment_reason"),
            models.CheckConstraint(condition=Q(service__in=SERVICE_VALUES), name="finance_adjustment_service_known"),
        ]

    def delete(self, *args, **kwargs):
        raise InvoiceChangeError("an adjustment is never deleted")


class ChargeQuerySet(FinanceQuerySet):
    """Service charges and their reversals: written once, never changed or deleted."""

    def update(self, **kwargs):
        raise InvoiceChangeError("service charges are never changed: reverse it")

    def delete(self):
        raise InvoiceChangeError("service charges are never deleted: reverse it")

    def bulk_update(self, objs, fields, batch_size=None):
        raise InvoiceChangeError("service charges are never changed: reverse it")

    def update_or_create(self, *args, **kwargs):
        raise InvoiceChangeError("service charges are never changed: reverse it")

    def _raw_delete(self, using):
        raise InvoiceChangeError("service charges are never deleted: reverse it")


class _ChargeRow(BaseModel):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise InvoiceChangeError(f"a {type(self).__name__} never changes")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise InvoiceChangeError(f"a {type(self).__name__} is never deleted")


class ServiceCharge(_ChargeRow):
    """The agreed price of something extra a client bought from a service, e.g. a pack of Khatwa AI minutes
    (design/finance.md §4.6): it becomes a line of the client's next invoice; nothing is charged by itself.
    **Append-only** (the model, its queryset and database triggers, migration 0021). Which invoice carries it is read
    from the invoice lines, never stored here: it is *open* until an issued (or overdue) invoice has a line for it,
    and open again when that invoice is voided. A mistake is undone once, by a ``ServiceChargeReversal``.

    ``source`` and ``source_ref`` name what it was recorded for in the app that recorded it, together unique, so
    recording the same thing twice gives one charge (``finance.charges.record``)."""

    Service = Service  # the module's: ``ServiceCharge.Service``

    class Kind(models.TextChoices):
        EXTRA_MINUTES = "extra_minutes"  # quantity: minutes

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="finance_service_charges")
    service = models.CharField(max_length=20, choices=Service.choices)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    quantity = models.PositiveIntegerField()  # whole units of the kind
    amount_minor = models.BigIntegerField()  # the whole price, above zero
    currency = models.CharField(max_length=3)
    charged_on = models.DateField()  # the Cairo day it was recorded
    source = models.CharField(max_length=40)
    source_ref = models.CharField(max_length=100)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(ChargeQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["source", "source_ref"], name="finance_charge_source_once"),
            models.CheckConstraint(
                condition=Q(service__in=["lms", "khatwa_ai", "vstream"]), name="finance_charge_service_known"
            ),
            models.CheckConstraint(condition=Q(kind__in=["extra_minutes"]), name="finance_charge_kind_known"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="finance_charge_quantity_positive"),
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="finance_charge_amount_positive"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_charge_currency_iso"),
            models.CheckConstraint(condition=~Q(source="") & ~Q(source_ref=""), name="finance_charge_source_given"),
        ]
        indexes = [models.Index(fields=["client", "currency"], name="finance_charge_client")]

    def __str__(self) -> str:
        return f"{self.service} {self.kind} {self.pk}"


class ServiceChargeReversal(_ChargeRow):
    """Cancels a service charge that no issued invoice carries, once, with a reason (kept here, never audited). An
    insert trigger refuses one for a charge on an issued invoice: that one is voided or credited instead."""

    charge = models.OneToOneField(ServiceCharge, on_delete=models.PROTECT, related_name="reversal")
    reason = models.CharField(max_length=REASON_MAX)
    reversed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(ChargeQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.CheckConstraint(condition=~Q(reason=""), name="finance_charge_reversal_reason")]

    def __str__(self) -> str:
        return f"reversal of {self.charge_id}"


class InvoiceLine(BaseModel):
    """One line of an invoice (design/finance.md §1.2): ``base_fee`` (pro rata by days), ``commission`` (only when
    ``finance.commission`` allows one), ``adjustment``, ``charge`` (one ``ServiceCharge``, §4.6) or ``order_credit``
    (below zero: orders reversed after the commission line it ``corrects`` billed them, §3.6). **No tax kind** (§11.3).
    ``description`` is a fixed template per kind, never text from a platform; ``basis`` is flat JSON (for a commission:
    the base, the rate, the band, the report's id and version). Frozen with its invoice once issued (a trigger)."""

    class Kind(models.TextChoices):
        BASE_FEE = "base_fee"
        COMMISSION = "commission"
        ADJUSTMENT = "adjustment"
        CHARGE = "charge"
        ORDER_CREDIT = "order_credit"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=12, choices=Kind.choices)
    description = models.CharField(max_length=200)
    amount_minor = models.BigIntegerField()
    basis = models.JSONField(default=dict)
    adjustment = models.ForeignKey(Adjustment, on_delete=models.PROTECT, null=True, blank=True, related_name="lines")
    charge = models.ForeignKey(ServiceCharge, on_delete=models.PROTECT, null=True, blank=True, related_name="lines")
    # the issued commission line an order_credit gives back a part of
    corrects = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="credit_lines")

    @property
    def service(self) -> str:
        """Derived, never stored: the charge's or the adjustment's own service (neither ever changes), and LMS for
        the contract's base fee, its commission and an order credit."""
        source = self.charge or self.adjustment
        return source.service if source is not None else Service.LMS.value

    objects = ScopedManager.from_queryset(FinanceQuerySet)()

    class Meta:
        ordering = ["invoice_id", "position"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "position"], name="finance_invoice_line_position"),
            models.UniqueConstraint(fields=["invoice", "corrects"], name="finance_invoice_line_one_credit"),
            models.CheckConstraint(
                condition=Q(kind="order_credit", corrects__isnull=False, amount_minor__lt=0)
                | (~Q(kind="order_credit") & Q(corrects__isnull=True)),
                name="finance_invoice_line_credit",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=["base_fee", "commission", "adjustment", "charge", "order_credit"]),
                name="finance_invoice_line_kind",
            ),
            models.CheckConstraint(
                condition=Q(kind="adjustment", adjustment__isnull=False, charge__isnull=True)
                | Q(kind="charge", charge__isnull=False, adjustment__isnull=True, amount_minor__gt=0)
                | Q(kind="order_credit", adjustment__isnull=True, charge__isnull=True)
                | (
                    ~Q(kind__in=["adjustment", "charge", "order_credit"])
                    & Q(adjustment__isnull=True, charge__isnull=True, amount_minor__gte=0)
                ),
                name="finance_invoice_line_shape",
            ),
        ]


# The lines that tell a client's sales: their numbers, and the totals that would give them away, are read only with
# clients.business_metrics (design/finance.md §7.1).
SALES_LINES = (InvoiceLine.Kind.COMMISSION, InvoiceLine.Kind.ORDER_CREDIT)


class BilledOrderQuerySet(FinanceQuerySet):
    """Written once, when an invoice is issued; never changed or deleted."""

    def update(self, **kwargs):
        raise InvoiceChangeError("billed orders are never changed")

    def delete(self):
        raise InvoiceChangeError("billed orders are never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise InvoiceChangeError("billed orders are never changed")

    def update_or_create(self, *args, **kwargs):
        raise InvoiceChangeError("billed orders are never changed")

    def _raw_delete(self, using):
        raise InvoiceChangeError("billed orders are never deleted")


class BilledOrder(_ChargeRow):
    """One paid order an issued ``per_order`` commission line counted, by its signed ``paid`` event (design/finance.md
    §3.6): which orders a line billed is this fact, never a recount. **Append-only** (the model, its queryset and
    triggers). It is beside the invoice, not in its snapshot. A payment is on one invoice in force at most (a trigger):
    after a void the month's new invoice bills it again."""

    line = models.ForeignKey(InvoiceLine, on_delete=models.PROTECT, related_name="billed_orders")
    event = models.ForeignKey("finance.SalesEvent", on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(BilledOrderQuerySet)()

    class Meta:
        ordering = ["line_id", "id"]
        constraints = [models.UniqueConstraint(fields=["line", "event"], name="finance_billed_order_once_per_line")]

    def __str__(self) -> str:
        return f"{self.event_id} on {self.line_id}"


class CreditNoteQuerySet(AppendOnlyQuerySet):
    """As every append-only finance table, and also read with ``finance.revenue`` (the dashboard's totals)."""

    scope_permissions = REVENUE_READERS


class CreditNote(BaseModel):
    """The only way to reduce an issued invoice (design/finance.md §1.2): its own gapless series (``CN-<year>-0001``),
    issued at once with a reason (kept here, never audited) and a salted snapshot whose SHA-256 is audited. The sum of
    an invoice's credit notes never exceeds its total (checked under the invoice's lock). Immutable from creation."""

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="credit_notes")
    number = models.CharField(max_length=20, unique=True)
    issued_on = models.DateField()
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    reason = models.CharField(max_length=REASON_MAX)
    # Whether it gives back orders reversed after this invoice billed them (§3.6), as its writer said. Null: not asked,
    # because no order credit was open (and every note older than the question).
    for_reversed_orders = models.BooleanField(null=True, blank=True)
    snapshot = models.TextField()
    snapshot_sha256 = models.CharField(max_length=64)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(CreditNoteQuerySet)()

    class Meta:
        ordering = ["invoice_id", "issued_on", "number"]
        constraints = [
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="finance_credit_note_positive"),
            models.CheckConstraint(condition=Q(currency__regex=CURRENCY), name="finance_credit_note_currency_iso"),
            models.CheckConstraint(condition=~Q(reason=""), name="finance_credit_note_reason"),
        ]

    def __str__(self) -> str:
        return self.number

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise InvoiceChangeError("a credit note never changes")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise InvoiceChangeError("a credit note is never deleted")


class CorrectionQuerySet(FinanceQuerySet):
    """What was found and decided about an issued invoice's corrections: written once, never changed or deleted."""

    def update(self, **kwargs):
        raise InvoiceChangeError("an invoice correction is never changed")

    def delete(self):
        raise InvoiceChangeError("an invoice correction is never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise InvoiceChangeError("an invoice correction is never changed")

    def update_or_create(self, *args, **kwargs):
        raise InvoiceChangeError("an invoice correction is never changed")

    def _raw_delete(self, using):
        raise InvoiceChangeError("an invoice correction is never deleted")


class InvoiceCorrection(_ChargeRow):
    """What the commission lines of an issued invoice would be from newer data of its month (design/finance.md §2.4,
    ``finance.corrections``): one row each time that changes, ``number`` 1, 2, ... per invoice; the newest one counts.
    A row with ``difference_minor`` zero says the difference is gone. **A state, never a document**: it changes no
    invoice, draft or amount to pay. **Append-only** (the model, its queryset and triggers, migration 0032).

    ``now_minor`` = what was invoiced + ``order_credits_minor`` (zero or less: given or to be given back by
    itself for reversed orders, §3.6) + ``settled_minor`` (corrections already settled) + ``difference_minor``."""

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="corrections")
    number = models.PositiveIntegerField()
    sales_invoiced_minor = models.BigIntegerField(null=True, blank=True)  # null: no line is a share of the sales
    sales_now_minor = models.BigIntegerField(null=True, blank=True)
    orders_invoiced = models.PositiveIntegerField(null=True, blank=True)  # null: no line is an amount per order
    orders_now = models.PositiveIntegerField(null=True, blank=True)
    invoiced_minor = models.BigIntegerField()
    now_minor = models.BigIntegerField()
    order_credits_minor = models.BigIntegerField(default=0, db_default=0)
    settled_minor = models.BigIntegerField(default=0, db_default=0)
    difference_minor = models.BigIntegerField()  # above zero: too little was invoiced; below: too much
    report = models.ForeignKey(MonthlyReport, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    sales_totals = models.ForeignKey(
        "finance.SalesTotalsReport", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    since = models.DateTimeField()  # when the invoice last began to differ
    found_at = models.DateTimeField()  # when this difference was first found: what settles it is made later

    objects = ScopedManager.from_queryset(CorrectionQuerySet)()

    class Meta:
        ordering = ["invoice_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "number"], name="finance_correction_number"),
            models.CheckConstraint(condition=Q(number__gt=0), name="finance_correction_number_positive"),
            models.CheckConstraint(
                condition=Q(
                    now_minor=models.F("invoiced_minor")
                    + models.F("order_credits_minor")
                    + models.F("settled_minor")
                    + models.F("difference_minor"),
                    order_credits_minor__lte=0,
                ),
                name="finance_correction_adds_up",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.invoice_id} #{self.number}"


class CorrectionClosing(_ChargeRow):
    """A person's decision on an invoice's correction (design/finance.md §2.4): **settled** by the credit note or the
    adjustment they name, or **dismissed** with a reason (kept here, never audited). One per correction (two people at
    once cannot both decide), and a document settles one correction. The triggers keep: the invoice's newest
    correction, a difference that is not zero, a document of the same client and currency, in the right direction,
    made after the difference was found. **Append-only**, as the correction."""

    class Outcome(models.TextChoices):
        SETTLED = "settled"
        DISMISSED = "dismissed"

    correction = models.OneToOneField(InvoiceCorrection, on_delete=models.PROTECT, related_name="closing")
    outcome = models.CharField(max_length=9, choices=Outcome.choices)
    credit_note = models.OneToOneField(
        CreditNote, on_delete=models.PROTECT, null=True, blank=True, related_name="settles"
    )
    adjustment = models.OneToOneField(
        Adjustment, on_delete=models.PROTECT, null=True, blank=True, related_name="settles"
    )
    reason = models.CharField(max_length=REASON_MAX, blank=True, default="", db_default="")
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    closed_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(CorrectionQuerySet)()

    class Meta:
        ordering = ["closed_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(outcome="settled", credit_note__isnull=False, adjustment__isnull=True, reason="")
                | Q(outcome="settled", credit_note__isnull=True, adjustment__isnull=False, reason="")
                | (Q(outcome="dismissed", credit_note__isnull=True, adjustment__isnull=True) & ~Q(reason="")),
                name="finance_correction_closing_shape",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.correction_id} {self.outcome}"


class AllocationQuerySet(PaymentQuerySet):
    """Append-only as payments are, and read by whoever reads payments or invoices."""

    scope_permissions = frozenset((*READERS, RECORD_PAYMENT))


class PaymentAllocation(BaseModel):
    """A part of a client's payment that pays one of its invoices (design/finance.md §1.9), said by a person, never
    matched by itself. **Append-only** (the model, its queryset and database triggers, migration 0029): a mistake is
    undone by a row that names the one it ``cancels``, with a reason, and copies its payment, invoice and amount.

    The service and the triggers keep: a ``payment`` that is not reversed, an issued or overdue invoice of the same
    client and currency, and never more than the payment has left or the invoice has open. What it means for the
    invoice is derived (``finance.settlement``)."""

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="allocations")
    amount_minor = models.BigIntegerField()  # in the payment's and the invoice's one currency
    cancels = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="cancelled_by"
    )  # one-to-one: cancelled at most once
    reason = models.CharField(max_length=REASON_MAX, blank=True, default="")  # a cancellation's; never audited
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(AllocationQuerySet)()

    class Meta:
        ordering = ["recorded_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount_minor__gt=0), name="finance_allocation_amount_positive"),
            models.CheckConstraint(
                condition=Q(cancels__isnull=True, reason="") | (Q(cancels__isnull=False) & ~Q(reason="")),
                name="finance_allocation_cancel_shape",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.payment_id} on {self.invoice_id}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PaymentChangeError("an allocation is never changed: cancel it")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PaymentChangeError("an allocation is never deleted: cancel it")


class ProposalDismissal(BaseModel):
    """An Owner set aside the suspension proposal of an overdue invoice (design/finance.md §5; PR F6), with a reason
    (kept here, never audited: it is free text). The proposal comes back ``finance.overdue.RETURN_AFTER_DAYS`` days
    after ``dismissed_on`` if the invoice is still overdue. Immutable from creation (the model and a database
    trigger); never deleted."""

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="proposal_dismissals")
    alert_id = models.UUIDField()  # the proposal alert set aside (notifications owns it)
    dismissed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    dismissed_on = models.DateField()  # the Cairo day
    reason = models.CharField(max_length=REASON_MAX)

    objects = ScopedManager.from_queryset(FinanceQuerySet)()

    class Meta:
        ordering = ["invoice_id", "dismissed_on", "created_at"]
        constraints = [models.CheckConstraint(condition=~Q(reason=""), name="finance_proposal_dismissal_reason")]
        indexes = [models.Index(fields=["invoice", "dismissed_on"], name="finance_dismissal_invoice")]

    def __str__(self) -> str:
        return f"{self.invoice_id} {self.dismissed_on}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise InvoiceChangeError("a dismissal never changes")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise InvoiceChangeError("a dismissal is never deleted")


class InvoiceSend(BaseModel):
    """One email of an issued invoice or of one of its credit notes to a contact of the client (design/finance.md
    §4.4, PR F9): who sent it, when, to which contact (its id only: the address is personal data, decision 20, and is
    never kept here, in the audit log or in a log line) and how it went. Every send is one row, a resend too.

    The row is written **before** the email goes out, as ``sending``, and moves once to ``sent`` or ``failed`` (the
    mail server refused it or could not be reached) after the attempt: a crash in between leaves a visible ``sending``
    row, never an email with no record. Nothing else ever changes and nothing is deleted (the model and a database
    trigger)."""

    class Outcome(models.TextChoices):
        SENDING = "sending"
        SENT = "sent"
        FAILED = "failed"

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="sends")
    credit_note = models.ForeignKey(  # null: the invoice itself was sent
        CreditNote, on_delete=models.PROTECT, null=True, blank=True, related_name="sends"
    )
    contact_id = models.UUIDField()  # the fleet.ClientContact chosen; kept if the contact is removed later
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    sent_at = models.DateTimeField()  # when the attempt began (the row is written just before the email goes out)
    outcome = models.CharField(max_length=7, choices=Outcome.choices)

    objects = ScopedManager.from_queryset(InvoiceQuerySet)()

    class Meta:
        ordering = ["invoice_id", "sent_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(outcome__in=["sending", "sent", "failed"]), name="finance_invoice_send_outcome"
            ),
        ]
        indexes = [models.Index(fields=["invoice", "sent_at"], name="finance_send_invoice")]

    def __str__(self) -> str:
        return f"{self.invoice_id} {self.sent_at:%Y-%m-%d %H:%M} {self.outcome}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise InvoiceChangeError("a send's record changes only once, from sending to its outcome (settle)")
        if self.outcome != self.Outcome.SENDING:
            raise InvoiceChangeError("a send is recorded as sending before the email goes out")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def settle(self, outcome: str) -> None:
        """The one change a record takes: ``sending`` to ``sent`` or ``failed``, inside the caller's transaction."""
        if outcome not in (self.Outcome.SENT, self.Outcome.FAILED):
            raise InvoiceChangeError(f"a send ends as sent or failed, not {outcome!r}")
        # guard: unscoped-ok: locks this one record, already in the caller's hands
        stored = type(self).objects.select_for_update().filter(pk=self.pk).values_list("outcome", flat=True).first()
        if stored != self.Outcome.SENDING:
            raise InvoiceChangeError("this send's outcome is already recorded")
        self.outcome = outcome
        super().save(update_fields=["outcome", "updated_at"])

    def delete(self, *args, **kwargs):
        raise InvoiceChangeError("a sent invoice's record is never deleted")


class DocumentCounter(models.Model):
    """The last number given in one gapless series and calendar year (``INV``, ``CN``; design/finance.md §4.2). Locked
    (``SELECT ... FOR UPDATE``) in the issuing transaction, so a failed issue rolls the number back with it."""

    class Series(models.TextChoices):
        INVOICE = "INV"
        CREDIT_NOTE = "CN"

    id = models.BigAutoField(primary_key=True)
    series = models.CharField(max_length=3, choices=Series.choices)
    year = models.PositiveSmallIntegerField()
    last = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["series", "year"], name="finance_counter_once"),
            models.CheckConstraint(condition=Q(series__in=["INV", "CN"]), name="finance_counter_series"),
        ]

    def __str__(self) -> str:
        return f"{self.series}-{self.year}"


# --- the platform's signed sales events (edtech-sales/1; the sales receiver) -----------------------------------------

SALES_VIEW = "sales.view"  # a client's sales events: a new key, held by no role at install


class SalesQuerySet(ScopedQuerySet):
    """Listed with ``sales.view`` only. Append-only: there is no update or delete path, in the model or the database."""

    scope_permissions = frozenset((SALES_VIEW,))

    def update(self, **kwargs):
        raise AppendOnlyError("sales events are never updated")

    def delete(self):
        raise AppendOnlyError("sales events are never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("sales events are never updated")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("sales events are never updated")

    def _raw_delete(self, using):
        raise AppendOnlyError("sales events are never deleted")


class _SalesRow(BaseModel):
    """What both sales tables hold of one signed event: the fields of the event exactly as the platform sent them."""

    class Meta:
        abstract = True

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    server = models.ForeignKey("fleet.Server", on_delete=models.PROTECT, related_name="+")  # the sender
    signer = models.ForeignKey(ReportSigningKey, on_delete=models.PROTECT, related_name="+")
    stream = models.CharField(max_length=64)  # the sender's stream; a new one is not a reset of ``seq``
    seq = models.BigIntegerField()  # the platform database's own gapless sequence: one per client, not per server
    event_id = models.UUIDField()
    order_ref = models.CharField(max_length=40)
    kind = models.CharField(max_length=40)
    amount_minor = models.BigIntegerField()  # an integer in minor units; never a float
    currency = models.CharField(max_length=40)
    exponent = models.SmallIntegerField()
    occurred_at = models.DateTimeField()
    order_status = models.CharField(max_length=40)
    content_sha256 = models.CharField(max_length=64)  # of the event's fields (``finance.sales.content_sha256``)
    received_at = models.DateTimeField()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError(f"a {type(self).__name__} is never updated")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError(f"a {type(self).__name__} is never deleted")


class SalesEvent(_SalesRow):
    """One accepted event: unique per (client, seq) and per (client, event_id); the database refuses any change."""

    objects = ScopedManager.from_queryset(SalesQuerySet)()

    class Meta:
        ordering = ["client_id", "seq"]
        constraints = [
            models.UniqueConstraint(fields=["client", "seq"], name="finance_sales_seq_once_per_client"),
            models.UniqueConstraint(fields=["client", "event_id"], name="finance_sales_event_once_per_client"),
            models.CheckConstraint(condition=Q(seq__gte=1), name="finance_sales_seq_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.client_id} #{self.seq}"


MAX_SALES_CANDIDATES = 5  # distinct conflicting events kept per (client, seq); past that, handled but not kept


class SalesEventCandidate(_SalesRow):
    """An event whose ``seq`` or ``event_id`` is already held with other content: kept as sent, never applied, with a
    critical alert for a person. Append-only like the events. It holds the ``seq`` it claimed, so the sender goes on."""

    kept = models.ForeignKey(
        SalesEvent, on_delete=models.PROTECT, null=True, related_name="+"
    )  # the event it clashes with
    clash = models.CharField(max_length=8)  # "seq" or "event_id": which identity matched an event held already

    objects = ScopedManager.from_queryset(SalesQuerySet)()

    class Meta:
        ordering = ["client_id", "seq", "received_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["client", "seq", "content_sha256"], name="finance_sales_candidate_once"),
            models.CheckConstraint(condition=Q(clash__in=["seq", "event_id"]), name="finance_sales_candidate_clash"),
        ]

    def __str__(self) -> str:
        return f"{self.client_id} #{self.seq} (conflict)"


class SalesTotalsReport(BaseModel):
    """One accepted ``edtech-sales-totals/1`` snapshot (``finance.sales_totals``): what the platform says one Cairo
    month holds, as signed. History is append-only (the database refuses a change); the current snapshot of a (client,
    period) is the one received last, as an older ``generated_at`` of the same server is never stored."""

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    server = models.ForeignKey("fleet.Server", on_delete=models.PROTECT, related_name="+")  # the sender
    signer = models.ForeignKey(ReportSigningKey, on_delete=models.PROTECT, related_name="+")
    stream = models.CharField(max_length=64)
    period = models.DateField()  # the month's first day
    generated_at = models.DateTimeField()
    through_seq = models.BigIntegerField()
    outbox_since = models.DateTimeField(null=True, blank=True)
    currencies = models.JSONField(default=list)  # per currency: exponent, events totals, approved-order totals
    checks = models.JSONField(default=dict)  # counts only
    payload = models.BinaryField(max_length=16 * 1024)
    payload_sha256 = models.CharField(max_length=64)
    signature = models.BinaryField(max_length=64)
    received_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(SalesQuerySet)()

    class Meta:
        ordering = ["client_id", "period", "received_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["server", "period", "generated_at"], name="finance_sales_totals_once"),
            models.CheckConstraint(condition=Q(period__day=1), name="finance_sales_totals_first_day"),
            models.CheckConstraint(condition=Q(through_seq__gte=0), name="finance_sales_totals_seq"),
        ]
        indexes = [models.Index(fields=["client", "period", "received_at"], name="finance_sales_totals_current")]

    def __str__(self) -> str:
        return f"{self.client_id} {self.period:%Y-%m} through #{self.through_seq}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("a sales totals report is never updated")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("a sales totals report is never deleted")
