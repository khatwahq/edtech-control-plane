"""The AI service's own runtime settings (the rules are in ``aireviewer.service_settings``). ``settings/`` is another
thing: the panel's numbers for the Money tab.

| Route (under ``/api/ai-reviewer/``) | Method | Needs |
| --- | --- | --- |
| ``service-settings/`` | GET (prices: also ``aireviewer.costs`` or ``.manage``, else null) | ``aireviewer.view`` |
| ``service-settings/`` | PATCH ``{version, changes: {name: value or null}}`` | ``aireviewer.manage``, step-up |
| ``service-settings/history/`` | GET (``?before=&limit=``; prices as above) | ``aireviewer.view`` |

A setting marked ``owner_only`` is changed by an Owner alone (403 ``owner_only``). Prices are whole micro US dollars.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from . import client as service
from . import service_settings, services
from .serializers import Closed, WholeNumber
from .views import _valid, _View

MAX_VERSION = 2**31 - 2


class ChangesField(serializers.Field):
    """``{name: value or null}``: names the panel knows; a value is a whole number, a text or a list of texts. The
    service checks the rest, with its own limits."""

    default_error_messages = {
        "not_an_object": "An object of settings is needed.",
        "empty": "Nothing to change.",
        "unknown": "Unknown setting.",
        "value": "A whole number, a text, a list of texts or null is needed.",
    }

    @staticmethod
    def _readable(value) -> bool:
        if isinstance(value, str):
            return len(value) <= service.MAX_SETTING_TEXT
        if isinstance(value, list):
            return len(value) <= service.MAX_SETTING_ITEMS and all(isinstance(v, str) and len(v) <= 64 for v in value)
        return value is None or (type(value) is int and 0 <= value <= service.MAX_WHOLE)

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            self.fail("not_an_object")
        if not data:
            self.fail("empty")
        if any(name not in service.SETTING_NAMES for name in data):
            self.fail("unknown")
        if not all(self._readable(value) for value in data.values()):
            self.fail("value")
        return data


class ChangeSerializer(Closed):
    version = WholeNumber(min_value=0, max_value=MAX_VERSION, required=False)
    changes = ChangesField()


class HistoryQuery(Closed):
    before = serializers.IntegerField(min_value=1, max_value=MAX_VERSION, required=False)
    limit = serializers.IntegerField(min_value=1, max_value=service_settings.HISTORY_MAX, required=False)


class ServiceSettingsView(_View):
    def get(self, request):
        if not services.enabled():
            return Response({"enabled": False, **service_settings.NOT_SUPPORTED})
        return Response({"enabled": True, **service_settings.read(request.user)})

    def patch(self, request):
        service_settings.may_change(request.user, request=request._request)
        values = _valid(ChangeSerializer, request)
        data = service_settings.change(
            request.user, version=values.get("version"), changes=values["changes"], request=request._request
        )
        return Response({"enabled": True, **data})


class ServiceSettingsHistoryView(_View):
    def get(self, request):
        query = HistoryQuery(data=request.query_params.dict())
        query.is_valid(raise_exception=True)
        if not services.enabled():
            return Response({"enabled": False, "supported": False, "results": [], "next_before": None})
        return Response({"enabled": True, **service_settings.history(request.user, **query.validated_data)})
