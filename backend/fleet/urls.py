from django.urls import path

from . import access_key_views, views

# No DELETE route on clients or servers: they are archived and restored (a contact, personal data, is removed).
urlpatterns = [
    path("clients/", views.ClientListView.as_view(), name="fleet-clients"),
    path("clients/choices/", views.ClientChoicesView.as_view(), name="fleet-client-choices"),
    path("clients/<uuid:pk>/", views.ClientDetailView.as_view(), name="fleet-client"),
    path("clients/<uuid:pk>/pin/", views.ClientPinView.as_view(), name="fleet-client-pin"),
    path(
        "clients/<uuid:pk>/business-source/",
        views.ClientBusinessSourceView.as_view(),
        name="fleet-client-business-source",
    ),
    path("clients/<uuid:pk>/running/", views.ClientRunningView.as_view(), name="fleet-client-running"),
    path("clients/<uuid:pk>/archive/", views.ClientArchiveView.as_view(), name="fleet-client-archive"),
    path("clients/<uuid:pk>/restore/", views.ClientRestoreView.as_view(), name="fleet-client-restore"),
    path("clients/<uuid:pk>/contacts/", views.ClientContactListView.as_view(), name="fleet-client-contacts"),
    path(
        "clients/<uuid:pk>/contacts/<uuid:contact_pk>/",
        views.ClientContactDetailView.as_view(),
        name="fleet-client-contact",
    ),
    path(
        "clients/<uuid:pk>/contacts/<uuid:contact_pk>/remove/",
        views.ClientContactRemoveView.as_view(),
        name="fleet-client-contact-remove",
    ),
    path("server-access/", access_key_views.ServerAccessView.as_view(), name="fleet-server-access"),
    path(
        "server-access/<uuid:pk>/remove/",
        access_key_views.ServerAccessRemoveView.as_view(),
        name="fleet-server-access-remove",
    ),
    path("servers/", views.ServerListView.as_view(), name="fleet-servers"),
    path("servers/<uuid:pk>/", views.ServerDetailView.as_view(), name="fleet-server"),
    path("servers/<uuid:pk>/archive/", views.ServerArchiveView.as_view(), name="fleet-server-archive"),
    path("servers/<uuid:pk>/restore/", views.ServerRestoreView.as_view(), name="fleet-server-restore"),
    path("servers/<uuid:pk>/host-key/", views.ServerHostKeyView.as_view(), name="fleet-server-host-key"),
    path(
        "servers/<uuid:pk>/host-key/revert/",
        views.ServerHostKeyRevertView.as_view(),
        name="fleet-server-host-key-revert",
    ),
    path("servers/<uuid:pk>/installed/", views.ServerInstalledView.as_view(), name="fleet-server-installed"),
    path("servers/<uuid:pk>/cost/", views.ServerCostView.as_view(), name="fleet-server-cost"),
    path(
        "servers/<uuid:pk>/maintenance/start/",
        views.ServerMaintenanceStartView.as_view(),
        name="fleet-server-maintenance-start",
    ),
    path(
        "servers/<uuid:pk>/maintenance/end/",
        views.ServerMaintenanceEndView.as_view(),
        name="fleet-server-maintenance-end",
    ),
]
