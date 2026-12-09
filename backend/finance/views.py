"""finance API, PRs F1 and F2 (design/finance.md §1.1, §1.4, §2, §7). No screen uses it yet (F7).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/contracts/`` | contracts (``?client=<id>``) | a contract with its first version |
| ``/api/finance/contracts/<id>/`` | a contract, its versions and their commission terms | |
| ``/api/finance/contracts/<id>/versions/`` | | a new version (append-only) |
| ``/api/finance/contracts/<id>/end/`` | | the contract's end, once |
| ``/api/finance/monthly-reports/`` | the monthly reports (``?client=<id>``, ``?period=YYYY-MM``) | |
| ``/api/finance/report-keys/`` | the servers' report keys (``?server=<id>``) | |
| ``/api/finance/report-keys/<id>/trust/`` | | trust a pending key (its fingerprint, compared) |
| ``/api/finance/report-keys/<id>/retire/`` | | retire the trusted key |
| ``/api/finance/report-keys/<id>/revoke/`` | | revoke a key; its reports are marked |
| ``POST /hooks/monthly/`` | | the signed monthly report (the agent's report token, ``monthly``) |

Reading contracts and reports needs ``finance.view`` (or ``finance.manage``), through ``for_user``. A report's totals
and its mismatch days are the client's sales: shown only with ``clients.business_metrics`` as well (decision 33 (3)).
Report keys are read by finance readers and ``servers.secrets`` holders. Writing a contract needs ``finance.manage``
and a fresh step-up (``finance.contract``); a key change needs an Owner or ``servers.secrets`` and a fresh step-up
(``finance.report_key``). Each write view checks the permission first, before it reads the request or looks anything
up (a refused caller gets 403, audited, never a 400 or a 404); the service checks again under its locks.
"""

from __future__ import annotations

import uuid

from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import monthly, report_keys, services
from .exceptions import StaleVersion
from .models import (
    KEY_READERS,
    READERS,
    CommissionTerms,
    Contract,
    ContractVersion,
    MonthlyReport,
    ReportSigningKey,
    version_end,
)
from .serializers import (
    AddVersionSerializer,
    CreateContractSerializer,
    EndContractSerializer,
    KeyChangeSerializer,
    TrustKeySerializer,
)

BUSINESS = "clients.business_metrics"  # a client's sales figures (decision 33 (3))


class _HoldsReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the service decides, under its locks, and audits a refusal
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in READERS)


def _reader(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in READERS if key in held), READERS[0])


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _terms_data(terms: CommissionTerms | None) -> dict | None:
    if terms is None:
        return None
    return {
        "model": terms.model,
        "rate_bp": terms.rate_bp,
        "tiers": terms.tiers,
        "bands": terms.bands,
        "minimum_minor": terms.minimum_minor,
        "cap_minor": terms.cap_minor,
        "base": terms.base,
        "currency": terms.currency,
        "has_rate": terms.has_rate,
    }


def _contracts_data(user, contracts: list[Contract]) -> list[dict]:
    reader = _reader(user)
    ids = [contract.pk for contract in contracts]
    versions: dict = {}
    for row in ContractVersion.objects.for_user(user, reader).filter(contract_id__in=ids).order_by("version"):
        versions.setdefault(row.contract_id, []).append(row)
    terms = {
        row.contract_version_id: row
        for row in CommissionTerms.objects.for_user(user, reader).filter(contract_version__contract_id__in=ids)
    }
    data = []
    for contract in contracts:
        rows = versions.get(contract.pk, [])
        out = []
        for index, row in enumerate(rows):
            row.contract = contract
            successor = rows[index + 1] if index + 1 < len(rows) else None
            out.append(
                {
                    "id": str(row.pk),
                    "version": row.version,
                    "starts_on": row.starts_on,
                    "ends_on": version_end(row, successor),  # derived, never stored
                    "plan": row.plan,
                    "package": str(row.package_id) if row.package_id else None,
                    "base_fee_minor": row.base_fee_minor,
                    "currency": row.currency,
                    "billing_period": row.billing_period,
                    "payment_terms_days": row.payment_terms_days,
                    "signed_on": row.signed_on,
                    "created_at": row.created_at,
                    "commission_terms": _terms_data(terms.get(row.pk)),
                }
            )
        data.append(
            {
                "id": str(contract.pk),
                "client": {"id": str(contract.client_id), "name": contract.client.name, "slug": contract.client.slug},
                "number": contract.number,
                "ends_on": contract.ends_on,
                "end_reason": contract.end_reason,
                "ended_at": contract.ended_at,
                "version": contract.version,
                "created_at": contract.created_at,
                "versions": out,
            }
        )
    return data


