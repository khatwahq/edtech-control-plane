"""The AI Speaking Reviewer API (decision 52). No screen uses it yet.

| Route (under ``/api/ai-reviewer/``) | Method | Needs |
| --- | --- | --- |
| ``tenants/`` | GET | ``aireviewer.view`` |
| ``clients/<id>/`` | GET (plan, standing, usage; cost with ``aireviewer.costs``) | ``aireviewer.view`` |
| ``clients/<id>/`` | POST (set up), PATCH (minutes, cycle day, status) | ``aireviewer.manage``, step-up |
| ``clients/<id>/keys/`` | GET | ``aireviewer.view`` |
| ``clients/<id>/keys/`` | POST (the raw key, once) | ``aireviewer.keys``, step-up |
| ``clients/<id>/keys/<key>/revoke/`` | POST | ``aireviewer.keys``, step-up |
| ``extra-requests/`` | GET (``?status=``) | ``aireviewer.view`` |
| ``extra-requests/<id>/approve/``, ``…/reject/`` | POST | ``aireviewer.manage``, step-up |

Durations are whole milliseconds, money whole micro-units with its currency.
"""

from __future__ import annotations

from django.views.decorators.debug import sensitive_variables
from rest_framework import status
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import services
from .models import KEYS, MANAGE, VIEW
from .serializers import EmptySerializer, KeySerializer, LinkSerializer, UpdateSerializer

COST_CURRENCY = "USD"  # the service counts its provider costs in millionths of a US dollar
COST_EXPONENT = 6


class _HoldsReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the view's first call decides, and audits a refusal
        return VIEW in rbac.effective_permissions(request.user)


class _View(APIView):
    write_key = MANAGE

    def get_permissions(self):
        return [IsAuthenticated(), _HoldsReader()]

    def may_write(self, request) -> None:
        gate = services.may_issue_keys if self.write_key == KEYS else services.may_manage
        gate(request.user, request=request._request)


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store"
    return response


def _client(link) -> dict | None:
    if link is None:
        return None
    return {"id": str(link.client_id), "name": link.client.name, "slug": link.client.slug}


def _tenant(tenant) -> dict | None:
    if tenant is None:
        return None
    return {
        "id": str(tenant.id),
        "slug": tenant.slug,
        "name": tenant.name,
        "status": tenant.status,
        "cycle_day": tenant.cycle_day,
        "pool_ms": tenant.pool_ms,
        "default_student_ms": tenant.default_student_ms,
    }


def _key(key) -> dict:
    return {
        "id": str(key.id),
        "label": key.label,
        "prefix": key.prefix,
        "revoked_at": key.revoked_at,
        "last_used_at": key.last_used_at,
        "created_at": key.created_at,
    }


def _extra(row, link) -> dict:
    return {
        "id": str(row.id),
        "client": _client(link),
        "duration_ms": row.ms,
        "status": row.status,
        "note": row.note,
        "cycle_start": row.cycle_start,
        "created_at": row.created_at,
        "decided_at": row.decided_at,
    }


class TenantListView(_View):
    def get(self, request):
        if not services.enabled():
            return Response({"enabled": False, "results": [], "unlinked": []})
        linked, unlinked = services.overview(request.user)
        return Response(
            {
                "enabled": True,
                "results": [{"client": _client(link), "tenant": _tenant(tenant)} for link, tenant in linked],
                "unlinked": [_tenant(tenant) for tenant in unlinked],
            }
        )


class ClientView(_View):
    def get(self, request, pk):
        link, tenant, standing, usage, costs = services.report(request.user, pk)
        used = {
            "cycle_start": usage.cycle_start,
            "attempts": usage.attempts,
            "billed_ms": usage.billed_ms,
            "storage_bytes": usage.storage_bytes,
        }
        if costs:
            used["cost"] = {
                "amount_micro": usage.cost_micro_usd,
                "currency": COST_CURRENCY,
                "exponent": COST_EXPONENT,
            }
        return Response(
            {
                "client": _client(link),
                "tenant": _tenant(tenant),
                "standing": {
                    "cycle_start": standing.cycle_start,
                    "limit_ms": standing.limit_ms,
                    "used_ms": standing.used_ms,
                    "remaining_ms": standing.remaining_ms,
                },
                "usage": used,
            }
        )

    def post(self, request, pk):
        self.may_write(request)
        values = _valid(LinkSerializer, request)
        link, tenant, adopted = services.link_client(request.user, pk, values=values, request=request._request)
        body = {"client": _client(link), "tenant": _tenant(tenant), "adopted": adopted}
        return Response(body, status=status.HTTP_201_CREATED)

    def patch(self, request, pk):
        self.may_write(request)
        values = _valid(UpdateSerializer, request)
        link, tenant = services.update_tenant(request.user, pk, values=values, request=request._request)
        return Response({"client": _client(link), "tenant": _tenant(tenant)})


class ClientKeysView(_View):
    write_key = KEYS

    def get(self, request, pk):
        return Response({"results": [_key(key) for key in services.keys(request.user, pk)]})

    @sensitive_variables()
    def post(self, request, pk):
        self.may_write(request)
        label = _valid(KeySerializer, request)["label"]
        issued = services.issue_key(request.user, pk, label=label, request=request._request)
        # the only time the value exists outside the service and the person who asked: never cached anywhere
        return _no_store(Response({**_key(issued.key), "key": issued.value}, status=status.HTTP_201_CREATED))


class ClientKeyRevokeView(_View):
    write_key = KEYS

    def post(self, request, pk, key_id):
        self.may_write(request)
        _valid(EmptySerializer, request)
        return Response(_key(services.revoke_key(request.user, pk, key_id, request=request._request)))


class ExtraRequestListView(_View):
    def get(self, request):
        if not services.enabled():
            return Response({"enabled": False, "results": []})
        rows = services.extra_requests(request.user, request.query_params.get("status"))
        return Response({"enabled": True, "results": [_extra(row, link) for row, link in rows]})


class ExtraRequestDecisionView(_View):
    decision = ""

    def post(self, request, pk):
        self.may_write(request)
        _valid(EmptySerializer, request)
        row, link, already = services.decide_extra(request.user, pk, self.decision, request=request._request)
        return Response({**_extra(row, link), "already_decided": already})
