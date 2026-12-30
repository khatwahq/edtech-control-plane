"""finance API, PRs F1 and F2 (design/finance.md §1.1, §1.4, §2, §7). No screen uses it yet (F7).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/contracts/`` | contracts (``?client=<id>``; ``contract_list``) | a contract with its first version |
| ``/api/finance/contracts/<id>/`` | a contract, its versions and their commission terms | |
| ``/api/finance/contracts/<id>/versions/`` | | a new version (append-only) |
| ``/api/finance/contracts/<id>/end/`` | | the contract's end, once |
| ``/api/finance/clients/<id>/plan/`` | the client's contract versions, the one in force first (PR F7b) | |
| ``/api/finance/monthly-reports/`` | the monthly reports (``?client=<id>``, ``?period=YYYY-MM``) | |
| ``/api/finance/report-keys/`` | the servers' report keys (``?server=<id>``) | |
| ``/api/finance/report-keys/<id>/trust/`` | | trust a pending key (its fingerprint, compared) |
| ``/api/finance/report-keys/<id>/retire/`` | | retire the trusted key |
| ``/api/finance/report-keys/<id>/revoke/`` | | revoke a key; its reports are marked |
| ``/api/finance/conflicts/`` | the open conflicts: a version with other reports kept beside it (FQ12) | |
| ``/api/finance/conflicts/<report id>/`` | the kept report and its candidates, side by side | |
| ``/api/finance/conflicts/<report id>/resolve/`` | | keep the report, or use a candidate instead |
| ``POST /hooks/monthly/`` | | the signed monthly report (the agent's report token, ``monthly``) |

Reading contracts and reports needs ``finance.view`` (or ``finance.manage``), through ``for_user``. A report's totals
and its mismatch days are the client's sales: shown only with ``clients.business_metrics`` as well (decision 33 (3)).
So are a contract's commission numbers (rates, bands, tiers, minimum, cap and amount per order; Supervisor, 15 Dec
21:55): without that permission the contracts read and the plan leave them out and say ``"commission": "hidden"``; the
terms carry the model.
Report keys are read by finance readers and ``servers.secrets`` holders. Writing a contract needs ``finance.manage``
and a fresh step-up (``finance.contract``); a key change needs an Owner or ``servers.secrets`` and a fresh step-up
(``finance.report_key``). The conflicts need ``finance.view`` itself (403 without it, whatever else is held); resolving
one also needs ``finance.manage`` and a fresh step-up (``finance.report_resolve``). Each write view checks the
permission first, before it reads the request or looks anything up (a refused caller gets 403, audited, never a 400 or
a 404); the service checks again under its locks.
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

from core.periods import MAX_MONTHS, PERIODS, month_of, parse_period
from fleet.models import Client
from rbac import services as rbac

from . import conflicts, contract_list, monthly, report_keys, sales, sales_reconciliation, sales_totals, services
from .exceptions import StaleVersion
from .models import (
    KEY_READERS,
    PAYMENT_TERMS_DAYS,
    READERS,
    SALES_VIEW,
    VIEW,
    CommissionTerms,
    Contract,
    ContractVersion,
    FinanceSettings,
    MonthlyReport,
    MonthlyReportCandidate,
    ReportSigningKey,
    SalesEvent,
    SalesEventCandidate,
    SalesTotalsReport,
    version_end,
)
from .serializers import (
    AddVersionSerializer,
    CreateContractSerializer,
    EndContractSerializer,
    KeyChangeSerializer,
    ResolveConflictSerializer,
    TrustKeySerializer,
)
from .server_costs import cairo_today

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


# A commission term's numbers (rates, bands, tiers, minimum, cap, amount per order): with a payment's amount, which
# finance.view reads, and the base fee they let a reader work back to the client's sales, so they come only with
# clients.business_metrics too (Supervisor, 15 Dec 21:55). Without it they are left out of the answer (not nulled: null
# means "not set"), and the contract says ``"commission": "hidden"``. The model, base, currency and whether a rate is
# set stay.
COMMISSION_NUMBERS = ("rate_bp", "tiers", "bands", "minimum_minor", "cap_minor", "per_order_minor")


def _terms_data(terms: CommissionTerms | None, sales: bool) -> dict | None:
    if terms is None:
        return None
    data = {
        "model": terms.model,
        "rate_bp": terms.rate_bp,
        "tiers": terms.tiers,
        "bands": terms.bands,
        "minimum_minor": terms.minimum_minor,
        "cap_minor": terms.cap_minor,
        "per_order_minor": terms.per_order_minor,
        "base": terms.base,
        "currency": terms.currency,
        "has_rate": terms.has_rate,
    }
    return data if sales else {key: value for key, value in data.items() if key not in COMMISSION_NUMBERS}


def _contracts_data(user, contracts: list[Contract]) -> list[dict]:
    reader = _reader(user)
    sales = BUSINESS in rbac.effective_permissions(user)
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
                    "upfront_minor": row.upfront_minor,
                    "currency": row.currency,
                    "billing_period": row.billing_period,
                    "payment_terms_days": row.payment_terms_days,
                    "signed_on": row.signed_on,
                    "created_at": row.created_at,
                    "commission_terms": _terms_data(terms.get(row.pk), sales),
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
                "commission": "shown" if sales else "hidden",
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
        params = request.query_params
        rows = _readable(request.user)
        client = params.get("client")
        if client is not None:
            if not _is_uuid(client):
                raise ValidationError({"client": ["Give a client id."]})
            rows = rows.filter(client_id=client)
        page = contract_list.page(request.user, _reader(request.user), rows, params)
        data = _contracts_data(request.user, page.contracts)
        return Response({"results": [{**row, **page.extra[row["id"]]} for row in data], **page.summary})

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


# --- the client's plan (PR F7b): read only ------------------------------------------------------------------------


def _in_force(contract: dict, version: dict, today) -> bool:
    if contract["ends_on"] is not None and contract["ends_on"] < today:
        return False
    return version["starts_on"] <= today and (version["ends_on"] is None or version["ends_on"] >= today)


class ClientPlanView(_FinanceView):
    """A client's contract versions, newest first with the one in force at the top: each with its payment terms,
    currency, billing period and commission terms, whose numbers come only with ``clients.business_metrics`` too, as on
    the contracts read (``COMMISSION_NUMBERS``; ``commission`` says ``"hidden"`` without it).
    ``default_payment_terms_days``: the Settings' days, which an invoice of a version without its own takes (read,
    never made here: an absent Settings row is the default). Nothing is written."""

    http_method_names = ["get", "head", "options"]

    def get(self, request, pk):
        # guard: unscoped-ok: whether the client named exists; the caller reads every client's contracts (scope all)
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        user = request.user
        sales = BUSINESS in rbac.effective_permissions(user)
        contracts = _contracts_data(user, list(_readable(user).filter(client_id=pk)))
        today = cairo_today()
        rows = []
        for contract in contracts:
            head = {"id": contract["id"], "number": contract["number"], "ends_on": contract["ends_on"]}
            for version in contract["versions"]:
                rows.append({**version, "contract": head, "in_force": _in_force(contract, version, today)})
        rows.sort(key=lambda row: (not row["in_force"], -row["starts_on"].toordinal()))
        settings_row = FinanceSettings.objects.for_user(user, _reader(user)).filter(singleton=True).first()
        return Response(
            {
                "commission": "shown" if sales else "hidden",
                "default_payment_terms_days": settings_row.payment_terms_days if settings_row else PAYMENT_TERMS_DAYS,
                "results": rows,
            }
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
        # who trusted it: "person" (an Owner or servers.secrets, comparing the fingerprint), "prepare" (the system,
        # from the server's own "Prepare server", GAP 4c), or null while it never was
        "trusted_via": "prepare" if row.trusted_from_prepare else ("person" if row.trusted_by_id else None),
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


# --- conflicting monthly reports (FQ12, decision 44) ------------------------------------------------------------------


class _HoldsView(BasePermission):
    """``finance.view`` itself, for every method: a conflict shows business numbers, and only its holders are alerted.
    A write then also needs ``finance.manage`` (the service, audited)."""

    def has_permission(self, request, view):
        return VIEW in rbac.effective_permissions(request.user)


class _ConflictView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsView()]


def _side(row, sales: bool) -> dict:
    data = {
        "id": str(row.pk),
        "state": row.state,
        "server": str(row.server_id),
        "received_at": row.received_at,
        "signed_by": row.signer.fingerprint,
        "payload_sha256": row.payload_sha256,
    }
    if sales:  # a client's sales: finance.view AND business_metrics, as for every report (decision 33 (3))
        data["totals"] = row.totals
    return data


def _conflict_data(user, kept: MonthlyReport) -> dict:
    candidates = list(
        MonthlyReportCandidate.objects.for_user(user, VIEW)
        .filter(client_id=kept.client_id, period=kept.period, version=kept.version)
        .select_related("signer")
        .order_by("received_at", "created_at", "id")
    )
    if not candidates:
        raise NotFound
    newer = (
        MonthlyReport.objects.for_user(user, VIEW)
        .filter(client_id=kept.client_id, period=kept.period, version__gt=kept.version)
        .exclude(state=MonthlyReport.State.REJECTED)
        .order_by("-version")
        .values_list("version", flat=True)
        .first()
    )
    replaced_by = (
        MonthlyReport.objects.for_user(user, VIEW).filter(supersedes=kept).values_list("pk", flat=True).first()
    )
    sales = BUSINESS in rbac.effective_permissions(user)
    is_open = kept.state != MonthlyReport.State.REJECTED and (
        any(row.state == MonthlyReportCandidate.State.OPEN for row in candidates)
        or bool(conflicts.open_alerts(kept.client_id, kept))
    )
    return {
        "id": str(kept.pk),
        "client": {"id": str(kept.client_id), "name": kept.client.name, "slug": kept.client.slug},
        "period": f"{kept.period:%Y-%m}",
        "report_version": kept.version,
        "state": "open" if is_open else "resolved",
        "version": conflicts.conflict_version(candidates),
        "newer_version": newer,  # set: a higher version settled the numbers; only "keep" is left
        "replaced_by": str(replaced_by) if replaced_by and kept.state == MonthlyReport.State.REJECTED else None,
        "invoiced": conflicts.invoiced(kept.client_id, kept.period),  # an issued invoice is never changed (§2.4)
        "totals_visible": sales,
        "kept": _side(kept, sales),
        "candidates": [_side(row, sales) for row in candidates],
    }


def _kept(user, pk) -> MonthlyReport:
    row = MonthlyReport.objects.for_user(user, VIEW).select_related("client", "signer").filter(pk=pk).first()
    if row is None:
        raise NotFound
    return row


class ConflictListView(_ConflictView):
    def get(self, request):
        rows = (
            MonthlyReportCandidate.objects.for_user(request.user, VIEW)
            .filter(state=MonthlyReportCandidate.State.OPEN)
            .order_by("received_at", "id")
        )
        groups: dict = {}
        for row in rows[:1000]:
            entry = groups.setdefault((row.client_id, row.period, row.version), [0, row.received_at])
            entry[0] += 1
        reports = MonthlyReport.objects.for_user(request.user, VIEW).select_related("client")
        results = []
        for (client_id, period, version), (count, first) in list(groups.items())[:200]:
            kept = (
                reports.filter(client_id=client_id, period=period, version=version)
                .exclude(state=MonthlyReport.State.REJECTED)
                .first()
            )
            if kept is None:
                continue
            results.append(
                {
                    "id": str(kept.pk),
                    "client": {"id": str(kept.client_id), "name": kept.client.name, "slug": kept.client.slug},
                    "period": f"{period:%Y-%m}",
                    "report_version": version,
                    "open_candidates": count,
                    "first_received_at": first,
                }
            )
        return Response({"results": results})


class ConflictDetailView(_ConflictView):
    def get(self, request, pk):
        return Response(_conflict_data(request.user, _kept(request.user, pk)))


class ConflictResolveView(_ConflictView):
    def post(self, request, pk):
        conflicts.may_resolve(request.user, request=request._request)
        data = _valid(ResolveConflictSerializer, request)
        try:
            conflicts.resolve(
                request.user, pk, choice=data["choice"], version=data.get("version"), request=request._request
            )
        except StaleVersion as exc:
            kept = MonthlyReport.objects.for_user(request.user, VIEW).filter(pk=pk).first()
            if kept is not None:
                exc.extra = {"version": _conflict_data(request.user, kept)["version"]}
            raise
        return Response(_conflict_data(request.user, _kept(request.user, pk)))


@csrf_exempt  # no session, no cookie: the agent's report token is the only credential (design/finance.md §2.1)
@require_POST
def monthly_report(request):
    answer = monthly.receive(request)
    if answer.status in (204, 401):
        return HttpResponse(status=answer.status)
    return JsonResponse({"code": answer.code}, status=answer.status)


@csrf_exempt  # no session, no cookie: the agent's report token is the only credential (edtech-sales/1)
@require_POST
def sales_events(request):
    answer = sales.receive(request)
    if answer.status == 200:
        return JsonResponse({"accepted_through": answer.accepted_through})
    if answer.status == 401:
        return HttpResponse(status=401)
    return JsonResponse({"code": answer.code}, status=answer.status)


@csrf_exempt  # no session, no cookie: the agent's report token is the only credential (edtech-sales-totals/1)
@require_POST
def sales_totals_report(request):
    answer = sales_totals.receive(request)
    if answer.status in (204, 401):
        return HttpResponse(status=answer.status)
    return JsonResponse({"code": answer.code}, status=answer.status)


# --- the platform's signed sales events: read only (the receiver is finance.sales) ----------------------------------


class _HoldsSalesView(BasePermission):
    def has_permission(self, request, view):
        return SALES_VIEW in rbac.effective_permissions(request.user)


def _sales_data(row, amounts: bool) -> dict:
    data = {
        "id": str(row.pk),
        "server": str(row.server_id),
        "stream": row.stream,
        "seq": row.seq,
        "event_id": str(row.event_id),
        "order_ref": row.order_ref,
        "kind": row.kind,
        "currency": row.currency,
        "exponent": row.exponent,
        "occurred_at": row.occurred_at,
        "order_status": row.order_status,
        "received_at": row.received_at,
    }
    if amounts:  # a client's sales: sales.view AND clients.business_metrics (decision 33)
        data["amount_minor"] = row.amount_minor
    return data


class SalesEventListView(APIView):
    """``GET /api/finance/sales-events/?client=<id>&before=<seq>``: the client's events, newest first (at most 100 a
    page), and the conflicting ones kept for a person. Read only: no other method exists."""

    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), _HoldsSalesView()]

    def get(self, request):
        client = _uuid_param(request, "client")
        if client is None:
            raise ValidationError({"client": ["Give a client id."]})
        amounts = BUSINESS in rbac.effective_permissions(request.user)
        rows = SalesEvent.objects.for_user(request.user, SALES_VIEW).filter(client_id=client)
        before = request.query_params.get("before")
        if before is not None:
            if not before.isdigit() or int(before) > 2**62:
                raise ValidationError({"before": ["Give a sequence number."]})
            rows = rows.filter(seq__lt=int(before))
        page = list(rows.order_by("-seq")[:100])
        conflicts_ = SalesEventCandidate.objects.for_user(request.user, SALES_VIEW).filter(client_id=client)
        return Response(
            {
                "amounts": "shown" if amounts else "hidden",
                "results": [_sales_data(row, amounts) for row in page],
                "next_before": page[-1].seq if len(page) == 100 else None,
                "conflicts": [
                    {**_sales_data(row, amounts), "clash": row.clash, "kept_seq": row.kept.seq if row.kept else None}
                    for row in conflicts_.select_related("kept").order_by("-seq", "-received_at")[:50]
                ],
            }
        )


class SalesReconciliationView(APIView):
    """``GET /api/finance/sales-reconciliation/?client=<id>[&period=YYYY-MM]``: per Cairo month and currency, the stored
    events against the platform's signed totals and approved orders (``finance.sales_reconciliation``), newest month
    first. Counts with ``sales.view``; amounts also need ``clients.business_metrics``. Read only.

    ``period`` is one month (``YYYY-MM``) or a reporting period (``core.periods``): then every month the period touches,
    each month whole (totals are signed per month), at most ``MAX_MONTHS``. Without it: the newest 14 months."""

    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), _HoldsSalesView()]

    def get(self, request):
        client = _uuid_param(request, "client")
        if client is None:
            raise ValidationError({"client": ["Give a client id."]})
        rows = SalesTotalsReport.objects.for_user(request.user, SALES_VIEW).filter(client_id=client)
        period = request.query_params.get("period")
        window, limit = None, 14
        if period in PERIODS:
            window, limit = parse_period(request.query_params), MAX_MONTHS
            if window.first is not None:
                rows = rows.filter(period__gte=month_of(window.first))
            rows = rows.filter(period__lte=month_of(window.last))
        elif period is not None:
            start = sales_totals.period_start(period)
            if start is None:
                raise ValidationError({"period": ["Give a month as YYYY-MM, or a period."]})
            rows = rows.filter(period=start)
        amounts = BUSINESS in rbac.effective_permissions(request.user)
        current = list(rows.order_by("-period", "-received_at", "-generated_at").distinct("period")[: limit + 1])
        answer = {
            "amounts": "shown" if amounts else "hidden",
            "results": [sales_reconciliation.data(report, amounts) for report in current[:limit]],
        }
        if window is not None:
            earliest = current[limit - 1].period if len(current) > limit else (current[-1].period if current else None)
            answer["period"] = window.data(window.since(earliest))
            answer["series_truncated"] = len(current) > limit
        return Response(answer)
