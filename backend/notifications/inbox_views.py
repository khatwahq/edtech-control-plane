"""The inbox API (``notifications.inbox`` says what an item is and how its state moves).

| Route | |
| --- | --- |
| ``GET /api/inbox/`` | the caller's list, newest first: ``?state=`` (``active``, the default; ``unread``; ``read``; ``done``; ``cleared``), ``?category=``, ``?page=``, ``?page_size=`` |
| ``GET /api/inbox/count/`` | the unread count and the count per tab |
| ``POST /api/inbox/read-all/`` | ``{items: [{id, revision}]}``: marks read what the caller's list showed (a page at most) |
| ``GET /api/inbox/<id>/`` | one item |
| ``POST /api/inbox/<id>/read/``, ``/done/``, ``/restore/`` | ``{revision}``: the item, marked |

Every signed-in staff user has an inbox, with what their permissions show them now: without any it is empty, never a
403, so the sidebar can always ask for the count. An item that is not the caller's to see is a 404.
"""  # noqa: E501  (the table's rows)

from __future__ import annotations

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import inbox
from .categories import CATEGORIES
from .exceptions import NotFound, StaleVersion
from .serializers import ClosedSerializer
from .views import Pages, _choice


class RevisionSerializer(ClosedSerializer):
    revision = serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)


class ShownSerializer(ClosedSerializer):
    id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=1)


class ReadAllSerializer(ClosedSerializer):
    items = ShownSerializer(many=True, max_length=Pages.max_page_size)


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class _InboxView(APIView):
    permission_classes = [IsAuthenticated]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    def item(self, user, pk) -> dict:
        held = rbac.effective_permissions(user)
        alert = inbox.items(user, held).filter(pk=pk).first()
        if alert is None:
            raise NotFound("This item is not in your inbox.", "not_found")
        return inbox.data(user, held, [alert])[0]


class InboxListView(_InboxView):
    def get(self, request):
        state = _choice(request.query_params, "state", inbox.FILTERS) or "active"
        category = _choice(request.query_params, "category", CATEGORIES)
        held = rbac.effective_permissions(request.user)
        paginator = Pages()
        page = paginator.paginate_queryset(inbox.listed(request.user, held, state, category), request, view=self)
        return paginator.get_paginated_response(inbox.data(request.user, held, page))


class InboxCountView(_InboxView):
    def get(self, request):
        return Response(inbox.counts(request.user))


class InboxReadAllView(_InboxView):
    def post(self, request):
        shown = _valid(ReadAllSerializer, request)["items"]
        marked = inbox.mark_all_read(request.user, [(item["id"], item["revision"]) for item in shown])
        return Response({"marked": marked, **inbox.counts(request.user)})


class InboxItemView(_InboxView):
    def get(self, request, pk):
        return Response(self.item(request.user, pk))


class InboxMarkView(_InboxView):
    mark = None  # inbox.mark_read, inbox.mark_done or inbox.restore: set in the routes

    def post(self, request, pk):
        revision = _valid(RevisionSerializer, request).get("revision")
        try:
            self.mark(request.user, pk, revision=revision)
        except StaleVersion as exc:
            current = self.item(request.user, pk)
            exc.extra = {"revision": current["revision"], "current": current}
            raise
        return Response(self.item(request.user, pk))
