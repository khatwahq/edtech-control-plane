"""``GET /api/today/``: the staff's daily work home, in one request.

Four sections, each computed by the app that owns it with the scoped querysets of its own page, and returned only when
the caller holds that page's permission (no new permission: the server omits the section, the SPA shows what it gets).

| section | who gets it | what |
| --- | --- | --- |
| ``follow_ups`` | ``crm.view`` or ``crm.manage`` | MY follow-ups, overdue or due today, within the caller's scope |
| ``alerts`` | an alert or audience permission | open (not acknowledged) alerts, critical first |
| ``invoices`` | ``finance.view`` or ``finance.manage`` | overdue invoices, longest first; a hidden total stays hidden |
| ``onboardings`` | ``clients.onboard`` | the onboardings in progress, the latest saved first |

Each section is ``{"count", "results" (at most LIMIT), "can_act"}``; ``alerts`` also has ``by_severity``. The number of
queries does not depend on the number of rows (a test pins it). A signed-in user who holds none of these gets an
empty ``sections``.
"""

from __future__ import annotations

from rest_framework.response import Response
from rest_framework.views import APIView

from crm import services as crm
from finance import services as finance
from notifications import services as alerts
from onboarding import services as onboarding
from rbac import services as rbac

LIMIT = 8  # rows per section; "see all" goes to the full page


class TodayView(APIView):
    """Any signed-in staff user: what they get depends on what they hold, never on a query parameter."""

    def get(self, request):
        user = request.user
        held = rbac.effective_permissions(user)
        built = {
            "follow_ups": crm.today_follow_ups(user, held, LIMIT),
            "alerts": alerts.today_alerts(user, held, LIMIT),
            "invoices": finance.today_overdue_invoices(user, held, LIMIT),
            "onboardings": onboarding.today_onboardings(user, held, LIMIT),
        }
        response = Response({"sections": {name: data for name, data in built.items() if data is not None}})
        response["Cache-Control"] = "no-store"
        return response
