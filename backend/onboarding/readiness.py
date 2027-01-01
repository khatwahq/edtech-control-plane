"""The wizard's record-completeness checks: what the database already holds for each of the design's 12 steps,
and for the optional "video" step while the video app offers it.

Reads only. No outbound call, no write, and no value in the answer: a step, a fixed code and a status, so no name,
address, domain or amount leaves here. ``ok`` = the record is there (it does not say it was verified); ``blocked`` = a
record that a later step cannot do without is missing; ``warn`` = missing, but nothing refuses because of it; ``off`` =
not checked (no check for this step yet, or the caller may not know).

Contract and payment facts are finance's: without its read permissions both steps answer ``off``/``hidden`` whatever is
recorded. The other facts (a contact, a domain, a server) are answered to every holder of ``clients.onboard``.

The keys are ``models.STEPS``. ``progress_of`` answers the same checks for many onboardings at once, as done, not done
or not known: the wizard's own progress, never stored. A step is done only while its check says ``ok``.
"""

from __future__ import annotations

from django.db.models import BigIntegerField, Case, F, Q, Sum, When
from django.utils import timezone

from envbackup import services as envbackup
from finance.models import PAYMENT_READERS, READERS, Contract, Payment
from fleet import services as fleet
from fleet.models import ClientContact, Server, cairo_day
from rbac import services as rbac

from .models import BRAND_STEP, OPTIONAL_STEPS, STEP_KEYS, Onboarding

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"


# step -> (check, statuses), for a step that another app answers (onboarding may not import deployments)
_REGISTERED: dict = {}
_AVAILABLE: dict = {}


def register(step: str, check, statuses, available=None) -> None:
    """``check(user, client_id) -> (code, status)``. ``statuses(user, client_ids, held) -> {client_id: status}``
    answers for many clients in a fixed number of queries (``held``: the user's effective permissions); only whether it
    is ``ok``, ``off`` or neither has to agree with ``check``. ``available() -> bool``: whether the wizard has the step
    at all now (not given: always)."""
    _REGISTERED[step] = (check, statuses)
    if available is not None:
        _AVAILABLE[step] = available


_SEALED: list = []


def register_sealed(servers) -> None:
    """``servers(user, client_id, held) -> [{server, label, status, sealed_at, sealed_with,
    stored_at}]``: which servers have their env
    files sealed to the company recovery key."""
    _SEALED[:] = [servers]


def recovery(user, client_id) -> dict:
    """What the "recovery key" step shows. The key is one for the whole company, so nothing is asked of the reader."""
    held = rbac.effective_permissions(user)
    return {
        "recovery_key": envbackup.recovery_key(),
        "recovery_key_invalid": envbackup.recovery_key_invalid(),
        "recovery_servers": _SEALED[0](user, client_id, held) if _SEALED else [],
    }


def step_keys() -> tuple[str, ...]:
    """The steps the wizard has now, in order."""
    return tuple(key for key in STEP_KEYS if key not in _AVAILABLE or _AVAILABLE[key]())


def step_numbers(keys) -> dict[str, int]:
    """``{step: its number}``, from 1, among the ``keys`` a client cannot skip: the "Step 7 of 12" of every screen. An
    optional step has none."""
    return {key: number for number, key in enumerate((key for key in keys if key not in OPTIONAL_STEPS), 1)}


def _not_checked() -> tuple[str, str]:
    return "not_checked", OFF


def _contacts(client_ids):
    """The contacts one can reach."""
    # guard: unscoped-ok: existence only, for clients whose onboarding the caller may read
    return ClientContact.objects.filter(~Q(email="") | ~Q(phone=""), client_id__in=client_ids)


def _client(row, user, held) -> tuple[str, str]:
    if _contacts([row.client_id]).exists():
        return "contact_recorded", OK
    return "contact_missing", WARN


def _with_contact(client_ids, user, held) -> set:
    return set(_contacts(client_ids).values_list("client_id", flat=True))


def _reader(held, readers):
    """The finance read permission the caller holds, or None."""
    return next((key for key in readers if key in held), None)


def _running(contracts):
    return contracts.filter(Q(ends_on__isnull=True) | Q(ends_on__gte=cairo_day(timezone.now())))


def _contract(row, user, held) -> tuple[str, str]:
    reader = _reader(held, READERS)
    if reader is None:
        return "hidden", OFF
    contracts = Contract.objects.for_user(user, reader).filter(client_id=row.client_id)
    if _running(contracts).exists():
        return "contract_recorded", OK
    return ("contract_ended" if contracts.exists() else "contract_missing"), WARN


def _with_contract(client_ids, user, held) -> set | None:
    reader = _reader(held, READERS)
    if reader is None:
        return None
    contracts = Contract.objects.for_user(user, reader).filter(client_id__in=client_ids)
    return set(_running(contracts).values_list("client_id", flat=True))


def _standing(user, reader, client_ids):
    # reversed rows count for nothing; a refund takes money back
    return Payment.objects.for_user(user, reader).filter(
        client_id__in=client_ids, kind__in=(Payment.Kind.PAYMENT, Payment.Kind.REFUND), reversed_by__isnull=True
    )


def _paid(standing) -> set:
    """The clients with money left in some currency. The net is per currency and never leaves here."""
    refunded = When(kind=Payment.Kind.REFUND, then=-F("amount_minor"))
    signed = Case(refunded, default=F("amount_minor"), output_field=BigIntegerField())
    nets = standing.order_by("client_id", "currency").values("client_id", "currency").annotate(net=Sum(signed))
    return {line["client_id"] for line in nets if line["net"] > 0}


