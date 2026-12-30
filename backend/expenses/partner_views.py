"""The partners (``/api/finance/``; docs/design/partners.md): never revenue, an expense or a payment.

| Route | GET | POST / PATCH |
| --- | --- | --- |
| ``partners/``, ``partners/<id>/`` | the register | add one; change one (``version``) |
| ``partner-shares/`` | the default shares in force ``on=`` a day (today), and the history | new rows (``version``) |
| ``partner-entries/``, ``.../<id>/`` | contributions, loans and repayments, newest day first | one entry |
| ``partner-entries/<id>/reverse/`` | | its reversal, once |
| ``partner-balances/`` | per partner and currency, over everything recorded | |

The list of entries takes ``period=`` (``core.periods``; default everything), ``partner``, ``kind`` and ``offset``.
Reading needs ``finance.partners.view`` or ``manage``; writing ``manage`` and a fresh step-up, checked first."""

from __future__ import annotations

from django.contrib.postgres.aggregates import ArrayAgg
from django.db.models import Q
from django.utils.dateparse import parse_date
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core.periods import parse_period
from finance.services import cairo_today, exponent

from . import partners
from .ledger_views import PAGE, query_id, query_offset, within
from .models import FULL_SHARE, PARTNERS_READERS, Partner, PartnerEntry, PartnerShare
from .serializers import PartnerEntryInput, PartnerInput, ReverseInput, SharesInput
from .views import LIMIT, ExpensesView, _input, _list, _one, reader


class PartnersBase(ExpensesView):
    readers = PARTNERS_READERS


def _scoped(model, user):
    return model.objects.for_user(user, reader(user, PARTNERS_READERS))


def partner_data(row: Partner) -> dict:
    return {
        "id": str(row.pk),
        "name": row.name,
        "active": row.active,
        "version": row.version,
        "currencies": sorted(row.currencies),  # also those hidden in Settings now
    }


def _partners(user):
    held = ArrayAgg("entries__currency", distinct=True, filter=Q(entries__isnull=False), default=[])
    return _scoped(Partner, user).annotate(currencies=held)


def _share_data(row: PartnerShare) -> dict:
    return {
        "partner": {"id": str(row.partner_id), "name": row.partner.name},
        "share_bps": row.share_bps,
        "starts_on": row.starts_on,
    }


def _entries(user):
    return _scoped(PartnerEntry, user).select_related("partner", "reversed_by")


def entry_data(row: PartnerEntry) -> dict:
    try:
        reversed_by = str(row.reversed_by.pk)
    except PartnerEntry.DoesNotExist:
        reversed_by = None
    return {
        "id": str(row.pk),
        "partner": {"id": str(row.partner_id), "name": row.partner.name},
        "kind": row.kind,
        "happened_on": row.happened_on,
        "amount_minor": row.amount_minor,
        "currency": row.currency,
        "exponent": exponent(row.currency),
        "note": row.note,
        "reverses": str(row.reverses_id) if row.reverses_id else None,
        "reversed_by": reversed_by,
        "reason": row.reason,
        "recorded_by": str(row.recorded_by_id),
        "recorded_at": row.recorded_at,
    }


class PartnersView(PartnersBase):
    def get(self, request):
        return _list(request, _partners(request.user), partner_data)

    def post(self, request):
        partners.may_save(request.user, request=request._request)
        values, _ = _input(PartnerInput, request)
        row = partners.create(request.user, values, request=request._request)
        return _one(_partners(request.user), row.pk, partner_data, status.HTTP_201_CREATED)


class PartnerView(PartnersBase):
    def get(self, request, pk):
        return _one(_partners(request.user), pk, partner_data)

    def patch(self, request, pk):
        partners.may_save(request.user, request=request._request)
        values, version = _input(PartnerInput, request)
        partners.update(request.user, pk, values, version=version, request=request._request)
        return _one(_partners(request.user), pk, partner_data)


def _on(params):
    if "on" not in params:
        return cairo_today()
    try:
        day = parse_date(params["on"])
    except ValueError:  # well formed, no such day
        day = None
    if day is None:
        raise ValidationError({"on": ["Give a day, YYYY-MM-DD."]})
    return day


def _shares(user, day, code=status.HTTP_200_OK) -> Response:
    rows = _scoped(PartnerShare, user)
    state = partners.shares_on(rows, day)
    history = list(rows.select_related("partner").order_by("-starts_on", "-recorded_at", "id")[: LIMIT + 1])
    return Response(
        {
            **state,
            "on": day,
            "required_bps": FULL_SHARE,
            "shares": [_share_data(row) for row in state["shares"]],
            "version": rows.count(),
            "history": [
                {**_share_data(row), "recorded_by": str(row.recorded_by_id), "recorded_at": row.recorded_at}
                for row in history[:LIMIT]
            ],
            "more": len(history) > LIMIT,
        },
        status=code,
    )


class SharesView(PartnersBase):
    def get(self, request):
        return _shares(request.user, _on(request.query_params))

    def post(self, request):
        partners.may_record_shares(request.user, request=request._request)
        values, version = _input(SharesInput, request)
        partners.record_shares(request.user, version=version, request=request._request, **values)
        return _shares(request.user, values["starts_on"], status.HTTP_201_CREATED)


class EntriesView(PartnersBase):
    def get(self, request):
        params = request.query_params
        rows = within(_entries(request.user), "happened_on", parse_period(params))
        if (partner := query_id(params, "partner")) is not None:
            rows = rows.filter(partner_id=partner)
        if (kind := params.get("kind")) is not None:
            if kind not in PartnerEntry.Kind.values:
                raise ValidationError({"kind": [f"One of {', '.join(PartnerEntry.Kind.values)}."]})
            rows = rows.filter(kind=kind)
        offset = query_offset(params)
        found = list(rows.order_by("-happened_on", "-recorded_at", "id")[offset : offset + PAGE + 1])
        return Response({"results": [entry_data(row) for row in found[:PAGE]], "more": len(found) > PAGE})

    def post(self, request):
        partners.may_record(request.user, request=request._request)
        values, _ = _input(PartnerEntryInput, request)
        values["currency_code"] = values.pop("currency")
        row = partners.record(request.user, request=request._request, **values)
        return _one(_entries(request.user), row.pk, entry_data, status.HTTP_201_CREATED)


class EntryView(PartnersBase):
    def get(self, request, pk):
        return _one(_entries(request.user), pk, entry_data)


class EntryReverseView(PartnersBase):
    def post(self, request, pk):
        partners.may_reverse(request.user, request=request._request)
        values, _ = _input(ReverseInput, request)
        row = partners.reverse(request.user, pk, reason=values["reason"], request=request._request)
        return _one(_entries(request.user), row.pk, entry_data, status.HTTP_201_CREATED)


class BalancesView(PartnersBase):
    def get(self, request):
        found = partners.balances(_scoped(PartnerEntry, request.user))
        return Response({"results": [{**row, "exponent": exponent(row["currency"])} for row in found]})
