"""The client hub's students count: ``GET /api/clients/<id>/students/``.

The count is ``business.students_total`` of the platform's server reports, as ``BusinessDay`` holds it (the client's
business source only; design/observability.md §7.3). The finance reports (monthly, sales totals) carry no student
count. It is a business number, so the rule is the business page's exactly: ``clients.business_metrics`` and nothing
else (decision 21). The value is the last day that measured one; a day whose report had ``null`` is skipped.

``fresh`` says whether that number is current, so the hub does not guess. The business pages have no freshness rule of
their own, so it is the panel's rule for reported values (``status.fresh``): the report that carried the number was
sampled within three report intervals. No number is not fresh.
"""

from __future__ import annotations

from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from fleet.models import Client, business_source_missing

from . import status
from .models import BusinessDay
from .views import BUSINESS, _BusinessView


class ClientStudentsView(_BusinessView):
    def get(self, request, pk):
        client = Client.business.for_user(request.user, BUSINESS).filter(pk=pk).first()
        if client is None:
            raise NotFound
        row = (
            BusinessDay.objects.for_user(request.user, BUSINESS)
            .filter(client=client, students_total__isnull=False)
            .order_by("-day")
            .values("students_total", "day", "sampled_at")
            .first()
        )
        return Response(
            {
                "students_total": row["students_total"] if row else None,
                "day": row["day"].isoformat() if row else None,
                "sampled_at": row["sampled_at"].isoformat() if row else None,
                "fresh": status.fresh(row["sampled_at"] if row else None, status.REPORT_EVERY, status.clock()),
                "source_set": client.business_source_id is not None,
                "source_missing": business_source_missing(client),
            }
        )
