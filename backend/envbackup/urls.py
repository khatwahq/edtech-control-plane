from django.urls import path

from . import views

urlpatterns = [
    path("env-backups/", views.OverviewView.as_view(), name="env-backup-overview"),
    path("clients/<uuid:pk>/env-backups/", views.ClientCopiesView.as_view(), name="env-backup-client"),
    path("env-backups/<uuid:pk>/download/", views.DownloadView.as_view(), name="env-backup-download"),
    path("env-backups/<uuid:pk>/drills/", views.DrillView.as_view(), name="env-backup-drill"),
]
