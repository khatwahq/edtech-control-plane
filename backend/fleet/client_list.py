"""The clients list's rows and filters, in one place: ``GET /api/clients/`` and, through ``fleet.services``, the list
summary and the tab counts (``clientlist``) read the same rows, so a filter, a count and a page always agree."""

from __future__ import annotations

from django.db.models import Q
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination

from rbac import services as rbac

from .eligibility import updates_blocked
from .models import CLIENT_READERS, IN_SERVICE_SERVERS, Client
from .serializers import ClientSerializer


class Pages(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


def reader_key(user, keys) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in keys if key in held), keys[0])


def choice(params, name: str, choices) -> str | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    if value not in choices:
        raise ValidationError({name: [f"One of {', '.join(choices)}."]})
    return value


def flag(params, name: str) -> bool | None:
    value = params.get(name)
    if value in (None, ""):
        return None
    if value not in ("true", "false"):
        raise ValidationError({name: ["true or false."]})
    return value == "true"


def matching_clients(user, params):
    """The clients ``user`` may read that match ``kind``, ``support_policy``, ``updates_blocked`` and ``search``, of
    any stage and status."""
    clients = Client.objects.for_user(user, reader_key(user, CLIENT_READERS))
    for name, choices in (("kind", Client.Kind.values), ("support_policy", Client.SupportPolicy.values)):
        if value := choice(params, name, choices):
            clients = clients.filter(**{name: value})
    blocked = flag(params, "updates_blocked")
    if blocked is not None:
        clients = clients.filter(updates_blocked() if blocked else ~updates_blocked())
    if search := params.get("search", "").strip()[:100]:
        clients = clients.filter(Q(name__icontains=search) | Q(slug__icontains=search))
    return clients


def listed_clients(user, params):
    """``matching_clients`` narrowed by ``status`` (archived ones only when asked for) and ``stage``, in the list's
    order, with what ``ClientSerializer`` reads."""
    clients = (
        matching_clients(user, params)
        .select_related("pinned_release")
        .annotate(in_service_servers=IN_SERVICE_SERVERS)  # the business-source warning flag, in the same query
        .order_by(*Client._meta.ordering)  # an aggregate drops the model's default ordering
    )
    wanted = choice(params, "status", Client.Status.values)
    if wanted:
        clients = clients.filter(status=wanted)
    elif not flag(params, "include_archived"):
        clients = clients.exclude(status=Client.Status.ARCHIVED)  # kept for history, hidden by default
    if stage := choice(params, "stage", Client.Stage.values):
        clients = clients.filter(stage=stage)
    return clients


def client_rows(clients) -> list[dict]:
    return ClientSerializer(clients, many=True).data