def _with_payment(client_ids, user, held) -> set | None:
    reader = _reader(held, PAYMENT_READERS)
    return None if reader is None else _paid(_standing(user, reader, client_ids))


def _payment(row, user, held) -> tuple[str, str]:
    reader = _reader(held, PAYMENT_READERS)
    if reader is None:
        return "hidden", OFF
    standing = _standing(user, reader, [row.client_id])
    if _paid(standing):
        return "payment_recorded", OK
    paid = standing.filter(kind=Payment.Kind.PAYMENT).exists()
    return ("payment_refunded" if paid else "payment_missing"), WARN


def _servers(client_ids):
    # guard: unscoped-ok: existence only, for clients whose onboarding the caller may read
    return Server.objects.filter(client_id__in=client_ids, archived_at__isnull=True).exclude(
        status=Server.Status.DECOMMISSIONED
    )


def _addressed(client_ids):
    return _servers(client_ids).exclude(address="")


def _pinned(client_ids):
    return _addressed(client_ids).exclude(ssh_host_key_fingerprint="")  # the same server must have both


def _with_server(client_ids, user, held) -> set:
    return set(_addressed(client_ids).values_list("client_id", flat=True))


def _with_host_key(client_ids, user, held) -> set:
    return set(_pinned(client_ids).values_list("client_id", flat=True))


def _server(row, user, held) -> tuple[str, str]:
    servers = _servers([row.client_id])
    if _addressed([row.client_id]).exists():
        return "server_recorded", OK
    return ("address_missing" if servers.exists() else "server_missing"), BLOCKED


def _server_confirm(row, user, held) -> tuple[str, str]:
    if _pinned([row.client_id]).exists():
        return "host_key_recorded", OK
    return "host_key_missing", BLOCKED


def _team_access(row, user, held) -> tuple[str, str]:
    """The same list for every client; whether it has a key is no secret, whose they are is (servers.access.manage)."""
    return ("access_key_listed", OK) if fleet.access_keys.any_listed() else ("access_key_missing", BLOCKED)


def _recovery_key(row, user, held) -> tuple[str, str]:
    return ("recovery_key_set", OK) if envbackup.configured_tag() else ("recovery_key_missing", BLOCKED)


def _with_team_access(client_ids, user, held) -> set:
    return set(client_ids) if fleet.access_keys.any_listed() else set()


def _with_recovery_key(client_ids, user, held) -> set:
    return set(client_ids) if envbackup.configured_tag() else set()


def _brand(row, user, held) -> tuple[str, str]:
    return ("brand_finished", OK) if row.brand_done_at else ("brand_unfinished", BLOCKED)


# the wizard's steps, in order (``models.STEPS``); None = answered by a registered check, else not checked yet
CHECKS = (
    ("client", _client),
    ("contract", _contract),
    ("payment", _payment),
    ("server", _server),
    ("server_setup", None),
    ("server_confirm", _server_confirm),
    ("domain", None),
    ("video", None),
    ("team_access", _team_access),
    ("recovery_key", _recovery_key),
    ("prepare", None),
    ("brand", _brand),
    ("deploy", None),
)
# the same checks for many clients: the clients whose step is done, or None when the caller may not know
_DONE = {
    "client": _with_contact,
    "contract": _with_contract,
    "payment": _with_payment,
    "server": _with_server,
    "server_confirm": _with_host_key,
    "team_access": _with_team_access,
    "recovery_key": _with_recovery_key,
}


def checks_of(user, row: Onboarding) -> list[dict]:
    """One ``{step, number, code, status, optional}`` per step, in the wizard's order (``number``: ``step_numbers``,
    None for an optional step). ``row`` is one the caller was allowed to read."""
    held = frozenset(rbac.effective_permissions(user))
    results = []
    keys = step_keys()
    numbers = step_numbers(keys)
    for step, check in CHECKS:
        if step not in keys:
            continue
        if check:
            code, status = check(row, user, held)
        elif step in _REGISTERED:
            code, status = _REGISTERED[step][0](user, row.client_id)
        else:
            code, status = _not_checked()
        results.append(
            {
                "step": step,
                "number": numbers.get(step),
                "code": code,
                "status": status,
                "optional": step in OPTIONAL_STEPS,
            }
        )
    return results


def progress_of(user, rows: list[Onboarding], held=None) -> dict:
    """``{onboarding pk: {step: True, False or None}}``: done, not done, or not known (not checked yet, or not for this
    person). It agrees with ``checks_of`` (``ok`` = True, ``off`` = None) in a number of queries that does not depend on
    the number of rows. It holds only the steps the wizard has now. ``rows`` are ones the caller was allowed to
    read."""
    if not rows:
        return {}
    held = rbac.effective_permissions(user) if held is None else held
    ids = [row.client_id for row in rows]
    keys = step_keys()
    found: dict = {row.pk: dict.fromkeys(keys) for row in rows}
    for step in keys:
        if step in _DONE:
            done = _DONE[step](ids, user, held)
            answers = {} if done is None else {pk: pk in done for pk in ids}
        elif step in _REGISTERED:
            statuses = _REGISTERED[step][1](user, ids, held)
            answers = {pk: None if status == OFF else status == OK for pk, status in statuses.items()}
        else:
            continue
        for row in rows:
            found[row.pk][step] = answers.get(row.client_id)
    for row in rows:
        found[row.pk][BRAND_STEP] = bool(row.brand_done_at)
    return found
