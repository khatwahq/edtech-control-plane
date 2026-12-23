from django.urls import path

from . import views

urlpatterns = [
    path("panel-update/", views.OverviewView.as_view(), name="panel-update"),
    path("panel-update/previews/", views.PreviewsView.as_view(), name="panel-update-previews"),
    path("panel-update/previews/<uuid:pk>/", views.PreviewView.as_view(), name="panel-update-preview"),
    path("panel-update/requests/", views.RequestsView.as_view(), name="panel-update-requests"),
    path("panel-update/requests/<uuid:pk>/", views.RequestView.as_view(), name="panel-update-request"),
    path("panel-update/requests/<uuid:pk>/approve/", views.ApproveView.as_view(), name="panel-update-approve"),
    path("panel-update/requests/<uuid:pk>/cancel/", views.CancelView.as_view(), name="panel-update-cancel"),
]
