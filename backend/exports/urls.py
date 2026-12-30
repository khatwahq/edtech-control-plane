from django.urls import path

from . import views

urlpatterns = [
    path("exports/", views.ExportView.as_view(), name="export-create"),
    path("exports/datasets/", views.DatasetsView.as_view(), name="export-datasets"),
]
