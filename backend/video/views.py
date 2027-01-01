"""The video billing API (``video.services`` has the rules). While ``VIDEO_BILLING_ENABLED`` is off every route answers
404 to whoever is signed in, and 401 to anyone else, as every route of the panel does.

| Route (under ``/api/video/``) | Method | Needs |
| --- | --- | --- |
| ``clients/``, ``clients/<id>/`` | GET | ``video.view`` |
| ``clients/<id>/library/`` | PUT, DELETE (``?version=``) | ``video.manage``, step-up ``video.client`` |
| ``clients/<id>/library/job/`` | GET the newest job | ``video.view`` |
| ``.../library/create/``, ``.../apply/``, ``.../connect/`` | POST | ``video.manage``, step-up ``video.client`` |
| ``.../library/setup/``, ``.../rotate/`` | POST, with ``library_key`` once | the same; the key: an Owner |
| ``.../library/old-key-deleted/`` | POST | ``video.manage``, step-up ``video.client`` |
| ``clients/<id>/library/check/`` | POST | ``video.manage`` |
| ``clients/<id>/plan/`` | POST a new version | ``video.manage``, step-up ``video.client`` |
| ``clients/<id>/months/<yyyy-mm>/extra/`` | POST typed GPU minutes | ``video.manage`` |
| ``rates/`` | GET | ``video.costs`` |
| ``rates/`` | POST a new version | ``video.costs`` and an Owner, step-up ``video.rates`` |
| ``prices/`` | GET, POST a new version | the same as ``rates/`` |

One client's answer holds its ``use``: this month so far and up to twelve ended months. A value that is not known is
null with a ``reason`` (``no_library``, ``not_read``, ``not_typed``), never 0.

The job routes also need ``VIDEO_LIBRARY_ENABLED``. A POST answers 202: the ssh-worker does the work.

Money is whole millionths of a US dollar (``*_micro``), sizes are bytes. A markup, a package price and the
reason for no margin are null for a reader with neither ``video.costs`` nor ``video.manage``; ``may_see_prices`` says
so.
"""

from __future__ import annotations

import re
from datetime import date

from rest_framework import exceptions, status
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import library_requests, services, usage
from .exceptions import Invalid
from .models import COSTS, PRICED_ITEMS, VIEW, VideoPrice, VideoRate
from .serializers import (
    DEFAULT_MODE,
    ExtraUsageSerializer,
    LibraryKeySerializer,
    LibrarySerializer,
    PlanSerializer,
    PriceSerializer,
    RateSerializer,
    VersionSerializer,
)

MONEY = {"currency": "USD", "exponent": 6}
RATE_FIELDS = (*PRICED_ITEMS, "account_minimum_month_micro", "free_gpu_minutes_month")


class _SwitchedOn(BasePermission):
    def has_permission(self, request, view):
        if not services.enabled():
            raise exceptions.NotFound
        return True


class _HoldsReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the view's first call decides, and audits a refusal
        return view.read_key in rbac.effective_permissions(request.user)


class _View(APIView):
    read_key = VIEW

    def get_permissions(self):
        return [IsAuthenticated(), _SwitchedOn(), _HoldsReader()]


def _valid(serializer_class, request) -> tuple[dict, int | None]:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = dict(serializer.validated_data)
    return values, values.pop("version", None)


def _query_version(request) -> int | None:
    value = request.query_params.get("version")
    if value is None:
        return None
    if not (value.isascii() and value.isdigit() and len(value) <= 9):
        raise Invalid("The version is a whole number.", "invalid_version")
    return int(value)


def _month(value: str) -> date:
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value) or value.startswith("0000"):
        raise Invalid("The month is written YYYY-MM.", "invalid_month")
    return date.fromisoformat(f"{value}-01")


def _figure(found: usage.Figure, name: str) -> dict:
    return {
        name: found.value,
        "days_read": found.days_read,
        "days_missing": found.days_missing,
        "reason": found.reason,
    }


