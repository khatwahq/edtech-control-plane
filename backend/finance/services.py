"""Writes to contracts, contract versions and commission terms (design/finance.md §1.1, §7), PR F1.

Every write needs ``finance.manage`` (dangerous) and a **fresh step-up** (purpose ``finance.contract``, single use,
spent only on a write that would happen), and is audited with flat details: ids, version numbers, a model name and
``has_rate``. **Never an amount, a rate or a free text** (§7.3: ``audit.view`` holders are not finance readers).

Rules:

- a contract is created with its first version; its ``number`` is unique per client; a client's contracts never
  overlap (a new one starts after every earlier one has ended);
- a new version names the contract's version (missing: 428 ``version_required``; stale: 409 ``stale_version``) and
  starts strictly after the newest version (409 ``version_overlap``), so one version is in force on any day; an
  ended contract takes no new version;
- a contract's end is set once, with a reason, on or after its newest version's start;
- the client's ``contract_start`` and ``contract_end`` mirror its newest contract (its first version's start and its
  end), written through ``fleet.services`` in the same transaction.

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row (step 2b), the ``Contract`` row, then
the session (step 3), the step-up, the writes and the audit event (last).
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.currencies import require_listed
from fleet import services as fleet
from fleet.models import Client
from rbac import services as rbac

from . import (  # noqa: F401  (signed_channel: for learning)
    contract_list,
    report_keys,
    report_money,
    revenue,
    settlement,
    share_overview,
    signed_channel,
)
from .books import deals_in
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import (
    MANAGE,
    MAX_BANDS,
    MAX_BASIS_POINTS,
    READERS,
    REVENUE,
    SALES_LINES,
    VIEW,
    CommissionTerms,
    Contract,
    ContractVersion,
    FinanceSettings,
    Invoice,
    InvoiceLine,
    Payment,
)
from .payment_fx import in_egp, to_egp  # noqa: F401  (for the profit and loss, and the exports)
from .payment_service import with_service
from .server_costs import cairo_today, exponent
from .share_rates import share_rates  # noqa: F401  (for the clients list)

PURPOSE = "finance.contract"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
VERSION_FIELDS = (
    "starts_on",
    "plan",
    "package",
    "base_fee_minor",
    "upfront_minor",
    "currency",
    "billing_period",
    "signed_on",
)


# --- shared steps ----------------------------------------------------------------------------------------------------


def _require(permissions: dict, key: str) -> None:
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _step_up(actor, request) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)


def _lock_client(pk) -> Client:
    # guard: unscoped-ok: the client the caller named, locked (step 2b); the caller holds finance.manage (scope all)
    client = Client.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if client is None:
        raise NotFound("This client does not exist.", "not_found")
    return client


def _lock_contract(pk) -> Contract:
    # guard: unscoped-ok: the contract the view found through for_user, locked after its client (step 2b)
    contract = Contract.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if contract is None:
        raise NotFound("This contract no longer exists.", "not_found")
    return contract


def _versions(contract: Contract) -> list[ContractVersion]:
    # guard: unscoped-ok: the versions of the locked contract, read by the service that writes them
    return list(ContractVersion.objects.filter(contract=contract).order_by("version"))


def _first_start(contract: Contract):
    # guard: unscoped-ok: the first version's start of a contract of the locked client
    first = ContractVersion.objects.filter(contract=contract).order_by("version").first()
    return first.starts_on if first else None


def _client_contracts(client: Client) -> list[Contract]:
    # guard: unscoped-ok: the contracts of the locked client, read by the service that writes them
    return list(Contract.objects.filter(client=client))


def _check_package(package_id) -> None:
    """The features package named exists (display only). Read through the relation, so finance imports no features
    code; finance never changes a package."""
    if package_id is None:
        return
    package_model = ContractVersion._meta.get_field("package").related_model
    # guard: unscoped-ok: an existence check on the id the caller gave; nothing of the package is shown
    if not package_model.objects.filter(pk=package_id).exists():
        raise Invalid("This features package does not exist.", "unknown_package")


def check_bands(model, bands) -> list | None:
    """Student bands (design/finance.md §11.1): only for the ``student_band`` model; at most 10, each exactly
    ``{from_students, rate_bp}``; ``from_students`` a whole number, the first 1, strictly increasing; ``rate_bp`` a
    whole number of basis points or null ("negotiated per contract")."""
    if bands is None:
        return None
    if model != CommissionTerms.Model.STUDENT_BAND:
        raise Invalid("Bands are only for the student-band model.", "bands_not_student_band")
    if not isinstance(bands, list) or len(bands) > MAX_BANDS:
        raise Invalid(f"Give at most {MAX_BANDS} bands.", "invalid_bands")
    previous = None
    for band in bands:
        if not isinstance(band, dict) or set(band) != {"from_students", "rate_bp"}:
            raise Invalid("Each band is {from_students, rate_bp}.", "invalid_bands")
        start, rate = band["from_students"], band["rate_bp"]
        if type(start) is not int or (rate is not None and type(rate) is not int):
            raise Invalid("Band numbers are whole numbers.", "invalid_bands")
        if start < 1 or (rate is not None and not 0 <= rate <= MAX_BASIS_POINTS):
            raise Invalid("A band's numbers are out of bounds.", "invalid_bands")
        if (previous is None and start != 1) or (previous is not None and start <= previous):
            raise Invalid("Bands start at 1 student and at strictly increasing counts.", "invalid_bands")
        previous = start
    return bands


def check_model(model) -> None:
    """The tiered model is retired (design/finance.md §11.1): stored rows stay readable, new terms never use it."""
    if model in (CommissionTerms.Model.TIERED,):
        raise Invalid(
            "The tiered model is retired: choose another model.",
            "commission_model_retired",
        )


def _check_terms(terms: dict | None) -> dict | None:
    """Commission terms as stored: shapes and bounds only. Which model and numbers are right is the owner's (FQ1 to
    FQ3); a missing number stays missing (no default) and means no commission line."""
    if terms is None:
        return None
    check_model(terms.get("model"))
    if terms.get("tiers") is not None:
        raise Invalid("Tiers are only for the retired tiered model.", "tiers_not_tiered")
    check_bands(terms.get("model"), terms.get("bands"))
    if terms.get("model") in (CommissionTerms.Model.PER_ORDER,):
        if terms.get("rate_bp") is not None:
            raise Invalid("A fixed amount per order replaces the rate: give no rate.", "rate_with_per_order")
    elif terms.get("per_order_minor") is not None:
        raise Invalid("An amount per order is only for the per-order model.", "amount_not_per_order")
    minimum, cap = terms.get("minimum_minor"), terms.get("cap_minor")
    if minimum is not None and cap is not None and cap < minimum:
        raise Invalid("The cap cannot be below the minimum.", "cap_below_minimum")
    return terms


def _watch_charges(client: Client) -> None:
    """A service charge waiting for a contract may have one now, or no longer (design/finance.md §4.6)."""
    from . import charges  # here: charges reads invoices, which read the Settings, which import this module

    charges.watch(client)


def _contract_dates(client: Client, contracts: list[Contract], starts: dict) -> tuple:
    """The client's mirrored dates: its newest contract's first start and its end (both null without a contract)."""
    if not contracts:
        return None, None
    newest = max(contracts, key=lambda c: starts[c.pk])
    return starts[newest.pk], newest.ends_on


def _create_version(actor, contract: Contract, previous: ContractVersion | None, data: dict) -> ContractVersion:
    values = {name: data.get(name) for name in VERSION_FIELDS if name != "package"}
    values["package_id"] = data.get("package")
    try:
        with transaction.atomic():  # a savepoint: a concurrent version is a 409
            # guard: unscoped-ok: system write under the contract lock
            version = ContractVersion.objects.create(
                contract=contract,
                version=(previous.version + 1) if previous else 1,
                supersedes=previous,
                created_by=actor,
                **values,
            )
    except IntegrityError:
        raise Conflict("Another version was added meanwhile: reload and try again.", "version_overlap") from None
    return version


def _default_terms(version_currency: str) -> dict:
    """The Settings' default commission terms, copied (design/finance.md §11.1): a later change to the Settings never
    changes the version. Without a default model there is nothing to copy (409 ``no_default_terms``). The default's
    currency, when empty, is the version's."""
    # guard: unscoped-ok: the single Settings row, read by the service that copies it (finance.manage, scope all)
    row = FinanceSettings.objects.filter(singleton=True).first()
    if row is None or not row.commission_model:
        raise Conflict("The Settings have no default commission terms yet.", "no_default_terms")
    return {
        "model": row.commission_model,
        "rate_bp": row.commission_rate_bp,
        "minimum_minor": row.commission_minimum_minor,
        "bands": row.commission_bands,
        "base": CommissionTerms.Base.PAID_ORDERS,
        "currency": row.commission_currency or version_currency,
    }


