from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

VIEW, MANAGE, KEYS, COSTS = "aireviewer.view", "aireviewer.manage", "aireviewer.keys", "aireviewer.costs"


class AiTenantQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({VIEW, MANAGE, KEYS})


class AiTenant(BaseModel):
    """Which tenant of the service is which client of the panel: one each way. Never removed (the service has no way
    to delete a tenant)."""

    client = models.OneToOneField("fleet.Client", on_delete=models.PROTECT, related_name="ai_tenant")
    remote_id = models.UUIDField(unique=True)
    linked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(AiTenantQuerySet)()


class AppendOnlyError(Exception):
    """An attempt to change or delete recorded usage."""


class AiUsageQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({VIEW})

    def update(self, **kwargs):
        raise AppendOnlyError("recorded usage is never updated: a new reading is a new row")

    def delete(self):
        raise AppendOnlyError("recorded usage is never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("recorded usage is never updated: a new reading is a new row")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("recorded usage is never updated: a new reading is a new row")

    def _raw_delete(self, using):
        raise AppendOnlyError("recorded usage is never deleted")

    def latest_per_cycle(self):
        """What each client used in each cycle: its newest reading."""
        return self.order_by("client_id", "period_start", "-read_at").distinct("client_id", "period_start")


class AiUsageMonth(BaseModel):
    """A client's usage in one of the service's monthly cycles, as read at ``read_at``. The service answers for the
    current cycle only, so this is the panel's history of it: the newest row of a cycle is its value, and after the
    cycle resets it is the last value read before the reset.

    **Never updated, never deleted** (owner's rule: no purge of usage data), through the model, its queryset or any
    database client (triggers, migration 0003). A reading that differs from the newest one adds a row.

    Whole units as the service gives them; ``cost_micro_usd`` is millionths of a US dollar, never converted. The cycle
    starts on ``period_start`` (the tenant's cycle day, not the calendar month); the service gives no end."""

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="ai_usage_months")
    period_start = models.DateField()
    attempts = models.PositiveBigIntegerField()
    billed_ms = models.PositiveBigIntegerField()
    cost_micro_usd = models.PositiveBigIntegerField()
    storage_bytes = models.PositiveBigIntegerField()
    read_at = models.DateTimeField()  # when the panel asked

    objects = ScopedManager.from_queryset(AiUsageQuerySet)()

    class Meta:
        ordering = ["client_id", "period_start", "read_at"]
        indexes = [models.Index(fields=["client", "period_start", "read_at"], name="aireviewer_usage_cycle")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("recorded usage is never updated: a new reading is a new row")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("recorded usage is never deleted")


# --- what the panel itself keeps for the management screen (decision 57) ---------------------------------------------


class ProviderId(models.TextChoices):
    """The providers behind the service, by the names its admin API uses."""

    AZURE_SPEECH = "azure_speech"
    ANTHROPIC = "anthropic"
    DEEPSEEK = "deepseek"
    OPENAI = "openai", "OpenAI"


class RecordQuerySet(ScopedQuerySet):
    """Prices, costs and budgets: a change is a new row, so a report of an earlier month keeps the value of its day."""

    scope_permissions = frozenset({VIEW, MANAGE, COSTS})

    def update(self, **kwargs):
        raise AppendOnlyError("this record is never updated: a change is a new row")

    def delete(self):
        raise AppendOnlyError("this record is never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("this record is never updated: a change is a new row")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("this record is never updated: a change is a new row")

    def _raw_delete(self, using):
        raise AppendOnlyError("this record is never deleted")


class _Record(BaseModel):
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(RecordQuerySet)()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("this record is never updated: a change is a new row")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("this record is never deleted")


class AiPlan(_Record):
    """What a client pays a month for the service and the minutes it gets, from ``starts_on`` until the next row's.
    Of two rows with the same ``starts_on`` the higher ``version`` counts (a correction). ``price_micro``: millionths
    of a US dollar, never converted. The minutes are also the tenant's pool on the service, which enforces them."""

    class Kind(models.TextChoices):
        STANDARD = "standard"
        CUSTOM = "custom"

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="ai_plans")
    version = models.PositiveIntegerField()  # 1, 2, ... per client
    kind = models.CharField(max_length=8, choices=Kind.choices)
    price_micro = models.PositiveBigIntegerField()
    pool_ms = models.PositiveBigIntegerField()
    starts_on = models.DateField()

    class Meta:
        ordering = ["client_id", "version"]
        constraints = [
            models.UniqueConstraint(fields=["client", "version"], name="aireviewer_plan_version_once"),
            models.CheckConstraint(condition=Q(kind__in=["standard", "custom"]), name="aireviewer_plan_kind_known"),
            models.CheckConstraint(condition=Q(pool_ms__gt=0), name="aireviewer_plan_has_minutes"),
            models.CheckConstraint(condition=Q(version__gte=1), name="aireviewer_plan_version_from_one"),
        ]


class AiSettings(_Record):
    """The report's two numbers and what a new subscription or pack is offered at, from ``starts_on`` until the next
    row's: what the service's own server costs a month (null: not known, so no cost, profit or margin is given) and
    the minutes a month at which our own GPU would break even (information only). ``version``: 1, 2, ... over the
    whole table."""

    version = models.PositiveIntegerField(unique=True)
    server_month_micro = models.PositiveBigIntegerField(null=True, blank=True)
    break_even_ms = models.PositiveBigIntegerField()
    # Null: not said by this row, so the value in force before it still counts (aireviewer.money.offer_on).
    standard_price_micro = models.PositiveBigIntegerField(null=True, blank=True)
    standard_pool_ms = models.PositiveBigIntegerField(null=True, blank=True)
    default_pack_price_micro = models.PositiveBigIntegerField(null=True, blank=True)
    default_pack_ms = models.PositiveBigIntegerField(null=True, blank=True)
    starts_on = models.DateField()

    class Meta:
        ordering = ["version"]
        constraints = [
            models.CheckConstraint(condition=Q(break_even_ms__gt=0), name="aireviewer_settings_break_even"),
            *(
                models.CheckConstraint(
                    condition=Q(**{f"{name}__isnull": True}) | Q(**{f"{name}__gt": 0}),
                    name=f"aireviewer_settings_{short}",
                )
                for name, short in (
                    ("standard_pool_ms", "standard_pool"),
                    ("default_pack_price_micro", "pack_price"),
                    ("default_pack_ms", "pack_minutes"),
                )
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="aireviewer_settings_version_from_one"),
        ]


class AiProviderBudget(_Record):
    """A provider's monthly budget: the newest ``version`` counts. Null: no alert. Passing it warns, never stops."""

    provider = models.CharField(max_length=12, choices=ProviderId.choices)
    version = models.PositiveIntegerField()  # 1, 2, ... per provider
    budget_micro = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["provider", "version"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "version"], name="aireviewer_budget_version_once"),
            models.CheckConstraint(
                condition=Q(provider__in=["azure_speech", "anthropic", "deepseek", "openai"]),
                name="aireviewer_budget_provider_known",
            ),
            models.CheckConstraint(
                condition=Q(budget_micro__isnull=True) | Q(budget_micro__gt=0), name="aireviewer_budget_positive"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="aireviewer_budget_version_from_one"),
        ]