def _readable(user):
    return Contract.objects.for_user(user, _reader(user)).select_related("client")


class _FinanceView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsReader()]


class ContractListView(_FinanceView):
    def get(self, request):
        rows = _readable(request.user)
        client = request.query_params.get("client")
        if client is not None:
            if not _is_uuid(client):
                raise ValidationError({"client": ["Give a client id."]})
            rows = rows.filter(client_id=client)
        return Response({"results": _contracts_data(request.user, list(rows.order_by("-created_at")[:200]))})

    def post(self, request):
        services.may_create_contract(request.user, request=request._request)
        data = _valid(CreateContractSerializer, request)
        contract = services.create_contract(
            request.user,
            client_id=data["client"],
            number=data["number"],
            first=dict(data["first_version"]),
            terms=_terms(data),
            from_settings=data.get("commission_from_settings", False),
            request=request._request,
        )
        return Response(_one(request, contract.pk), status=status.HTTP_201_CREATED)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _terms(data: dict) -> dict | None:
    terms = data.get("commission_terms")
    return dict(terms) if terms is not None else None


def _one(request, pk) -> dict:
    contract = _readable(request.user).filter(pk=pk).first()
    if contract is None:
        raise NotFound
    return _contracts_data(request.user, [contract])[0]


class _ContractWrite(_FinanceView):
    def _contract(self, pk) -> Contract:
        # guard: unscoped-ok: the contract named in the URL; the service refuses anyone without finance.manage (audited)
        contract = Contract.objects.filter(pk=pk).first()
        if contract is None:
            raise NotFound
        return contract

    def _write(self, request, pk, call):
        contract = self._contract(pk)
        try:
            call(contract)
        except StaleVersion as exc:
            current = _readable(request.user).filter(pk=pk).first()
            if current is not None:
                exc.extra = {"version": current.version}
            raise
        return Response(_one(request, pk))


class ContractDetailView(_FinanceView):
    def get(self, request, pk):
        return Response(_one(request, pk))


class ContractVersionsView(_ContractWrite):
    def post(self, request, pk):
        services.may_add_version(request.user, request=request._request)
        data = _valid(AddVersionSerializer, request)
        version = data.pop("version", None)
        terms = _terms(data)
        data.pop("commission_terms", None)
        from_settings = data.pop("commission_from_settings", False)
        return self._write(
            request,
            pk,
            lambda contract: services.add_version(
                request.user,
                contract,
                data=data,
                terms=terms,
                from_settings=from_settings,
                version=version,
                request=request._request,
            ),
        )


class ContractEndView(_ContractWrite):
    def post(self, request, pk):
        services.may_end_contract(request.user, request=request._request)
        data = _valid(EndContractSerializer, request)
        return self._write(
            request,
            pk,
            lambda contract: services.end_contract(
                request.user,
                contract,
                ends_on=data["ends_on"],
                reason=data["reason"],
                version=data.get("version"),
                request=request._request,
            ),
        )


# --- the monthly reports and their keys (F2) -------------------------------------------------------------------------


def _uuid_param(request, name: str) -> str | None:
    value = request.query_params.get(name)
    if value is not None and not _is_uuid(value):
        raise ValidationError({name: [f"Give a {name} id."]})
    return value


