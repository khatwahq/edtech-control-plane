"""The onboarding wizard's API (W-1). Every route needs ``clients.onboard``; the server decides, the UI only hides.

| route | method | what |
| ``/api/onboarding/`` | GET, POST | the onboardings in progress; start one for a client |
| ``/api/onboarding/clients/`` | GET | the clients that have no onboarding yet |
| ``/api/onboarding/preview/`` | GET | the newest platform preview that is ready, or why there is none |
| ``/api/onboarding/<id>/`` | GET | the steps, the Brand step's values and problems, the uploads |
| ``/api/onboarding/<id>/brand/`` | PUT | save the typed values (the draft may be incomplete) |
| ``/api/onboarding/<id>/brand/finish/`` | POST | finish the step (refused while a field has a problem) |
| ``/api/onboarding/<id>/assets/<role>/`` | GET, POST, DELETE | the image, upload (multipart ``file``), remove |
| ``/api/onboarding/<id>/brand.zip`` | GET | the brand files for the platform's generator |
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.querysets import ALL
from fleet.models import Client
from rbac import services as rbac
from releases import services as releases

from . import brand_form, services
from .exceptions import Invalid, NotFound, StaleVersion
from .models import LIVE_STEPS, STEPS, Onboarding

KEY = "clients.onboard"
CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
}


class HoldsOnboard(BasePermission):
    def has_permission(self, request, view):
        return rbac.effective_permissions(request.user).get(KEY) == ALL


def _no_store(response):
    response["Cache-Control"] = "no-store"
    return response


def _steps(row: Onboarding) -> list[dict]:
    """done / current / next per step. Only Brand is live in W-1 (the others say "coming next"): it is done once its
    step is finished, else it is the current one; every other step is next."""
    out, current_set = [], False
    for key, title, hint, link in STEPS:
        live = key in LIVE_STEPS
        done = live and bool(row.brand_done_at)
        if done:
            state = "done"
        elif live and not current_set:
            state, current_set = "current", True
        else:
            state = "next"
        out.append({"key": key, "title": title, "hint": hint, "live": live, "state": state, "link": link})
    return out


def _summary(row: Onboarding) -> dict:
    steps = _steps(row)
    return {
        "id": str(row.pk),
        "client": {"id": str(row.client_id), "name": row.client.name, "slug": row.client.slug},
        "brand_done": bool(row.brand_done_at),
        "steps_done": sum(1 for step in steps if step["state"] == "done"),
        "steps_total": len(steps),
        "updated_at": row.updated_at,
        "created_at": row.created_at,
    }


def _detail(row: Onboarding) -> dict:
    names, refused, rows = services.files_of(row)
    problems = brand_form.problems(row.client.slug, row.brand, names, refused)
    return {
        **_summary(row),
        "version": row.version,
        "steps": _steps(row),
        "brand": brand_form.clean(row.brand),
        "problems": problems,
        "labels": brand_form.LABELS,
        "assets": {
            role: {
                "present": role in rows,
                "size": rows[role].size if role in rows else 0,
                "suffix": rows[role].suffix if role in rows else "",
            }
            for role in services.ROLES
        },
        "preview": {
            "light_surface": brand_form.LIGHT_SURFACE,
            "dark_surface": brand_form.DARK_SURFACE,
            "header_text": brand_form.HEADER_TEXT,
        },
        "brand_request": {
            "enabled": services.brand_request_enabled(),
            "reason": "" if services.brand_request_enabled() else services.REQUEST_OFF_REASON,
        },
    }


def _row(request, pk) -> Onboarding:
    row = Onboarding.objects.for_user(request.user, KEY).select_related("client").filter(pk=pk).first()
    if row is None:
        raise NotFound("This onboarding does not exist.", "not_found")
    return row


class _View(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), HoldsOnboard()]


class OnboardingListView(_View):
    def get(self, request):
        rows = Onboarding.objects.for_user(request.user, KEY).select_related("client").order_by("-updated_at")
        return _no_store(Response({"results": [_summary(row) for row in rows]}))

    def post(self, request):
        client_id = request.data.get("client") if isinstance(request.data, dict) else None
        if not client_id:
            raise Invalid("Choose a client.", "client_required")
        try:
            row = services.start(request.user, client_id, request=request._request)
        except (ValueError, TypeError):
            raise Invalid("Choose a client.", "client_required") from None
        row = _row(request, row.pk)
        return _no_store(Response(_detail(row), status=status.HTTP_201_CREATED))


class ClientChoicesView(_View):
    def get(self, request):
        clients = (
            # guard: unscoped-ok: clients.onboard (HoldsOnboard) decides who may pick a client; three fields shown
            Client.objects.filter(kind=Client.Kind.CUSTOMER, onboarding__isnull=True)
            .exclude(status="archived")
            .order_by("name")
            .values("id", "name", "slug")
        )
        return _no_store(
            Response({"results": [{"id": str(c["id"]), "name": c["name"], "slug": c["slug"]} for c in clients]})
        )


class PreviewView(_View):
    """Which platform preview the Brand step shows: the newest release whose bundle the panel unpacked (state ``ok``),
    else the reason in a fixed word (the page turns it into a sentence). Asking also queues the fetch for a release
    the panel has not looked at yet, so the first visit after a release starts it."""

    def get(self, request):
        return _no_store(Response(releases.brand_preview_status()))


class OnboardingDetailView(_View):
    def get(self, request, pk):
        return _no_store(Response(_detail(_row(request, pk))))


def _version(request) -> int | None:
    value = request.data.get("version") if isinstance(request.data, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _query_version(request) -> int | None:
    """The version of an upload or a removal, in the query string (their bodies are a file or nothing)."""
    text = request.query_params.get("version", "")
    return int(text) if text.isdigit() else None


class BrandView(_View):
    parser_classes = [JSONParser]

    def put(self, request, pk):
        row = _row(request, pk)
        values = request.data.get("values") if isinstance(request.data, dict) else None
        if not isinstance(values, dict) or any(
            not isinstance(v, str | int) or isinstance(v, bool) for v in values.values()
        ):
            raise Invalid("Send the values as text.", "bad_values")
        try:
            services.save_brand(request.user, row, values, version=_version(request), request=request._request)
        except StaleVersion as exc:
            exc.extra = {"current": _detail(_row(request, pk))}
            raise
        return _no_store(Response(_detail(_row(request, pk))))


class BrandFinishView(_View):
    parser_classes = [JSONParser]

    def post(self, request, pk):
        row = _row(request, pk)
        try:
            services.finish_brand(request.user, row, version=_version(request), request=request._request)
        except StaleVersion as exc:
            exc.extra = {"current": _detail(_row(request, pk))}
            raise
        return _no_store(Response(_detail(_row(request, pk))))


class AssetView(_View):
    parser_classes = [MultiPartParser]

    def get(self, request, pk, role):
        row = _row(request, pk)
        _, _, rows = services.files_of(row)
        asset = rows.get(role)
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
        if upload.size > services.MAX_UPLOAD:
            raise Invalid("This file is too big. Logos and icons must be small.", "asset_too_big")
        try:
            services.upload(
                request.user,
                row,
                role,
                upload.name or "",
                upload.read(),
                version=_query_version(request),
                request=request._request,
            )
        except StaleVersion as exc:
            exc.extra = {"current": _detail(_row(request, pk))}
            raise
        return _no_store(Response(_detail(_row(request, pk)), status=status.HTTP_201_CREATED))

    def delete(self, request, pk, role):
        row = _row(request, pk)
        try:
            services.remove_asset(request.user, row, role, version=_query_version(request), request=request._request)
        except StaleVersion as exc:
            exc.extra = {"current": _detail(_row(request, pk))}
            raise
        return _no_store(Response(_detail(_row(request, pk))))


class BrandZipView(_View):
    def get(self, request, pk):
        row = _row(request, pk)
        data = services.export_zip(request.user, row, request=request._request)
        response = HttpResponse(data, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{row.client.slug}-brand.zip"'
        return _no_store(response)
