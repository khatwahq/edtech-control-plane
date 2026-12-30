"""A client's pictures (``/api/content/clients/<id>/assets/``).

| Route | Method | Needs |
| --- | --- | --- |
| ``assets/`` | POST a picture (multipart, the one field ``file``) | ``content.edit`` |
| ``assets/<sha256>/`` | GET it, always as a download | ``content.view`` |

In a module of its own because it hands out a file (tests/guards, ``FILE_ANSWERS``): one picture, and nothing else of
the content. It is sent as an expense's receipt is (``expenses.receipt_views``)."""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from . import pictures, services
from .exceptions import Invalid
from .models import MAX_PICTURE_BYTES
from .views import ContentView, picture_data


class PicturesView(ContentView):
    parser_classes = [MultiPartParser]

    def post(self, request, pk):
        services.may_add_picture(request.user, request=request._request)
        files = request.FILES.getlist("file")
        if len(files) != 1 or set(request.data) != {"file"}:
            raise Invalid("Send one picture, in the field file, and nothing else.", "file_required")
        if files[0].size > MAX_PICTURE_BYTES:  # before it is read into memory
            raise pictures.too_big()
        row, new = services.add_picture(request.user, pk, data=files[0].read(), request=request._request)
        return Response(picture_data(row), status=status.HTTP_201_CREATED if new else status.HTTP_200_OK)


class PictureView(ContentView):
    def get(self, request, pk, sha256):
        row = services.picture(request.user, pk, sha256)
        response = HttpResponse(bytes(row.content), content_type=pictures.CONTENT_TYPES[row.file_type])
        response["Content-Disposition"] = f'attachment; filename="picture-{row.sha256[:12]}.{row.file_type}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        response["Content-Security-Policy"] = "sandbox; default-src 'none'; frame-ancestors 'none'"
        response["Cross-Origin-Resource-Policy"] = "same-origin"
        response["X-Content-SHA256"] = row.sha256
        return response
