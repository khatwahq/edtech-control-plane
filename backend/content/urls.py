from django.urls import path

from . import picture_views, views

_CLIENT = "content/clients/<uuid:pk>/"

urlpatterns = [
    path(_CLIENT, views.ClientView.as_view(), name="content-client"),
    path(f"{_CLIENT}draft/", views.DraftView.as_view(), name="content-draft"),
    path(f"{_CLIENT}assets/", picture_views.PicturesView.as_view(), name="content-pictures"),
    path(f"{_CLIENT}assets/<str:sha256>/", picture_views.PictureView.as_view(), name="content-picture"),
    path(f"{_CLIENT}versions/", views.VersionsView.as_view(), name="content-versions"),
    path(f"{_CLIENT}versions/<int:number>/", views.VersionView.as_view(), name="content-version"),
    path(f"{_CLIENT}changes/", views.ChangesView.as_view(), name="content-changes"),
]
