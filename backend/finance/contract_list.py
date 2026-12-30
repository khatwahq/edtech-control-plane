"""The contracts list (Finance > Contracts): each contract's derived status, the tabs' counts, filters and paging.
Read only: a status is worked out on today's Cairo day at every read and never stored.

**Status**, the first that fits:

1. ``ended``: the contract's last day (``ends_on``) is before today. On its last day it has not ended.
2. ``draft``: not signed. A contract is signed when its current version or an earlier one has a ``signed_on`` up to
   today. A contract in force without one is still a draft, noted ``in_force_unsigned``: invoices do not ask for a
   signing date, so either the date was left out or the paper is missing.
3. ``awaiting_first_payment``: signed, its upfront value is above zero, and the client has no standing ``upfront``
   payment, in any currency.
4. ``active``: everything else. An upfront value of zero awaits nothing.

The upfront value, what counts as standing (not reversed) and what is not classified are ``finance.hub_money``'s
(``readings``, ``upfront_value``), the client hub's own balance.

A contract that starts later takes the same status (its value is owed once agreed), noted ``not_started``.

**Notes** (``status_notes``, codes) say what the status could not know; none is a guess:

- ``in_force_unsigned``: see 2.
- ``not_started``: signed, its first version starts after today.
- ``upfront_unknown``: no upfront value is known, so whether a first payment is awaited is not known (``active``).
- ``payments_hidden``: the reader lacks ``finance.view``, so payments were not read (``active``).
- ``unclassified_payments``: ``awaiting_first_payment``, but the client has payments or refunds with no purpose, one of
  which may be it.
- ``payment_in_other_currency``: ``active``, but no upfront payment is in the value's currency.
- ``upfront_refunded``: ``active``, but refunds leave nothing paid towards the upfront value in its currency.
- ``payment_of_other_contract``: ``active``, but the client has several contracts with an upfront value (or an unknown
  one) in this currency and is not known to have paid them all. A payment names no contract, so it may be another's.

**Counts**: ``all`` = ``active`` + ``draft`` + ``ended``, the tabs. ``awaiting_first_payment`` is a part of ``active``,
given beside it and never added. The ``status`` filter takes the same names with the same meaning: ``status=active``
also returns the rows awaiting their first payment. Counts follow every other filter (client, search, plan) but not
``status``; ``total`` follows ``status`` too.

**current**: the version in force; if none yet, the first to come; once ended, the last. Its ``ends_on`` is the
**contract's** last day (null: no end date), not the day before a next version. ``signed_on`` is the version's own, or
the newest earlier version's when it states none. ``value_minor`` is, by ``value_kind``: ``upfront``, the contract's
one-off value (it may come from another version than the current one, as in the hub's balance); ``base_fee``, the
current version's fee per ``billing_period``, only when the upfront value is unknown or zero; or null, neither stated.
``value_currency`` is that amount's own. Commission is never part of it.

Every contract the filters keep is read to count the tabs, in a fixed number of queries whatever the number of rows.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from . import hub_money, list_params
from .list_params import PAGE
from .models import VIEW, Contract, ContractVersion
from .server_costs import cairo_today, exponent

ACTIVE, AWAITING, DRAFT, ENDED = "active", "awaiting_first_payment", "draft", "ended"
STATUSES = (ACTIVE, AWAITING, DRAFT, ENDED)

IN_FORCE_UNSIGNED = "in_force_unsigned"
NOT_STARTED = "not_started"
PAYMENTS_HIDDEN = "payments_hidden"
OTHER_CURRENCY = "payment_in_other_currency"
REFUNDED = "upfront_refunded"
OTHER_CONTRACT = "payment_of_other_contract"


@dataclass(frozen=True)
class Page:
    contracts: list[Contract]
    extra: dict[str, dict]  # by contract id: the fields this module adds to a row
    summary: dict


def _current(versions: list[ContractVersion], today: date) -> ContractVersion | None:
    """The newest version started by ``today``, else the first (``versions`` oldest first)."""
    return next((row for row in reversed(versions) if row.starts_on <= today), versions[0] if versions else None)


def _signed_on(versions: list[ContractVersion], current: ContractVersion | None) -> date | None:
    if current is None:
        return None
    dates = (row.signed_on for row in reversed(versions) if row.version <= current.version)
    return next((day for day in dates if day is not None), None)


def _paid_notes(currency: str, reading: hub_money.Reading) -> list[str]:
    """Why the client's upfront payments may not be this contract's first payment."""
    if currency not in reading.upfront_payments:
        return [OTHER_CURRENCY]
    row = next(row for row in reading.balance["currencies"] if row["currency"] == currency)
    if row["paid_minor"] <= 0:
        return [REFUNDED]
    settled = row["balance_minor"] is not None and row["balance_minor"] <= 0
    return [] if settled or reading.contracts_valued.get(currency, 0) < 2 else [OTHER_CONTRACT]


def status_of(
    contract: Contract, versions: list[ContractVersion], reading: hub_money.Reading | None, today: date
) -> tuple[str, list[str]]:
    """(status, notes); ``versions`` oldest first, ``reading`` None when the reader may not see payments."""
    if contract.ends_on is not None and contract.ends_on < today:
        return ENDED, []
    current = _current(versions, today)
    signed = _signed_on(versions, current)
    if current is None or signed is None or signed > today:
        return DRAFT, [IN_FORCE_UNSIGNED] if current is not None and current.starts_on <= today else []
    notes = [NOT_STARTED] if current.starts_on > today else []
    currency, value = hub_money.upfront_value(versions)
    if value is None:
        return ACTIVE, [*notes, hub_money.UNKNOWN]
    if value == 0:
        return ACTIVE, notes
    if reading is None:
        return ACTIVE, [*notes, PAYMENTS_HIDDEN]
    if reading.upfront_payments:
        return ACTIVE, notes + _paid_notes(currency, reading)
    unclassified = any(row["unclassified_count"] for row in reading.balance["currencies"])
    return AWAITING, [*notes, hub_money.UNCLASSIFIED] if unclassified else notes


def _current_data(contract: Contract, versions: list[ContractVersion], today: date) -> dict | None:
    current = _current(versions, today)
    if current is None:
        return None
    currency, value = hub_money.upfront_value(versions)
    kind = "upfront"
    if not value and current.base_fee_minor is not None:
        kind, currency, value = "base_fee", current.currency, current.base_fee_minor
    elif value is None:
        kind, currency = None, None
    return {
        "version": current.version,
        "plan": current.plan,
        "currency": current.currency,
        "value_minor": value,
        "value_kind": kind,
        "value_currency": currency,
        "value_exponent": exponent(currency) if currency else None,
        "billing_period": current.billing_period,
        "starts_on": current.starts_on,
        "signed_on": _signed_on(versions, current),
        "ends_on": contract.ends_on,
    }


def _matches(status: str, asked: str) -> bool:
    return not asked or status == asked or (asked == ACTIVE and status == AWAITING)


def page(user, reader: str, rows, params, size: int | None = None) -> Page:
    """``rows``: the contracts the reader may see, through ``for_user`` with ``reader``, narrowed to a client if asked.
    ``plans``, the plans to choose from, are the current plans of all of them, whatever the search and the filters.
    ``size``: how many rows to give, ``PAGE`` when not said."""
    size = size or PAGE
    asked = list_params.choice(params, "status", STATUSES)
    name = list_params.search(params)
    plan = params.get("plan", "")
    offset = list_params.offset(params)

    everything = list(rows.order_by("-created_at", "id"))
    versions: dict = defaultdict(list)
    found = ContractVersion.objects.for_user(user, reader).filter(contract__in=rows.order_by())
    for row in found.order_by("version"):
        versions[row.contract_id].append(row)
    today = cairo_today()
    plan_of = {pk: _current(held, today).plan for pk, held in versions.items()}

    kept = everything
    if name:
        matching = set(rows.filter(client__name__icontains=name).order_by().values_list("pk", flat=True))
        kept = [row for row in kept if row.pk in matching]
    if plan:
        kept = [row for row in kept if plan_of.get(row.pk) == plan]

    # finance.manage alone reads contracts, never payments
    readings = hub_money.readings(user, {row.client_id for row in kept}) if reader == VIEW else {}
    statuses = {row.pk: status_of(row, versions[row.pk], readings.get(row.client_id), today) for row in kept}
    counts = {"all": len(kept), ACTIVE: 0, DRAFT: 0, ENDED: 0, AWAITING: 0}
    for status, _ in statuses.values():
        counts[status] += 1
    counts[ACTIVE] += counts[AWAITING]

    chosen = [row for row in kept if _matches(statuses[row.pk][0], asked)]
    shown = chosen[offset : offset + size]
    extra = {
        str(row.pk): {
            "status": statuses[row.pk][0],
            "status_notes": statuses[row.pk][1],
            "current": _current_data(row, versions[row.pk], today),
        }
        for row in shown
    }
    summary = {
        "more": len(chosen) > offset + size,
        "total": len(chosen),
        "counts": counts,
        "plans": sorted(set(plan_of.values()), key=lambda value: (value.casefold(), value)),
    }
    return Page(shown, extra, summary)
