"""The export API (decision 56).

| Route | Method | Permission |
| --- | --- | --- |
| ``/api/exports/datasets/`` | GET: the datasets the caller may export | signed in |
| ``/api/exports/`` | POST: the file | the dataset's export and read permissions (+ step-up ``exports.create``) |

A POST so that filters stay out of URLs and access logs.
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from . import services, xlsxfile
from .parsers import ExportBodyParser
from .throttles import ExportThrottle

CONTENT_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": xlsxfile.CONTENT_TYPE,
}


class DatasetsView(APIView):
    def get(self, request):
        return Response({"results": services.available(request.user)})


class ExportView(APIView):
    parser_classes = [ExportBodyParser]
    throttle_classes = [UserRateThrottle, ExportThrottle]

    def throttled(self, request, wait):
        services.refuse_throttled(request.user, request.data, request=request._request)
        super().throttled(request, wait)

    def post(self, request):
        file = services.create(request.user, request.data, request=request._request)
        response = HttpResponse(file.content, content_type=CONTENT_TYPES[file.format])
        response["Content-Disposition"] = f'attachment; filename="{file.name}"'
        response["Cache-Control"] = "no-store"
        response["X-Content-SHA256"] = file.sha256
        return response