def _terms_for(terms: dict | None, from_settings: bool, version_currency: str) -> dict | None:
    """The terms a new version gets: the explicit body if given (it overrides the default), else the Settings' default
    when asked for, else none."""
    if terms is not None or not from_settings:
        return terms
    return _default_terms(version_currency)


def _had(client: Client, code: str) -> str | None:
    """``code`` if the client deals in it already: hidden means not offered to new clients, and a client may go on."""
    return code if deals_in(client, code) else None


def _check_terms_currency(client: Client, terms: dict | None, copied: bool, version_currency: str, newest=None) -> None:
    """The terms' currency is the new version's own (already checked), the one the previous version's terms had, one
    the client deals in, or a listed one. Copied terms name ``commission_from_settings``: the request holds no currency
    of theirs."""
    if terms is None or terms["currency"] == version_currency:
        return
    # guard: unscoped-ok: the terms of the locked contract's newest version
    before = CommissionTerms.objects.filter(contract_version=newest).first() if newest is not None else None
    field = "commission_from_settings" if copied else "commission_terms.currency"
    # guard: not-a-secret: an ISO currency code
    same = before is not None and before.currency == terms["currency"]
    require_listed(terms["currency"], field, kept=terms["currency"] if same else _had(client, terms["currency"]))


def _create_terms(actor, version: ContractVersion, terms: dict | None) -> CommissionTerms | None:
    if terms is None:
        return None
    # guard: unscoped-ok: system write under the contract lock, with its version
    return CommissionTerms.objects.create(contract_version=version, created_by=actor, **terms)