PREPAID = ("anthropic", "deepseek", "openai")  # paid from a balance; Azure is billed after use, so it has no wallet


class AiWalletEntry(_Record):
    """A step in a prepaid provider's wallet, in millionths of a US dollar (``aireviewer.wallets``).

    ``topup``: money added. ``credit_micro`` is what the provider credited; what was paid, in which currency and at
    which rate, is its ``expense`` alone. Reversing the expense takes the top-up back: there is no other correction.
    ``in_balance``: the balance last typed held it already, so it adds nothing.

    ``reconcile``: the balance the provider's own page showed. ``total_micro``: all the service had ever charged for
    this provider at that moment, read from it in the same request. ``expected_micro``: what the panel thought was
    left just before (null: it could not say). ``read_at``: the time of that reading, by the service's clock.

    ``reset``: the panel saw a lifetime total lower than an earlier one, so the service's ledger is another (a restored
    or new database) and what was spent meanwhile is unknown. Nothing is said to be left until somebody reconciles."""

    class Kind(models.TextChoices):
        TOPUP = "topup"
        RECONCILE = "reconcile"
        RESET = "reset"

    provider = models.CharField(max_length=12, choices=ProviderId.choices)
    version = models.PositiveIntegerField()  # 1, 2, ... per provider, every kind
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # null: the panel itself, a reset only
    kind = models.CharField(max_length=9, choices=Kind.choices)
    credit_micro = models.PositiveBigIntegerField(null=True, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    in_balance = models.BooleanField(default=False)
    expense = models.OneToOneField(
        "expenses.Expense", on_delete=models.PROTECT, null=True, blank=True, related_name="ai_topup"
    )
    balance_micro = models.PositiveBigIntegerField(null=True, blank=True)
    expected_micro = models.BigIntegerField(null=True, blank=True)
    total_micro = models.PositiveBigIntegerField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["provider", "version"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "version"], name="aireviewer_wallet_version_once"),
            models.CheckConstraint(condition=Q(provider__in=PREPAID), name="aireviewer_wallet_provider_prepaid"),
            models.CheckConstraint(condition=Q(version__gte=1), name="aireviewer_wallet_version_from_one"),
            models.CheckConstraint(
                condition=Q(
                    kind="topup",
                    created_by__isnull=False,
                    read_at__isnull=True,
                    credit_micro__gt=0,
                    paid_on__isnull=False,
                    expense__isnull=False,
                    balance_micro__isnull=True,
                    expected_micro__isnull=True,
                    total_micro__isnull=True,
                )
                | Q(
                    kind="reconcile",
                    created_by__isnull=False,
                    read_at__isnull=False,
                    credit_micro__isnull=True,
                    paid_on__isnull=True,
                    expense__isnull=True,
                    in_balance=False,
                    balance_micro__isnull=False,
                    total_micro__isnull=False,
                )
                | Q(
                    kind="reset",
                    created_by__isnull=True,
                    credit_micro__isnull=True,
                    paid_on__isnull=True,
                    expense__isnull=True,
                    in_balance=False,
                    balance_micro__isnull=True,
                    expected_micro__isnull=True,
                    total_micro__isnull=False,
                    read_at__isnull=False,
                ),
                name="aireviewer_wallet_shape",
            ),
        ]