def _month_use(found: usage.MonthUse) -> dict:
    return {
        "month": f"{found.month:%Y-%m}",
        "storage": _figure(found.storage, "mean_bytes"),
        "delivery": {**_figure(found.delivery, "bytes"), "days_lowered": found.delivery_lowered},
        "gpu": {
            "minutes": found.gpu_minutes,
            "version": found.extra_version,
            "reason": usage.NOT_TYPED if found.gpu_minutes is None else None,
        },
    }


def _plan(row, prices: bool) -> dict | None:
    if row is None:
        return None
    return {
        "id": str(row.pk),
        "version": row.version,
        "mode": row.mode,
        "markup_bp": row.markup_bp if prices else None,
        "package_price_micro": row.package_price_micro if prices else None,
        "storage_limit_bytes": row.storage_limit_bytes,
        "delivery_limit_bytes": row.delivery_limit_bytes,
        "drm_tier": row.drm_tier,
        "gpu_allowed": row.gpu_allowed,
        "reason": (row.reason or None) if prices else None,  # it would tell a package price of 0
        "note": (row.note or None) if prices else None,
        "starts_on": row.starts_on,
        "created_at": row.created_at,
    }


def _line(line: services.Line, prices: bool) -> dict:
    library = line.library
    return {
        "client": {"id": str(line.client.pk), "name": line.client.name, "slug": line.client.slug},
        "library": {"id": str(library.library_uuid), "linked_at": library.created_at} if library else None,
        "plan": _plan(line.plan, prices),
    }


def _detail(request, found: services.Detail) -> dict:
    prices = services.may_see_prices(request.user)
    return {
        **MONEY,
        "may_see_prices": prices,
        "default_mode": DEFAULT_MODE,
        **_line(found, prices),
        "library_version": found.library_version,
        "plan_version": found.plans[0].version if found.plans else 0,
        "plan_history": [_plan(row, prices) for row in found.plans],
        "use": {
            "current": _month_use(found.use.current),
            "closed": [_month_use(row) for row in found.use.closed],
        },
    }


class ClientListView(_View):
    def get(self, request):
        prices = services.may_see_prices(request.user)
        results = [_line(line, prices) for line in services.overview(request.user)]
        return Response({**MONEY, "may_see_prices": prices, "results": results})


class ClientView(_View):
    def get(self, request, pk):
        return Response(_detail(request, services.detail(request.user, pk)))


class ClientLibraryView(_View):
    def put(self, request, pk):
        services.may_link(request.user, request=request._request)
        values, version = _valid(LibrarySerializer, request)
        found = services.link_library(request.user, pk, version=version, request=request._request, **values)
        return Response(_detail(request, found), status=status.HTTP_201_CREATED)

    def delete(self, request, pk):
        services.may_unlink(request.user, request=request._request)
        version = _query_version(request)
        found = services.unlink_library(request.user, pk, version=version, request=request._request)
        return Response(_detail(request, found))


class _LibrariesSwitchedOn(BasePermission):
    def has_permission(self, request, view):
        if not services.library_jobs.enabled():
            raise exceptions.NotFound
        return True


class _JobView(_View):
    def get_permissions(self):
        return [IsAuthenticated(), _LibrariesSwitchedOn(), _HoldsReader()]


def _job(found: library_requests.Latest) -> dict:
    row = found.job
    return {
        "library_version": found.library_version,
        "library_id": str(found.library_uuid) if found.library_uuid else None,  # linked now, whatever the job says
        "connected_at": found.connected_at,
        "server": found.server,
        "connection": found.connection
        and {
            "connected_at": found.connected_at,
            "key_last4": found.connection.last4 or None,
            "key_set_at": found.connection.key_set_at,
            "servers": [
                {"server": str(one["id"]), **{name: one[name] for name in ("label", "set_at", "current", "unsure")}}
                for one in found.connection.servers
            ],
        },
        "old_key": found.old_key and {"last4": found.old_key.last4 or None, "since": found.old_key_since},
        "job": row
        and {
            "id": str(row.pk),
            "action": row.action,
            "state": row.state,
            "failure_code": row.failure_code,
            "library_name": row.name,
            "domains": row.domains,
            "test_sent": row.test_sent,
            "library_id": str(row.library_uuid) if row.library_uuid else None,
            "settings_before": row.settings_before,
            "settings": row.settings_found,
            "created_at": row.created_at,
            "finished_at": row.finished_at,
            **(
                {"steps": row.steps, "needs": row.needs or None, "key_expired": row.waited_too_long}
                if row.steps
                else {}
            ),
        },
    }