def _record_version(request, actor, client: Client, contract: Contract, version, terms, from_settings=False) -> None:
    audit.record(
        "finance.contract_version_created",
        actor=actor,
        target_type="contract",
        target_id=contract.pk,
        request=request,
        details={"client_id": str(client.pk), "contract_id": str(contract.pk), "version": version.version},
    )
    if terms is not None:
        audit.record(
            "finance.commission_terms_set",
            actor=actor,
            target_type="contract",
            target_id=contract.pk,
            request=request,
            details={
                "version_id": str(version.pk),
                "model": terms.model,
                "has_rate": terms.has_rate,
                "from_settings": from_settings,
            },
        )


# --- the permission, before anything else ---------------------------------------------------------------------------
# A write view calls these before it validates the request or looks a contract up, so a caller without
# finance.manage gets 403 (audited as refused), never a 400 or a 404 that says whether a contract exists. The service
# checks again under its locks.


def _manage_gate(actor) -> None:
    _require(rbac.effective_permissions(actor), MANAGE)


@audit.refusals("finance.contract_created", target_type="contract")
def may_create_contract(actor, *, request=None) -> None:
    _manage_gate(actor)


@audit.refusals("finance.contract_version_created", target_type="contract")
def may_add_version(actor, *, request=None) -> None:
    _manage_gate(actor)


