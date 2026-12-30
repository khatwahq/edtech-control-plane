"""Joins what each app answers about the clients on one page. Every part is read with the permission that guards it on
its own page; without it the part is ``{"hidden": true}`` and nothing of it is read. A part that is shown says
``"hidden": false``."""

from __future__ import annotations

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from features import services as features
from features.models import PERMISSION as PACKAGES
from finance import services as finance
from fleet import services as fleet
from fleet.models import SERVER_READERS, Client
from monitoring import services as monitoring
from rbac import services as rbac

HEALTH = ("healthy", "warn", "down", "unknown", "maintenance", "none")  # none: no server in service
TABS = ("status", "stage", "include_archived")  # what the counts are split by, so no filter of theirs
HIDDEN = {"hidden": True}
NO_STATE = {"status": None, "running": None, "source": None, "versions": []}
NO_SHARE = {"model": None, "rate_bp": None, "rates_bp": []}
NO_PACKAGE = {"package": None, "custom": False, "outdated": False, "matches_package": False}


def _server_key(user) -> str | None:
    held = rbac.effective_permissions(user)
    return next((key for key in SERVER_READERS if key in held), None)


def _health_filter(params, server_key: str | None) -> set[str]:
    """The wanted statuses (``health``, one or several with commas). Refused without a server reader: filtered rows, or
    a count of them, would tell the health that the rows hide."""
    text = params.get("health") or ""
    if not text:
        return set()
    if server_key is None:
        raise PermissionDenied("Filtering clients by health needs a server read permission.")
    wanted = set(text.split(","))
    if not wanted <= set(HEALTH):
        raise ValidationError({"health": [f"One or more of {', '.join(HEALTH)}, separated by commas."]})
    return wanted


def _with_health(clients, wanted: set[str], states: dict):
    found = Q(pk__in=[pk for pk, state in states.items() if state["status"] in wanted])
    if "none" in wanted:
        found |= ~Q(pk__in=list(states))
    return clients.filter(found)


def summary(user, params, paginate) -> list[dict]:
    """The rows of one page of ``GET /api/clients/`` (``paginate`` takes the queryset and returns the page), each with
    ``health``, ``version_running``, ``share`` and ``package``."""
    server_key = _server_key(user)
    wanted = _health_filter(params, server_key)
    now = timezone.now()
    clients = fleet.listed_clients(user, params)
    states = None
    if wanted:
        states = monitoring.client_states(user, server_key, now=now)
        clients = _with_health(clients, wanted, states)
    page = list(paginate(clients))
    ids = [client.pk for client in page]
    if states is None and server_key is not None:
        states = monitoring.client_states(user, server_key, ids, now=now)
    shares = finance.share_rates(user, ids)
    packages = features.chosen_packages(user, ids) if PACKAGES in rbac.effective_permissions(user) else None

    def part(found: dict | None, client: Client, empty: dict, keys=None) -> dict:
        if found is None:
            return dict(HIDDEN)
        values = found.get(client.pk, empty)
        return {"hidden": False, **{key: values[key] for key in keys or values}}

    return [
        {
            **row,
            "health": part(states, client, NO_STATE, ("status",)),
            "version_running": part(states, client, NO_STATE, ("running", "source", "versions")),
            "share": part(shares, client, NO_SHARE),
            "package": part(packages, client, NO_PACKAGE),
        }
        for client, row in zip(page, fleet.client_rows(page), strict=True)
    ]


def counts(user, params) -> dict:
    """How many clients each tab of the list has under the other filters: ``all`` is every client that is not archived
    (``uat`` + ``live`` + ``stopped``), ``stopped`` the suspended ones of either stage."""
    if given := [name for name in TABS if name in params]:
        raise ValidationError({name: ["The counts are split by this: it is not a filter here."] for name in given})
    server_key = _server_key(user)
    wanted = _health_filter(params, server_key)
    clients = fleet.matching_clients(user, params)
    if wanted:
        clients = _with_health(clients, wanted, monitoring.client_states(user, server_key))
    Status, Stage = Client.Status, Client.Stage
    return clients.aggregate(
        all=Count("pk", filter=~Q(status=Status.ARCHIVED)),
        uat=Count("pk", filter=Q(status=Status.ACTIVE, stage=Stage.UAT)),
        live=Count("pk", filter=Q(status=Status.ACTIVE, stage=Stage.LIVE)),
        stopped=Count("pk", filter=Q(status=Status.SUSPENDED)),
        archived=Count("pk", filter=Q(status=Status.ARCHIVED)),
    )
