from django.urls import path

from . import services, views

# No DELETE route: an entry is hidden, never deleted.
urlpatterns = [
    path("catalogs/", views.CatalogsView.as_view(), name="catalogs"),
    *[
        route
        for name in services.KINDS
        for route in (
            path(
                f"catalogs/{name}/",
                (views.CurrenciesView if name in ("currencies",) else views.EntryCreateView).as_view(list_name=name),
                name=f"catalogs-{name}",
            ),
            path(
                f"catalogs/{name}/order/", views.EntryOrderView.as_view(list_name=name), name=f"catalogs-{name}-order"
            ),
            path(
                f"catalogs/{name}/<uuid:pk>/",
                views.EntryDetailView.as_view(list_name=name),
                name=f"catalogs-{name}-detail",
            ),
        )
    ],
]
