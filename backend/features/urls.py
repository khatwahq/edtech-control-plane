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
]