@audit.refusals("finance.contract_ended", target_type="contract")
def may_end_contract(actor, *, request=None) -> None:
    _manage_gate(actor)


# --- contracts -------------------------------------------------------------------------------------------------------


@audit.refusals("finance.contract_created", target_type="contract")
def create_contract(
    actor,
    *,
    client_id,
    number: str,
    first: dict,
    terms: dict | None = None,
    from_settings: bool = False,
    request=None,
):
    """A new contract with its first version (and its commission terms: the body given, else the Settings' default
    when ``from_settings``, else none)."""
    number = (number or "").strip()
    if not number:
        raise Invalid("Give the contract's number.", "invalid_number")
    terms = _check_terms(terms)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, MANAGE)
        client = _lock_client(client_id)
        if client.status == Client.Status.ARCHIVED:
            raise Conflict("Restore the client before giving it a contract.", "archived")
        contracts = _client_contracts(client)
        if any(c.number == number for c in contracts):
            raise Conflict("This client already has a contract with this number.", "number_taken")
        starts = {c.pk: _first_start(c) for c in contracts}
        if any(c.ends_on is None or c.ends_on >= first["starts_on"] for c in contracts):
            raise Conflict(
                "The client's earlier contract is still in force on this start date: end it first.",
                "contract_overlap",
            )
        _check_package(first.get("package"))
        copied = terms is None and from_settings
        terms = _terms_for(terms, from_settings, first["currency"])
        require_listed(first["currency"], "first_version.currency", kept=_had(client, first["currency"]))
        _check_terms_currency(client, terms, copied, first["currency"])
        # checked before the step-up is spent: the mirror would be refused
        if client.support_until is not None and client.support_until < first["starts_on"]:
            raise Conflict(
                "The client's support end is before this contract's start: change the support end first.",
                "support_before_contract",
            )
        _step_up(actor, request)
        try:
            with transaction.atomic():
                # guard: unscoped-ok: system write under the client lock
                contract = Contract.objects.create(client=client, number=number, created_by=actor)
        except IntegrityError:
            raise Conflict("This client already has a contract with this number.", "number_taken") from None
        version = _create_version(actor, contract, None, first)
        stored_terms = _create_terms(actor, version, terms)
        starts[contract.pk] = version.starts_on
        start, end = _contract_dates(client, [*contracts, contract], starts)
        mirrored = fleet.mirror_contract_dates(client, start=start, end=end)
        _watch_charges(client)
        audit.record(
            "finance.contract_created",
            actor=actor,
            target_type="contract",
            target_id=contract.pk,
            request=request,
            details={"client_id": str(client.pk), "client_dates_changed": mirrored},
        )
        _record_version(request, actor, client, contract, version, stored_terms, copied)
    return contract


@audit.refusals("finance.contract_version_created", target_type="contract", target_arg="contract")
def add_version(
    actor,
    contract: Contract,
    *,
    data: dict,
    terms: dict | None = None,
    from_settings: bool = False,
    version: int | None,
    request=None,
):
    """A new version of the contract's terms, from ``data["starts_on"]``: it closes the previous version the day
    before. Nothing of an earlier version changes. Its commission terms: the body given, else the Settings' default
    (copied) when ``from_settings``, else none."""
    terms = _check_terms(terms)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, MANAGE)
        client = _lock_client(contract.client_id)
        contract = _lock_contract(contract.pk)
        _check_version(version, contract.version)
        if contract.ends_on is not None:
            raise Conflict("This contract has ended: record a new contract instead.", "contract_ended")
        versions = _versions(contract)
        newest = versions[-1] if versions else None
        if newest is not None and data["starts_on"] <= newest.starts_on:
            raise Conflict(
                "A new version starts after the newest one: versions never overlap and are never changed.",
                "version_overlap",
            )
        _check_package(data.get("package"))
        copied = terms is None and from_settings
        terms = _terms_for(terms, from_settings, data["currency"])
        # a renewal, or a return to a currency the client had: never refused, even if the currency is hidden now
        require_listed(data["currency"], "currency", kept=_had(client, data["currency"]))
        _check_terms_currency(client, terms, copied, data["currency"], newest)
        _step_up(actor, request)
        created = _create_version(actor, contract, newest, data)
        stored_terms = _create_terms(actor, created, terms)
        contract.version += 1
        contract.save(update_fields=["version", "updated_at"])
        _watch_charges(client)
        _record_version(request, actor, client, contract, created, stored_terms, copied)
    return contract


