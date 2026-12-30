from django.urls import path

from . import views

urlpatterns = [
    path("cloudflare/", views.ConnectionView.as_view(), name="cloudflare-connection"),
    path("cloudflare/test/", views.ConnectionTestView.as_view(), name="cloudflare-connection-test"),
    path("clients/<uuid:pk>/cloudflare/", views.DomainView.as_view(), name="cloudflare-domain"),
    path("clients/<uuid:pk>/cloudflare/real-ip/", views.DomainRealIpView.as_view(), name="cloudflare-real-ip"),
    path("clients/<uuid:pk>/cloudflare/<str:action>/", views.DomainActionView.as_view(), name="cloudflare-action"),
    path("servers/<uuid:pk>/cloudflare/", views.ServerDomainView.as_view(), name="cloudflare-server-domain"),
    path(
        "servers/<uuid:pk>/cloudflare/real-ip/",
        views.ServerDomainRealIpView.as_view(),
        name="cloudflare-server-real-ip",
    ),
    path(
        "servers/<uuid:pk>/cloudflare/<str:action>/",
        views.ServerDomainActionView.as_view(),
        name="cloudflare-server-action",
    ),
]
