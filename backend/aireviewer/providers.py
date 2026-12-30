"""The Providers tab (decision 57): the providers behind the service, what each cost this month, and a monthly budget
that warns and never stops anything.

Everything about a provider (role, region, model, whether a key is set) is the service's answer; the panel keeps the
budgets only (:class:`AiProviderBudget`, append-only). No key is sent, received or stored: at most its last four
characters pass through to the screen, and they are never logged, audited or put in an error.

**Month cost.** The calendar month (Africa/Cairo) so far, over all clients. Attempts charged before the service kept
the parts are ``unsplit``: then no provider's cost is known exactly, so none is shown (``month_cost_reason``). The known
part is still a lower bound: if it alone passes the budget, the budget is passed; otherwise nobody can say.

**The alert** (``aireviewer.budget_exceeded``, Owners only, no amounts): at most one per provider and calendar month.
It is resolved when the month's cost is no longer above the budget (raised or cleared) and when the month ends; once
resolved it is not opened again that month. ``aireviewer.budget_near`` is the same for Azure alone, which has no
wallet (``wallets``): above NEAR_PERCENT of its budget, until the budget itself is passed. An unknown cost opens and
resolves nothing. Checked after each read of the
providers and by the hourly ``aireviewer_usage_snapshot``, both in ``web``: no worker holds the admin key (decision 52).

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the provider's advisory lock, then the session (step 3)
or the alert (step 2d), and the audit events last. No lock is held while the service is called."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.periods import month_of
from notifications import services as alerts
from notifications.models import OWNERS, Alert, Severity, Subject
from rbac import services as rbac

from . import client as service
from . import free_tier, money
from .exceptions import Conflict, NotFound, ServiceFailed, StaleVersion, TooSoon, VersionRequired
from .models import COSTS, MANAGE, VIEW, AiProviderBudget, AiSettings
from .services import TENANT_PURPOSE, _failed, _require, _require_enabled

logger = logging.getLogger(__name__)

BUDGET_KIND = "aireviewer.budget_exceeded"
NEAR_KIND = "aireviewer.budget_near"
NEAR_PERCENT = 80
NEAR_PROVIDERS = ("azure_speech",)
SCREEN = "/khatwa-ai"  # an alert's link is a path without a query, so it cannot name the tab
TEST_EVERY_SECONDS = 60
NAMES = {"azure_speech": "Azure Speech", "anthropic": "Anthropic", "deepseek": "DeepSeek", "openai": "OpenAI"}
_LOCK_BASE = 734_500  # pg advisory locks of this module: base + the provider's place in PROVIDER_IDS

CONNECTED, FAILING, NOT_CONFIGURED, UNKNOWN = "connected", "failing", "not_configured", "unknown"
UNSPLIT, NOT_REPORTED, UNAVAILABLE = "unsplit", "not_reported", "unavailable"  # why a month cost is null
WAITING = "waiting"  # Azure's free tier has no free place or minutes now: nothing was asked, nothing failed
LOST_MESSAGE = "The answer was lost, so the result of the test is unknown. Wait a minute and test again."


# --- this month's cost ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class MonthCosts:
    month: date
    reason: str | None  # why the exact costs are unknown; None: they are exact
    known: dict[str, int] = field(default_factory=dict)  # exact, or with UNSPLIT a lower bound
    error: str | None = None  # the code of a failed call (an older service without the report is not a failure)

    def exact(self, provider: str) -> int | None:
        return self.known[provider] if self.reason is None else None

    def over(self, provider: str, budget: int | None) -> bool | None:
        """Whether the cost is above the budget; None when that cannot be said."""
        if budget is None:
            return False
        if self.known.get(provider, 0) > budget:
            return True
        return False if self.reason is None else None


def _month_costs() -> MonthCosts:
    today = timezone.localdate()
    month = month_of(today)
    try:
        rows = service.cost_report(month, today)
    except service.ServiceError as exc:
        # guard: not-a-secret: compares the service client's fixed error code
        if exc.code == service.NOT_FOUND:
            return MonthCosts(month, NOT_REPORTED)
        return MonthCosts(month, UNAVAILABLE, error=exc.code)
    known = {
        "azure_speech": sum(row.speech_micro_usd for row in rows),
        **{name: sum(row.feedback.get(name, 0) for row in rows) for name in service.FEEDBACK_IDS},
    }
    return MonthCosts(month, UNSPLIT if any(row.unsplit_micro_usd for row in rows) else None, known)


# --- reading --------------------------------------------------------------------------------------------------------


def _aware(moment: datetime | None) -> datetime | None:
    return moment.replace(tzinfo=UTC) if moment is not None and moment.tzinfo is None else moment


def _status(row: service.Provider) -> tuple[str, datetime | None]:
    """The status and when it was last seen. An error stays after a later success: the newer counts."""
    good, bad = _aware(row.last_ok_at), _aware(row.last_error_at)
    checked = max((moment for moment in (good, bad) if moment), default=None)
    if not row.configured:
        return NOT_CONFIGURED, checked
    if checked is None:
        return UNKNOWN, None
    return (CONNECTED if checked == good else FAILING), checked


def _newest_budget(rows, provider: str) -> AiProviderBudget | None:
    return rows.filter(provider=provider).order_by("-version").first()


def overview(actor) -> dict:
    """The tab: every provider, whatever the service answered, and the service's own server."""
    _require(actor, VIEW)
    _require_enabled()
    details: dict[str, service.Provider] = {}
    available, healthy = True, True
    try:
        details = {row.id: row for row in service.list_providers()}
    except service.ServiceError as exc:
        # guard: not-a-secret: compares the service client's fixed error code
        available, healthy = False, exc.code == service.NOT_FOUND
    # a service that did not answer is not asked again: the reader would wait for a second timeout
    costs = (
        _month_costs() if healthy else MonthCosts(month_of(timezone.localdate()), UNAVAILABLE, error=service.NETWORK)
    )
    healthy = healthy and costs.error is None
    check_budgets_quietly(costs)
    if details:
        free_tier.check_quietly(list(details.values()))

    held = rbac.effective_permissions(actor)
    may_see = COSTS in held
    # the service's rates: also for who may switch a client's prosody on, who has to see what it adds
    may_see_rates = may_see or MANAGE in held
    budgets = AiProviderBudget.objects.for_user(actor, VIEW)
    providers = []
    for name in service.PROVIDER_IDS:
        row = details.get(name)
        status, checked_at = _status(row) if row else (UNKNOWN, None)
        budget = _newest_budget(budgets, name)
        amount = budget.budget_micro if budget else None
        if name in service.OPTIONAL_IDS and not (row or budget or costs.known.get(name)):
            continue
        providers.append(
            {
                "id": name,
                "role": row.role if row else None,
                "status": status,
                "region": row.region if row else None,
                "model": row.model if row else None,
                "prosody": row.prosody if row else None,
                "prosody_locales": list(row.prosody_locales) if row and row.prosody_locales is not None else None,
                "price_micro_per_hour": row.price_micro_per_hour if row and may_see_rates else None,
                "prosody_extra_micro_per_hour": row.prosody_extra_micro_per_hour if row and may_see_rates else None,
                "key": {"configured": row.configured if row else None, "last4": row.key_last4 if row else None},
                "budget_micro": amount if may_see else None,
                "month_cost_micro": costs.exact(name) if may_see else None,
                "month_cost_reason": costs.reason if may_see else None,
                "over_budget": costs.over(name, amount) if may_see and amount is not None else None,
                "checked_at": checked_at,
                "azure_tier": free_tier.data(row),
                "version": budget.version if budget else 0,
            }
        )
    settings = money.in_force(AiSettings.objects.for_user(actor, VIEW), timezone.localdate())  # as settings/ reads it
    server_cost = settings.server_month_micro if settings and may_see else None
    return {
        "enabled": True,
        "details_available": available,
        "providers": providers,
        "server": {"status": "healthy" if healthy else "failing", "month_cost_micro": server_cost},
    }