@audit.refusals("finance.contract_ended", target_type="contract", target_arg="contract")
def end_contract(actor, contract: Contract, *, ends_on, reason: str, version: int | None, request=None):
    """Sets the contract's last day, once, with a reason (kept on the contract; the audit says only that one was
    given). The client's contract end follows when this is its newest contract."""
    reason = (reason or "").strip()
    if not reason:
        raise Invalid("Give the reason the contract ends.", "reason_required")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, MANAGE)
        client = _lock_client(contract.client_id)
        contract = _lock_contract(contract.pk)
        _check_version(version, contract.version)
        if contract.ends_on is not None:
            raise Conflict("This contract has already ended.", "already_ended")
        versions = _versions(contract)
        if versions and ends_on < versions[-1].starts_on:
            raise Invalid("A contract ends on or after its newest version's start.", "ends_before_version")
        _step_up(actor, request)
        contract.ends_on = ends_on
        contract.end_reason = reason
        contract.ended_by = actor
        contract.ended_at = timezone.now()
        contract.version += 1
        contract.save(update_fields=["ends_on", "end_reason", "ended_by", "ended_at", "version", "updated_at"])
        contracts = _client_contracts(client)
        start, end = _contract_dates(client, contracts, {c.pk: _first_start(c) for c in contracts})
        mirrored = fleet.mirror_contract_dates(client, start=start, end=end)
        _watch_charges(client)
        audit.record(
            "finance.contract_ended",
            actor=actor,
            target_type="contract",
            target_id=contract.pk,
            request=request,
            details={"client_id": str(client.pk), "reason_given": True, "client_dates_changed": mirrored},
        )
    return contract


# --- reading: the "Today" page ---------------------------------------------------------------------------------------


def today_overdue_invoices(user, held, limit: int) -> dict | None:
    """The "Today" page's finance section (``GET /api/today/``): the overdue invoices the caller may read with something
    still to pay (``finance.settlement``), the longest overdue first; ``None`` without ``finance.view`` or
    ``finance.manage``. Read-only. A total that would reveal the commission is ``None`` ("hidden"), as is the open
    amount, unless the caller also holds ``clients.business_metrics``, as on the invoice list (design/finance.md §7.1).
    Three queries whatever the number of rows."""
    key = next((key for key in READERS if key in held), None)
    if key is None:
        return None
    sales = "clients.business_metrics" in held
    late = Invoice.objects.for_user(user, key).filter(status=Invoice.Status.OVERDUE)
    rows = settlement.owing(late).order_by("due_on", "id")
    page = rows.select_related("client").prefetch_related(
        Prefetch(
            "lines",
            queryset=InvoiceLine.objects.for_user(user, key).filter(kind__in=SALES_LINES),
            to_attr="commission_lines",
        )
    )
    today = cairo_today()
    results = []
    for row in page[:limit]:
        hidden = bool(row.commission_lines) and not sales
        results.append(
            {
                "id": str(row.pk),
                "number": row.number,
                "client": {"id": str(row.client_id), "name": row.client.name},
                "currency": row.currency,
                "exponent": exponent(row.currency),
                "total_minor": None if hidden else row.total_minor,
                "open_minor": None if hidden else row.open_sum,
                "settlement": row.settlement,
                "commission": "hidden" if hidden else "shown",
                "due_on": row.due_on,
                "days_overdue": max(0, (today - row.due_on).days),
            }
        )
    return {"count": rows.count(), "results": results, "can_act": False}


