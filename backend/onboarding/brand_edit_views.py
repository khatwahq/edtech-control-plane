"""The API of a client's brand edit (W-2). Every route needs ``clients.brand.edit``; the server decides, the UI hides.

| route | method | what |
| ``/api/brand-edits/?client=<id>`` | GET | whether edits are on, and that client's edits, newest first |
| ``/api/brand-edits/`` | POST | ask for an edit of a client's brand (``{client}``): the bot reads the current one |
| ``/api/brand-edits/<id>/`` | GET | the edit: its state, the form's values, the before, the problems, the PR |
| ``/api/brand-edits/<id>/brand/`` | PUT | save typed values (``{version, values}``) |
| ``/api/brand-edits/<id>/assets/<role>/`` | GET, POST, DELETE | a picture (``?side=``), replace it, drop that |
| ``/api/brand-edits/<id>/preview/`` | POST | the before/after (``{version}``): needed before a confirm |
| ``/api/brand-edits/<id>/confirm/`` | POST | confirm (``{version}``, step-up ``clients.brand_edit``) |
| ``/api/brand-edits/<id>/cancel/`` | POST | stop an edit that was not confirmed (``{version}``) |
"""

from __future__ import annotations

import uuid

from django.http import HttpResponse
from rest_framework import status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.querysets import ALL
from rbac import services as rbac

from . import brand_edit, brand_edits, brand_form
from .exceptions import Invalid, NotFound, StaleVersion
from .models import BrandEdit
from .views import CONTENT_TYPES, _no_store, _query_version, _version

KEY = brand_edits.KEY
HISTORY = 10


class HoldsBrandEdit(BasePermission):
    def has_permission(self, request, view):
        return rbac.effective_permissions(request.user).get(KEY) == ALL


class _View(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), HoldsBrandEdit()]


def _switch() -> dict:
    on = brand_edits.enabled()
    return {"enabled": on, "reason": "" if on else brand_edits.OFF_REASON}


def _summary(row: BrandEdit) -> dict:
    return {
        "id": str(row.pk),
        "client": {"id": str(row.client_id), "name": row.client.name, "slug": row.client.slug},
        "state": row.state,
        "state_label": BrandEdit.State(row.state).label,
        "version": row.version,
        "pr": {"number": row.pr_number, "url": row.pr_url} if row.pr_number else None,
        "reason_code": row.reason_code,
        "reason": row.reason,
        "merge_sha": row.merge_sha[:12],
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "finished_at": row.finished_at,
    }


def _files(row: BrandEdit) -> tuple[list[dict], dict | None]:
    """The files the edit changes (only once previewed), or the early refusal."""
    if row.state != BrandEdit.State.DRAFT or row.previewed_version != row.version:
        return [], None
    try:
        result = brand_edits.plan_of(row)
    except brand_edit.Refused as exc:
        return [], {"code": exc.code, "message": exc.message}
    files = []
    for rel, data in sorted(result.changes.items()):
        change = "removed" if data is None else "changed" if rel in row.base.get("files", {}) else "added"
        files.append({"path": result.full(rel), "change": change})
    return files, None


def _detail(row: BrandEdit) -> dict:
    pictures = brand_edits.files_of(row)
    files, refusal = _files(row)
    return {
        **_summary(row),
        "switch": _switch(),
        "brand": brand_form.clean(row.brand) if row.brand else {},
        "before": brand_form.clean(row.before) if row.before else {},
        "problems": brand_edits.problems_of(row),
        "labels": brand_form.LABELS,
        "assets": {
            role: {
                side: {"present": role in pictures[side], "suffix": getattr(pictures[side].get(role), "suffix", "")}
                for side in ("before", "after")
            }
            for role in brand_edits.ROLES
        },
        "preview": {
            "light_surface": brand_form.LIGHT_SURFACE,
            "dark_surface": brand_form.DARK_SURFACE,
            "header_text": brand_form.HEADER_TEXT,
        },
        "previewed": row.state == BrandEdit.State.DRAFT and row.previewed_version == row.version,
        "diff": brand_edit.field_diff(row.before, row.brand) if row.before else [],
        "replaced": sorted(pictures["after"]),
        "files": files,
        "refusal": refusal,
        "base_sha": row.base_sha[:12],
        "branch": row.branch,
        "status_seen": row.status_seen,
        "confirmed_by": row.confirmed_by.name if row.confirmed_by_id else "",
        "confirmed_at": row.confirmed_at,
        "wait_until": row.wait_until,
    }


