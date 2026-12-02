from django.urls import path

from core import views as core_views

handler404 = "core.views.not_found"
handler500 = "core.views.server_error"

urlpatterns = [
    path("api/health/", core_views.health, name="health"),
]
