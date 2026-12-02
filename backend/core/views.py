from django.http import JsonResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response


@api_view(["GET"])
@permission_classes([AllowAny])  # one of the listed unauthenticated endpoints (SECURITY_AND_PERMISSIONS.md §2)
def health(request: Request) -> Response:
    """The control plane's own health. Says nothing about the database, servers or versions."""
    return Response({"status": "ok"})


def not_found(request, exception=None) -> JsonResponse:
    """handler404: the API's error shape instead of an HTML page (used when DEBUG is off)."""
    return JsonResponse({"status": 404, "code": "not_found", "message": "Not found.", "fields": {}}, status=404)


def server_error(request) -> JsonResponse:
    """handler500: no details, ever."""
    return JsonResponse({"status": 500, "code": "server_error", "message": "Server error.", "fields": {}}, status=500)
