"""The Clients tab of the Khatwa AI screen (decision 57).

| Route (under ``/api/ai-reviewer/``) | Method | Needs |
| --- | --- | --- |
| ``overview/`` | GET | ``aireviewer.view`` |
| ``clients/<id>/plan/`` | GET | ``aireviewer.view`` and ``aireviewer.costs`` or ``aireviewer.manage`` |
| ``clients/<id>/plan/`` | POST | ``aireviewer.manage``, step-up ``aireviewer.tenant`` |
| ``clients/<id>/packs/`` | GET | ``aireviewer.view`` |
| ``clients/<id>/packs/`` | PUT (the whole list) | ``aireviewer.manage``, step-up ``aireviewer.tenant`` |
| ``extra-requests/`` | GET (``?status=``) | ``aireviewer.view`` |
| ``extra-requests/<id>/approve/``, ``…/reject/`` | POST | ``aireviewer.manage``, step-up ``aireviewer.extra`` |

A price is null for a reader with neither ``aireviewer.costs`` nor ``aireviewer.manage`` (``clients_tab``).
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response

from . import clients_tab, services
from .serializers import EmptySerializer, PacksSerializer, PlanSerializer
from .services import MS_PER_MINUTE
from .views import COST_CURRENCY, COST_EXPONENT, _client, _valid, _View


def _money(amount_micro: int | None, shown: bool) -> dict | None:
    if amount_micro is None or not shown:
        return None
    return {"amount_micro": amount_micro, "currency": COST_CURRENCY, "exponent": COST_EXPONENT}


class OverviewView(_View):
    def get(self, request):
        costs = clients_tab.may_see_costs(request.user)
        if not services.enabled():
            totals = {"active_clients": 0, "used_ms": None, "pool_ms": None, "pending_requests": 0}
            empty = {"enabled": False, "may_see_costs": costs, "clients": [], "totals": totals, "unlinked_tenants": 0}
            return Response(empty)
        prices = clients_tab.may_see_prices(request.user)
        found = clients_tab.overview(request.user)
        offer = clients_tab.offer(request.user)
        return Response(
            {
                "enabled": True,
                "may_see_costs": costs,
                "clients": [_line(line, prices, offer) for line in found.lines],
                "totals": {
                    "active_clients": found.active,
                    "used_ms": found.used_ms,
                    "pool_ms": found.pool_ms,
                    "pending_requests": found.pending,
                },
                "unlinked_tenants": found.unlinked,
            }
        )


def _line(line, prices: bool, offer) -> dict:
    return {
        "client": _client(line.link),
        "plan": {
            "kind": line.plan.kind if line.plan else None,
            "price": _money(line.plan.price_micro if line.plan else None, prices),
            "pool_ms": line.tenant.pool_ms if line.tenant else None,  # the minutes in force, as the service has them
            "is_current_standard": offer.is_standard(line.plan) if line.plan else None,
        },
        "status": line.tenant.status if line.tenant else None,
        "prosody_enabled": line.tenant.prosody_enabled if line.tenant else None,  # null: the service has no such option
        "used_ms": line.use.used_ms if line.use else None,
        "limit_ms": line.use.limit_ms if line.use else None,
        "used_bp": line.use.used_bp if line.use else None,
        "cycle_start": line.cycle_start,
        "renews_on": line.renews_on,
        "cycle_day": line.tenant.cycle_day if line.tenant else None,  # the day set: ``renews_on`` clamps it to a month
        "pending_requests": line.pending,
    }


def _plan(plan, offer) -> dict | None:
    if plan is None:
        return None
    return {
        "id": str(plan.pk),
        "kind": plan.kind,
        "price": _money(plan.price_micro, True),  # this answer is given only to someone who may see prices
        "pool_ms": plan.pool_ms,
        "is_current_standard": offer.is_standard(plan),  # false: an older standard; null: a custom plan
        "starts_on": plan.starts_on,
        "created_at": plan.created_at,
    }


def _plans(actor, current, history) -> dict:
    offer = clients_tab.offer(actor)
    return {
        "enabled": True,
        "current": _plan(current, offer),
        "history": [_plan(plan, offer) for plan in history],
    }


class ClientPlanView(_View):
    def get(self, request, pk):
        clients_tab.may_read_plan(request.user)
        if not services.enabled():
            return Response({"enabled": False, "current": None, "history": []})
        return Response(_plans(request.user, *clients_tab.plan(request.user, pk)))

    def post(self, request, pk):
        self.may_write(request)
        values = _valid(PlanSerializer, request)
        found = clients_tab.set_plan(request.user, pk, values=values, request=request._request)
        return Response(_plans(request.user, *found), status=status.HTTP_201_CREATED)


def _packs(actor, packs) -> dict:
    prices, offer = clients_tab.may_see_prices(actor), clients_tab.offer(actor)
    return {
        "enabled": packs is not None,
        "version": packs.version if packs else None,
        "results": [
            {
                "id": pack.id,
                "duration_ms": pack.minutes * MS_PER_MINUTE,
                "price": _money(pack.price_minor * clients_tab.MICRO_PER_CENT, prices),
            }
            for pack in (packs.packs if packs else ())
        ],
        "default": {
            "duration_ms": offer.default_pack_ms,
            "price": _money(offer.default_pack_price_micro, prices),
        },
    }


class ClientPacksView(_View):
    def get(self, request, pk):
        found = clients_tab.packs(request.user, pk) if services.enabled() else None
        return Response(_packs(request.user, found))

    def put(self, request, pk):
        self.may_write(request)
        values = _valid(PacksSerializer, request)
        stored = clients_tab.replace_packs(
            request.user, pk, version=values["version"], wanted=values["packs"], request=request._request
        )
        return Response(_packs(request.user, stored))


def _extra(row, link, use, prices: bool) -> dict:
    price = None if row.price_minor is None else row.price_minor * clients_tab.MICRO_PER_CENT
    return {
        "id": str(row.id),
        "client": _client(link),
        "duration_ms": row.ms,
        "status": row.status,
        "note": row.note,
        "cycle_start": row.cycle_start,
        "created_at": row.created_at,
        "decided_at": row.decided_at,
        "pack_id": row.pack_id,
        "price": _money(price, prices),
        "used_ms": use.used_ms if use else None,
        "limit_ms": use.limit_ms if use else None,
    }


class ExtraRequestListView(_View):
    def get(self, request):
        if not services.enabled():
            return Response({"enabled": False, "results": []})
        prices = clients_tab.may_see_prices(request.user)
        rows = clients_tab.extra_requests(request.user, request.query_params.get("status"))
        items = clients_tab.on_invoice([row for row, _, _ in rows])
        results = [{**_extra(*row, prices), "invoice_item": items[row[0].id]} for row in rows]
        return Response({"enabled": True, "results": results})


class ExtraRequestDecisionView(_View):
    decision = ""

    def post(self, request, pk):
        self.may_write(request)
        _valid(EmptySerializer, request)
        row, link, already, invoice_item = clients_tab.decide_extra(
            request.user, pk, self.decision, request=request._request
        )
        # used_ms and limit_ms are null here: the decision is answered without asking the service again
        body = _extra(row, link, None, clients_tab.may_see_prices(request.user))
        return Response({**body, "already_decided": already, "invoice_item": invoice_item})
