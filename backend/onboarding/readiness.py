"""The wizard's record-completeness checks: what the database already holds for each of the design's 12 steps.

Reads only. No outbound call, no write, and no value in the answer: a step, a fixed code and a status, so no name,
address, domain or amount leaves here. ``ok`` = the record is there (it does not say it was verified); ``blocked`` = a
record that a later step cannot do without is missing; ``warn`` = missing, but nothing refuses because of it; ``off`` =
not checked (no check for this step yet, or the caller may not know).

Contract and payment facts are finance's: without its read permissions both steps answer ``off``/``hidden`` whatever is
recorded. The other facts (a contact, a domain, a server) are answered to every holder of ``clients.onboard``.

The keys are the design's steps, not ``models.STEPS`` (the older 10-step list the detail answer still shows).
"""

from __future__ import annotations

from django.db.models import Q
from django.utils import timezone

from finance.models import PAYMENT_READERS, READERS, Contract, Payment
from fleet.models import ClientContact, Server, cairo_day
from rbac import services as rbac

from .models import Onboarding

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"


def _not_checked() -> tuple[str, str]:
    return "not_checked", OFF


def _client(row, held) -> tuple[str, str]:
    # guard: unscoped-ok: existence only, for a client whose onboarding the caller may read
    contacts = ClientContact.objects.filter(client_id=row.client_id)
    if contacts.filter(~Q(email="") | ~Q(phone="")).exists():
        return "contact_recorded", OK
    return "contact_missing", WARN


def _contract(row, held) -> tuple[str, str]:
    if not held.intersection(READERS):
        return "hidden", OFF
    # guard: unscoped-ok: a finance reader was just checked (scope all); existence only
    contracts = Contract.objects.filter(client_id=row.client_id)
    if contracts.filter(Q(ends_on__isnull=True) | Q(ends_on__gte=cairo_day(timezone.now()))).exists():
        return "contract_recorded", OK
    return ("contract_ended" if contracts.exists() else "contract_missing"), WARN


def _payment(row, held) -> tuple[str, str]:
    if not held.intersection(PAYMENT_READERS):
        return "hidden", OFF
    # guard: unscoped-ok: a payment reader was just checked (scope all); existence only, never an amount
    payments = Payment.objects.filter(client_id=row.client_id, kind=Payment.Kind.PAYMENT, reversed_by__isnull=True)
    return ("payment_recorded", OK) if payments.exists() else ("payment_missing", WARN)


def _servers(row):
    # guard: unscoped-ok: existence only, for a client whose onboarding the caller may read
    return Server.objects.filter(client_id=row.client_id, archived_at__isnull=True).exclude(
        status=Server.Status.DECOMMISSIONED
    )


def _server(row, held) -> tuple[str, str]:
    servers = _servers(row)
    if servers.exclude(address="").exists():
        return "server_recorded", OK
    return ("address_missing" if servers.exists() else "server_missing"), BLOCKED


def _server_confirm(row, held) -> tuple[str, str]:
    # the same server must have both
    if _servers(row).exclude(address="").exclude(ssh_host_key_fingerprint="").exists():
        return "host_key_recorded", OK
    return "host_key_missing", BLOCKED


def _domain(row, held) -> tuple[str, str]:
    return ("domain_recorded", OK) if row.client.domain else ("domain_missing", BLOCKED)


def _brand(row, held) -> tuple[str, str]:
    return ("brand_finished", OK) if row.brand_done_at else ("brand_unfinished", BLOCKED)


# the design's 12 steps, in order (panel-v2 handoff §14.1); None = no database record answers this step yet
CHECKS = (
    ("client", _client),
    ("contract", _contract),
    ("payment", _payment),
    ("server", _server),
    ("server_setup", None),
    ("server_confirm", _server_confirm),
    ("domain", _domain),
    ("team_access", None),
    ("recovery_key", None),
    ("prepare", None),
    ("brand", _brand),
    ("deploy", None),
)


def checks_of(user, row: Onboarding) -> list[dict]:
    """One ``{step, code, status}`` per step, in the wizard's order. ``row`` is one the caller was allowed to read."""
    held = frozenset(rbac.effective_permissions(user))
    results = []
    for step, check in CHECKS:
        code, status = check(row, held) if check else _not_checked()
        results.append({"step": step, "code": code, "status": status})
    return results
