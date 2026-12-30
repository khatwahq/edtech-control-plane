"""The Providers tab of the Khatwa AI screen (decision 57; the rules are in ``aireviewer.providers``).

| Route (under ``/api/ai-reviewer/``) | Method | Needs |
| --- | --- | --- |
| ``providers/`` | GET (budgets and costs with ``aireviewer.costs``, else null) | ``aireviewer.view`` |
| ``providers/<id>/`` | PATCH ``{budget_micro, version}`` | ``aireviewer.manage``, step-up |
| ``providers/<id>/test/`` | POST ``{}`` (429 ``throttled``: one a minute per provider) | ``aireviewer.manage`` |

Money is whole micro US dollars. A key is never read, received or returned: only whether one is set and its last four
characters.
"""

from __future__ import annotations

from rest_framework.response import Response

from . import providers, services
from .serializers import Closed, EmptySerializer, WholeNumber
from .views import _valid, _View

MAX_BUDGET_MICRO = 10**12  # a million US dollars a month


class BudgetSerializer(Closed):
    budget_micro = WholeNumber(min_value=1, max_value=MAX_BUDGET_MICRO, allow_null=True)
    version = WholeNumber(min_value=0, max_value=2**31 - 2, required=False)


class ProviderListView(_View):
    def get(self, request):
        if not services.enabled():
            return Response({"enabled": False, "details_available": False, "providers": [], "server": None})
        return Response(providers.overview(request.user))


class ProviderView(_View):
    def patch(self, request, provider):
        providers.may_set_budget(request.user, request=request._request)
        values = _valid(BudgetSerializer, request)
        row = providers.set_budget(
            request.user,
            provider,
            budget_micro=values["budget_micro"],
            version=values.get("version"),
            request=request._request,
        )
        # whoever sets a budget sees the one they set
        return Response({"id": row.provider, "budget_micro": row.budget_micro, "version": row.version})


class ProviderTestView(_View):
    def post(self, request, provider):
        providers.may_test(request.user, request=request._request)
        _valid(EmptySerializer, request)
        return Response(providers.test_connection(request.user, provider, request=request._request))