# --- the budget alert -----------------------------------------------------------------------------------------------


def _lock_provider(provider: str) -> None:
    # guard: unscoped-ok: an advisory lock, no rows read
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK_BASE + service.PROVIDER_IDS.index(provider)])


def _dedupe(provider: str, month: date, kind: str = BUDGET_KIND) -> str:
    return f"{kind}:{provider}:{month:%Y-%m}"


def _check_budgets(costs: MonthCosts) -> None:
    current = {_dedupe(name, costs.month, kind) for name in service.PROVIDER_IDS for kind in (BUDGET_KIND, NEAR_KIND)}
    # guard: unscoped-ok: system path; the open budget alerts, to close those of an earlier month
    still_open = Alert.objects.filter(kind__in=(BUDGET_KIND, NEAR_KIND), resolved_at__isnull=True)
    for dedupe in list(still_open.values_list("dedupe", flat=True)):
        if dedupe not in current:
            alerts.resolve_alert(dedupe)
    month = f"{costs.month:%Y-%m}"
    for name in service.PROVIDER_IDS:
        with transaction.atomic(), audit.batch():
            _lock_provider(name)  # against a budget being changed, and another check
            # guard: unscoped-ok: system path; the budget is compared here and shown to nobody
            budget = _newest_budget(AiProviderBudget.objects.all(), name)
            amount = budget.budget_micro if budget else None
            over = costs.over(name, amount)
            text = f"{NAMES[name]} has passed its monthly budget for {month}. The service goes on."
            _alert_once(BUDGET_KIND, name, costs.month, over, text)
            if name in NEAR_PROVIDERS:
                near = costs.over(name, amount * NEAR_PERCENT // 100 if amount is not None else None)
                text = f"{NAMES[name]} has used more than {NEAR_PERCENT}% of its monthly budget for {month}."
                _alert_once(NEAR_KIND, name, costs.month, False if over else near, text)


def _alert_once(kind: str, name: str, month: date, holds: bool | None, text: str) -> None:
    """Opens the month's one alert of this kind, or resolves it; None: nobody can say, so neither."""
    dedupe = _dedupe(name, month, kind)
    if holds is False:
        alerts.resolve_alert(dedupe)
    # guard: unscoped-ok: system path; whether this month's one alert was raised and resolved already
    elif holds and not Alert.objects.filter(dedupe=dedupe, resolved_at__isnull=False).exists():
        alerts.open_alert(
            kind,
            Severity.WARNING,
            subject_type=Subject.PANEL,
            text=text,
            dedupe=dedupe,
            audience=OWNERS,
            link=SCREEN,
        )


def check_budgets_quietly(costs: MonthCosts | None = None) -> str | None:
    """Checks the budgets against this month's cost (read now unless given). It never raises: whoever calls it has
    other work to do. Returns the fixed code of what went wrong, or None."""
    try:
        costs = costs or _month_costs()
        _check_budgets(costs)
    except Exception as exc:  # the type only: an error's text may quote a value
        logger.error("ai budget check failed: %s", type(exc).__name__)
        return "internal"
    return costs.error


# --- writes ---------------------------------------------------------------------------------------------------------


# Checked by the view before it reads the request: a refused caller gets 403 (audited).
@audit.refusals("aireviewer.budget_set", target_type="ai_provider")
def may_set_budget(actor, *, request=None) -> None:
    _require(actor, MANAGE)


@audit.refusals("aireviewer.provider_tested", target_type="ai_provider")
def may_test(actor, *, request=None) -> None:
    _require(actor, MANAGE)


def _known(provider: str) -> str:
    if provider not in service.PROVIDER_IDS:
        raise NotFound("This provider does not exist.", "not_found")
    return provider


@audit.refusals("aireviewer.budget_set", target_type="ai_provider")
def set_budget(
    actor, provider: str, *, budget_micro: int | None, version: int | None, request=None
) -> AiProviderBudget:
    """A new budget row (None: no alert), made on ``version`` (0: none set yet). The alert follows at the next check:
    the screen reads the providers again after a save, and the hourly command does it anyway."""
    _require(actor, MANAGE)
    _require_enabled()
    provider = _known(provider)
    if version is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        if MANAGE not in permissions:
            _require(actor, MANAGE)
        _lock_provider(provider)
        newest = _newest_budget(AiProviderBudget.objects.for_user(actor, MANAGE), provider)
        current = newest.version if newest else 0
        if version != current:
            raise StaleVersion(current)
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), TENANT_PURPOSE)
        row = AiProviderBudget.objects.create(
            provider=provider, version=current + 1, budget_micro=budget_micro, created_by=actor
        )
        audit.record(
            "aireviewer.budget_set",
            actor=actor,
            target_type="ai_provider",
            target_id=provider,
            request=request,
            details={"provider": provider, "budget_version": row.version, "cleared": budget_micro is None},
        )
    return row


