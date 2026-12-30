"""The content API (``content.services`` has the rules). While ``CLIENT_CONTENT_ENABLED`` is off every route answers 404
to whoever is signed in, and 401 to anyone else, as every route of the panel does.

| Route (under ``/api/content/clients/<id>/``) | Method | Needs |
| --- | --- | --- |
| the client: its draft, pictures, newest version, and the catalog of its release | GET | ``content.view`` |
| ``draft/`` | PATCH with ``version`` | ``content.edit`` |
| ``assets/``, ``assets/<sha256>/`` | POST and GET a picture | ``content.picture_views`` |
| ``versions/``, ``versions/<n>/`` | GET | ``content.view`` |
| ``changes/`` (the draft against the newest version) | GET | ``content.view`` |

Publishing, restoring, importing and the preview are not built: they have no route."""

from __future__ import annotations

from dataclasses import asdict

from rest_framework import exceptions
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import services
from .models import VIEW, ContentAsset, ContentVersion
from .serializers import DraftSerializer


class _SwitchedOn(BasePermission):
    def has_permission(self, request, view):
        if not services.enabled():
            raise exceptions.NotFound
        return True


class _HoldsReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the view's first call decides, and audits a refusal
        return VIEW in rbac.effective_permissions(request.user)


class ContentView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _SwitchedOn(), _HoldsReader()]


def picture_data(row: ContentAsset) -> dict:
    return {
        "sha256": row.sha256,
        "type": row.file_type,
        "bytes": row.size,
        "width": row.width,
        "height": row.height,
        "uploaded_at": row.created_at,
    }


def _version(row: ContentVersion) -> dict:
    return {
        "number": row.number,
        "sha256": row.sha256,
        "min_platform": row.min_platform,
        "draft_version": row.draft_version,
        "created_at": row.created_at,
        "created_by_name": row.created_by.name,
    }


def _detail(found: services.Detail) -> dict:
    draft = found.draft
    return {
        "client": {"id": str(found.client.pk), "name": found.client.name, "slug": found.client.slug},
        "draft": {
            "version": found.version,
            "document": found.document,
            "updated_at": draft.updated_at if draft else None,
            "updated_by_name": draft.updated_by.name if draft else "",
        },
        "pictures": [picture_data(row) for row in found.pictures],
        "latest_version": _version(found.latest) if found.latest else None,
        "catalog": asdict(found.catalog) if found.catalog else None,  # null: its release has none, nothing is editable
    }


class ClientView(ContentView):
    def get(self, request, pk):
        return Response(_detail(services.detail(request.user, pk)))


class DraftView(ContentView):
    def patch(self, request, pk):
        services.may_edit(request.user, request=request._request)
        serializer = DraftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        patch = dict(serializer.validated_data)
        version = patch.pop("version", None)
        found = services.save_draft(request.user, pk, patch=patch, version=version, request=request._request)
        return Response(_detail(found))


class VersionsView(ContentView):
    def get(self, request, pk):
        return Response({"results": [_version(row) for row in services.versions(request.user, pk)]})


class VersionView(ContentView):
    def get(self, request, pk, number):
        row = services.version(request.user, pk, number)
        return Response({**_version(row), "document": row.document})


class ChangesView(ContentView):
    def get(self, request, pk):
        draft_version, against, found = services.changes(request.user, pk)
        return Response({"draft_version": draft_version, "against_version": against, "changes": found})
