"""The library of reports (Screen 82).

- ``GET /api/reports/library/``: the reports the caller's pages show (signed in).
- ``POST`` the same: one of them as an Excel file; ``reports.export`` and what the report's page needs, and the step-up
  ``exports.create``.

A POST so that filters stay out of URLs and access logs."""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from exports import services as exports

from . import library


class LibraryView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [exports.parsers.ExportBodyParser]
    http_method_names = ["get", "head", "options", "post"]

    def get_throttles(self):
        kinds = (
            [UserRateThrottle, exports.throttles.ExportThrottle]
            if self.request.method == "POST"
            else [UserRateThrottle]
        )
        return [kind() for kind in kinds]

    def throttled(self, request, wait):
        if request.method == "POST":
            library.refuse_throttled(request.user, request.data, request=request._request)
        super().throttled(request, wait)

    def get(self, request):
        return Response({"results": library.listed(request.user)}, headers={"Cache-Control": "no-store"})

    def post(self, request):
        file = library.create(request.user, request.data, request=request._request)
        response = HttpResponse(file.content, content_type=exports.xlsxfile.CONTENT_TYPE)
        response["Content-Disposition"] = f'attachment; filename="{file.name}"'
        response["Cache-Control"] = "no-store"
        response["X-Content-SHA256"] = file.sha256
        return response