def _row(request, pk) -> BrandEdit:
    row = BrandEdit.objects.for_user(request.user, KEY).select_related("client", "confirmed_by").filter(pk=pk).first()
    if row is None:
        raise NotFound("This brand edit does not exist.", "not_found")
    return row


def _fresh(request, pk, call):
    """Runs a write; a stale version answers 409 with the current edit, so the page can reload it."""
    try:
        call()
    except StaleVersion as exc:
        exc.extra = {"current": _detail(_row(request, pk))}
        raise
    return _detail(_row(request, pk))


class BrandEditListView(_View):
    parser_classes = [JSONParser]

    def get(self, request):
        text = request.query_params.get("client", "")
        try:
            client_id = uuid.UUID(text)
        except ValueError:
            raise Invalid("Choose a client.", "client_required") from None
        rows = (
            BrandEdit.objects.for_user(request.user, KEY)
            .select_related("client")
            .filter(client_id=client_id)
            .order_by("-created_at")[:HISTORY]
        )
        return _no_store(Response({"switch": _switch(), "results": [_summary(row) for row in rows]}))

    def post(self, request):
        client_id = request.data.get("client") if isinstance(request.data, dict) else None
        try:
            row = brand_edits.start(request.user, uuid.UUID(str(client_id)), request=request._request)
        except ValueError:
            raise Invalid("Choose a client.", "client_required") from None
        return _no_store(Response(_detail(_row(request, row.pk)), status=status.HTTP_201_CREATED))


class BrandEditDetailView(_View):
    def get(self, request, pk):
        return _no_store(Response(_detail(_row(request, pk))))


class BrandEditBrandView(_View):
    parser_classes = [JSONParser]

    def put(self, request, pk):
        row = _row(request, pk)
        values = request.data.get("values") if isinstance(request.data, dict) else None
        if not isinstance(values, dict) or any(
            not isinstance(v, str | int) or isinstance(v, bool) for v in values.values()
        ):
            raise Invalid("Send the values as text.", "bad_values")
        version = _version(request)
        return _no_store(
            Response(
                _fresh(
                    request,
                    pk,
                    lambda: brand_edits.save(request.user, row, values, version=version, request=request._request),
                )
            )
        )


class BrandEditAssetView(_View):
    parser_classes = [MultiPartParser]

    def get(self, request, pk, role):
        row = _row(request, pk)
        side = request.query_params.get("side", "after")
        asset = brand_edits.files_of(row).get(side, {}).get(role)
        if asset is None:
            raise NotFound("There is no such file.", "not_found")
        response = HttpResponse(bytes(asset.content), content_type=CONTENT_TYPES[asset.suffix])
        response["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'"
        response["X-Content-Type-Options"] = "nosniff"
        return _no_store(response)

    def post(self, request, pk, role):
        row = _row(request, pk)
        upload = request.FILES.get("file")
        if upload is None:
            raise Invalid("Choose a file to upload.", "file_required")
        if upload.size > brand_edits.MAX_UPLOAD:
            raise Invalid("This file is too big. Logos and icons must be small.", "asset_too_big")
        version, name, data = _query_version(request), upload.name or "", upload.read()
        detail = _fresh(
            request,
            pk,
            lambda: brand_edits.upload(request.user, row, role, name, data, version=version, request=request._request),
        )
        return _no_store(Response(detail, status=status.HTTP_201_CREATED))

    def delete(self, request, pk, role):
        row = _row(request, pk)
        version = _query_version(request)
        return _no_store(
            Response(
                _fresh(
                    request,
                    pk,
                    lambda: brand_edits.revert_asset(
                        request.user, row, role, version=version, request=request._request
                    ),
                )
            )
        )


class BrandEditPreviewView(_View):
    parser_classes = [JSONParser]

    def post(self, request, pk):
        row = _row(request, pk)
        version = _version(request)
        detail = _fresh(
            request, pk, lambda: brand_edits.preview(request.user, row, version=version, request=request._request)
        )
        return _no_store(Response(detail))


class BrandEditConfirmView(_View):
    parser_classes = [JSONParser]

    def post(self, request, pk):
        row = _row(request, pk)
        version = _version(request)
        detail = _fresh(
            request, pk, lambda: brand_edits.confirm(request.user, row, version=version, request=request._request)
        )
        return _no_store(Response(detail))


class BrandEditCancelView(_View):
    parser_classes = [JSONParser]

    def post(self, request, pk):
        row = _row(request, pk)
        version = _version(request)
        detail = _fresh(
            request, pk, lambda: brand_edits.cancel(request.user, row, version=version, request=request._request)
        )
        return _no_store(Response(detail))
