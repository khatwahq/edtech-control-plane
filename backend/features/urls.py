from django.urls import path

from . import views

# No DELETE route: a package is archived and restored, never deleted (design/phase-3.md §3.4).
urlpatterns = [
    path("features/catalog/", views.CatalogView.as_view(), name="features-catalog"),
    path("features/packages/", views.PackageListView.as_view(), name="features-packages"),
    path("features/packages/<uuid:pk>/", views.PackageDetailView.as_view(), name="features-package"),
    path("features/packages/<uuid:pk>/archive/", views.PackageArchiveView.as_view(), name="features-package-archive"),
    path("features/packages/<uuid:pk>/restore/", views.PackageRestoreView.as_view(), name="features-package-restore"),
    path("clients/<uuid:pk>/package/", views.ClientPackageView.as_view(), name="features-client-package"),
    path(
        "clients/<uuid:pk>/package/reapply/",
        views.ClientPackageReapplyView.as_view(),
        name="features-client-package-reapply",
    ),
    # the signer (decision 36): the request path; no route returns a file's bytes
    path("clients/<uuid:pk>/features/sign/", views.ClientSignView.as_view(), name="features-client-sign"),
    path("clients/<uuid:pk>/features/requests/", views.ClientRequestsView.as_view(), name="features-client-requests"),
    path("clients/<uuid:pk>/features/files/", views.ClientFilesView.as_view(), name="features-client-files"),
    # the client's "Powered by Khatwa" switch, written into the next signed file only when off
    path(
        "clients/<uuid:pk>/features/powered-by/", views.ClientPoweredByView.as_view(), name="features-client-powered-by"
    ),
    # GAP 7: move a client from the Mac key to the panel's key (an Owner uploads the Mac-signed rotation)
    path(
        "clients/<uuid:pk>/features/mac-rotation/check/",
        views.ClientMacRotationCheckView.as_view(),
        name="features-client-mac-rotation-check",
    ),
    path(
        "clients/<uuid:pk>/features/mac-rotation/",
        views.ClientMacRotationView.as_view(),
        name="features-client-mac-rotation",
    ),
    path("features/requests/<uuid:pk>/", views.RequestDetailView.as_view(), name="features-request"),
    path("features/requests/<uuid:pk>/cancel/", views.RequestCancelView.as_view(), name="features-request-cancel"),
    # suspension (PR 3i): the state is read from deployments' /api/clients/<id>/suspension/
    path("clients/<uuid:pk>/suspend/", views.ClientSuspendView.as_view(), name="features-client-suspend"),
    path("clients/<uuid:pk>/unsuspend/", views.ClientUnsuspendView.as_view(), name="features-client-unsuspend"),
    # a second Owner approves a held suspend now (owner, 17 Dec)
    path(
        "clients/<uuid:pk>/suspend/approve/",
        views.ClientSuspendApproveView.as_view(),
        name="features-client-suspend-approve",
    ),
]