def _test_event(actor, request, provider: str, phase: str, *, refusal: str = "", **details) -> None:
    details = {"provider": provider, "phase": phase, **details}
    audit.record(
        "aireviewer.provider_tested",
        actor=actor,
        target_type="ai_provider",
        target_id=provider,
        outcome=audit.REFUSED if refusal else audit.SUCCESS,
        request=request,
        details={**details, "refusal": refusal} if refusal else details,
    )


def _test_error(exc: service.ServiceError):
    # guard: not-a-secret: compares the service client's fixed error code
    if exc.code == service.TOO_SOON:
        return TooSoon(TEST_EVERY_SECONDS)
    # guard: not-a-secret: compares the service client's fixed error code
    if exc.code == service.CONFLICT:
        return Conflict("This provider has no key on the AI server yet.", "provider_not_configured")
    if exc.code in (service.NETWORK, service.BAD_RESPONSE):
        return ServiceFailed(LOST_MESSAGE, "outcome_unknown")
    return _failed(exc)


@audit.refusals("aireviewer.provider_tested", target_type="ai_provider")
def test_connection(actor, provider: str, *, request=None) -> dict:
    """One small real call to the provider, made by the service; at most one a minute per provider, whoever asks."""
    _require(actor, MANAGE)
    _require_enabled()
    provider = _known(provider)
    with transaction.atomic():
        rbac.require_session(actor, request)
        if not cache.add(f"aireviewer.provider_test:{provider}", 1, TEST_EVERY_SECONDS):
            raise TooSoon(TEST_EVERY_SECONDS)
        _test_event(actor, request, provider, "started")
    try:
        result = service.test_provider(provider)
    except service.ServiceError as exc:
        error = _test_error(exc)
        _test_event(actor, request, provider, "failed", refusal=error.code)
        raise error from None
    _test_event(actor, request, provider, "done", works=result.ok)
    # guard: not-a-secret: compares the service's fixed result code
    waiting = not result.ok and result.code == WAITING
    code = None if result.ok else WAITING if waiting else service.known_code(result.code or "error")
    status = CONNECTED if result.ok else UNKNOWN if waiting else FAILING
    return {"status": status, "code": code, "checked_at": _aware(result.checked_at)}
