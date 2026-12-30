"""The export API (decision 56).

| Route | Method | Permission |
| --- | --- | --- |
| ``/api/exports/datasets/`` | GET: the datasets the caller may export | signed in |
| ``/api/exports/`` | POST: the file | the dataset's export and read permissions (+ step-up ``exports.create``) |

A POST so that filters stay out of URLs and access logs.
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from . import services
from .throttles import ExportThrottle

CONTENT_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

# What a body that is not JSON becomes: a field the service knows nothing of, so it refuses it as any other bad request.
# A mapping, because the CSRF check looks for its token in the body of a form.
_NOT_JSON = {"not_json": True}


class ExportBodyParser(JSONParser):
    """Takes any body, and gives ``_NOT_JSON`` for one that is not JSON. The session's CSRF check reads the body before
    the view runs, so a parser that raised there would refuse the attempt before it could be counted and audited. The
    service refuses it (400 ``invalid_request``), and audits it."""

    media_type = "*/*"

    def parse(self, stream, media_type=None, parser_context=None):
        if (media_type or "").split(";")[0].strip().lower() != JSONParser.media_type:
            return dict(_NOT_JSON)
        try:
            return super().parse(stream, media_type, parser_context)
        except (ParseError, RecursionError):
            return dict(_NOT_JSON)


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
