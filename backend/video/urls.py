from django.urls import path

from . import views

urlpatterns = [
    path("video/clients/", views.ClientListView.as_view(), name="video-clients"),
    path("video/clients/<uuid:pk>/", views.ClientView.as_view(), name="video-client"),
    path("video/clients/<uuid:pk>/library/", views.ClientLibraryView.as_view(), name="video-client-library"),
    path("video/clients/<uuid:pk>/plan/", views.ClientPlanView.as_view(), name="video-client-plan"),
    path("video/rates/", views.RatesView.as_view(), name="video-rates"),
]
