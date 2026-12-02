"""A URLconf full of routes that anonymous users can reach. The endpoint guard must flag every one except
``protected/`` (and the router's views that keep the default permissions); ``header-gate/`` answers 403 to an
anonymous request, so only the static access check flags it. Never included in the project's URLconf."""

from django.http import JsonResponse
from django.urls import include, path
from rest_framework import permissions, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from rest_framework.views import APIView


class AlwaysTrue(permissions.BasePermission):
    def has_permission(self, request, view):
        return True


class CustomAlwaysTrue(APIView):
    permission_classes = [AlwaysTrue]

    def get(self, request):
        return Response({})


class AllowAnyOrAdmin(APIView):
    permission_classes = [permissions.AllowAny | permissions.IsAdminUser]

    def get(self, request):
        return Response({})


class ReadOnlyForAnyone(APIView):
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def get(self, request):
        return Response({})


class OverridesGetPermissions(APIView):
    def get_permissions(self):
        return [permissions.AllowAny()]

    def get(self, request, pk):
        return Response({})


class ThingViewSet(viewsets.ViewSet):
    def list(self, request):
        return Response([])

    @action(detail=False, methods=["post"], permission_classes=[permissions.AllowAny])
    def reset(self, request):
        return Response({})


class LetsInAHeader(permissions.BasePermission):
    """Denies the anonymous probe (403) yet lets anyone in who sends a header: only the static check sees it."""

    def has_permission(self, request, view):
        return "HTTP_X_LET_ME_IN" in request.META


class HeaderGate(APIView):
    permission_classes = [LetsInAHeader]

    def get(self, request):
        return Response({})


class Protected(APIView):
    def get(self, request):
        return Response({})


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def any_function(request):
    return Response({})


def plain_django(request, name):
    return JsonResponse({})


router = DefaultRouter()
router.register("things", ThingViewSet, basename="thing")

urlpatterns = [
    path("custom/", CustomAlwaysTrue.as_view()),
    path("allow-or-admin/", AllowAnyOrAdmin.as_view()),
    path("read-only/", ReadOnlyForAnyone.as_view()),
    path("get-permissions/<int:pk>/", OverridesGetPermissions.as_view()),
    path("function/", any_function),
    path("plain/<slug:name>/", plain_django),
    path("header-gate/", HeaderGate.as_view()),
    path("protected/", Protected.as_view()),
    path("api/", include(router.urls)),
]
