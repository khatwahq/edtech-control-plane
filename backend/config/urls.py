from django.urls import include, path

from core import views as core_views

handler404 = "core.views.not_found"
handler500 = "core.views.server_error"

urlpatterns = [
    path("api/health/", core_views.health, name="health"),
    path("api/", include("accounts.urls")),
    path("api/", include("rbac.urls")),
    path("api/", include("audit.urls")),
    path("api/", include("fleet.urls")),
    path("api/", include("releases.urls")),
    path("api/", include("notifications.urls")),
]
