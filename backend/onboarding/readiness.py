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

from django.db.models import BigIntegerField, Case, F, Q, Sum, When
from django.utils import timezone

from finance.models import PAYMENT_READERS, READERS, Contract, Payment
from fleet.models import ClientContact, Server, cairo_day
from rbac import services as rbac

from .models import Onboarding

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"


# step -> check(user, client_id), for a step that another app answers (onboarding may not import deployments)
_REGISTERED: dict = {}


def register(step: str, check) -> None:
    _REGISTERED[step] = check


def _not_checked() -> tuple[str, str]:
    return "not_checked", OFF


def _client(row, user, held) -> tuple[str, str]:
    # guard: unscoped-ok: existence only, for a client whose onboarding the caller may read
    contacts = ClientContact.objects.filter(client_id=row.client_id)
    if contacts.filter(~Q(email="") | ~Q(phone="")).exists():
        return "contact_recorded", OK
    return "contact_missing", WARN


def _reader(held, readers):
    """The finance read permission the caller holds, or None."""
    return next((key for key in readers if key in held), None)


def _contract(row, user, held) -> tuple[str, str]:
    reader = _reader(held, READERS)
    if reader is None:
        return "hidden", OFF
    contracts = Contract.objects.for_user(user, reader).filter(client_id=row.client_id)
    if contracts.filter(Q(ends_on__isnull=True) | Q(ends_on__gte=cairo_day(timezone.now()))).exists():
        return "contract_recorded", OK
    return ("contract_ended" if contracts.exists() else "contract_missing"), WARN


def _payment(row, user, held) -> tuple[str, str]:
    reader = _reader(held, PAYMENT_READERS)
    if reader is None:
        return "hidden", OFF
    # reversed rows count for nothing; a refund takes money back. The net is per currency and never leaves here
    standing = Payment.objects.for_user(user, reader).filter(
        client_id=row.client_id, kind__in=(Payment.Kind.PAYMENT, Payment.Kind.REFUND), reversed_by__isnull=True
    )
    refunded = When(kind=Payment.Kind.REFUND, then=-F("amount_minor"))
    signed = Case(refunded, default=F("amount_minor"), output_field=BigIntegerField())
    nets = standing.order_by("currency").values("currency").annotate(net=Sum(signed))
    if any(line["net"] > 0 for line in nets):
        return "payment_recorded", OK
    paid = standing.filter(kind=Payment.Kind.PAYMENT).exists()
    return ("payment_refunded" if paid else "payment_missing"), WARN


def _servers(row):
    # guard: unscoped-ok: existence only, for a client whose onboarding the caller may read
    return Server.objects.filter(client_id=row.client_id, archived_at__isnull=True).exclude(
        status=Server.Status.DECOMMISSIONED
    )


def _server(row, user, held) -> tuple[str, str]:
    servers = _servers(row)
    if servers.exclude(address="").exists():
        return "server_recorded", OK
    return ("address_missing" if servers.exists() else "server_missing"), BLOCKED


def _server_confirm(row, user, held) -> tuple[str, str]:
    # the same server must have both
    if _servers(row).exclude(address="").exclude(ssh_host_key_fingerprint="").exists():
        return "host_key_recorded", OK
    return "host_key_missing", BLOCKED


def _domain(row, user, held) -> tuple[str, str]:
    return ("domain_recorded", OK) if row.client.domain else ("domain_missing", BLOCKED)


def _brand(row, user, held) -> tuple[str, str]:
    return ("brand_finished", OK) if row.brand_done_at else ("brand_unfinished", BLOCKED)


# the design's 12 steps, in order (panel-v2 handoff §14.1); None = answered by a registered check, else not checked yet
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
        if check:
            code, status = check(row, user, held)
        elif step in _REGISTERED:
            code, status = _REGISTERED[step](user, row.client_id)
        else:
            code, status = _not_checked()
        results.append({"step": step, "code": code, "status": status})
    return results