class LibraryJobView(_JobView):
    def get(self, request, pk):
        return Response(_job(library_requests.latest(request.user, pk)))


class LibraryRequestView(_JobView):
    action = ""

    def post(self, request, pk):
        library_requests.may_request(request.user, request=request._request)
        _, version = _valid(VersionSerializer, request)
        found = library_requests.request_job(
            request.user, pk, action=self.action, version=version, request=request._request
        )
        return Response(_job(found), status=status.HTTP_202_ACCEPTED)


class LibrarySetupView(_JobView):
    """``setup`` and ``rotate``. The key, when one is given, goes to the service call and into nothing else here."""

    action = ""

    def post(self, request, pk):
        library_requests.may_request(request.user, request=request._request)
        values, version = _valid(LibraryKeySerializer, request)
        found = library_requests.request_job(
            request.user, pk, action=self.action, version=version, request=request._request, **values
        )
        return Response(_job(found), status=status.HTTP_202_ACCEPTED)


class OldKeyDeletedView(_JobView):
    def post(self, request, pk):
        library_requests.may_confirm(request.user, request=request._request)
        _, version = _valid(VersionSerializer, request)
        return Response(
            _job(library_requests.old_key_deleted(request.user, pk, version=version, request=request._request))
        )


class ClientPlanView(_View):
    def post(self, request, pk):
        services.may_set_plan(request.user, request=request._request)
        values, version = _valid(PlanSerializer, request)
        found = services.set_plan(request.user, pk, values=values, version=version, request=request._request)
        return Response(_detail(request, found), status=status.HTTP_201_CREATED)


class ClientExtraUsageView(_View):
    def post(self, request, pk, month):
        services.may_record_extra(request.user, request=request._request)
        first = _month(month)
        values, version = _valid(ExtraUsageSerializer, request)
        found = services.record_extra(request.user, pk, first, version=version, request=request._request, **values)
        return Response(_detail(request, found), status=status.HTTP_201_CREATED)


def _list_row(row: VideoRate | VideoPrice | None, fields: tuple[str, ...]) -> dict | None:
    if row is None:
        return None
    return {
        "id": str(row.pk),
        "version": row.version,
        **{name: getattr(row, name) for name in fields},
        "starts_on": row.starts_on,
        "created_at": row.created_at,
    }


def _rates(current, rows) -> dict:
    return {
        **MONEY,
        "version": rows[0].version if rows else 0,
        "current": _list_row(current, RATE_FIELDS),
        "history": [_list_row(row, RATE_FIELDS) for row in rows],
    }


class RatesView(_View):
    read_key = COSTS

    def get(self, request):
        return Response(_rates(*services.rates(request.user)))

    def post(self, request):
        services.may_change_rates(request.user, request=request._request)
        values, version = _valid(RateSerializer, request)
        found = services.set_rates(request.user, values=values, version=version, request=request._request)
        return Response(_rates(*found), status=status.HTTP_201_CREATED)


def _price(row: VideoPrice | None) -> dict | None:
    found = _list_row(row, PRICED_ITEMS)
    return found and {
        **found,
        "no_margin_items": row.no_margin_items,
        "reason": row.reason or None,
        "note": row.note or None,
    }


def _prices(current, rows, low) -> dict:
    return {
        **MONEY,
        "version": rows[0].version if rows else 0,
        "current": _price(current),
        "at_or_below_cost": low,
        "history": [_price(row) for row in rows],
    }


class PricesView(_View):
    read_key = COSTS

    def get(self, request):
        return Response(_prices(*services.prices(request.user)))

    def post(self, request):
        services.may_change_prices(request.user, request=request._request)
        values, version = _valid(PriceSerializer, request)
        found = services.set_prices(request.user, values=values, version=version, request=request._request)
        return Response(_prices(*found), status=status.HTTP_201_CREATED)