# --- GAP 4c: the report key a server's own prepare named (the one entry point other apps use) -------------------------


def pin_report_key_from_prepare(server_id, prepare_id, fingerprint: str) -> bool:
    """For ``deployments.provisioning``: a prepare of ``server_id`` ended ``ok`` and its setup's result line named the
    server's report-signing key (a public fingerprint). Pins it so the monthly ingest trusts that key on first sight
    (``report_keys.pinned_prepare``). False, pinning nothing, for anything but the exact form."""
    return report_keys.pin_from_prepare(server_id, prepare_id, fingerprint)


# --- money received, for the profit and loss (expenses.profit_loss, docs/design/profit-and-loss.md) -------------------


def may_read_revenue(user) -> None:
    """``Forbidden`` without ``finance.revenue`` and ``clients.business_metrics``, as the revenue dashboard."""
    revenue.may_read(user)


def money_received(user):
    """The payments and refunds that count, each with its ``service`` ("" when not said; ``finance.payment_service``).
    A reversed row and its reversal are both left out. For totals only: the caller shows no row, client or note."""
    rows = Payment.objects.for_user(user, REVENUE)
    kept = rows.filter(kind__in=(Payment.Kind.PAYMENT, Payment.Kind.REFUND), reversed_by__isnull=True)
    return with_service(kept)


# the Reports section (docs/design/reports.md): rows of money in EGP
INCOME_KINDS = report_money.INCOME_KINDS
first_money_day = report_money.first_day
money_in_egp = report_money.received
money_from = report_money.received_from
billed_in_egp = report_money.billed
open_in_egp = report_money.still_open
days_to_pay = report_money.days_to_pay
days_late = report_money.days_late


def month_rates(user, months: list) -> dict:
    """The newest rate of each (month, from, to) in ``months`` (oldest first)."""
    return revenue.rates(user, months)


# --- payments as they count now (exports) ---------------------------------------------------------------------------


def as_they_count(payments):
    """``payments`` (the caller's scoped rows) with ``purpose_now`` and ``service`` ("" when neither the row nor a later
    tag says one; ``finance.payment_purpose``, ``finance.payment_service``)."""
    return with_service(payments)


def as_they_are_settled(invoices):
    """``invoices`` (the caller's scoped rows) with ``settlement``, ``paid_sum`` and ``open_sum``
    (``finance.settlement``). The caller hides the amounts wherever it hides the invoice's total."""
    return settlement.with_settlement(invoices)


# --- for the app that approved a purchase ----------------------------------------------------------------------------
# ``finance.charges`` imports this module (through the invoices' settings), so it is imported when called.


def record_charge(actor, **charge):
    """``finance.charges.record``: read its docstring first, it says what the caller must have checked."""
    from . import charges

    return charges.record(actor, **charge)


def charges_standing(source: str, refs) -> dict[str, str]:
    """``finance.charges.standing``: what became of the charges of the caller's own references."""
    from . import charges

    return charges.standing(source, refs)


# --- the tabs of the Finance page, whole, for the exports (decision 56) ----------------------------------------------


def contracts_as_listed(user, status: str, client_id, limit: int) -> list[tuple[Contract, dict]]:
    """The Contracts tab's rows (``contract_list``), up to ``limit``, each with its derived status and version."""
    rows = Contract.objects.for_user(user, VIEW).select_related("client")
    if client_id is not None:
        rows = rows.filter(client_id=client_id)
    found = contract_list.page(user, VIEW, rows, {"status": status}, size=limit)
    return [(row, found.extra[str(row.pk)]) for row in found.contracts]


def revenue_share_of(user, month) -> dict:
    """The Revenue tab of ``month`` (``share_overview.month_view``). The caller has checked who may read it."""
    return share_overview.month_view(user, month)
