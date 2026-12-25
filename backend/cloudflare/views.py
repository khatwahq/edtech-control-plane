"""The API of a client's domain on Cloudflare (decision 50). The wizard's screens come later.

| route | method | what |
| ``/api/clients/<id>/cloudflare/`` | GET | state, nameserver instructions, the DNS plan, what blocks proxying |
| ``/api/clients/<id>/cloudflare/zone/`` | POST | add (or find) the zone |
| ``/api/clients/<id>/cloudflare/check/`` | POST | ask Cloudflare again whether the zone is active |
| ``/api/clients/<id>/cloudflare/records/`` | POST | DNS records (``{server, confirm}``) |
| ``/api/clients/<id>/cloudflare/proxy/`` | POST | SSL strict, cache rule, proxying (``{server, confirm, ...}``) |
| ``/api/clients/<id>/cloudflare/unproxy/`` | POST | DNS only again |
| ``/api/clients/<id>/cloudflare/real-ip/`` | POST | an Owner confirms the server's nginx (``{server, label}``) |
| ``/api/cloudflare/`` | GET | the last connection test and how many zones are set up |
| ``/api/cloudflare/test/`` | POST | test the connection (the worker does it; read the result with GET) |

``/api/cloudflare/`` and its test are for Owners only; the token itself is on the host and never in an answer.
Every write to a domain needs ``clients.domain.manage`` and a step-up (``clients.domain_manage``); ``real-ip`` needs an
Owner.
"""

from __future__ import annotations

import uuid

from rest_framework import status
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.querysets import ALL
from rbac import services as rbac

from . import connection, gate, services
from .exceptions import Invalid, NotFound
from .models import DomainRecord

KEY = services.KEY
ACTIONS = ("zone", "check", "records", "proxy", "unproxy")
MAX_CONFIRM = 8


def _holds(user, *keys) -> bool:
    permissions = rbac.effective_permissions(user)
    return any(permissions.get(key) == ALL for key in keys)


class CanRead(BasePermission):
    def has_permission(self, request, view):
        return _holds(request.user, "clients.view", "clients.domain.manage")


class CanManage(BasePermission):
    def has_permission(self, request, view):
        return _holds(request.user, "clients.domain.manage")


def instructions(row) -> list[str]:
    if not row or not row.name_servers or row.zone_status == services.ACTIVE:
        return []
    return [
        "First add the records, and copy every other record the domain already has (email above all) into "
        "Cloudflare: after the change only Cloudflare's records answer.",
        f"Sign in where {row.domain} was bought (the registrar). Turn DNSSEC off there if it is on.",
        "Replace the domain's nameservers with exactly these two: " + ", ".join(row.name_servers) + ".",
        "Save. It usually takes a few minutes, sometimes up to a day. The panel checks by itself.",
    ]


def _state(client) -> dict:
    row = services.setup_of(client)
    # guard: unscoped-ok: the view has checked the permission (scope all)
    records = DomainRecord.objects.filter(setup=row) if row else []
    return {
        "enabled": services.enabled(),
        "domain": client.domain,
        "zone": {
            "added": bool(row and row.zone_id),
            "status": row.zone_status if row else "",
            "name_servers": row.name_servers if row else [],
            "created_by_panel": bool(row and row.zone_created_by_panel),
            "checked_at": row.zone_checked_at if row else None,
            "next_check_at": services.next_check_at(row),
        },
        "instructions": instructions(row),
        "ssl_strict": bool(row and row.ssl_strict),
        "cache_rule": bool(row and row.has_cache_rule),
        "step": row.action if row else "",
        "step_state": row.action_state if row else "",
        "error": row.error if row else "",
        "error_numbers": row.error_numbers if row else [],
        "plan": row.plan if row else [],
        "records": [
            {
                "name": r.name,
                "type": r.type,
                "content": r.content,
                "proxied": r.proxied,
                "created_by_panel": r.created_by_panel,
            }
            for r in records
        ],
        "real_ip": {"server": str(row.real_ip_server_id), "at": row.real_ip_at}
        if row and row.real_ip_server_id
        else None,
        "warnings": {"api_upload_limit": services.UPLOAD_WARNING},
    }


class IsOwner(BasePermission):
    def has_permission(self, request, view):
        return rbac.is_owner(request.user)


def _no_store(response):
    response["Cache-Control"] = "no-store"
    return response


class DomainView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), CanRead()]

    def get(self, request, pk):
        client = services.client_of(pk)
        data = _state(client)
        server_id = request.query_params.get("server")
        if server_id:
            server = gate.server_of(client, _uuid(server_id))
            found = gate.blockers(services.setup_of(client), server)
            data["proxy_blockers"] = [{"code": code, "message": gate.MESSAGES[code]} for code in found]
        return _no_store(Response(data))


def _uuid(value) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise Invalid(gate.MESSAGES["server_unknown"], "server_unknown") from None


def _flag(data, name) -> bool:
    value = data.get(name, False)
    if not isinstance(value, bool):
        raise Invalid(f"{name} must be true or false.", "bad_request")
    return value


def _params(data: dict, action: str) -> dict:
    if action not in ("records", "proxy"):
        return {}
    confirm = data.get("confirm", [])
    if (
        not isinstance(confirm, list)
        or len(confirm) > MAX_CONFIRM
        or not all(isinstance(item, str) and len(item) == 24 for item in confirm)
    ):
        raise Invalid("Send the confirmations the plan listed.", "bad_request")
    params = {"server": str(_uuid(data.get("server"))), "confirm": confirm}
    if action == "proxy":
        params["proxy_api"] = _flag(data, "proxy_api")
        params["confirm_zone_settings"] = _flag(data, "confirm_zone_settings")
    return params


def _body(request) -> dict:
    if not isinstance(request.data, dict):
        raise Invalid("Send a JSON object.", "bad_request")
    return request.data


class DomainActionView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), CanManage()]

    def post(self, request, pk, action):
        if action not in ACTIONS:
            raise NotFound("There is no such step.", "not_found")
        client = services.client_of(pk)
        services.request_action(
            request.user, request.auth, client, action, _params(_body(request), action), request=request._request
        )
        return _no_store(Response(_state(client), status=status.HTTP_202_ACCEPTED))


class DomainRealIpView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), IsOwner()]

    def post(self, request, pk):
        client = services.client_of(pk)
        data = _body(request)
        services.confirm_real_ip(
            request.user, request.auth, client, _uuid(data.get("server")), str(data.get("label", "")),
            request=request._request,
        )  # fmt: skip
        return _no_store(Response(_state(client)))


class ConnectionView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), IsOwner()]

    def get(self, request):
        return _no_store(Response(connection.state()))


class ConnectionTestView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), IsOwner()]

    def post(self, request):
        connection.request_test(request.user, request=request._request)
        return _no_store(Response(connection.state(), status=status.HTTP_202_ACCEPTED))