def _report_data(row: MonthlyReport, sales: bool) -> dict:
    data = {
        "id": str(row.pk),
        "client": {"id": str(row.client_id), "name": row.client.name, "slug": row.client.slug},
        "server": str(row.server_id),
        "period": f"{row.period:%Y-%m}",
        "version": row.version,
        "state": row.state,
        "received_at": row.received_at,
        "late": row.late,
        "payload_sha256": row.payload_sha256,
        "signed_by": row.signer.fingerprint,
        "signer_revoked": row.signer_revoked,
        "check": row.daily_check,
    }
    if sales:  # the client's sales and where they differ from the daily numbers: finance.view AND business_metrics
        data["totals"] = row.totals
        data["mismatch_days"] = row.mismatch_days
    return data


class MonthlyReportListView(_FinanceView):
    def get(self, request):
        rows = MonthlyReport.objects.for_user(request.user, _reader(request.user)).select_related("client", "signer")
        if (client := _uuid_param(request, "client")) is not None:
            rows = rows.filter(client_id=client)
        if (period := request.query_params.get("period")) is not None:
            try:
                rows = rows.filter(period=monthly.schema.period_start(period))
            except monthly.schema.Invalid:
                raise ValidationError({"period": ["Give a month as YYYY-MM."]}) from None
        sales = BUSINESS in rbac.effective_permissions(request.user)
        page = rows.order_by("-period", "-version")[:200]
        return Response({"results": [_report_data(row, sales) for row in page]})


class _HoldsKeyReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the view's first call decides, and audits a refusal
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in KEY_READERS)


def _key_reader(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in KEY_READERS if key in held), KEY_READERS[0])


def _key_data(row: ReportSigningKey) -> dict:
    return {
        "id": str(row.pk),
        "server": str(row.server_id),
        "fingerprint": row.fingerprint,
        "state": row.state,
        "first_seen_at": row.first_seen_at,
        "trusted_at": row.trusted_at,
        "retired_at": row.retired_at,
        "revoked_at": row.revoked_at,
        "version": row.version,
    }


class _KeyView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsKeyReader()]


class ReportKeyListView(_KeyView):
    def get(self, request):
        rows = ReportSigningKey.objects.for_user(request.user, _key_reader(request.user))
        if (server := _uuid_param(request, "server")) is not None:
            rows = rows.filter(server_id=server)
        return Response({"results": [_key_data(row) for row in rows.order_by("-first_seen_at")[:200]]})


class _KeyChange(_KeyView):
    gate = staticmethod(report_keys.may_trust)
    serializer = KeyChangeSerializer

    def change(self, request, pk, data: dict) -> ReportSigningKey:
        raise NotImplementedError

    def post(self, request, pk):
        type(self).gate(request.user, request=request._request)
        data = _valid(self.serializer, request)
        try:
            key = self.change(request, pk, data)
        except StaleVersion as exc:
            # guard: unscoped-ok: the key named in the URL; the caller passed the permission check above
            current = ReportSigningKey.objects.filter(pk=pk).first()
            if current is not None:
                exc.extra = {"version": current.version}
            raise
        return Response(_key_data(key))


class ReportKeyTrustView(_KeyChange):
    gate = staticmethod(report_keys.may_trust)
    serializer = TrustKeySerializer

    def change(self, request, pk, data):
        return report_keys.trust(
            request.user, pk, fingerprint=data["fingerprint"], version=data.get("version"), request=request._request
        )


class ReportKeyRetireView(_KeyChange):
    gate = staticmethod(report_keys.may_retire)

    def change(self, request, pk, data):
        return report_keys.retire(request.user, pk, version=data.get("version"), request=request._request)


class ReportKeyRevokeView(_KeyChange):
    gate = staticmethod(report_keys.may_revoke)

    def change(self, request, pk, data):
        return report_keys.revoke(request.user, pk, version=data.get("version"), request=request._request)


@csrf_exempt  # no session, no cookie: the agent's report token is the only credential (design/finance.md §2.1)
@require_POST
def monthly_report(request):
    answer = monthly.receive(request)
    if answer.status in (204, 401):
        return HttpResponse(status=answer.status)
    return JsonResponse({"code": answer.code}, status=answer.status)
