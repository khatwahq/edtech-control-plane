"""Alerts API (design/phase-3.md §6.1; SECURITY_AND_PERMISSIONS.md §6.2c). Default authentication and
``IsAuthenticated``, narrowed by catalog permissions; every queryset comes from ``for_user(user, permission)``.
Alerts are opened and resolved by the code that watches each condition, never through the API, and never deleted.

| Route | GET | POST |
| --- | --- | --- |
| ``/api/alerts/`` | alerts.view or alerts.ack | |
| ``/api/alerts/<id>/`` | alerts.view or alerts.ack (with the delivery state of its messages) | |
| ``/api/alerts/<id>/acknowledge/`` | | alerts.ack (with ``version``) |

An alert with an audience (``models.AUDIENCES``, e.g. the finance alerts) is listed only to the holders of that
permission and to Owners; a holder of such a permission without an alert permission reaches these routes and sees only
those alerts (design/finance.md §7.4). An Owners' alert (``models.OWNERS``, the suspension proposal) is listed to
Owners only, whatever permissions anyone else holds.

A message that work finished well (``services.tell``) is no alert: these routes never list it, the inbox does.

List filters: ``state`` (``active``: open or acknowledged; ``open``; ``acknowledged``; ``resolved``), ``severity``,
``subject_type``, ``search`` (in the text). Each alert also says whether any of its messages failed for good, and the
name of its server or client (``subject_name``), null for the panel and for a reader who may not see that server or
client (``notifications.details``).
"""

from __future__ import annotations

from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import details, services
from . import serializers as s
from .exceptions import StaleVersion
from .models import ALERT_READERS, AUDIENCE_READERS, Alert, Notification, Severity, Subject
from .services import reader_key as _reader_key

STATES = {
    "active": {"resolved_at__isnull": True},
    "open": {"resolved_at__isnull": True, "acknowledged_at__isnull": True},
    "acknowledged": {"resolved_at__isnull": True, "acknowledged_at__isnull": False},
    "resolved": {"resolved_at__isnull": False},
}


def _visible(user, key: str):
    """The alerts of these routes: conditions only. News (``services.tell``) is the inbox's."""
    return services.visible_alerts(user, key).filter(message=False)


class Pages(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


class HoldsAny(BasePermission):
    def __init__(self, *keys: str):
        self.keys = keys

    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in self.keys)


def _choice(params, name: str, allowed) -> str | None:
    value = params.get(name)
    if value in (None, ""):
        return None
    if value not in allowed:
        raise ValidationError({name: [f"One of {', '.join(sorted(allowed))}."]})
    return value


def _failed_ids(user, key: str, ids) -> set:
    rows = Notification.objects.for_user(user, key).filter(alert_id__in=ids, state=Notification.State.FAILED)
    return set(rows.values_list("alert_id", flat=True))


def _with_delivery(user, key: str, alerts: list[Alert]) -> list[dict]:
    failed = _failed_ids(user, key, [alert.pk for alert in alerts])
    typed = details.of(user, rbac.effective_permissions(user), alerts)
    return [
        {
            **s.AlertSerializer(alert).data,
            "subject_name": details.subject_name(alert, typed[alert.pk]),
            "delivery_failed": alert.pk in failed,
        }
        for alert in alerts
    ]


class _AlertsView(APIView):
    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), HoldsAny(*ALERT_READERS, *AUDIENCE_READERS)]
        return [IsAuthenticated(), HoldsAny("alerts.ack")]

    def _alert(self, request, pk, key: str | None = None) -> Alert:
        key = key or _reader_key(request.user)
        alert = _visible(request.user, key).select_related("acknowledged_by").filter(pk=pk).first()
        if alert is None:
            raise NotFound
        return alert


class AlertListView(_AlertsView):
    def get(self, request):
        params = request.query_params
        key = _reader_key(request.user)
        alerts = _visible(request.user, key).select_related("acknowledged_by")
        if state := _choice(params, "state", STATES):
            alerts = alerts.filter(**STATES[state])
        if severity := _choice(params, "severity", Severity.values):
            alerts = alerts.filter(severity=severity)
        if subject_type := _choice(params, "subject_type", Subject.values):
            alerts = alerts.filter(subject_type=subject_type)
        if search := params.get("search", "").strip()[:64]:
            alerts = alerts.filter(text__icontains=search)
        paginator = Pages()
        page = paginator.paginate_queryset(alerts, request, view=self)
        return paginator.get_paginated_response(_with_delivery(request.user, key, list(page)))


class AlertDetailView(_AlertsView):
    def get(self, request, pk):
        key = _reader_key(request.user)
        alert = self._alert(request, pk, key)
        rows = Notification.objects.for_user(request.user, key).filter(alert_id=alert.pk)
        delivery: dict[str, dict[str, int]] = {}
        for channel, state in rows.values_list("channel", "state"):
            counts = delivery.setdefault(channel, dict.fromkeys(Notification.State.values, 0))
            counts[state] += 1
        data = _with_delivery(request.user, key, [alert])[0]
        return Response({**data, "delivery": delivery})


class AcknowledgeView(_AlertsView):
    def post(self, request, pk):
        serializer = s.VersionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        alert = self._alert(request, pk, "alerts.ack")
        try:
            alert = services.acknowledge(
                request.user, alert, version=serializer.validated_data.get("version"), request=request._request
            )
        except StaleVersion as exc:  # the actor passed every check: show them the alert as it is now
            current = _with_delivery(request.user, "alerts.ack", [self._alert(request, pk, "alerts.ack")])[0]
            exc.extra = {"version": current["version"], "current": current}
            raise
        return Response(_with_delivery(request.user, "alerts.ack", [self._alert(request, alert.pk, "alerts.ack")])[0])
