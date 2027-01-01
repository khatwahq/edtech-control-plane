from django.urls import path

from . import views

urlpatterns = [
    path("video/clients/", views.ClientListView.as_view(), name="video-clients"),
    path("video/clients/<uuid:pk>/", views.ClientView.as_view(), name="video-client"),
    path("video/clients/<uuid:pk>/library/", views.ClientLibraryView.as_view(), name="video-client-library"),
    path("video/clients/<uuid:pk>/library/job/", views.LibraryJobView.as_view(), name="video-library-job"),
    path(
        "video/clients/<uuid:pk>/library/create/",
        views.LibraryRequestView.as_view(action="create"),
        name="video-library-create",
    ),
    path(
        "video/clients/<uuid:pk>/library/check/",
        views.LibraryRequestView.as_view(action="check"),
        name="video-library-check",
    ),
    path(
        "video/clients/<uuid:pk>/library/apply/",
        views.LibraryRequestView.as_view(action="apply"),
        name="video-library-apply",
    ),
    path(
        "video/clients/<uuid:pk>/library/connect/",
        views.LibraryRequestView.as_view(action="connect"),
        name="video-library-connect",
    ),
    path(
        "video/clients/<uuid:pk>/library/setup/",
        views.LibrarySetupView.as_view(action="setup"),
        name="video-library-setup",
    ),
    path(
        "video/clients/<uuid:pk>/library/rotate/",
        views.LibrarySetupView.as_view(action="rotate"),
        name="video-library-rotate",
    ),
    path(
        "video/clients/<uuid:pk>/library/old-key-deleted/",
        views.OldKeyDeletedView.as_view(),
        name="video-library-old-key-deleted",
    ),
    path("video/clients/<uuid:pk>/plan/", views.ClientPlanView.as_view(), name="video-client-plan"),
    path(
        "video/clients/<uuid:pk>/months/<str:month>/extra/",
        views.ClientExtraUsageView.as_view(),
        name="video-client-extra",
    ),
    path("video/rates/", views.RatesView.as_view(), name="video-rates"),
    path("video/prices/", views.PricesView.as_view(), name="video-prices"),
]
