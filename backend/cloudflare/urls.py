from django.urls import path

from . import views

urlpatterns = [
    path("cloudflare/", views.ConnectionView.as_view(), name="cloudflare-connection"),
    path("cloudflare/test/", views.ConnectionTestView.as_view(), name="cloudflare-connection-test"),
    path("clients/<uuid:pk>/cloudflare/", views.DomainView.as_view(), name="cloudflare-domain"),
    path("clients/<uuid:pk>/cloudflare/real-ip/", views.DomainRealIpView.as_view(), name="cloudflare-real-ip"),
    path("clients/<uuid:pk>/cloudflare/<str:action>/", views.DomainActionView.as_view(), name="cloudflare-action"),
]
