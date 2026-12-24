"""The support share's rate of many clients, for the clients list. The contract's own terms in force today; nothing is
computed from a client's sales, and no rate is supplied that the terms do not carry (design/finance.md §3.3)."""

from __future__ import annotations

from collections import defaultdict

from rbac import services as rbac

from .models import READERS, CommissionTerms, Contract, ContractVersion, version_in_force
from .server_costs import cairo_today

BUSINESS = "clients.business_metrics"  # a contract's commission numbers (views.COMMISSION_NUMBERS)


def _rates(terms: CommissionTerms) -> tuple[list[int], bool]:
    """The rates the terms may charge, and whether each is known (a band's null rate is the terms' own)."""
    Model = CommissionTerms.Model
    if terms.model in (Model.PERCENT, Model.HYBRID):
        rates = [terms.rate_bp]
    elif terms.model in (Model.STUDENT_BAND,):
        rates = [terms.rate_bp if band["rate_bp"] is None else band["rate_bp"] for band in terms.bands or []]
    else:  # a fee or an amount per order is no percentage; the retired tiers are not billed
        rates = []
    known = {rate for rate in rates if rate is not None}
    return sorted(known), None not in rates


def share_rates(user, client_ids) -> dict | None:
    """``{client id: {"model", "rate_bp", "rates_bp"}}`` for the clients with commission terms in force today, or None
    when ``user`` may not read them: that takes a finance reader **and** ``clients.business_metrics``, as on the
    contracts read. ``rate_bp`` (basis points) is the one rate; null when the terms have none, or several by the number
    of students, which ``rates_bp`` lists. With two contracts in force the later one counts, as in the client hub.
    Three reads for any number of clients."""
    held = rbac.effective_permissions(user)
    key = next((key for key in READERS if key in held), None)
    if key is None or BUSINESS not in held:
        return None
    contracts = list(Contract.objects.for_user(user, key).filter(client_id__in=client_ids))
    versions = defaultdict(list)
    for version in ContractVersion.objects.for_user(user, key).filter(contract__in=contracts):
        versions[version.contract_id].append(version)
    today = cairo_today()
    newest: dict = {}
    for contract in contracts:
        version = version_in_force(versions[contract.pk], contract, today)
        if version is None:
            continue
        other = newest.get(contract.client_id)
        if other is None or version.starts_on > other.starts_on:
            newest[contract.client_id] = version
    in_force = {version.pk: client_id for client_id, version in newest.items()}
    answer = {}
    for terms in CommissionTerms.objects.for_user(user, key).filter(contract_version_id__in=in_force):
        rates, complete = _rates(terms)
        answer[in_force[terms.contract_version_id]] = {
            "model": terms.model,
            "rate_bp": rates[0] if complete and len(rates) == 1 else None,
            "rates_bp": rates,
        }
    return answer
